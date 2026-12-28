using System.Net;
using System.Net.Http.Json;
using System.Net.Http.Headers;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.TestHost;
using Intelliman.Server.Recovery;
using System.Text.Json;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Recovery;
using Intelliman.Core.Recovery;
using Intelliman.Core.Direct;
using Intelliman.Core.Hosting;
using Intelliman.Server.Direct;
using Microsoft.AspNetCore.Builder;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Niobium.File;
using Niobium.Messaging;
using Niobium.Messaging.Dapr;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class DurableDispatchRuntimeTests
{
    private static string Fingerprint => new('f', 64);
    private static HostProfile Profile => For(DeploymentEnvironment.Test);
    private static HostProfile For(DeploymentEnvironment environment) => HostProfile.Create(new IntellimanOptions
        { Environment = environment, Role = HostRole.Dispatcher });

    private static WebApplicationBuilder Builder(bool durable = true, bool recover = true, string revision = "rev1", DeploymentEnvironment environment = DeploymentEnvironment.Test)
    {
        var builder = WebApplication.CreateSlimBuilder();
        string suffix=environment.ToString().ToLowerInvariant();
        builder.Configuration.AddInMemoryCollection(new Dictionary<string, string?>
        {
            ["Intelliman:Relay:Enabled"] = "true",
            ["Intelliman:Relay:PublicationRecovery:Enabled"] = recover.ToString(),
            ["Intelliman:Relay:DurableDispatch:Enabled"] = durable.ToString(),
            ["Intelliman:Environment"] = environment.ToString(),
            ["Intelliman:Dispatch:Enabled"] = "true",
            ["Intelliman:WhatsApp:Runtime:Enabled"] = "true",
            ["Intelliman:WhatsApp:AccountAlias"] = "sender",
            ["Intelliman:WhatsApp:CatalogAccountFingerprint"] = Fingerprint,
            ["Intelliman:RoutingRevision"] = revision,
            ["Intelliman:Storage:Media"] = $"https://fixturemedia{suffix}.blob.core.windows.net",
            ["Intelliman:Storage:ApplicationState"] = $"https://fixturestate{suffix}.table.core.windows.net",
            ["Intelliman:Destinations:north:GroupId"] = "111@g.us",
            ["Intelliman:Destinations:south:GroupId"] = "222@g.us",
            ["Intelliman:Routes:WhatsApp:route:SourceId"] = "source",
            ["Intelliman:Routes:WhatsApp:route:Destinations:0"] = "north",
            ["Intelliman:Routes:WhatsApp:route:Destinations:1"] = "south",
            ["Intelliman:Dapr:PubSubName"] = $"intelliman-sender-{suffix}-bus",
            ["Intelliman:Dapr:PublisherAppId"] = $"intelliman-edge-{suffix}",
            ["Intelliman:Dapr:PublisherComponent"] = "intelliman-edge-queues",
            ["Intelliman:Dapr:RecoveryPublisherAppId"] = $"intelliman-sender-{suffix}",
            ["CONTAINER_APP_NAME"]=$"intelliman-sender-{suffix}",
            ["WHATSAPP_SENDER_GUARD_KEY"] = new string('a', 64),
            ["WHATSAPP_SENDER_OPERATOR_KEY"] = new string('b', 48)
        });
        return builder;
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test)]
    [DataRow(DeploymentEnvironment.Prod)]
    public void PreprocessorDispatchRequiresExplicitIndependentPairInBothHostedScopes(DeploymentEnvironment environment)
    {
        var builder=Builder(environment:environment);
        builder.Configuration["Intelliman:Relay:PreprocessorDispatch:Enabled"]="true";
        Assert.ThrowsExactly<InvalidOperationException>(()=>builder.AddDirect(For(environment),
            () => builder.Configuration["CONTAINER_APP_NAME"]));
        var ordinary=Builder(environment:environment);
        Assert.IsTrue(ordinary.AddDirect(For(environment), () => ordinary.Configuration["CONTAINER_APP_NAME"]));
        var configured=Builder(environment:environment);
        configured.Configuration["Intelliman:Relay:PreprocessorDispatch:Enabled"]="true";
        configured.Configuration["Intelliman:Dapr:PreprocessorPublisherAppId"]="fixture-processor";
        configured.Configuration["Intelliman:Dapr:PreprocessorPublisherComponent"]="fixture-processor-bus";
        Assert.IsTrue(configured.AddDirect(For(environment), () => configured.Configuration["CONTAINER_APP_NAME"]));
        Assert.IsTrue(configured.Services.Any(x=>x.ServiceType==typeof(Intelliman.Core.Preprocessing.PreprocessDispatchCustody)));
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test)]
    [DataRow(DeploymentEnvironment.Prod)]
    public void TargetHistoryRequiresTheSameOwningDurableSenderAndOptionalBuild(DeploymentEnvironment environment)
    {
        foreach(string missing in new[]{"Relay:Enabled","Relay:DurableDispatch:Enabled","Relay:PublicationRecovery:Enabled",
            "Dispatch:Enabled","WhatsApp:Runtime:Enabled"})
        {
            var refused=Builder(environment:environment);
            refused.Configuration["Intelliman:Relay:HistoryRecovery:TargetEnabled"]="true";
            refused.Configuration["Intelliman:"+missing]="false";
            Assert.ThrowsExactly<InvalidOperationException>(()=>refused.AddDirect(For(environment),()=>refused.Configuration["CONTAINER_APP_NAME"]),missing);
        }
        var local=Builder(environment:DeploymentEnvironment.Local);
        local.Configuration["Intelliman:Relay:HistoryRecovery:TargetEnabled"]="true";
        Assert.ThrowsExactly<InvalidOperationException>(()=>local.AddDirect(For(DeploymentEnvironment.Local),()=>local.Configuration["CONTAINER_APP_NAME"]));
        var ordinary=Builder(environment:environment);
        Assert.IsTrue(ordinary.AddDirect(For(environment),()=>ordinary.Configuration["CONTAINER_APP_NAME"]));
        Assert.IsTrue(ordinary.Services.Any(x=>x.ImplementationType==typeof(UnavailableWahaTargetHistory)));
        var opted=Builder(environment:environment);
        opted.Configuration["Intelliman:Relay:HistoryRecovery:TargetEnabled"]="true";
#if INTELLIMAN_WAHA_HISTORY
        Assert.IsTrue(opted.AddDirect(For(environment),()=>opted.Configuration["CONTAINER_APP_NAME"]));
        Assert.IsTrue(opted.Services.Any(x=>x.ServiceType==typeof(IWahaRetainedTargetHistory)));
        Assert.IsFalse(opted.Services.Any(x=>x.ImplementationType==typeof(UnavailableWahaTargetHistory)));
#else
        Assert.ThrowsExactly<InvalidOperationException>(()=>opted.AddDirect(For(environment),()=>opted.Configuration["CONTAINER_APP_NAME"]));
#endif
        // Registration only. No sender is started, history opened or message sent.
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test)]
    [DataRow(DeploymentEnvironment.Prod)]
    public void RecoveryControlUsesActualOwnedDurableDispatcherCompositionInBothHostedScopes(DeploymentEnvironment environment)
    {
        var profile=For(environment);
        Guid tenant=Guid.NewGuid(),subject=Guid.NewGuid();
        void Enable(WebApplicationBuilder builder)
        {
            builder.Configuration["Intelliman:Relay:RecoveryControl:Enabled"]="true";
            builder.Configuration["Intelliman:Relay:RecoveryControl:OperatorTenantId"]=tenant.ToString("D");
            builder.Configuration["Intelliman:Relay:RecoveryControl:OperatorSubjectId"]=subject.ToString("D");
        }

        var disabled=Builder(environment:environment);
        Assert.IsTrue(disabled.AddDirect(profile,()=>disabled.Configuration["CONTAINER_APP_NAME"]));
        Assert.IsFalse(disabled.Services.Any(x=>x.ServiceType==typeof(RecoveryScope)));
        Assert.IsFalse(RecoveryReplayEndpoint.Register(disabled,profile,true));

        var configured=Builder(environment:environment);Enable(configured);
        Assert.IsTrue(configured.AddDirect(profile,()=>configured.Configuration["CONTAINER_APP_NAME"]));
        var descriptor=configured.Services.Single(x=>x.ServiceType==typeof(RecoveryScope));
        Assert.IsInstanceOfType<RecoveryScope>(descriptor.ImplementationInstance);
        var scope=(RecoveryScope)descriptor.ImplementationInstance!;
        Assert.AreEqual(environment.ToString().ToUpperInvariant(),scope.Environment);
        Assert.AreEqual(RecoveryRole.Sender,scope.Role);Assert.AreEqual("sender",scope.AccountAlias);
        Assert.AreEqual(new RecoveryActor(tenant,subject),scope.Operators.Single());
        Assert.AreEqual("1-source",scope.SourceKeys.Single());
        Assert.HasCount(1,configured.Services.Where(x=>x.ServiceType==typeof(IDispatchAdmissionGate)).ToArray());
        Assert.IsTrue(RecoveryReplayEndpoint.Register(configured,profile,true));
        var replayGate=configured.Services.Single(x=>x.ServiceType==typeof(IReplayAdmissionGate));
        Assert.AreEqual(typeof(TableReplayAdmissionGate),replayGate.ImplementationType);

        var wrongOwner=Builder(environment:environment);Enable(wrongOwner);
        Assert.ThrowsExactly<InvalidOperationException>(()=>wrongOwner.AddDirect(profile,()=>"fixture-foreign-native-app"));
        Assert.IsFalse(wrongOwner.Services.Any(x=>x.ServiceType==typeof(RecoveryScope)));
        var wrongScope=Builder(environment:environment);Enable(wrongScope);
        wrongScope.Configuration["Intelliman:Environment"]=(environment==DeploymentEnvironment.Test
            ? DeploymentEnvironment.Prod : DeploymentEnvironment.Test).ToString();
        Assert.ThrowsExactly<InvalidOperationException>(()=>wrongScope.AddDirect(profile,()=>wrongScope.Configuration["CONTAINER_APP_NAME"]));
        Assert.IsFalse(wrongScope.Services.Any(x=>x.ServiceType==typeof(RecoveryScope)));
        // Actual registration only; no client resolved, listener started or provider invoked.
    }

    private static DeadLetterScope RepairScope(DeploymentEnvironment environment)
        => new(environment,"fixture-"+environment.ToString().ToLowerInvariant()+"-bus",RelayQueue.Dispatch);

    private static void ConfigureRepair(WebApplicationBuilder builder,DeploymentEnvironment environment,Guid tenant,Guid subject)
    {
        builder.Configuration["Intelliman:Relay:RecoveryControl:Enabled"]="true";
        builder.Configuration["Intelliman:Relay:DurableDispatch:RepairExecution:Enabled"]="true";
        builder.Configuration["Intelliman:Relay:RecoveryControl:OperatorTenantId"]=tenant.ToString("D");
        builder.Configuration["Intelliman:Relay:RecoveryControl:OperatorSubjectId"]=subject.ToString("D");
        builder.Configuration["Intelliman:Relay:RecoveryControl:CustodyEnvironment"]=environment.ToString();
        builder.Configuration["Intelliman:Relay:RecoveryControl:ServiceBusNamespace"]=RepairScope(environment).NamespaceAlias+".servicebus.windows.net";
    }

    private static void ConfigurePreprocessor(WebApplicationBuilder builder)
    {
        builder.Configuration["Intelliman:Relay:PreprocessorDispatch:Enabled"]="true";
        builder.Configuration["Intelliman:Dapr:PreprocessorPublisherAppId"]="fixture-processor";
        builder.Configuration["Intelliman:Dapr:PreprocessorPublisherComponent"]="fixture-processor-bus";
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test)]
    [DataRow(DeploymentEnvironment.Prod)]
    public void ExplicitRepairReusesAdmittedPreprocessorAndRoleCredential(DeploymentEnvironment environment)
    {
        var b=Builder(environment:environment);
        var tenant=Guid.NewGuid();var subject=Guid.NewGuid();
        ConfigureRepair(b,environment,tenant,subject);ConfigurePreprocessor(b);
        Assert.IsTrue(b.AddDirect(For(environment),()=>b.Configuration["CONTAINER_APP_NAME"]));
        Assert.IsTrue(b.Services.Any(d=>d.ServiceType==typeof(Intelliman.Core.Preprocessing.PreprocessDispatchCustody)));
        Assert.IsTrue(DeadLetterRepairExecutionEndpoint.Register(b,For(environment),true));
        Assert.AreEqual(new DeadLetterExecutionAuthority(RepairScope(environment),tenant,subject),
            b.Services.Single(d=>d.ServiceType==typeof(DeadLetterExecutionAuthority)).ImplementationInstance);
        Assert.HasCount(1,b.Services.Where(d=>d.ServiceType==typeof(IDeadLetterRepairIntentStore)).ToArray());
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test)]
    [DataRow(DeploymentEnvironment.Prod)]
    public void ExplicitRepairRejectsAmbiguousOwnerOrGateBeforeRegistration(DeploymentEnvironment environment)
    {
        var tenant=Guid.NewGuid();var subject=Guid.NewGuid();
        foreach(string mismatch in new[]{"gate","owner","publisher","namespace","namespace-drift","storage-drift","label","actor","authority","custody",
            "credential","session","admission","preprocess-enable","preprocess-disable","preprocess-app","preprocess-component"})
        {
            var b=Builder(environment:environment);
            ConfigureRepair(b,environment,tenant,subject);
            if(mismatch.StartsWith("preprocess-",StringComparison.Ordinal)&&mismatch!="preprocess-enable") ConfigurePreprocessor(b);
            Assert.IsTrue(b.AddDirect(For(environment),()=>b.Configuration["CONTAINER_APP_NAME"]));
            switch(mismatch)
            {
                case "gate": b.Services.AddSingleton<IDispatchAdmissionGate>(new RepairGate(TimeProvider.System));break;
                case "owner": b.Services.AddSingleton(new RecoveryScope(environment.ToString().ToUpperInvariant(),RecoveryRole.Sender,"sender",[new(tenant,subject)],["1-source"]));break;
                case "publisher": b.Configuration["Intelliman:Dapr:RecoveryPublisherAppId"]="foreign-fixture";break;
                case "credential": b.Configuration["WHATSAPP_SENDER_OPERATOR_KEY"]=new string('d',48);break;
                case "session": b.Services.AddSingleton(new SessionOperator("sender",new string('b',48)));break;
                case "admission": b.Services.AddSingleton(new RecoveryAdmissionEndpoint(new string('b',48),
                    (RecoveryScope)b.Services.Single(d=>d.ServiceType==typeof(RecoveryScope)).ImplementationInstance!,new(tenant,subject),TimeProvider.System));break;
                case "preprocess-enable": ConfigurePreprocessor(b);break;
                case "preprocess-disable": b.Configuration["Intelliman:Relay:PreprocessorDispatch:Enabled"]="false";break;
                case "preprocess-app": b.Configuration["Intelliman:Dapr:PreprocessorPublisherAppId"]="foreign-fixture-app";break;
                case "preprocess-component": b.Configuration["Intelliman:Dapr:PreprocessorPublisherComponent"]="foreign-fixture-bus";break;
                case "namespace": b.Configuration["Intelliman:Relay:RecoveryControl:ServiceBusNamespace"]=null;break;
                case "namespace-drift": b.Configuration["Intelliman:Relay:RecoveryControl:ServiceBusNamespace"]="foreign-fixture-bus.servicebus.windows.net";break;
                case "storage-drift": b.Configuration["Intelliman:Storage:ApplicationState"]="https://foreignfixture.table.core.windows.net";break;
                case "custody": b.Services.AddSingleton(ConfiguredDeadLetterCustody.ReadExecution(b.Configuration.GetSection("Intelliman"),For(environment)));break;
                case "label": b.Configuration["Intelliman:Relay:RecoveryControl:CustodyEnvironment"]=environment==DeploymentEnvironment.Test?"PROD":"TEST";break;
                case "actor": b.Configuration["Intelliman:Relay:RecoveryControl:OperatorSubjectId"]=Guid.NewGuid().ToString("D");break;
                case "authority": b.Services.AddSingleton(new DeadLetterExecutionAuthority(RepairScope(environment),tenant,subject));break;
            }
            Assert.ThrowsExactly<InvalidOperationException>(()=>DeadLetterRepairExecutionEndpoint.Register(b,For(environment),true),mismatch);
            Assert.IsFalse(b.Services.Any(d=>d.ServiceType==typeof(DeadLetterRepairExecutionEndpoint)),mismatch);
            Assert.IsFalse(b.Services.Any(d=>d.ServiceType==typeof(IDeadLetterRepairIntentStore)),mismatch);
        }
        foreach(string disabled in new[]{"Relay:Enabled","Relay:RecoveryControl:Enabled","Dispatch:Enabled","WhatsApp:Runtime:Enabled"})
        {
            var b=Builder(environment:environment);
            ConfigureRepair(b,environment,tenant,subject);
            b.Configuration["Intelliman:"+disabled]="false";
            Assert.ThrowsExactly<InvalidOperationException>(()=>b.AddDirect(For(environment),
                ()=>throw new AssertFailedException("Invalid repair opt-in read native metadata.")),disabled);
            Assert.IsFalse(b.Services.Any(d=>d.ServiceType==typeof(ConfiguredDeadLetterCustody)));
        }
        var ordinary=Builder(environment:environment);
        Assert.IsTrue(ordinary.AddDirect(For(environment),()=>ordinary.Configuration["CONTAINER_APP_NAME"]));
        Assert.IsFalse(DeadLetterRepairExecutionEndpoint.Register(ordinary,For(environment),true));
        Assert.IsFalse(ordinary.Services.Any(d=>d.ServiceType==typeof(ConfiguredDeadLetterCustody)));
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test)]
    [DataRow(DeploymentEnvironment.Prod)]
    public async Task ExplicitRepairUsesActualNamedReceiptClientForOnlyOneFrozenTarget(DeploymentEnvironment environment)
    {
        var source = new SourceOutboxFixture();
        var command = await CaptureAsync(source,[]);
        var files = new MemoryFiles();
        var targets = new TargetStore();
        var vendor = new Vendor();
        var builder = Builder(environment:environment);
        Guid actorTenant=Guid.NewGuid(),actorSubject=Guid.NewGuid(),repairId=Guid.NewGuid();
        ConfigureRepair(builder,environment,actorTenant,actorSubject);
        Assert.IsTrue(builder.AddDirect(For(environment), () => builder.Configuration["CONTAINER_APP_NAME"]));
        Assert.IsTrue(DeadLetterRepairExecutionEndpoint.Register(builder,For(environment),true));
        var gateDescriptor=builder.Services.Single(d=>d.ServiceType==typeof(IDispatchAdmissionGate));
        Assert.AreEqual(typeof(TableDispatchAdmissionGate),gateDescriptor.ImplementationType);
        Assert.IsTrue(builder.Services.Remove(gateDescriptor));
        builder.Services.AddSingleton<IDispatchAdmissionGate>(new RepairGate(source.Clock));
        var authority=(DeadLetterExecutionAuthority)builder.Services.Single(d=>d.ServiceType==typeof(DeadLetterExecutionAuthority)).ImplementationInstance!;
        Assert.AreEqual(new DeadLetterExecutionAuthority(RepairScope(environment),actorTenant,actorSubject),authority);
        source.Register(builder.Services);
        builder.Services.AddSingleton<IFileService>(files);
        builder.Services.AddSingleton<ITargetDeliveryStore>(targets);
        var repairStore = new RepairStore();
        var storeDescriptor=builder.Services.Single(d=>d.ServiceType==typeof(IDeadLetterRepairIntentStore));
        Assert.AreEqual(typeof(TableDeadLetterRepairIntentStore),storeDescriptor.ImplementationType);
        Assert.IsTrue(builder.Services.Remove(storeDescriptor));
        builder.Services.AddSingleton<IDeadLetterRepairIntentStore>(repairStore);
        builder.Services.AddHttpClient(typeof(IWahaSender).FullName!).AddHttpMessageHandler(()=>new VendorTransport(vendor));
        await using var services=builder.Services.BuildServiceProvider();
        await using var scope=services.CreateAsyncScope();
        var bindings=scope.ServiceProvider.GetRequiredService<CatalogDispatchBindings>().ResolveConfigured(command).Route;
        var plan=TargetDeliveryLedger.FreezePlan(command,"sender",bindings.Bindings.Select(b=>b.BindingSha256).ToArray());
        Assert.IsTrue(await targets.TryCreatePlanAsync(plan,default));
        foreach (var target in plan.Targets)
        {
            Assert.IsTrue(await targets.TryCreateAsync(TargetDeliveryLedger.Initial(target),default));
            var row=(await targets.ReadAsync(plan.JobId,target.TargetKey,default))!;
            for (int i=0;i<(target.GroupAlias=="north" ? 1 : 3);i++)
            {
                var claim=TargetDeliveryLedger.Admit(row,source.Clock.Now,Guid.NewGuid().ToString("N")).State;
                Assert.IsTrue(await targets.TryReplaceAsync(row,claim,default));
                row=(await targets.ReadAsync(plan.JobId,target.TargetKey,default))!;
                var outcome=target.GroupAlias=="north"
                    ? TargetDeliveryLedger.Acknowledge(row,row.Version,row.ClaimId!,source.Clock.Now,new string('c',64))
                    : TargetDeliveryLedger.RefuseBeforeSubmit(row,row.Version,row.ClaimId!,source.Clock.Now);
                Assert.IsTrue(await targets.TryReplaceAsync(row,outcome,default));
                row=(await targets.ReadAsync(plan.JobId,target.TargetKey,default))!;
            }
        }
        var selected=targets.States.Values.Single(t=>t.Target.GroupAlias=="south");
        var publication=source.Rows.Values.Single();
        var dlqScope=RepairScope(environment);
        repairStore.Row=new DeadLetterRepairIntent{ ScopeKey=DeadLetterRepairAdmission.ScopeKey(dlqScope),OwnershipKey=new string('a',64),RepairId=repairId.ToString("N"),
            ETag="repair-fixture",Fingerprint=new string('b',64),JobId=plan.JobId,OwnershipSha256=DeadLetterOwnership.Compute(dlqScope,publication,plan,
                plan.Targets.Select(t=>targets.States[(plan.JobId,t.TargetKey)]).ToArray()),ActorTenant=actorTenant,ActorSubject=actorSubject,Reason="fixture",
            Action=(int)RepairAction.ResumeExhausted,SequenceNumber=20,BrokerMessageIdSha256=new string('d',64),BodySha256=new string('e',64),
            RecordedAt=source.Clock.Now,PublicationSource=publication.Intent.Source,PublicationPost=publication.Intent.Post,PublicationETag=publication.ETag,
            PlanSha256=plan.PlanSha256,TargetKey=selected.Target.TargetKey,TargetETag=selected.StoreETag,OperationIndex=selected.Index,
            TargetVersion=selected.Version,GrantedAttempt=4 };
        var coordinator=scope.ServiceProvider.GetRequiredService<DurableDispatchCoordinator>();
        // The real mapped execution endpoint uses only an immutable grant lookup.
        // TestServer has no native listener or background worker; the coordinator
        // still uses the real named receipt SDK over fictional HTTP transport.
        var web=WebApplication.CreateBuilder();
        web.WebHost.UseTestServer();
        web.Services.AddSingleton(coordinator);
        await using var app=web.Build();
        app.Use((context,next)=> { context.Connection.RemoteIpAddress=IPAddress.Loopback; return next(context); });
        services.GetRequiredService<DeadLetterRepairExecutionEndpoint>().Map(app);
        await app.StartAsync();
        using var client=app.GetTestClient();
        client.BaseAddress=new Uri("http://localhost");
        client.DefaultRequestHeaders.Add("X-Intelliman-Operation","dead-letter");
        object request=new { ownershipKey=repairStore.Row.OwnershipKey,repairId,confirm=true };
        Assert.AreEqual(HttpStatusCode.Unauthorized,(await client.PostAsJsonAsync(DeadLetterRepairExecutionEndpoint.Path,request)).StatusCode);
        client.DefaultRequestHeaders.Authorization=new AuthenticationHeaderValue("Bearer",new string('b',48));
        Assert.AreEqual(HttpStatusCode.BadRequest,(await client.PostAsJsonAsync(DeadLetterRepairExecutionEndpoint.Path,
            new { ownershipKey=repairStore.Row.OwnershipKey,repairId,confirm=false })).StatusCode);
        var ownRow=repairStore.Row!;
        var other=environment==DeploymentEnvironment.Test?DeploymentEnvironment.Prod:DeploymentEnvironment.Test;
        repairStore.Row=ownRow with { ScopeKey=DeadLetterRepairAdmission.ScopeKey(RepairScope(other)) };
        Assert.AreEqual(HttpStatusCode.Conflict,(await client.PostAsJsonAsync(DeadLetterRepairExecutionEndpoint.Path,request)).StatusCode);
        Assert.HasCount(0,vendor.Sends);
        repairStore.Row=ownRow;
        var response=await client.PostAsJsonAsync(DeadLetterRepairExecutionEndpoint.Path,request);
        Assert.AreEqual(HttpStatusCode.OK,response.StatusCode);
        var result=await response.Content.ReadFromJsonAsync<DurableDispatchRepairResult>();
        Assert.IsTrue(result!.OperationAccepted);
        Assert.AreEqual(1,vendor.Sends.Count);
        Assert.AreEqual("222@g.us",vendor.Sends.Single().Group);
        Assert.AreEqual(repairId,targets.States[(plan.JobId,selected.Target.TargetKey)].Receipts.Single().RepairId);
        var repeated=await client.PostAsJsonAsync(DeadLetterRepairExecutionEndpoint.Path,request);
        Assert.IsTrue((await repeated.Content.ReadFromJsonAsync<DurableDispatchRepairResult>())!.OperationAccepted);
        Assert.AreEqual(1,vendor.Sends.Count);
    }

    private sealed class RepairStore : IDeadLetterRepairIntentStore
    {
        internal DeadLetterRepairIntent? Row;
        public Task<DeadLetterRepairIntent?> ReadAsync(string scope,string key,CancellationToken token) => Task.FromResult(Row);
        public Task<bool> TryCreateAsync(DeadLetterRepairIntent intent,CancellationToken token) => throw new NotSupportedException();
    }

    private sealed class RepairGate(TimeProvider clock) : IDispatchAdmissionGate
    {
        public Task<DispatchAdmissionPermit?> TryGrantAsync(DispatchPostCommand command,StoredPublicationIntent publication,FrozenDispatchPlan plan,
            TargetDeliveryState target,string claimId,Guid? repairId,CancellationToken token)
        {
            Assert.IsNotNull(repairId);
            return Task.FromResult<DispatchAdmissionPermit?>(new(command.JobId,target.Target.TargetKey,target.Version,target.StoreETag!,claimId,clock.GetUtcNow().AddSeconds(20)));
        }
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test)]
    [DataRow(DeploymentEnvironment.Prod)]
    public async Task ActualReceiptClientResumesUnfinishedAlbumWithoutResendingCompletedGroup(DeploymentEnvironment environment)
    {
        SourceOutboxFixture source = new();
        MemoryFiles files = new();
        MediaReference first = await new ImageWriter(files).StoreAsync("image/jpeg", [255, 216, 255, 1], default);
        MediaReference second = await new ImageWriter(files).StoreAsync("image/jpeg", [255, 216, 255, 2], default);
        var command = await CaptureAsync(source, [first, second]);
        TargetStore targets = new();
        Vendor vendor = new() { RejectGroup = "222@g.us" };

        // The real shared SDK uses the actual guard/account handlers with a
        // fictional HTTP transport. No production or network client is reached.
        await Assert.ThrowsAsync<InvalidOperationException>(() => HandleAsync(source, files, targets, vendor, command,environment:environment));
        Assert.AreEqual(3, vendor.Sends.Count);
        Assert.AreEqual(2, targets.States.Values.Single(x => x.Target.GroupAlias == "north").Receipts.Length);
        Assert.AreEqual(TargetState.Uncertain, targets.States.Values.Single(x => x.Target.GroupAlias == "south").State);

        source.Clock.Now += TimeSpan.FromMinutes(6);
        vendor.RejectGroup = null;
        await HandleAsync(source, files, targets, vendor, command,environment:environment);
        Assert.AreEqual(5, vendor.Sends.Count); // prior accepted north is never repeated
        Assert.AreEqual(2, vendor.Sends.Count(x => x.Group == "111@g.us"));
        Assert.AreEqual(3, vendor.Sends.Count(x => x.Group == "222@g.us"));
        Assert.IsTrue(targets.States.Values.All(x => x.State == TargetState.Complete
            && x.Receipts.Length == 2 && x.Receipts.All(r => r.ProviderIdentitySha256.Length == 64)));
        Assert.AreEqual("original caption", vendor.Sends[0].Caption);
        Assert.AreEqual("", vendor.Sends[1].Caption);
        Assert.AreEqual("original caption", vendor.Sends[3].Caption);
        Assert.AreEqual("", vendor.Sends[4].Caption);
        CollectionAssert.AreEqual(new byte[] {255, 216, 255, 1}, vendor.Sends[3].Bytes!);
        CollectionAssert.AreEqual(new byte[] {255, 216, 255, 2}, vendor.Sends[4].Bytes!);
        await HandleAsync(source, files, targets, vendor, command,environment:environment);
        Assert.AreEqual(5, vendor.Sends.Count);
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test)]
    [DataRow(DeploymentEnvironment.Prod)]
    public async Task ActualDaprHandlerDefersProvenPreSubmitMediaFailureWithoutProviderCallUntilPersistedDue(DeploymentEnvironment environment)
    {
        SourceOutboxFixture source=new();
        var mediaBytes=new byte[]{255,216,255,1};
        var omitted=new MemoryFiles();
        var reference=await new ImageWriter(omitted).StoreAsync("image/jpeg",mediaBytes,default);
        var command=await CaptureAsync(source,[reference]);
        var files=new MemoryFiles();
        var targets=new TargetStore();
        var vendor=new Vendor();
        await Assert.ThrowsAsync<InvalidOperationException>(()=>HandleAsync(source,files,targets,vendor,command,environment:environment));
        Assert.IsEmpty(vendor.Sends);
        Assert.IsTrue(targets.States.Values.All(t=>t.Attempts==1&&t.State==TargetState.Ready&&
            t.RetryNotBefore==source.Clock.Now.AddSeconds(30)&&t.RetryPolicy==TargetRetryPolicy.Default));
        var restored=await new ImageWriter(files).StoreAsync("image/jpeg",mediaBytes,default);
        Assert.AreEqual(reference.Sha256,restored.Sha256);
        Assert.AreEqual(reference.ContentType,restored.ContentType);
        source.Clock.Now+=TimeSpan.FromSeconds(29);
        await Assert.ThrowsAsync<InvalidOperationException>(()=>HandleAsync(source,files,targets,vendor,command,environment:environment));
        Assert.IsEmpty(vendor.Sends);
        Assert.IsTrue(targets.States.Values.All(t=>t.Attempts==1));
        source.Clock.Now+=TimeSpan.FromSeconds(1);
        await HandleAsync(source,files,targets,vendor,command,environment:environment);
        Assert.HasCount(2,vendor.Sends);
        Assert.IsTrue(targets.States.Values.All(t=>t.State==TargetState.Complete&&t.Receipts.Single().Attempt==2&&t.RetryNotBefore==null));
    }

    [TestMethod]
    public void ActualDurableRegistrationValidatesBoundedRetryConfiguration()
    {
        var builder=Builder();
        builder.Configuration.AddInMemoryCollection(new Dictionary<string,string?>
        {
            ["Intelliman:Relay:DurableDispatch:MaximumAttemptsPerOperation"]="2",
            ["Intelliman:Relay:DurableDispatch:InitialRetryBackoffSeconds"]="9",
            ["Intelliman:Relay:DurableDispatch:MaximumRetryBackoffSeconds"]="18"
        });
        Assert.IsTrue(builder.AddDirect(Profile, () => builder.Configuration["CONTAINER_APP_NAME"]));
        using var services=builder.Services.BuildServiceProvider();
        Assert.AreEqual(new TargetRetryPolicy(2,9,18),services.GetRequiredService<TargetRetryPolicy>());
        var invalid=Builder();
        invalid.Configuration.AddInMemoryCollection(new Dictionary<string,string?>
        {
            ["Intelliman:Relay:DurableDispatch:MaximumAttemptsPerOperation"]="11"
        });
        Assert.ThrowsExactly<ArgumentOutOfRangeException>(()=>invalid.AddDirect(Profile, () => invalid.Configuration["CONTAINER_APP_NAME"]));
    }

    [TestMethod]
    public async Task WrongSupervisorOrRouteCannotSubmitAndWrongReceiptIsNotSuccess()
    {
        SourceOutboxFixture source = new();
        var command = await CaptureAsync(source, []);
        MemoryFiles files = new();
        TargetStore targets = new();
        Vendor vendor = new() { Account = new string('e', 64) };
        await Assert.ThrowsAsync<WahaException>(() => HandleAsync(source, files, targets, vendor, command));
        Assert.IsEmpty(vendor.Sends);
        Assert.IsEmpty(targets.States);
        vendor.Account = Fingerprint;
        await Assert.ThrowsAsync<InvalidOperationException>(() => HandleAsync(source, files, targets, vendor, command, "rev2"));
        Assert.IsEmpty(vendor.Sends);
        vendor.WrongReceipt = true;
        await Assert.ThrowsAsync<InvalidOperationException>(() => HandleAsync(source, files, targets, vendor, command));
        Assert.AreEqual(2, vendor.Sends.Count);
        Assert.IsTrue(targets.States.Values.All(x => x.State == TargetState.Uncertain && x.Receipts.IsEmpty));
    }

    [TestMethod]
    public void DisabledLegacyPathAndInvalidOptIns()
    {
        var ordinary = Builder(durable: false, recover: false);
        Assert.IsTrue(ordinary.AddDirect(Profile, () => ordinary.Configuration["CONTAINER_APP_NAME"]));
        Assert.IsFalse(ordinary.Services.Any(d => d.ServiceType == typeof(ITargetDeliveryStore)));
        Assert.IsTrue(ordinary.Services.Any(d => d.ImplementationType == typeof(DirectDispatch)));
        Assert.ThrowsExactly<InvalidOperationException>(() => Builder(recover: false).AddDirect(Profile, () => "intelliman-sender-test"));
        var invalid = Builder();
        invalid.Configuration["Intelliman:WhatsApp:CatalogAccountFingerprint"] = "";
        Assert.ThrowsExactly<InvalidOperationException>(() => invalid.AddDirect(Profile, () => invalid.Configuration["CONTAINER_APP_NAME"]));
        var active = Builder();
        Assert.IsTrue(active.AddDirect(Profile, () => active.Configuration["CONTAINER_APP_NAME"]));
        Assert.IsTrue(active.Services.Any(d => d.ImplementationType == typeof(DurableTargetRecoveryHostedService)));
        Assert.IsTrue(active.Services.Any(d => d.ServiceType == typeof(IAcknowledgedPublicationScan)));
        Assert.IsTrue(active.Services.Any(d => d.ServiceType == typeof(ITargetRecoveryScan)));
    }

    [TestMethod]
    [DataRow(DeploymentEnvironment.Test, true)]
    [DataRow(DeploymentEnvironment.Test, false)]
    [DataRow(DeploymentEnvironment.Prod, true)]
    [DataRow(DeploymentEnvironment.Prod, false)]
    public async Task QueueAndDueSweepShareClaimsWhileTheFirstReceiptIsInFlight(
        DeploymentEnvironment environment, bool queueFirst)
    {
        var source = new SourceOutboxFixture();
        var command = await CaptureAsync(source, []);
        var targets = new TargetStore();
        var vendor = new Vendor();
        var hold = new HoldFirstReply();
        var builder = Builder(environment: environment);
        Assert.IsTrue(builder.AddDirect(For(environment), () => builder.Configuration["CONTAINER_APP_NAME"]));
        source.Register(builder.Services);
        builder.Services.AddSingleton<IFileService>(new MemoryFiles());
        builder.Services.AddSingleton<ITargetDeliveryStore>(targets);
        builder.Services.AddSingleton<ITargetRecoveryScan>(new DuePage(targets));
        builder.Services.AddHttpClient(typeof(IWahaSender).FullName!)
            .AddHttpMessageHandler(() => hold).AddHttpMessageHandler(() => new VendorTransport(vendor));
        await using var services = builder.Services.BuildServiceProvider();
        await using var queueScope = services.CreateAsyncScope();
        await using var sweepScope = services.CreateAsyncScope();
        var queue = queueScope.ServiceProvider.GetRequiredService<IMessageHandler<DispatchPostCommand>>();
        var sweep = sweepScope.ServiceProvider.GetRequiredService<TargetRecovery>();
        var route = queueScope.ServiceProvider.GetRequiredService<CatalogDispatchBindings>().ResolveConfigured(command).Route;
        var plan = TargetDeliveryLedger.FreezePlan(command, "sender", route.Bindings.Select(b => b.BindingSha256).ToArray());
        Assert.IsTrue(await targets.TryCreatePlanAsync(plan, default));
        foreach (var target in plan.Targets)
            Assert.IsTrue(await targets.TryCreateAsync(TargetDeliveryLedger.Initial(target), default));

        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        Task Dispatch() => queue.HandleAsync(command, limit.Token);
        Task<TargetRecoveryReceipt> Recover() => sweep.SweepAsync(1, 25, limit.Token);
        TargetDeliveryState Row(string alias) => targets.States.Values.Single(t => t.Target.GroupAlias == alias);

        // Hold north's reply after submission. The other scope can finish south,
        // but cannot reclaim north or report that the whole job is complete.
        Task<TargetRecoveryReceipt>? firstSweep = queueFirst ? null : Recover();
        Task first = queueFirst ? Dispatch() : firstSweep!;
        try
        {
            await hold.Submitted.Task.WaitAsync(limit.Token);
            var claim = Row("north");
            Assert.AreEqual(TargetState.Claimed, claim.State);
            Assert.AreEqual(TargetState.Ready, Row("south").State);
            if (queueFirst)
                Assert.AreEqual(new TargetRecoveryReceipt(1, 2, 1, 0, 1, false, true), await Recover());
            else
                await Assert.ThrowsExactlyAsync<InvalidOperationException>(Dispatch);
            Assert.AreEqual(claim, Row("north"));
            Assert.AreEqual(TargetState.Complete, Row("south").State);
            Assert.AreEqual(1, Row("south").Receipts.Single().Attempt);
            CollectionAssert.AreEqual(new[] { "111@g.us", "222@g.us" }, vendor.Sends.Select(s => s.Group).ToArray());
        }
        finally
        {
            hold.Release.TrySetResult();
            await first.WaitAsync(limit.Token);
        }
        if (firstSweep != null)
            Assert.AreEqual(new TargetRecoveryReceipt(1, 2, 1, 1, 0, false, true), await firstSweep);
        Assert.IsTrue(targets.States.Values.All(t => t.State == TargetState.Complete && t.Receipts.Single().Attempt == 1));
        var final = targets.States.Values.ToArray();
        await HandleAsync(source, new MemoryFiles(), targets, vendor, command, environment: environment);
        Assert.AreEqual(new TargetRecoveryReceipt(1, 2, 0, 0, 0, false, true), await Recover());
        CollectionAssert.AreEquivalent(final, targets.States.Values.ToArray());
        Assert.HasCount(2, vendor.Sends);
    }

    private sealed class HoldFirstReply : DelegatingHandler
    {
        internal TaskCompletionSource Submitted { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal TaskCompletionSource Release { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            var response = await base.SendAsync(request, token);
            if (request.RequestUri!.AbsolutePath == "/api/sendText" && Submitted.TrySetResult())
                await Release.Task.WaitAsync(token);
            return response;
        }
    }

    // Return both keys, even after a claim or completion made the projection stale.
    private sealed class DuePage(TargetStore targets) : ITargetRecoveryScan
    {
        public Task<TargetRecoveryCursor?> ReadCursorAsync(CancellationToken token)
            => Task.FromResult<TargetRecoveryCursor?>(null);
        public Task<TargetRecoveryPage> ReadPageAsync(DateTimeOffset cutoff, string? continuation, int limit, CancellationToken token)
            => Task.FromResult(new TargetRecoveryPage(targets.States.Keys.Select(k => new TargetRecoveryKey(k.Item1, k.Item2)).ToArray(), null));
        public Task<bool> TryAdvanceAsync(TargetRecoveryCursor? expected, DateTimeOffset cutoff, string? continuation, CancellationToken token)
            => Task.FromResult(true);
    }

    [TestMethod]
    public async Task AwakeLanesAlternateAfterErrorAndNeverOverlap()
    {
        using CancellationTokenSource done = new();
        List<int> lanes = [], failures = [];
        int active = 0;
        await DurableTargetRecoveryHostedService.RunAsync(async (lane, token) =>
        {
            Assert.AreEqual(1, Interlocked.Increment(ref active));
            try
            {
                lanes.Add(lane);
                await Task.Yield();
                token.ThrowIfCancellationRequested();
                if (lanes.Count == 1) throw new IOException("synthetic first lane failure");
            }
            finally { Interlocked.Decrement(ref active); }
        }, failures.Add, (delay, token) =>
        {
            Assert.AreEqual(TimeSpan.FromSeconds(30), delay);
            Assert.AreEqual(0, active);
            if (lanes.Count == 4) done.Cancel();
            return Task.CompletedTask;
        }, TimeProvider.System, done.Token);
        CollectionAssert.AreEqual(new[] { 0, 1, 0, 1 }, lanes);
        CollectionAssert.AreEqual(new[] { 0 }, failures);
    }

    [TestMethod]
    public async Task ActualHostedRecoveryResolvesBothLanesAndCancelsAnInProgressTargetScanOnStop()
    {
        var builder = Builder();
        Assert.IsTrue(builder.AddDirect(Profile, () => builder.Configuration["CONTAINER_APP_NAME"]));
        var source = new SourceOutboxFixture();
        source.Register(builder.Services);
        var scans = new HostedRecoveryScans();
        builder.Services.AddSingleton<IAcknowledgedPublicationScan>(scans);
        builder.Services.AddSingleton<ITargetRecoveryScan>(scans);
        builder.Services.AddSingleton<TimeProvider>(new AcceleratedRecoveryClock(source.Clock.Now));
        builder.Services.AddSingleton<ITargetDeliveryStore>(new TargetStore());
        builder.Services.AddSingleton<IFileService>(new MemoryFiles());
        var vendor = new Vendor();
        builder.Services.AddHttpClient(typeof(IWahaSender).FullName!).AddHttpMessageHandler(() => new VendorTransport(vendor));
        await using var provider = builder.Services.BuildServiceProvider();
        var worker = provider.GetServices<IHostedService>().OfType<DurableTargetRecoveryHostedService>().Single();
        using var safety = new CancellationTokenSource(TimeSpan.FromSeconds(8));
        await worker.StartAsync(safety.Token);
        try
        {
            await scans.TargetEntered.Task.WaitAsync(safety.Token);
            Assert.AreEqual(1, scans.AcknowledgedPages);
            Assert.AreEqual(1, scans.AcknowledgedAdvances);
            Assert.AreEqual(0, scans.TargetAdvances);
            Assert.AreEqual(25, scans.AcknowledgedLimit);
            Assert.AreEqual(25, scans.TargetLimit);
            Assert.AreEqual(source.Clock.Now, scans.TargetCutoff);
            // No overlap or provider work: only the second lane waits.
            Assert.IsEmpty(vendor.Sends);
        }
        finally { await worker.StopAsync(safety.Token); }
        Assert.IsTrue(scans.TargetCancelled.Task.IsCompletedSuccessfully);
        Assert.AreEqual(0, scans.TargetAdvances); // no cursor advance after cancelled page read.
        Assert.AreEqual(1, scans.AcknowledgedPages);
        Assert.IsEmpty(vendor.Sends);
    }

    private sealed class AcceleratedRecoveryClock(DateTimeOffset now) : TimeProvider
    {
        public override DateTimeOffset GetUtcNow() => now;
        public override ITimer CreateTimer(TimerCallback callback, object? state, TimeSpan dueTime, TimeSpan period)
            => base.CreateTimer(callback, state, dueTime == TimeSpan.FromSeconds(30) ? TimeSpan.FromMilliseconds(5) : dueTime, period);
    }

    private sealed class HostedRecoveryScans : IAcknowledgedPublicationScan, ITargetRecoveryScan
    {
        internal int AcknowledgedPages, AcknowledgedAdvances, TargetAdvances, AcknowledgedLimit, TargetLimit;
        internal DateTimeOffset TargetCutoff;
        internal TaskCompletionSource TargetEntered = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal TaskCompletionSource TargetCancelled = new(TaskCreationOptions.RunContinuationsAsynchronously);
        Task<AcknowledgedPublicationCursor?> IAcknowledgedPublicationScan.ReadCursorAsync(CancellationToken token)
            => Task.FromResult<AcknowledgedPublicationCursor?>(null);
        public Task<PublicationScanPage> ReadPageAsync(string? continuation, int limit, CancellationToken token)
        {
            AcknowledgedPages++;
            AcknowledgedLimit = limit;
            return Task.FromResult(new PublicationScanPage([], null));
        }
        public Task<bool> TryAdvanceAsync(AcknowledgedPublicationCursor? expected, string? continuation, CancellationToken token)
        {
            AcknowledgedAdvances++;
            return Task.FromResult(true);
        }
        Task<TargetRecoveryCursor?> ITargetRecoveryScan.ReadCursorAsync(CancellationToken token)
            => Task.FromResult<TargetRecoveryCursor?>(null);
        public async Task<TargetRecoveryPage> ReadPageAsync(DateTimeOffset cutoff, string? continuation, int limit, CancellationToken token)
        {
            TargetCutoff = cutoff;
            TargetLimit = limit;
            TargetEntered.TrySetResult();
            try { await Task.Delay(Timeout.InfiniteTimeSpan, token); }
            catch (OperationCanceledException) when (token.IsCancellationRequested)
            {
                TargetCancelled.TrySetResult();
                throw;
            }
            throw new AssertFailedException("Synthetic read must wait for shutdown cancellation.");
        }
        public Task<bool> TryAdvanceAsync(TargetRecoveryCursor? expected, DateTimeOffset cutoff, string? continuation,
            CancellationToken token)
        {
            TargetAdvances++;
            return Task.FromResult(true);
        }
    }

    private static async Task<DispatchPostCommand> CaptureAsync(SourceOutboxFixture source, IReadOnlyList<MediaReference> media)
    {
        RelayPost original = new(new(SourceKind.WhatsApp, "source"), "post-id", source.Clock.Now,
            source.Clock.Now, "original caption", media);
        var command = DispatchPostCommand.Create("route", "rev1", original, [new("north"), new("south")]);
        var prior = new PublicationOutbox(source, source, (_, _) => Task.CompletedTask, (_, _) => Task.CompletedTask, source.Clock);
        var row = await prior.CaptureAsync(command, default);
        Assert.IsTrue(await prior.TryPublishAsync(row.Source, row.Post, TimeSpan.FromMinutes(2), default));
        return command;
    }

    private static async Task HandleAsync(SourceOutboxFixture source, MemoryFiles files, TargetStore targets,
        Vendor vendor, DispatchPostCommand command, string revision = "rev1", DeploymentEnvironment environment = DeploymentEnvironment.Test)
    {
        var builder = Builder(revision: revision, environment:environment);
        Assert.IsTrue(builder.AddDirect(For(environment), () => builder.Configuration["CONTAINER_APP_NAME"]));
        source.Register(builder.Services);
        builder.Services.AddSingleton<IFileService>(files);
        builder.Services.AddSingleton<ITargetDeliveryStore>(targets);
        builder.Services.AddHttpClient(typeof(IWahaSender).FullName!)
            .AddHttpMessageHandler(() => new VendorTransport(vendor));
        await using var services = builder.Services.BuildServiceProvider();
        await using var scope = services.CreateAsyncScope();
        var handler = scope.ServiceProvider.GetRequiredService<IMessageHandler<DispatchPostCommand>>();
        Assert.IsInstanceOfType<DurableQueueDispatch>(handler);
        await handler.HandleAsync(command, default);
    }

    private sealed class TargetStore : ITargetDeliveryStore
    {
        private readonly Dictionary<string, FrozenDispatchPlan> plans = [];
        internal readonly Dictionary<(string, string), TargetDeliveryState> States = [];
        private int version;
        public Task<FrozenDispatchPlan?> ReadPlanAsync(string jobId, CancellationToken token)
            => Task.FromResult(plans.GetValueOrDefault(jobId));
        public Task<bool> TryCreatePlanAsync(FrozenDispatchPlan plan, CancellationToken token)
            => Task.FromResult(plans.TryAdd(plan.JobId, plan));
        public Task<TargetDeliveryState?> ReadAsync(string jobId, string targetKey, CancellationToken token)
            => Task.FromResult(States.GetValueOrDefault((jobId, targetKey)));
        public Task<bool> TryCreateAsync(TargetDeliveryState initial, CancellationToken token)
            => Task.FromResult(States.TryAdd((initial.Target.JobId, initial.Target.TargetKey), initial with { StoreETag = (++version).ToString() }));
        public Task<bool> TryReplaceAsync(TargetDeliveryState expected, TargetDeliveryState replacement, CancellationToken token)
        {
            var key = (expected.Target.JobId, expected.Target.TargetKey);
            if (States.GetValueOrDefault(key)?.StoreETag != expected.StoreETag)
                return Task.FromResult(false);
            _ = TargetDeliveryLedger.RequireTransition(expected, replacement);
            States[key] = replacement with { StoreETag = (++version).ToString() };
            return Task.FromResult(true);
        }
    }

    private sealed record Sent(string Group, string Caption, byte[]? Bytes);
    private sealed class Vendor
    {
        internal string Account { get; set; } = Fingerprint;
        internal string? RejectGroup { get; set; }
        internal bool WrongReceipt { get; set; }
        internal List<Sent> Sends { get; } = [];
    }
    private sealed class VendorTransport(Vendor vendor) : DelegatingHandler
    {
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            string path = request.RequestUri!.AbsolutePath;
            HttpResponseMessage result;
            if (path == "/api/sessions/default")
                result = new(HttpStatusCode.OK) { Content = JsonContent.Create(new { name = "default", status = "WORKING" }) };
            else if (path == "/api/server/version")
                result = new(HttpStatusCode.OK) { Content = JsonContent.Create(new { engine = "NOWEB", version = "2026.11.1" }) };
            else
            {
                Assert.IsTrue(path is "/api/sendText" or "/api/sendImage");
                using JsonDocument json = JsonDocument.Parse(await request.Content!.ReadAsStringAsync(token));
                JsonElement body = json.RootElement;
                string group = body.GetProperty("chatId").GetString()!;
                string text = body.GetProperty(path == "/api/sendText" ? "text" : "caption").GetString()!;
                byte[]? bytes = path == "/api/sendText" ? null : body.GetProperty("file").GetProperty("data").GetBytesFromBase64();
                vendor.Sends.Add(new(group, text, bytes));
                if (vendor.RejectGroup == group)
                    return new(HttpStatusCode.ServiceUnavailable);
                result = new(HttpStatusCode.OK) { Content = JsonContent.Create(new
                {
                    key = new { remoteJid = vendor.WrongReceipt ? "999@g.us" : group, fromMe = true, id = "fixture-" + vendor.Sends.Count }
                }) };
            }
            result.Headers.Add("X-Intelliman-Guard", "owned-v1");
            result.Headers.Add("X-Intelliman-Catalog-Account", vendor.Account);
            return result;
        }
    }
}
