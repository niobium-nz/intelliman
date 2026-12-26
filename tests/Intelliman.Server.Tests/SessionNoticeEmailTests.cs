using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Intelliman.Core.Recovery;
using Intelliman.Server.Recovery;
using Microsoft.AspNetCore.Builder;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Niobium.Platform.Notification.Email;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class SessionNoticeEmailTests
{
    [TestMethod]
    [DataRow("TEST","PROD")]
    [DataRow("PROD","TEST")]
    public async Task ExistingNiobiumClientUsesOneAttemptAndCloudAloneReceivesReaderNotice(string environment,string foreign)
    {
        var builder = WebApplication.CreateSlimBuilder();
        var tenant = Guid.NewGuid();
        var subject = Guid.NewGuid();
        builder.Configuration.AddInMemoryCollection(new Dictionary<string,string?>
        {
            ["Intelliman:Environment"]=environment,
            ["Intelliman:Dispatch:Enabled"]="true",
            ["Intelliman:Relay:DurableDispatch:Enabled"]="true",
            ["Intelliman:Relay:RecoveryControl:OperatorTenantId"]=tenant.ToString("D"),
            ["Intelliman:Relay:RecoveryControl:OperatorSubjectId"]=subject.ToString("D"),
            ["Intelliman:Relay:SessionNotices:Enabled"]="true",
            ["Intelliman:Relay:SessionNotices:From"]="fixture@example.invalid",
            ["Intelliman:Relay:SessionNotices:To"]="operator@example.invalid",
            ["Intelliman:Relay:SessionNotices:ResendApiKey"]="fixture-not-real",
            ["Intelliman:Relay:SessionNotices:ReaderAccounts:reader:Sources:0"]="1-source"
        });
        SessionNoticeRegistration.Register(builder,builder.Configuration.GetSection("Intelliman"),RecoveryRole.Sender,"sender",["1-source"]);
        Wire wire = new();
        builder.Services.AddHttpClient(nameof(IEmailNotificationClient)).AddHttpMessageHandler(() => wire);
        await using var services = builder.Services.BuildServiceProvider();
        await using var scope = services.CreateAsyncScope();
        var settings = scope.ServiceProvider.GetRequiredService<SessionNoticeSettings>();
        Assert.HasCount(2,settings.DeliveryScopes);
        Assert.AreEqual(environment,settings.Scope.Environment);
        Assert.IsTrue(settings.DeliveryScopes.All(s=>s.Environment==environment));
        var sender = scope.ServiceProvider.GetRequiredService<ISessionNoticeHandoff>();
        DateTimeOffset now = new(2026,12,25,0,0,0,TimeSpan.Zero);
        var noticeScope = settings.DeliveryScopes.Single(s=>s.Role==RecoveryRole.Reader);
        var monitor = new SessionMonitor(environment,RecoveryRole.Reader,"reader",0,0,false,RecoveryObservedSession.Unavailable,null);
        var intent = SessionNotifications.Observe(noticeScope,monitor,null,new("weekly",now,7),now).Intents.Single();
        var claim = SessionNotifications.Advance(intent,Guid.NewGuid(),now);
        wire.Fail = true;
        Assert.IsNull(await sender.HandoffAsync(claim,default));
        Assert.AreEqual(1,wire.Calls); // no hidden resilience-handler retry
        wire.Fail = false;
        var receipt = await sender.HandoffAsync(claim,default); // distinct fixture call, actual runner never retries an unknown claim
        Assert.IsNotNull(receipt);
        Assert.AreEqual(64,receipt.Length);
        Assert.AreEqual(2,wire.Calls);
        await Assert.ThrowsExactlyAsync<NoticeNotSubmittedException>(()=>sender.HandoffAsync(claim with
        { AccountAlias="unconfigured" },default));
        await Assert.ThrowsExactlyAsync<NoticeNotSubmittedException>(()=>sender.HandoffAsync(claim with
        { Environment=foreign },default));
        Assert.AreEqual(2,wire.Calls);
    }

    private sealed class Wire : DelegatingHandler
    {
        internal bool Fail;
        internal int Calls;
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
        {
            Calls++;
            Assert.AreEqual("api.resend.com",request.RequestUri!.Host);
            Assert.AreEqual("/emails",request.RequestUri.AbsolutePath);
            Assert.AreEqual(HttpMethod.Post,request.Method);
            using var body = JsonDocument.Parse(await request.Content!.ReadAsStringAsync(token));
            StringAssert.Contains(body.RootElement.GetProperty("html").GetString()!,"not a predicted authentication expiry");
            return Fail ? new(HttpStatusCode.ServiceUnavailable)
                : new(HttpStatusCode.OK) { Content = JsonContent.Create(new { id="fictional-receipt" }) };
        }
    }
}
