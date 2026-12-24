using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Intelliman.Contracts.Invitations;
using Intelliman.Core.Invitations;
using Intelliman.Server.Invitations;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Routing;
using Microsoft.Extensions.DependencyInjection;
using Niobium.Messaging.Dapr;

namespace Intelliman.Server.Tests;
[TestClass]
public sealed class InvitationExecutionTests
{
    private static readonly DateTimeOffset Now=new(2026,12,25,0,0,0,TimeSpan.Zero);
    private const string Number="+12025550100", Code="FictionalCodeNotReal";
    private static readonly string Digest=new('a',64);
    private static readonly string Link=Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes("https://chat.whatsapp.com/"+Code)));
    private static readonly InviteBinding Binding=new("sender","group",Digest,Link,true,InviteMode.ExistingLink);
    private static readonly InvitationPolicy Policy=new("TEST",[Binding],[("producer","sender","group")],true);
    private sealed class Clock:TimeProvider{public override DateTimeOffset GetUtcNow()=>Now;}
    private sealed class Consents(InvitationAdmission admission,InviteWhatsAppGroupMemberCommand command):IInvitationConsentReader
    {
        internal bool Revoked;
        public Task<InvitationConsent?> ReadAsync(string env,string producer,string recipient,string binding,CancellationToken token)
            => Task.FromResult<InvitationConsent?>(new(env,producer,admission.RecipientCommitment(env,command),binding,new string('c',64),Now,Now.AddMinutes(5),true,!Revoked,Revoked));
    }
    private sealed class Store:IInvitationAuditStore
    {
        private InvitationAudit? saved;
        internal int Reservations;
        internal bool LoseClaim,Limited;
        public Task<InvitationAudit?> ReadAsync(string env,Guid id,CancellationToken token)=>Task.FromResult(saved);
        public Task<bool> TryCreateAsync(InvitationAudit record,CancellationToken token)
        { if(saved!=null)return Task.FromResult(false);saved=record with {StoreETag="tag0"};return Task.FromResult(true); }
        public Task<bool> TryReplaceAsync(InvitationAudit expected,InvitationAudit replacement,CancellationToken token)
        {if(saved!=expected)return Task.FromResult(false);saved=replacement with {StoreETag="tag"+replacement.Version};return Task.FromResult(true);}
        public Task<InviteReserveStatus> TryReserveAsync(InvitationAudit expected,InvitationAudit claimed,DateTimeOffset hour,int p,int g,CancellationToken token)
        {
            if(Limited)return Task.FromResult(InviteReserveStatus.RateLimited);
            if(saved!=expected)return Task.FromResult(InviteReserveStatus.Conflict);
            saved=claimed with {StoreETag="tag"+claimed.Version};Reservations++;
            if(LoseClaim)throw new IOException("fictional lost claim response");
            return Task.FromResult(InviteReserveStatus.Reserved);
        }
    }
    private sealed class Wire:IExistingLinkWire
    {
        internal int Reads,Sends;
        internal bool Lost,WrongLink,Member,Unavailable;
        public Task<ExistingLinkObservation> ObserveAsync(InviteWhatsAppGroupMemberCommand command,InvitationAudit audit,CancellationToken token)
        {
            Reads++;
            if(Unavailable)throw new IOException("fictional preflight unavailable");
            var proof=new InvitationRuntimeProof("TEST","sender",Digest,Link,audit.RecipientCommitment,Now,true,true,
                Member?InviteContactState.VerifiedMember:InviteContactState.VerifiedNonMember);
            return Task.FromResult(new ExistingLinkObservation(proof,WrongLink?"AnotherFictionalCode":Code,Number[1..]+"@c.us"));
        }
        public Task<InvitationProviderResult> SendPrivateInviteOnceAsync(string address,string message,CancellationToken token)
        {
            Sends++;Assert.AreEqual(Number[1..]+"@c.us",address);
            Assert.AreEqual("You are invited to join this WhatsApp group if you wish: https://chat.whatsapp.com/"+Code,message);
            if(Lost)throw new IOException("fictional uncertain send");
            return Task.FromResult(new InvitationProviderResult(InviteProviderDecision.Accepted,new string('d',64)));
        }
    }
    private static (InvitationExecution Runner,Store Store,Wire Wire,Consents Consent,InviteWhatsAppGroupMemberCommand Command) Fixture()
    {
        var command=new InviteWhatsAppGroupMemberCommand(1,Guid.NewGuid(),Number,"group","sender",Now,Now.AddMinutes(10));
        var admission=new InvitationAdmission(new byte[32],"fixture");
        var store=new Store();var wire=new Wire();var consent=new Consents(admission,command);var provider=new ExistingLinkInvitation(wire,new Clock());
        return(new InvitationExecution(admission,store,consent,provider,provider,new Clock()),store,wire,consent,command);
    }
    [TestMethod]
    public async Task AcceptedPrivateInvitationHasSingleProviderActionAndNoReplay()
    {
        var f=Fixture();
        Assert.AreEqual(InvitationExecutionResult.Terminal,await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default));
        Assert.AreEqual(InvitationExecutionResult.Terminal,await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default));
        Assert.AreEqual(1,f.Wire.Sends);Assert.AreEqual(1,f.Store.Reservations);
        var audit=(await f.Store.ReadAsync("TEST",f.Command.CommandId,default))!;
        Assert.AreEqual(InviteState.Accepted,audit.State);
        var json=JsonSerializer.Serialize(audit);
        Assert.IsFalse(json.Contains(Number,StringComparison.Ordinal));Assert.IsFalse(json.Contains(Code,StringComparison.Ordinal));
    }
    [TestMethod]
    public async Task LostSendAndLostReservationNeverAuthorizeRepeat()
    {
        var f=Fixture();f.Wire.Lost=true;
        await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default);await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default);
        Assert.AreEqual(1,f.Wire.Sends);Assert.AreEqual(InviteState.Unknown,(await f.Store.ReadAsync("TEST",f.Command.CommandId,default))!.State);
        f=Fixture();f.Store.LoseClaim=true;
        await Assert.ThrowsExactlyAsync<IOException>(()=>f.Runner.ExecuteAsync(Policy,"producer",f.Command,default));
        await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default);
        Assert.AreEqual(0,f.Wire.Sends);Assert.AreEqual(InviteState.Submitting,(await f.Store.ReadAsync("TEST",f.Command.CommandId,default))!.State);
    }
    [TestMethod]
    public async Task ChangedLinkMemberRevocationAndQuotaNeverSend()
    {
        foreach(int kind in Enumerable.Range(0,4))
        {
            var f=Fixture();
            f.Wire.WrongLink=kind==0;f.Wire.Member=kind==1;f.Consent.Revoked=kind==2;f.Store.Limited=kind==3;
            await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default);
            Assert.AreEqual(0,f.Wire.Sends);
            Assert.AreEqual(new[]{InviteState.PolicyRefused,InviteState.AlreadyMember,InviteState.OptedOut,InviteState.RateLimited}[kind],(await f.Store.ReadAsync("TEST",f.Command.CommandId,default))!.State);
        }
    }
    [TestMethod]
    public async Task BoundedRetryBeforeAnySubmitThenTerminal()
    {
        var f=Fixture();f.Wire.Unavailable=true;
        Assert.AreEqual(InvitationExecutionResult.RetryBeforeSubmit,await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default));
        Assert.AreEqual(InvitationExecutionResult.RetryBeforeSubmit,await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default));
        Assert.AreEqual(InvitationExecutionResult.Terminal,await f.Runner.ExecuteAsync(Policy,"producer",f.Command,default));
        Assert.AreEqual(0,f.Wire.Sends);
    }
    [TestMethod]
    public async Task ActualMappedDaprPairAcceptsOnlyExactDedicatedInvitationEnvelope()
    {
        var f=Fixture();var builder=WebApplication.CreateSlimBuilder();
        builder.Services.AddSingleton(f.Runner);builder.Services.AddSingleton(new InvitationWorkerScope(Policy,"producer"));
        builder.Services.AddScoped<IDaprQueueHandler<InviteWhatsAppGroupMemberCommand>,InvitationQueueHandler>();
        await using var app=builder.Build();
        new InvitationSubscription("invitation-bus","producer-app","producer-invitations").Map(app);
        var endpoint=((IEndpointRouteBuilder)app).DataSources.SelectMany(d=>d.Endpoints).OfType<RouteEndpoint>().Single(e=>e.RoutePattern.RawText=="/dapr/receive");
        async Task<string> Invoke(string sender,string component,string topic)
        {
            await using var scope=app.Services.CreateAsyncScope();var ctx=new DefaultHttpContext{RequestServices=scope.ServiceProvider};
            ctx.Connection.RemoteIpAddress=IPAddress.Loopback;ctx.Request.ContentType="application/cloudevents+json";
            ctx.Request.Body=new MemoryStream(JsonSerializer.SerializeToUtf8Bytes(new{specversion="1.0",type="com.dapr.event.sent",id="fixture",source=sender,pubsubname=component,topic,datacontenttype="application/json",data=f.Command},JsonSerializerOptions.Web));
            ctx.Response.Body=new MemoryStream();await endpoint.RequestDelegate!(ctx);
            return JsonDocument.Parse(((MemoryStream)ctx.Response.Body).ToArray()).RootElement.GetProperty("status").GetString()!;
        }
        Assert.AreEqual("RETRY",await Invoke("wrong","producer-invitations",InviteWhatsAppGroupMemberCommand.Queue));
        Assert.AreEqual("RETRY",await Invoke("producer-app","wrong",InviteWhatsAppGroupMemberCommand.Queue));
        Assert.AreEqual("RETRY",await Invoke("producer-app","producer-invitations","dispatchpostcommand"));
        Assert.AreEqual(0,f.Wire.Sends);
        Assert.AreEqual("SUCCESS",await Invoke("producer-app","producer-invitations",InviteWhatsAppGroupMemberCommand.Queue));
        Assert.AreEqual("SUCCESS",await Invoke("producer-app","producer-invitations",InviteWhatsAppGroupMemberCommand.Queue));
        Assert.AreEqual(1,f.Wire.Sends);
    }
}
