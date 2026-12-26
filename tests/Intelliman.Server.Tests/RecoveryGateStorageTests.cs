using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json;
using Azure.Core.Pipeline;
using Azure.Data.Tables;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Core.Hosting;
using Intelliman.Core.Recovery;
using Intelliman.Server.Direct;
using Intelliman.Server.Recovery;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.DependencyInjection;
using Niobium;
using Niobium.Database.StorageTable;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class RecoveryGateStorageTests
{
    private static readonly DateTimeOffset Now = new(2026, 12, 25, 0, 0, 0, TimeSpan.Zero);
    private static readonly RecoveryActor Actor = new(Guid.Parse("11111111-1111-1111-1111-111111111111"),
        Guid.Parse("22222222-2222-2222-2222-222222222222"));
    private static readonly RecoveryScope Scope = new("TEST", RecoveryRole.Sender, "sender", [Actor], ["1-source"]);
    private static readonly string Partition = TableRecoveryControlStore.Partition(Scope);

    [TestMethod]
    public async Task ActualSdkBatchesGateAndAuditWithExactConditionalTag()
    {
        using Wire wire = new();
        var store = new TableRecoveryControlStore(wire,Scope);
        RecoveryGate gate = (await store.ReadGateAsync(Scope, default))!;
        Assert.IsFalse(gate.Paused);
        Assert.AreEqual("W/\"gate-1\"", gate.StoreETag);
        var action = new RecoveryAction(Guid.NewGuid(), Scope.Environment, Scope.AccountAlias, Actor,
            RecoveryActionKind.PauseAdmission, "fixture pause");
        var (next, audit) = OperatorRecovery.Apply(Scope, Actor, gate, action, null, Now);
        Assert.IsTrue(await store.TryApplyAsync(gate, next, audit, default));
        StringAssert.Contains(wire.LastBatch!, "W/\"gate-1\"");
        StringAssert.Contains(wire.LastBatch!, "action-" + action.ActionId.ToString("N"));
        StringAssert.Contains(wire.LastBatch!, Partition);
        Assert.AreEqual(1, wire.Batches);
        wire.Conflict = true;
        Assert.IsFalse(await store.TryApplyAsync(gate, next, audit, default));
        Assert.AreEqual(2, wire.Batches);
    }

    [TestMethod]
    public async Task AdmissionUsesCurrentGateAndExactTargetVersion()
    {
        using Wire wire = new();
        var store = new TableRecoveryControlStore(wire,Scope);
        var source = new SourceIdentity(SourceKind.WhatsApp, "source");
        var route = new DirectRoute(source, "route", ["group"]);
        var routes = new EdgeRoutes("rev", [route]);
        var command = routes.Route(new(source, "post", Now, Now, "fixture", []));
        var plan = TargetDeliveryLedger.FreezePlan(command, "sender", [new string('a', 64)]);
        byte[] payload = JsonSerializer.SerializeToUtf8Bytes(command, JsonSerializerOptions.Web);
        var publication = PublicationIntentTransitions.Claim(PublicationIntentTransitions.Create(command, payload, Now),
            Now, TimeSpan.FromMinutes(2))!;
        var stored = new StoredPublicationIntent(publication, "pub-tag");
        var target = TargetDeliveryLedger.Initial(plan.Targets[0]) with { StoreETag = "target-tag" };
        var adapter = new TableDispatchAdmissionGate(store, Scope, routes, new Clock());
        var permit = await adapter.TryGrantAsync(command, stored, plan, target, "unique-claim", null, default);
        Assert.IsNotNull(permit);
        Assert.AreEqual("unique-claim", permit.ClaimId);
        Assert.AreEqual("target-tag", permit.TargetETag);
        Assert.AreEqual(target.Version, permit.TargetVersion);
        Assert.AreEqual(Now.AddSeconds(20), permit.ExpiresAt);
        StringAssert.Contains(wire.LastBatch!, "dispatch-");
        StringAssert.Contains(wire.LastBatch!, "target-tag");
        wire.Paused = true;
        Assert.IsNull(await adapter.TryGrantAsync(command, stored, plan, target, "another-claim", null, default));
        Assert.AreEqual(1, wire.Batches);
        wire.Paused = false;
        wire.Conflict = true;
        Assert.IsNull(await adapter.TryGrantAsync(command, stored, plan, target, "another-claim", null, default));
        Assert.AreEqual(2, wire.Batches);
    }

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public async Task PrivateOperatorPauseResumeAuditsExactActionAndReadsBackLostResponse(string stage)
    {
        var owner=Scope with {Environment=stage};
        var store = new OperatorFixture(stage);
        var builder = WebApplication.CreateSlimBuilder();
        builder.WebHost.UseTestServer();
        // In this isolated mapped fixture only, admit the fictional host at the outer HTTP filter.
        // The endpoint itself must refuse it before reading the recovery store.
        builder.Configuration["AllowedHosts"] = "localhost;fictional-external.invalid";
        builder.Services.AddSingleton<IRecoveryGateControl>(store);
        await using var app = builder.Build();
        app.Use((context, continuation) =>
        {
            context.Connection.RemoteIpAddress = IPAddress.Loopback;
            return continuation(context);
        });
        new RecoveryAdmissionEndpoint(new string('a', 64), owner, Actor, new Clock()).Map(app);
        await app.StartAsync();
        using HttpClient client = app.GetTestClient();
        const string path = "/operator/recovery/admission";
        client.BaseAddress = new Uri("http://localhost");
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.GetAsync(path)).StatusCode);
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", new string('a', 64));
        Guid actionId = Guid.NewGuid();
        foreach(var (host,header) in new (string,string?)[]{
            ("fictional-external.invalid",null),("localhost","X-Forwarded-Host"),
            ("localhost","Forwarded"),("localhost","X-Forwarded-For")})
        foreach(string method in new[]{"GET","POST"})
        {
            // Use a consistent fictional in-memory request authority.
            using var rejected=new HttpRequestMessage(new HttpMethod(method),new Uri("http://"+host+(method=="GET"?path:path+"/pause")));
            rejected.Headers.Host=host;
            if(header is not null)rejected.Headers.TryAddWithoutValidation(header,"localhost");
            if(method=="POST")
            {
                rejected.Headers.Add("X-Intelliman-Operation","pause");
                rejected.Content=new StringContent(JsonSerializer.Serialize(new {actionId=actionId.ToString("D"),reason="fictional"}),
                    Encoding.UTF8,"application/json");
            }
            using var denied=await client.SendAsync(rejected);
            Assert.AreEqual(HttpStatusCode.NotFound,denied.StatusCode,host+"/"+header+"/"+method);
        }
        Assert.AreEqual(0,store.GateReads);Assert.AreEqual(0,store.AuditReads);Assert.AreEqual(0,store.Writes);
        Assert.AreEqual(HttpStatusCode.OK, (await client.GetAsync(path)).StatusCode);
        async Task<HttpStatusCode> Action(string operation, Guid id, string reason, bool forwarded = false)
        {
            using var request = new HttpRequestMessage(HttpMethod.Post, path + "/" + operation)
            { Content = new StringContent(JsonSerializer.Serialize(new { actionId = id.ToString("D"), reason }), Encoding.UTF8, "application/json") };
            request.Headers.Add("X-Intelliman-Operation", operation);
            if (forwarded) request.Headers.Add("X-Forwarded-For", "127.0.0.1");
            using HttpResponseMessage result = await client.SendAsync(request);
            return result.StatusCode;
        }
        Assert.AreEqual(HttpStatusCode.NotFound, await Action("pause", actionId, "fixture", forwarded: true));
        Assert.AreEqual(0, store.Audits.Count);
        store.LoseReply = true;
        Assert.AreEqual(HttpStatusCode.OK, await Action("pause", actionId, "fixture"));
        Assert.IsTrue(store.Gate.Paused);
        Assert.AreEqual(Actor, store.Audits[actionId].Action.Actor);
        Assert.AreEqual(stage,store.Audits[actionId].Action.Environment);
        Assert.AreEqual(HttpStatusCode.OK, await Action("pause", actionId, "fixture"));
        Assert.AreEqual(HttpStatusCode.Conflict, await Action("pause", actionId, "different"));
        Assert.HasCount(1, store.Audits);
        Assert.AreEqual(HttpStatusCode.OK, await Action("resume", Guid.NewGuid(), "fixture resume"));
        Assert.IsFalse(store.Gate.Paused);
        Assert.HasCount(2, store.Audits);
    }

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public async Task PrivateGateEndpointNeverClaimsAnUnavailableOrUnconfirmedPause(string stage)
    {
        var owner=Scope with {Environment=stage};
        var store = new OperatorFixture(stage);
        var builder = WebApplication.CreateSlimBuilder();
        builder.WebHost.UseTestServer();
        builder.Services.AddSingleton<IRecoveryGateControl>(store);
        await using var app = builder.Build();
        app.Use((context, continuation) =>
        {
            context.Connection.RemoteIpAddress = IPAddress.Loopback;
            return continuation(context);
        });
        new RecoveryAdmissionEndpoint(new string('a', 64), owner, Actor, new Clock()).Map(app);
        await app.StartAsync();
        using HttpClient client = app.GetTestClient();
        const string path = "/operator/recovery/admission";
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", new string('a', 64));
        async Task<HttpStatusCode> Post(string operation, string id, string? purpose)
        {
            using var request = new HttpRequestMessage(HttpMethod.Post, path + "/" + operation)
            { Content = new StringContent(JsonSerializer.Serialize(new { actionId = id, reason = "fixture only" }), Encoding.UTF8, "application/json") };
            if (purpose != null) request.Headers.Add("X-Intelliman-Operation", purpose);
            using var result = await client.SendAsync(request);
            return result.StatusCode;
        }
        Guid actionId = Guid.NewGuid();
        Assert.AreEqual(HttpStatusCode.NotFound, await Post("pause", actionId.ToString("D"), "resume"));
        Assert.AreEqual(HttpStatusCode.NotFound, await Post("logout", actionId.ToString("D"), "logout"));
        Assert.AreEqual(HttpStatusCode.NotFound, await Post("pause", actionId.ToString("D"), null));
        Assert.AreEqual(HttpStatusCode.BadRequest, await Post("pause", "not-a-guid", "pause"));
        using (var malformed = new HttpRequestMessage(HttpMethod.Post, path + "/pause")
        { Content = new StringContent(JsonSerializer.Serialize(new { actionId = actionId.ToString("D"), reason = "fixture", actor = "not allowed" }), Encoding.UTF8, "application/json") })
        {
            malformed.Headers.Add("X-Intelliman-Operation", "pause");
            Assert.AreEqual(HttpStatusCode.BadRequest, (await client.SendAsync(malformed)).StatusCode);
        }
        Assert.IsEmpty(store.Audits);
        store.GateMissing = true;
        Assert.AreEqual(HttpStatusCode.ServiceUnavailable, (await client.GetAsync(path)).StatusCode);
        Assert.AreEqual(HttpStatusCode.ServiceUnavailable, await Post("pause", actionId.ToString("D"), "pause"));
        store.GateMissing = false;
        store.GateReadFailure = true;
        Assert.AreEqual(HttpStatusCode.ServiceUnavailable, (await client.GetAsync(path)).StatusCode);
        Assert.AreEqual(HttpStatusCode.ServiceUnavailable, await Post("pause", actionId.ToString("D"), "pause"));
        store.GateReadFailure = false;
        store.UnconfirmedWrite = true;
        Assert.AreEqual(HttpStatusCode.Conflict, await Post("pause", actionId.ToString("D"), "pause"));
        Assert.IsFalse(store.Gate.Paused);
        Assert.IsEmpty(store.Audits);
    }

    [TestMethod]
    [DataRow("TEST","PROD")]
    [DataRow("PROD","TEST")]
    public async Task ActualReplayPermitBatchesGateAndOneExactSeparateReplayClaim(string stage,string other)
    {
        var owner=Scope with {Environment=stage};
        using Wire wire=new(owner);
        var store=new TableRecoveryControlStore(wire,owner);
        var fixture=new ReplayFixture(owner);
        var adapter=new TableReplayAdmissionGate(store,owner,fixture.Routes,fixture,fixture,fixture,fixture,fixture,new Clock());
        var foreign=new ReplayFixture(owner with {Environment=other});
        Assert.IsNull(await adapter.TryGrantAsync(foreign.Command,foreign.Publication,foreign.Plan,foreign.Original,
            foreign.Replay,"foreign-replay",default));
        Assert.AreEqual(0,wire.ClientRequests);
        var admitted=await adapter.TryGrantAsync(fixture.Command,fixture.Publication,fixture.Plan,fixture.Original,
            fixture.Replay,"replay-claim",default);
        Assert.IsNotNull(admitted);
        Assert.AreEqual(fixture.Replay.ReplayId,admitted.ReplayId);
        Assert.AreEqual("replay-etag",admitted.ReplayETag);
        Assert.AreEqual(Now.AddSeconds(20),admitted.ExpiresAt);
        StringAssert.Contains(wire.LastBatch!,"replay-");
        StringAssert.Contains(wire.LastBatch!,"replay-etag");
        StringAssert.Contains(wire.LastBatch!,"original-tag");
        StringAssert.Contains(wire.LastBatch!,fixture.Replay.Request.EvidenceSha256);
        Assert.AreEqual(1,wire.Batches);
        wire.Paused=true;
        Assert.IsNull(await adapter.TryGrantAsync(fixture.Command,fixture.Publication,fixture.Plan,fixture.Original,
            fixture.Replay,"paused",default));
        wire.Paused=false;
        var replay=fixture.Replay;
        fixture.Replay=replay with {StoreETag="different-replay"};
        Assert.IsNull(await adapter.TryGrantAsync(fixture.Command,fixture.Publication,fixture.Plan,fixture.Original,
            replay,"stale-replay",default));
        fixture.Replay=replay;
        var original=fixture.Original;
        fixture.Original=original with {StoreETag="changed-original"};
        Assert.IsNull(await adapter.TryGrantAsync(fixture.Command,fixture.Publication,fixture.Plan,original,replay,"stale-original",default));
        fixture.Original=original;
        fixture.AuditAvailable=false;
        Assert.IsNull(await adapter.TryGrantAsync(fixture.Command,fixture.Publication,fixture.Plan,original,replay,"missing-audit",default));
        Assert.AreEqual(1,wire.Batches);
        fixture.AuditAvailable=true;
        wire.Conflict=true;
        Assert.IsNull(await adapter.TryGrantAsync(fixture.Command,fixture.Publication,fixture.Plan,original,replay,"lost-gate",default));
        Assert.AreEqual(2,wire.Batches);
    }

    private static Microsoft.Extensions.Configuration.ConfigurationManager RecoveryConfiguration(string stage)
    {
        var configuration=new Microsoft.Extensions.Configuration.ConfigurationManager();
        string suffix=stage.ToLowerInvariant();
        configuration["Environment"]=stage;
        configuration["RoutingRevision"]="fixture-recovery";
        configuration["Relay:Enabled"]="true";
        configuration["Relay:PublicationRecovery:Enabled"]="true";
        configuration["Relay:RecoveryControl:Enabled"]="true";
        configuration["Relay:DurableDispatch:Enabled"]="true";
        configuration["Dispatch:Enabled"]="true";
        configuration["WhatsApp:Runtime:Enabled"]="true";
        configuration["Relay:RecoveryControl:OperatorTenantId"]=Actor.TenantId.ToString("D");
        configuration["Relay:RecoveryControl:OperatorSubjectId"]=Actor.SubjectId.ToString("D");
        configuration["WhatsApp:AccountAlias"]="sender";
        configuration["Routes:WhatsApp:fixture:SourceId"]="source";
        configuration["Dapr:RecoveryPublisherAppId"]="fixture-sender-"+suffix;
        configuration["Dapr:PubSubName"]="fixture-sender-"+suffix+"-bus";
        configuration["Dapr:PublisherAppId"]="fixture-edge-"+suffix;
        configuration["Dapr:PublisherComponent"]="fixture-edge-"+suffix+"-bus";
        return configuration;
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test,"TEST","PROD")]
    [DataRow(DeploymentEnvironment.Prod,"PROD","TEST")]
    public async Task ExistingRegisteredRecoveryCompositionInjectsItsExactOwnerIntoTheTableAdapter(
        DeploymentEnvironment environment,string stage,string other)
    {
        using Wire wire=new(Scope with {Environment=stage});
        var configuration=RecoveryConfiguration(stage);
        var profile=HostProfile.Create(new IntellimanOptions{Environment=environment,Role=HostRole.Dispatcher});
        var subscription=new DispatchSubscription(configuration,configuration["Dapr:RecoveryPublisherAppId"]);
        var services=new ServiceCollection().AddSingleton<IAzureTableClientFactory>(wire);
        RecoveryAdmissionEndpoint.Register(services,configuration,new string('a',64),profile,subscription);
        using var provider=services.BuildServiceProvider();
        var owner=provider.GetRequiredService<RecoveryScope>();
        var store=provider.GetRequiredService<IRecoveryGateControl>();
        Assert.IsInstanceOfType<TableRecoveryControlStore>(store);
        Assert.AreEqual(stage,owner.Environment);Assert.AreEqual(Scope.AccountAlias,owner.AccountAlias);
        Assert.AreEqual(Actor,owner.Operators.Single());Assert.AreEqual("1-source",owner.SourceKeys.Single());
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.ReadGateAsync(owner with {},default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.ReadGateAsync(owner with {Environment=other},default));
        Assert.AreEqual(0,wire.ClientRequests);
        Assert.IsNotNull(await store.ReadGateAsync(owner,default));
        Assert.AreEqual(1,wire.ClientRequests);
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test,"TEST","PROD")]
    [DataRow(DeploymentEnvironment.Prod,"PROD","TEST")]
    public void RecoveryRegistrationRefusesForeignOrUnverifiedAuthorityBeforeStorage(
        DeploymentEnvironment environment,string stage,string other)
    {
        using Wire wire=new(Scope with {Environment=stage});
        var valid=RecoveryConfiguration(stage);
        var profile=HostProfile.Create(new IntellimanOptions{Environment=environment,Role=HostRole.Dispatcher});
        var subscription=new DispatchSubscription(valid,valid["Dapr:RecoveryPublisherAppId"]);
        foreach(var (key,value) in new[]{
            ("Environment",other),("Relay:Enabled","false"),("Relay:PublicationRecovery:Enabled","false"),
            ("Relay:DurableDispatch:Enabled","false"),("Dispatch:Enabled","false"),("WhatsApp:Runtime:Enabled","false"),
            ("WhatsApp:LegacyCatalog:Enabled","true"),("Dapr:RecoveryPublisherAppId","fixture-foreign"),
            ("Dapr:PubSubName","fixture-other-bus"),("Dapr:PublisherAppId","fixture-foreign-edge"),
            ("Dapr:PublisherComponent","fixture-foreign-edge-bus"),("RoutingRevision","different-revision"),
            ("Relay:RecoveryControl:OperatorTenantId",Guid.Empty.ToString("D"))})
        {
            var wrong=RecoveryConfiguration(stage);
            wrong[key]=value;
            var services=new ServiceCollection().AddSingleton<IAzureTableClientFactory>(wire);
            Assert.ThrowsExactly<InvalidOperationException>(()=>RecoveryAdmissionEndpoint.Register(
                services,wrong,new string('a',64),profile,subscription),key);
            Assert.IsFalse(services.Any(x=>x.ServiceType==typeof(RecoveryScope)),key);
        }
        Assert.ThrowsExactly<InvalidOperationException>(()=>new DispatchSubscription(valid,"fictional-other-native-app"));
        var duplicate=new ServiceCollection().AddSingleton<IAzureTableClientFactory>(wire)
            .AddSingleton(Scope with {Environment=other});
        Assert.ThrowsExactly<InvalidOperationException>(()=>RecoveryAdmissionEndpoint.Register(
            duplicate,valid,new string('a',64),profile,subscription));
        Assert.HasCount(1,duplicate.Where(x=>x.ServiceType==typeof(RecoveryScope)).ToArray());
        var off=RecoveryConfiguration(stage);off["Relay:RecoveryControl:Enabled"]="false";
        var disabled=new ServiceCollection().AddSingleton<IAzureTableClientFactory>(wire);
        RecoveryAdmissionEndpoint.Register(disabled,off,new string('a',64),profile,subscription);
        Assert.IsFalse(disabled.Any(x=>x.ServiceType==typeof(RecoveryScope)));
        Assert.AreEqual(0,wire.ClientRequests);
    }

    [TestMethod]
    [DataRow("TEST","PROD")]
    [DataRow("PROD","TEST")]
    public async Task RegisteredOwnerBindsGateAuditAndEveryGrantBeforeTableAccess(string stage,string other)
    {
        var owner=Scope with {Environment=stage};
        using Wire wire=new(owner);
        var store=new TableRecoveryControlStore(wire,owner);
        var foreignActor=Actor with {SubjectId=Guid.NewGuid()};
        foreach(var foreign in new[]{owner with {Environment=other},owner with {AccountAlias="foreign"},
            owner with {Role=RecoveryRole.Reader},owner with {Operators=[foreignActor]},owner with {SourceKeys=["1-foreign"]},
            owner with {}})
        {
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.ReadGateAsync(foreign,default));
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.ReadAuditAsync(foreign,Guid.NewGuid(),default));
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.TryInitializeAsync(foreign,true,default));
        }
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.ReadAuditAsync(owner,Guid.Empty,default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.TryInitializeAsync(owner,false,default));
        Assert.AreEqual(0,wire.ClientRequests);

        var gate=(await store.ReadGateAsync(owner,default))!;
        var pause=new RecoveryAction(Guid.NewGuid(),stage,owner.AccountAlias,Actor,RecoveryActionKind.PauseAdmission,"fixture");
        var (paused,audit)=OperatorRecovery.Apply(owner,Actor,gate,pause,null,Now);
        var advance=gate with {Version=gate.Version+1};
        var permit=new RecoveryPermit(stage,owner.AccountAlias,Guid.NewGuid(),advance.Version,new string('a',64),new string('b',64),0,"target-etag","1-source",Now,Now.AddSeconds(20));
        var dispatch=new DispatchAdmissionPermit(permit.JobId,permit.TargetKey,0,"target-etag","fixture-claim",permit.ExpiresAt);
        var dispatchGrant=new TableRecoveryControlStore.DispatchGrant(dispatch,Guid.NewGuid(),advance.Version,"1-source",Now,null);
        var replay=new ReplayAdmissionPermit(Guid.NewGuid(),permit.JobId,permit.TargetKey,0,"replay-etag","fixture-claim",permit.ExpiresAt);
        var replayGrant=new TableRecoveryControlStore.ReplayGrant(replay,Guid.NewGuid(),advance.Version,"1-source",
            "publication-etag",0,"target-etag",new string('c',64),Now);
        var before=wire.ClientRequests;
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.TryApplyAsync(gate,paused,audit with {Action=pause with {Actor=foreignActor}},default));
        foreach(var foreignGate in new[]{gate with {Environment=other},gate with {AccountAlias="foreign"}})
        {
            var foreignNext=foreignGate with {Version=advance.Version};
            var foreignAudit=audit with {Action=pause with {Environment=foreignGate.Environment,AccountAlias=foreignGate.AccountAlias}};
            var foreignPermit=permit with {Environment=foreignGate.Environment,AccountAlias=foreignGate.AccountAlias};
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.TryApplyAsync(foreignGate,foreignNext,foreignAudit,default));
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.TryGrantAsync(foreignGate,foreignNext,foreignPermit,default));
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.TryGrantDispatchAsync(foreignGate,foreignNext,dispatchGrant,default));
            await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.TryGrantReplayAsync(foreignGate,foreignNext,replayGrant,default));
        }
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.TryApplyAsync(gate,paused with {AccountAlias="foreign"},audit,default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.TryGrantAsync(gate,advance,permit with {SourceKey="1-foreign"},default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.TryGrantDispatchAsync(gate,advance,dispatchGrant with {SourceKey="1-foreign"},default));
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>store.TryGrantReplayAsync(gate,advance,replayGrant with {SourceKey="1-foreign"},default));
        Assert.AreEqual(before,wire.ClientRequests);
        Assert.AreEqual(0,wire.Batches);
        Assert.IsTrue(await store.TryApplyAsync(gate,paused,audit,default));
        StringAssert.Contains(wire.LastBatch!,TableRecoveryControlStore.Partition(owner));
        Assert.AreEqual(1,wire.Batches);
        Assert.AreEqual(before+1,wire.ClientRequests);
        wire.AuditReadRow=audit;
        Assert.AreEqual(audit,await store.ReadAuditAsync(owner,pause.ActionId,default));

        // Each independent fictional gate exercises the same exact conditional
        // batch for one valid owned source in the corresponding label.
        foreach(var kind in new[]{"ordinary","dispatch","replay"})
        {
            using Wire ownedWire=new(owner);
            var ownedStore=new TableRecoveryControlStore(ownedWire,owner);
            var current=(await ownedStore.ReadGateAsync(owner,default))!;
            Assert.AreEqual(gate,current);
            Assert.IsTrue(kind switch
            {
                "ordinary"=>await ownedStore.TryGrantAsync(current,advance,permit,default),
                "dispatch"=>await ownedStore.TryGrantDispatchAsync(current,advance,dispatchGrant,default),
                "replay"=>await ownedStore.TryGrantReplayAsync(current,advance,replayGrant,default),
                _=>false
            });
            Assert.AreEqual(1,ownedWire.Batches);
            StringAssert.Contains(ownedWire.LastBatch!,TableRecoveryControlStore.Partition(owner));
            StringAssert.Contains(ownedWire.LastBatch!,"1-source");
            StringAssert.Contains(ownedWire.LastBatch!,"gate-1");
        }
    }

    [TestMethod]
    public async Task ExplicitBootstrapCreatesPausedOnceAndNeverResetsExistingGate()
    {
        using Wire wire = new() { MissingGate = true };
        using var services = new ServiceCollection().AddSingleton(Scope)
            .AddSingleton(new TableRecoveryControlStore(wire,Scope)).BuildServiceProvider();
        using StringWriter output = new();
        Assert.AreEqual(0, await RecoveryGateBootstrap.RunAsync(services, output, default));
        StringAssert.Contains(output.ToString(), "\"createConfirmed\":true");
        StringAssert.Contains(output.ToString(), "\"paused\":true");
        Assert.AreEqual(1, wire.Initializations);
        wire.Paused = false;
        wire.GateVersion = 7;
        output.GetStringBuilder().Clear();
        Assert.AreEqual(0, await RecoveryGateBootstrap.RunAsync(services, output, default));
        StringAssert.Contains(output.ToString(), "\"createConfirmed\":false");
        StringAssert.Contains(output.ToString(), "\"paused\":false");
        StringAssert.Contains(output.ToString(), "\"version\":7");
        Assert.AreEqual(1, wire.Initializations);
        Assert.AreEqual(0, wire.Batches);
    }

    [TestMethod]
    public async Task BootstrapLostCreateReceiptReadbackAndUnconfirmedWriteAreNotRetried()
    {
        foreach (bool committed in new[] { true, false })
        {
            using Wire wire = new() { MissingGate = true, LoseInitialization = true, InitializeCommits = committed };
            using var services = new ServiceCollection().AddSingleton(Scope)
                .AddSingleton(new TableRecoveryControlStore(wire,Scope)).BuildServiceProvider();
            using StringWriter output = new();
            Assert.AreEqual(committed ? 0 : 3, await RecoveryGateBootstrap.RunAsync(services, output, default));
            if (committed)
            {
                StringAssert.Contains(output.ToString(), "\"createConfirmed\":false");
                StringAssert.Contains(output.ToString(), "\"paused\":true");
            }
            else StringAssert.Contains(output.ToString(), "unconfirmed");
            Assert.AreEqual(1, wire.Initializations);
            Assert.AreEqual(0, wire.Batches);
        }
    }

    [TestMethod]
    public async Task BootstrapWrongScopeOrUnavailableStoragePerformsNoCreate()
    {
        using Wire wire = new() { GateReadFailure = true };
        using var services = new ServiceCollection().AddSingleton(Scope)
            .AddSingleton(new TableRecoveryControlStore(wire,Scope)).BuildServiceProvider();
        using StringWriter output = new();
        Assert.AreEqual(3, await RecoveryGateBootstrap.RunAsync(services, output, default));
        Assert.AreEqual(0, wire.Initializations);
        using var wrong = new ServiceCollection().AddSingleton(Scope with { Environment = "PROD" })
            .AddSingleton(new TableRecoveryControlStore(wire,Scope)).BuildServiceProvider();
        Assert.AreEqual(2, await RecoveryGateBootstrap.RunAsync(wrong, output, default));
        Assert.AreEqual(0, wire.Initializations);
        var configuration = new Microsoft.Extensions.Configuration.ConfigurationManager();
        configuration["Intelliman:Storage:ApplicationState"] = "https://intellimanstdprod.table.core.windows.net";
        Assert.IsFalse(RecoveryGateBootstrap.ExpectedStorage(configuration));
        configuration["Intelliman:Storage:ApplicationState"] = "https://intellimanstdtest.table.core.windows.net/";
        Assert.IsTrue(RecoveryGateBootstrap.ExpectedStorage(configuration));
    }

    private sealed class ReplayFixture:IPublicationIntentStore,IPublicationPayloadStore,ITargetDeliveryStore,
        IReplayExecutionStore,IReplayAuditStore
    {
        internal EdgeRoutes Routes {get;}
        internal DispatchPostCommand Command {get;}
        internal StoredPublicationIntent Publication {get;}
        internal FrozenDispatchPlan Plan {get;}
        internal TargetDeliveryState Original {get;set;}
        internal ReplayExecutionState Replay {get;set;}
        internal RecoveryActionAudit Audit {get;}
        internal bool AuditAvailable=true;
        private readonly byte[] payload;
        internal ReplayFixture(RecoveryScope owner)
        {
            var source=new SourceIdentity(SourceKind.WhatsApp,"source");
            Routes=new("rev",[new DirectRoute(source,"route",["group"])]);
            Command=Routes.Route(new(source,"post",Now,Now,"replay fixture",[]));
            payload=JsonSerializer.SerializeToUtf8Bytes(Command,JsonSerializerOptions.Web);
            var ready=PublicationIntentTransitions.Create(Command,payload,Now);
            Publication=new(PublicationIntentTransitions.Acknowledge(PublicationIntentTransitions.Claim(ready,Now,TimeSpan.FromMinutes(2))!,Now),"publication-tag");
            Plan=TargetDeliveryLedger.FreezePlan(Command,"sender",[new string('a',64)]);
            var initial=TargetDeliveryLedger.Initial(Plan.Targets[0]);
            var claimed=TargetDeliveryLedger.Admit(initial,Now,"original").State;
            Original=TargetDeliveryLedger.Acknowledge(claimed,claimed.Version,"original",Now,new string('e',64)) with {StoreETag="original-tag"};
            var request=new ReplayRequest(Guid.NewGuid(),owner.Environment,owner.AccountAlias,Actor,"fixture deliberate replay",
                Publication.Intent.Source,Publication.Intent.Post,Command.JobId,Original.Target.TargetKey,Publication.ETag,
                Plan.PlanSha256,Original.Target.SnapshotSha256,Original.Version,Original.StoreETag!,Original.Target.Operations.Length,"");
            request=request with {EvidenceSha256=ReplayLedger.Evidence(request)};
            Replay=ReplayLedger.Initial(request) with {StoreETag="replay-etag"};
            var action=new RecoveryAction(request.ReplayId,owner.Environment,owner.AccountAlias,Actor,RecoveryActionKind.RequestReplay,
                request.Reason,Command.JobId,request.TargetKey,request.EvidenceSha256);
            var gate=new RecoveryGate(owner.Environment,owner.AccountAlias,0,false){StoreETag="gate-start"};
            (_,Audit)=OperatorRecovery.Apply(owner,Actor,gate,action,new(owner.Environment,Publication.Intent,Plan,[Original],Now),Now);
        }
        public Task<StoredPublicationIntent?> ReadAsync(string source,string post,CancellationToken token)
            =>Task.FromResult<StoredPublicationIntent?>(source==Publication.Intent.Source&&post==Publication.Intent.Post?Publication:null);
        public Task<bool> TryCreateAsync(PublicationIntent state,CancellationToken token)=>throw new AssertFailedException("No write");
        public Task<bool> TryReplaceAsync(string etag,PublicationIntent state,CancellationToken token)=>throw new AssertFailedException("No write");
        public Task PutAsync(string hash,ReadOnlyMemory<byte> bytes,CancellationToken token)=>throw new AssertFailedException("No write");
        public Task<byte[]> ReadAsync(string hash,int count,CancellationToken token)=>Task.FromResult(payload);
        public Task<FrozenDispatchPlan?> ReadPlanAsync(string job,CancellationToken token)=>Task.FromResult<FrozenDispatchPlan?>(Plan);
        Task<TargetDeliveryState?> ITargetDeliveryStore.ReadAsync(string job,string target,CancellationToken token)=>Task.FromResult<TargetDeliveryState?>(Original);
        public Task<bool> TryCreatePlanAsync(FrozenDispatchPlan plan,CancellationToken token)=>throw new AssertFailedException("No write");
        public Task<bool> TryCreateAsync(TargetDeliveryState state,CancellationToken token)=>throw new AssertFailedException("No write");
        public Task<bool> TryReplaceAsync(TargetDeliveryState old,TargetDeliveryState next,CancellationToken token)=>throw new AssertFailedException("No write");
        public Task<ReplayExecutionState?> ReadAsync(RecoveryScope scope,Guid id,CancellationToken token)=>Task.FromResult<ReplayExecutionState?>(Replay);
        public Task<bool> TryCreateAsync(ReplayExecutionState state,CancellationToken token)=>throw new AssertFailedException("No write");
        public Task<bool> TryReplaceAsync(ReplayExecutionState old,ReplayExecutionState state,CancellationToken token)=>throw new AssertFailedException("No write");
        public Task<RecoveryGate?> ReadGateAsync(RecoveryScope scope,CancellationToken token)=>throw new AssertFailedException("Actual Table gate used");
        public Task<RecoveryActionAudit?> ReadAuditAsync(RecoveryScope scope,Guid id,CancellationToken token)=>Task.FromResult<RecoveryActionAudit?>(AuditAvailable?Audit:null);
        public Task<bool> TryApplyAsync(RecoveryGate old,RecoveryGate next,RecoveryActionAudit audit,CancellationToken token)=>throw new AssertFailedException("No write");
    }

    private sealed class OperatorFixture(string stage) : IRecoveryGateControl
    {
        internal RecoveryGate Gate = new(stage, "sender", 0, false) { StoreETag = "tag-0" };
        internal Dictionary<Guid, RecoveryActionAudit> Audits = [];
        internal bool LoseReply, GateMissing, GateReadFailure, UnconfirmedWrite;
        internal int GateReads, AuditReads, Writes;
        public Task<RecoveryGate?> ReadGateAsync(RecoveryScope scope, CancellationToken token)
        {
            GateReads++;
            Assert.AreEqual(stage,scope.Environment);
            return GateReadFailure ? Task.FromException<RecoveryGate?>(new IOException("fixture read unavailable"))
                : Task.FromResult<RecoveryGate?>(GateMissing ? null : Gate);
        }
        public Task<RecoveryActionAudit?> ReadAuditAsync(RecoveryScope scope, Guid actionId, CancellationToken token)
        {
            AuditReads++;
            Assert.AreEqual(stage,scope.Environment);
            return Task.FromResult(Audits.GetValueOrDefault(actionId));
        }
        public Task<bool> TryApplyAsync(RecoveryGate expected, RecoveryGate replacement, RecoveryActionAudit audit, CancellationToken token)
        {
            Writes++;
            Assert.AreEqual(stage,expected.Environment);
            Assert.AreEqual(stage,replacement.Environment);
            Assert.AreEqual(stage,audit.Action.Environment);
            if (UnconfirmedWrite || expected.StoreETag != Gate.StoreETag || !Audits.TryAdd(audit.Action.ActionId, audit))
                return Task.FromResult(false);
            Gate = replacement with { StoreETag = "tag-" + replacement.Version };
            if (LoseReply) { LoseReply = false; throw new IOException("fixture response loss"); }
            return Task.FromResult(true);
        }
        public Task<bool> TryGrantAsync(RecoveryGate expected, RecoveryGate replacement, RecoveryPermit permit, CancellationToken token)
            => throw new NotSupportedException();
    }

    private sealed class Clock : TimeProvider
    {
        public override DateTimeOffset GetUtcNow() => Now;
    }

    private sealed class Wire(RecoveryScope? owner=null) : HttpMessageHandler, IAzureTableClientFactory
    {
        private RecoveryScope Owner=>owner??Scope;
        private string OwnerPartition=>TableRecoveryControlStore.Partition(Owner);
        internal int ClientRequests;
        internal bool Paused;
        internal bool Conflict;
        internal bool MissingGate, LoseInitialization, GateReadFailure;
        internal bool InitializeCommits = true;
        internal long GateVersion = 1;
        internal int Initializations;
        internal int Batches;
        internal RecoveryActionAudit? AuditReadRow;
        internal string? LastBatch;
        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions, string table,
            string? partition = null, CancellationToken cancellationToken = default)
        {
            Assert.AreEqual(TableRecoveryControlStore.Table, table);
            ClientRequests++;
            Assert.AreEqual(OwnerPartition, partition);
            return Task.FromResult(new TableServiceClient(new Uri("https://control.fixture.invalid"),
                new TableSharedKeyCredential("fictional", Convert.ToBase64String(new byte[32])),
                new TableClientOptions { Transport = new HttpClientTransport(new HttpClient(this, false)),
                    Retry = { MaxRetries = 0 } }));
        }

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            Assert.AreEqual("control.fixture.invalid", request.RequestUri!.Host);
            if (request.Method == HttpMethod.Get)
            {
                if (GateReadFailure) throw new HttpRequestException("fictional read failure");
                if (MissingGate) return new(HttpStatusCode.NotFound)
                {
                    Content = JsonContent.Create(new { error = new { code = "ResourceNotFound", message = "fixture" } })
                };
                if(AuditReadRow is {} audit)
                {
                    var rowKey="action-"+audit.Action.ActionId.ToString("N");
                    Assert.IsTrue(Uri.UnescapeDataString(request.RequestUri.AbsolutePath).Contains("RowKey='"+rowKey+"'",StringComparison.Ordinal));
                    var auditResponse=new HttpResponseMessage(HttpStatusCode.OK)
                    {
                        Content=JsonContent.Create(new Dictionary<string,object>
                        {
                            ["PartitionKey"]=OwnerPartition,["RowKey"]=rowKey,["SchemaVersion"]=1,
                            ["odata.etag"]="W/\"audit-1\"",["StateJson"]=JsonSerializer.Serialize(audit,JsonSerializerOptions.Web)
                        })
                    };
                    auditResponse.Headers.ETag=new EntityTagHeaderValue("\"audit-1\"",true);
                    return auditResponse;
                }
                var response = new HttpResponseMessage(HttpStatusCode.OK)
                {
                    Content = JsonContent.Create(new Dictionary<string, object>
                    {
                        ["PartitionKey"] = OwnerPartition, ["RowKey"] = "gate", ["SchemaVersion"] = 1,
                        ["odata.etag"] = "W/\"gate-1\"", ["StateJson"] = JsonSerializer.Serialize(
                            new RecoveryGate(Owner.Environment, Owner.AccountAlias, GateVersion, Paused), JsonSerializerOptions.Web)
                    })
                };
                response.Headers.ETag = new EntityTagHeaderValue("\"gate-1\"", true);
                return response;
            }
            Assert.AreEqual(HttpMethod.Post, request.Method);
            if (request.RequestUri.AbsolutePath.EndsWith("/" + TableRecoveryControlStore.Table, StringComparison.Ordinal))
            {
                Initializations++;
                using var json = JsonDocument.Parse(await request.Content!.ReadAsStringAsync(cancellationToken));
                Assert.AreEqual(OwnerPartition, json.RootElement.GetProperty("PartitionKey").GetString());
                Assert.AreEqual("gate", json.RootElement.GetProperty("RowKey").GetString());
                var created = JsonSerializer.Deserialize<RecoveryGate>(json.RootElement.GetProperty("StateJson").GetString()!, JsonSerializerOptions.Web)!;
                Assert.AreEqual(Owner.Environment, created.Environment);
                Assert.AreEqual(Owner.AccountAlias, created.AccountAlias);
                Assert.AreEqual(0L, created.Version);
                Assert.IsTrue(created.Paused);
                Assert.IsNull(created.StoreETag);
                if (InitializeCommits) { MissingGate = false; Paused = true; GateVersion = 0; }
                if (LoseInitialization) throw new HttpRequestException("fictional committed response lost");
                return new(HttpStatusCode.NoContent) { Headers = { ETag = new EntityTagHeaderValue("\"gate-1\"", true) } };
            }
            Assert.IsTrue(request.RequestUri.AbsolutePath.EndsWith("/$batch", StringComparison.Ordinal));
            LastBatch = await request.Content!.ReadAsStringAsync(cancellationToken);
            Batches++;
            if (Conflict) return new(HttpStatusCode.PreconditionFailed)
            {
                Content = JsonContent.Create(new { error = new { code = "UpdateConditionNotSatisfied", message = "fixture" } })
            };
            const string part = "Content-Type: application/http\r\nContent-Transfer-Encoding: binary\r\nContent-ID: ";
            string body = "--batchresponse\r\nContent-Type: multipart/mixed; boundary=changesetresponse\r\n\r\n"
                + "--changesetresponse\r\n" + part + "0\r\n\r\nHTTP/1.1 204 No Content\r\nETag: W/\"gate-2\"\r\n\r\n"
                + "--changesetresponse\r\n" + part + "1\r\n\r\nHTTP/1.1 204 No Content\r\nETag: W/\"new\"\r\n\r\n"
                + "--changesetresponse--\r\n--batchresponse--\r\n";
            var result = new HttpResponseMessage(HttpStatusCode.Accepted) { Content = new StringContent(body, Encoding.ASCII) };
            result.Content.Headers.ContentType = MediaTypeHeaderValue.Parse("multipart/mixed; boundary=batchresponse");
            return result;
        }
    }
}
