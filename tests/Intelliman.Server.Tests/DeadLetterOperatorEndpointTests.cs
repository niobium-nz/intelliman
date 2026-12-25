using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Security.Cryptography;
using System.Text.Json;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Recovery;
using Intelliman.Core.Direct;
using Intelliman.Core.Recovery;
using Intelliman.Server.Recovery;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class DeadLetterOperatorEndpointTests
{
    private const string Section = "Intelliman:DeadLetterOperator:";
    private const string Path = "/operator/dead-letter";
    private static readonly string OperatorKey = new('a',64), Fingerprint = new('c',64);
    private static readonly Guid Tenant = Guid.NewGuid(), Subject = Guid.NewGuid();
    private static readonly DateTimeOffset Now = new(2026,12,25,0,0,0,TimeSpan.Zero);
    private static readonly DeadLetterScope Scope = new(DeploymentEnvironment.Test,"intelliman-sb-test",RelayQueue.Dispatch);

    private static Dictionary<string,string?> Settings() => new()
    {
        ["Intelliman:Environment"] = "Test", ["Intelliman:Role"] = "Dispatcher",
        [Section+"Enabled"] = "true", [Section+"Namespace"] = DeadLetterOperatorEndpoint.Namespace,
        [Section+"TableEndpoint"] = DeadLetterOperatorEndpoint.TableEndpoint,
        [Section+"BlobEndpoint"] = DeadLetterOperatorEndpoint.BlobEndpoint,
        ["WHATSAPP_SENDER_OPERATOR_KEY"] = OperatorKey,
        ["Intelliman:Relay:RecoveryControl:OperatorTenantId"] = Tenant.ToString("D"), ["Intelliman:Relay:RecoveryControl:OperatorSubjectId"] = Subject.ToString("D"),
        [Section+"ClientId"] = Guid.NewGuid().ToString("D"), [Section+"PublisherApp"] = "edge",
        [Section+"PublisherComponent"] = "producer", [Section+"CatalogAccountFingerprint"] = Fingerprint,
        [Section+"RoutingRevision"] = "rev", [Section+"AccountAlias"] = "sender",
        [Section+"Routes:WhatsApp:route:SourceId"] = "source", [Section+"Routes:WhatsApp:route:Destinations:0"] = "one",
        [Section+"Destinations:one:GroupId"] = "123456@g.us"
    };

    private sealed class Fixture : IDeadLetterPeekTransport, IPublicationIntentStore, IPublicationPayloadStore,
        ITargetDeliveryStore, IDeadLetterRepairIntentStore
    {
        internal int Peeks, Creates;
        internal long Sequence = 20;
        internal DeadLetterRepairIntent? Intent;
        internal readonly DispatchPostCommand Command;
        internal readonly PublicationIntent Publication;
        internal readonly byte[] Payload, Envelope;
        internal readonly FrozenDispatchPlan Plan;
        internal TargetDeliveryState State;
        public Fixture()
        {
            Command = DispatchPostCommand.Create("route","rev",new(new(SourceKind.WhatsApp,"source"),"fixture-post",Now,Now,"private fixture text",[]),
                [new("one")]);
            Payload = JsonSerializer.SerializeToUtf8Bytes(Command,JsonSerializerOptions.Web);
            Publication = PublicationIntentTransitions.Claim(PublicationIntentTransitions.Create(Command,Payload,Now),Now,TimeSpan.FromMinutes(1))!;
            string binding = Convert.ToHexStringLower(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(
                new { Schema=1, Account="sender", Alias="one", Address="123456@g.us", Fingerprint })));
            Plan = TargetDeliveryLedger.FreezePlan(Command,"sender",[binding]);
            State = TargetDeliveryLedger.Initial(Plan.Targets[0]) with { StoreETag = "initial" };
            for (int i=0;i<3;i++)
            {
                var claim = TargetDeliveryLedger.Admit(State,Now,Guid.NewGuid().ToString("N")).State;
                State = TargetDeliveryLedger.RefuseBeforeSubmit(claim,claim.Version,claim.ClaimId!,Now) with { StoreETag = "tag-"+i };
            }
            Envelope = JsonSerializer.SerializeToUtf8Bytes(new { specversion="1.0",type="com.dapr.event.sent",id="event",source="edge",
                pubsubname="producer",topic=Scope.QueueName,datacontenttype="application/json",data=Command },JsonSerializerOptions.Web);
        }

        public Task<IReadOnlyList<PeekedDeadLetter>> PeekAsync(DeadLetterScope scope,long sequence,int max,CancellationToken token)
        {
            Assert.AreEqual(Scope,scope);
            Assert.IsTrue(max <= 50);
            Peeks++;
            return Task.FromResult<IReadOnlyList<PeekedDeadLetter>>(sequence <= Sequence
                ? [new(Sequence,Envelope,"MaxDeliveryCountExceeded",10,new string('e',64))] : []);
        }
        public Task<StoredPublicationIntent?> ReadAsync(string source,string post,CancellationToken token)
            => Task.FromResult<StoredPublicationIntent?>(source==Publication.Source && post==Publication.Post ? new(Publication,"publication") : null);
        public Task<bool> TryCreateAsync(PublicationIntent intent,CancellationToken token) => throw new NotSupportedException();
        public Task<bool> TryReplaceAsync(string etag,PublicationIntent next,CancellationToken token) => throw new NotSupportedException();
        public Task PutAsync(string sha,ReadOnlyMemory<byte> bytes,CancellationToken token) => throw new NotSupportedException();
        public Task<byte[]> ReadAsync(string sha,int limit,CancellationToken token) => Task.FromResult(Payload);
        public Task<FrozenDispatchPlan?> ReadPlanAsync(string job,CancellationToken token)
            => Task.FromResult<FrozenDispatchPlan?>(job==Plan.JobId ? Plan : null);
        Task<TargetDeliveryState?> ITargetDeliveryStore.ReadAsync(string job,string key,CancellationToken token)
            => Task.FromResult<TargetDeliveryState?>(job==Plan.JobId && key==State.Target.TargetKey ? State : null);
        public Task<bool> TryCreatePlanAsync(FrozenDispatchPlan plan,CancellationToken token) => throw new NotSupportedException();
        public Task<bool> TryCreateAsync(TargetDeliveryState state,CancellationToken token) => throw new NotSupportedException();
        public Task<bool> TryReplaceAsync(TargetDeliveryState expected,TargetDeliveryState replacement,CancellationToken token) => throw new NotSupportedException();
        Task<DeadLetterRepairIntent?> IDeadLetterRepairIntentStore.ReadAsync(string scope,string key,CancellationToken token)
            => Task.FromResult(Intent?.ScopeKey==scope && Intent.OwnershipKey==key ? Intent : null);
        public Task<bool> TryCreateAsync(DeadLetterRepairIntent row,CancellationToken token)
        {
            if (Intent != null) return Task.FromResult(false);
            Creates++;
            Intent = row with { ETag = "intent-fixture" };
            return Task.FromResult(true);
        }
    }
    private static WebApplicationFactory<Program> WithFakes(ScaffoldServerFactory origin,Fixture fixture,string peer="127.0.0.1")
        => origin.WithWebHostBuilder(builder => builder.ConfigureServices(services =>
        {
            services.AddSingleton<IStartupFilter>(new PeerAddress(IPAddress.Parse(peer)));
            services.RemoveAll<IDeadLetterPeekTransport>(); services.AddSingleton<IDeadLetterPeekTransport>(fixture);
            services.RemoveAll<IPublicationIntentStore>(); services.AddSingleton<IPublicationIntentStore>(fixture);
            services.RemoveAll<IPublicationPayloadStore>(); services.AddSingleton<IPublicationPayloadStore>(fixture);
            services.RemoveAll<ITargetDeliveryStore>(); services.AddSingleton<ITargetDeliveryStore>(fixture);
            services.RemoveAll<IDeadLetterRepairIntentStore>(); services.AddSingleton<IDeadLetterRepairIntentStore>(fixture);
        }));
    private static async Task<HttpResponseMessage> Post(HttpClient client,string operation,object body,
        bool authenticated=true,string? forwarded=null)
    {
        using var request = new HttpRequestMessage(HttpMethod.Post,Path+"/"+operation) { Content=JsonContent.Create(body) };
        request.Headers.Add("X-Intelliman-Operation","dead-letter");
        if (authenticated) request.Headers.Authorization = new AuthenticationHeaderValue("Bearer",OperatorKey);
        if (forwarded != null) request.Headers.Add("X-Forwarded-For",forwarded);
        return await client.SendAsync(request);
    }

    [TestMethod]
    public async Task PrivateOptInRequiresActorBoundPreviewAndExplicitConfirmationBeforeRecordingOnly()
    {
        var f = new Fixture();
        await using var origin = new ScaffoldServerFactory("Production",Settings());
        await using var app = WithFakes(origin,f);
        using var client = app.CreateClient();
        object scan = new { fromSequenceNumber=0L,maximumMessages=1 };
        Assert.AreEqual(HttpStatusCode.Unauthorized,(await Post(client,"inspect",scan,false)).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound,(await Post(client,"inspect",scan,forwarded:"127.0.0.1")).StatusCode);
        Assert.AreEqual(0,f.Peeks);
        var response = await Post(client,"inspect",scan);
        Assert.AreEqual(HttpStatusCode.OK,response.StatusCode);
        Assert.IsTrue(response.Headers.CacheControl!.NoStore);
        var page = await response.Content.ReadFromJsonAsync<DeadLetterPage>();
        Assert.IsNotNull(page);
        var evidence = page.Items.Single();
        string redacted = JsonSerializer.Serialize(page);
        Assert.IsFalse(redacted.Contains("private fixture text",StringComparison.Ordinal));
        Assert.IsFalse(redacted.Contains("123456@g.us",StringComparison.Ordinal));
        Guid id = Guid.NewGuid();
        string reason = "controlled fixture";
        var previewResponse = await Post(client,"preview",new { evidence, action=RepairAction.ResumeExhausted, repairId=id, reason, targetKey=f.State.Target.TargetKey });
        Assert.AreEqual(HttpStatusCode.OK,previewResponse.StatusCode);
        using var preview = JsonDocument.Parse(await previewResponse.Content.ReadAsStringAsync());
        var root = preview.RootElement;
        Assert.IsFalse(root.GetProperty("executionAvailable").GetBoolean());
        var request = root.GetProperty("request").Deserialize<DeadLetterRepairRequest>(JsonSerializerOptions.Web)!;
        string ownership = root.GetProperty("preview").GetProperty("ownershipSha256").GetString()!;
        object admit = new { repairId=id,reason,request,expectedOwnershipSha256=ownership,confirm=true };
        Assert.AreEqual(HttpStatusCode.BadRequest,(await Post(client,"admit",new { repairId=id,reason,request,expectedOwnershipSha256=ownership,confirm=false })).StatusCode);
        Assert.AreEqual(HttpStatusCode.Unauthorized,(await Post(client,"admit",new { repairId=id,reason="changed",request,expectedOwnershipSha256=ownership,confirm=true })).StatusCode);
        Assert.AreEqual(HttpStatusCode.Unauthorized,(await Post(client,"admit",new { repairId=Guid.NewGuid(),reason,request,expectedOwnershipSha256=ownership,confirm=true })).StatusCode);
        Assert.AreEqual(HttpStatusCode.Unauthorized,(await Post(client,"admit",new { repairId=id,reason,request,expectedOwnershipSha256=new string('9',64),confirm=true })).StatusCode);
        Assert.AreEqual(0,f.Creates);
        var admitted = await Post(client,"admit",admit);
        Assert.AreEqual(HttpStatusCode.Created,admitted.StatusCode);
        using var result = JsonDocument.Parse(await admitted.Content.ReadAsStringAsync());
        Assert.IsFalse(result.RootElement.GetProperty("executionAvailable").GetBoolean());
        Assert.IsTrue(result.RootElement.GetProperty("originalNotSettledByOperator").GetBoolean());
        Assert.AreEqual(Tenant,f.Intent!.ActorTenant);
        Assert.AreEqual(Subject,f.Intent.ActorSubject);
        Assert.AreEqual(f.Command.JobId,f.Intent.JobId);
        Assert.AreEqual(1,f.Creates);
        Assert.AreEqual(HttpStatusCode.Created,(await Post(client,"admit",admit)).StatusCode);
        Assert.AreEqual(1,f.Creates);
        int peeks = f.Peeks;
        Assert.AreEqual(HttpStatusCode.OK,(await Post(client,"status",new { repairId=id,evidence,expectedOwnershipSha256=ownership })).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound,(await Post(client,"status",new { repairId=Guid.NewGuid(),evidence,expectedOwnershipSha256=ownership })).StatusCode);
        Assert.AreEqual(peeks,f.Peeks);
        f.State = f.State with { StoreETag="changed" };
        Assert.AreEqual(HttpStatusCode.Conflict,(await Post(client,"admit",admit)).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound,(await Post(client,"execute",admit)).StatusCode);
    }

    [TestMethod]
    public async Task BrowserUsesSamePrivateAuthorizationAndPreservesLargeExactNumbers()
    {
        const long sequence = 9007199254740993L; // deliberately outside JS safe integer range
        var f = new Fixture { Sequence=sequence };
        await using var origin = new ScaffoldServerFactory("Production",Settings());
        await using var nonLocal = WithFakes(origin,f,"192.0.2.1");
        using var remote = nonLocal.CreateClient();
        Assert.AreEqual(HttpStatusCode.NotFound,(await remote.GetAsync(Path)).StatusCode);
        await using var app = WithFakes(origin,f);
        using var client = app.CreateClient();
        var shell = await client.GetAsync(Path);
        Assert.AreEqual(HttpStatusCode.OK,shell.StatusCode);
        Assert.IsTrue(shell.Headers.CacheControl!.NoStore);
        Assert.IsTrue(shell.Headers.Contains("Content-Security-Policy"));
        Assert.AreEqual(HttpStatusCode.OK,(await client.GetAsync(Path+"/app.js")).StatusCode);
        Assert.AreEqual(0,f.Peeks);
        var scan = new { fromSequenceNumber="9007199254740993",maximumMessages="1" };
        Assert.AreEqual(HttpStatusCode.Unauthorized,(await Post(client,"ui/inspect",scan,false)).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound,(await Post(client,"ui/inspect",scan,forwarded:"127.0.0.1")).StatusCode);
        Assert.AreEqual(0,f.Peeks);
        var response = await Post(client,"ui/inspect",scan);
        Assert.AreEqual(HttpStatusCode.OK,response.StatusCode);
        using var page = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        var evidence = page.RootElement.GetProperty("items")[0];
        Assert.AreEqual("9007199254740993",evidence.GetProperty("sequenceNumber").GetString());
        Assert.AreEqual("9007199254740994",page.RootElement.GetProperty("nextSequence").GetString());
        Guid id=Guid.NewGuid(); const string reason="browser fixture";
        var p = await Post(client,"ui/preview",new { evidence,action=RepairAction.ResumeExhausted,repairId=id,reason,targetKey=f.State.Target.TargetKey });
        Assert.AreEqual(HttpStatusCode.OK,p.StatusCode);
        using var preview = JsonDocument.Parse(await p.Content.ReadAsStringAsync());
        var request=preview.RootElement.GetProperty("request");
        string ownership=preview.RootElement.GetProperty("preview").GetProperty("ownershipSha256").GetString()!;
        Assert.AreEqual("9007199254740993",request.GetProperty("evidence").GetProperty("sequenceNumber").GetString());
        Assert.AreEqual(0,f.Creates);
        Assert.AreEqual(HttpStatusCode.BadRequest,(await Post(client,"ui/admit",new { repairId=id,reason,request,expectedOwnershipSha256=ownership,confirm=false })).StatusCode);
        var admitted=await Post(client,"ui/admit",new { repairId=id,reason,request,expectedOwnershipSha256=ownership,confirm=true });
        Assert.AreEqual(HttpStatusCode.Created,admitted.StatusCode);
        Assert.AreEqual(sequence,f.Intent!.SequenceNumber);
        Assert.AreEqual(1,f.Creates);
        int peeks=f.Peeks;
        Assert.AreEqual(HttpStatusCode.OK,(await Post(client,"ui/status",new { repairId=id,evidence,expectedOwnershipSha256=ownership })).StatusCode);
        Assert.AreEqual(peeks,f.Peeks);
        Assert.AreEqual(HttpStatusCode.NotFound,(await Post(client,"ui/execute",new { repairId=id,confirm=true })).StatusCode);
    }

    [TestMethod]
    [DataRow("Intelliman:Environment","Prod")]
    [DataRow("Intelliman:Role","Edge")]
    [DataRow("Intelliman:Relay:Enabled","true")]
    [DataRow("Intelliman:WhatsAppOnboarding:Enabled","true")]
    [DataRow(Section+"Namespace","intelliman-sb-prod.servicebus.windows.net")]
    [DataRow("WHATSAPP_SENDER_OPERATOR_KEY","weak")]
    public async Task RefusesCrossEnvironmentAndCoHostedWorkerProfiles(string setting,string value)
    {
        var settings = Settings(); settings[setting]=value;
        await using var origin = new ScaffoldServerFactory("Production",settings);
        Assert.ThrowsExactly<InvalidOperationException>(() => origin.CreateClient());
    }

    [TestMethod]
    public async Task ChangedBindingCannotPreviewAndNonLoopbackCannotPeek()
    {
        var settings = Settings(); settings[Section+"CatalogAccountFingerprint"]=new string('d',64);
        var f = new Fixture();
        await using var origin = new ScaffoldServerFactory("Production",settings);
        await using var nonLocal = WithFakes(origin,f,"192.0.2.1");
        using var remote = nonLocal.CreateClient();
        Assert.AreEqual(HttpStatusCode.NotFound,(await Post(remote,"inspect",new { fromSequenceNumber=0L,maximumMessages=1 })).StatusCode);
        Assert.AreEqual(0,f.Peeks);
        await using var app = WithFakes(origin,f);
        using var client=app.CreateClient();
        var scan=await Post(client,"inspect",new { fromSequenceNumber=0L,maximumMessages=1 });
        var page=await scan.Content.ReadFromJsonAsync<DeadLetterPage>();
        Assert.AreEqual(HttpStatusCode.Conflict,(await Post(client,"preview",new { evidence=page!.Items.Single(),action=RepairAction.ResumeExhausted,repairId=Guid.NewGuid(),reason="fixture" })).StatusCode);
        Assert.AreEqual(0,f.Creates);
    }
}
