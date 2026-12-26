#if INTELLIMAN_WAHA_HISTORY
using System.Text.Json;
using System.Net;
using System.Net.Http.Json;
using Microsoft.Extensions.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Server.Direct;
using Microsoft.AspNetCore.Builder;
using Microsoft.Extensions.DependencyInjection;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class ScopedWahaHistoryTests
{
    private static readonly DateTimeOffset Start=new(2026,12,25,0,0,0,TimeSpan.Zero);
    private static readonly string Fingerprint=new('a',64),Receipt=new('b',64);
    private sealed class Clock:TimeProvider{public override DateTimeOffset GetUtcNow()=>Start.AddMinutes(1);}
    private sealed class Store(TargetDeliveryState state):ITargetDeliveryStore
    {
        internal TargetDeliveryState State=state;
        public Task<FrozenDispatchPlan?> ReadPlanAsync(string id,CancellationToken token)=>throw new NotSupportedException();
        public Task<bool> TryCreatePlanAsync(FrozenDispatchPlan plan,CancellationToken token)=>throw new NotSupportedException();
        public Task<TargetDeliveryState?> ReadAsync(string id,string key,CancellationToken token)
            =>Task.FromResult<TargetDeliveryState?>(JsonSerializer.Deserialize<TargetDeliveryState>(JsonSerializer.Serialize(State)));
        public Task<bool> TryCreateAsync(TargetDeliveryState initial,CancellationToken token)=>throw new NotSupportedException();
        public Task<bool> TryReplaceAsync(TargetDeliveryState expected,TargetDeliveryState replacement,CancellationToken token)=>throw new NotSupportedException();
    }
    private sealed class Reader(Store store):IWahaRetainedTargetHistory
    {
        internal bool Change,Found=true;
        internal int Calls;
        public Task<WahaOutboundHistoryEvidence> ReadKnownOutboundAsync(string group,string account,string expected,
            DateTimeOffset from,DateTimeOffset through,int limit,CancellationToken token=default)
        {
            Calls++;
            Assert.AreEqual("100@g.us",group);Assert.AreEqual(Fingerprint,account);Assert.IsTrue(expected==Receipt);
            Assert.AreEqual(Start,from);Assert.AreEqual(Start.AddMinutes(1),through);Assert.AreEqual(50,limit);
            if(Change)store.State=store.State with{Version=store.State.Version+1,StoreETag="changed"};
            return Task.FromResult(new WahaOutboundHistoryEvidence(1,Found));
        }
    }
    [TestMethod]
    public async Task ExactFrozenTargetAndPersistedClaimOnlyPermitKnownIdentityRead()
    {
        var command=DispatchPostCommand.Create("route","rev",new RelayPost(new(SourceKind.WhatsApp,"source"),
            "fiction-id",Start,Start,"fiction",[]),[new("group","sender")]);
        var binding=CatalogDispatchBindings.BindingDigest("sender","group","100@g.us",Fingerprint);
        var target=TargetDeliveryLedger.Freeze(command,command.Destinations[0],"sender",binding);
        var claimed=TargetDeliveryLedger.Admit(TargetDeliveryLedger.Initial(target),Start,"claim").State;
        var uncertain=TargetDeliveryLedger.MarkUncertain(claimed,claimed.Version,"claim",Start,Receipt);
        var reserved=TargetDeliveryLedger.Reconcile(uncertain,uncertain.Version,Start.AddMinutes(1),
            new(HistoryStrength.Inconclusive,0,null)) with {StoreETag="tag"};
        var store=new Store(reserved);var reader=new Reader(store);var clock=new Clock();
        var groups=new Dictionary<string,string>{{"group","100@g.us"}};
        var candidate=new ScopedWahaTargetHistory(reader,store,"sender",Fingerprint,groups,clock);
        var req=TargetDeliveryLedger.HistoryRequest(reserved,clock.GetUtcNow());
        var absent=await candidate.ReadAsync(req with{ExpectedProviderIdentity=null},default);
        Assert.AreEqual(HistoryStrength.Absent,absent.Strength);
        absent=await new ScopedWahaTargetHistory(reader,store,"sender",Fingerprint,new Dictionary<string,string>{{"group","200@g.us"}},clock).ReadAsync(req,default);
        Assert.AreEqual(HistoryStrength.Absent,absent.Strength);Assert.AreEqual(0,reader.Calls);
        var exact=await candidate.ReadAsync(req,default);
        Assert.AreEqual(HistoryStrength.ExactVerifiedIdentity,exact.Strength);Assert.AreEqual(Receipt,exact.ProviderIdentitySha256);
        reader.Found=false;
        Assert.AreEqual(HistoryStrength.Inconclusive,(await candidate.ReadAsync(req,default)).Strength);
        reader.Found=true;reader.Change=true;
        Assert.AreEqual(HistoryStrength.Inconclusive,(await candidate.ReadAsync(req,default)).Strength);
    }
    [TestMethod]
    public void ReaderHistoryRequiresSelectedSourceWatchStartAndFingerprint()
    {
        var builder=WebApplication.CreateSlimBuilder();
        var watcher=builder.Configuration.GetSection("Intelliman:Watchers:WhatsApp");
        watcher["Runtime:AccountFingerprint"]=Fingerprint;
        watcher["Sources:source:HistoryRecovery:Enabled"]="true";
        watcher["Sources:source:WatchStartUtc"]="2026-12-25T00:00:00Z";
        var selected=new ReaderSources("reader",new Dictionary<string,SourceIdentity>{{"100@g.us",new(SourceKind.WhatsApp,"source")},{"200@g.us",new(SourceKind.WhatsApp,"other")}});
        WhatsAppHistoryRegistration.Register(builder,watcher,selected,"fixture-key");
        using var services=builder.Services.BuildServiceProvider();
        var scope=services.GetRequiredService<WhatsAppHistorySelections>().Require(new(SourceKind.WhatsApp,"source"));
        Assert.AreEqual(Start,scope.WatchStartUtc);Assert.AreEqual("100@g.us",scope.GroupAddress);
        Assert.ThrowsExactly<InvalidOperationException>(()=>services.GetRequiredService<WhatsAppHistorySelections>().Require(new(SourceKind.WhatsApp,"other")));
        Assert.IsNotNull(services.GetRequiredService<IWahaRetainedReaderHistory>());
        Assert.IsNull(services.GetService<IWahaRetainedTargetHistory>());
    }

    private sealed class GuardWire:DelegatingHandler
    {
        internal int Calls;
        internal string? Proof="history-proof-v1",Account=Fingerprint;
        internal HttpStatusCode Status=HttpStatusCode.OK;
        internal object Shape=new {inspectedEntries=1,exactIdentityFound=true};
        internal Action? OnRead;
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage req,CancellationToken token)
        {
            Calls++;Assert.AreEqual(HttpMethod.Get,req.Method);Assert.IsNull(req.Content);
            Assert.AreEqual("127.0.0.1",req.RequestUri!.Host);Assert.AreEqual(3000,req.RequestUri.Port);
            Assert.AreEqual("/api/intelliman/retained-target-history",req.RequestUri.AbsolutePath);
            Assert.AreEqual(new string('c',64),req.Headers.GetValues("X-Api-Key").Single());
            var q=Microsoft.AspNetCore.WebUtilities.QueryHelpers.ParseQuery(req.RequestUri.Query);
            Assert.HasCount(6,q);Assert.AreEqual("100@g.us",q["group"].ToString());Assert.AreEqual(Fingerprint,q["fingerprint"].ToString());
            Assert.AreEqual(Receipt,q["expected"].ToString());Assert.AreEqual(Start.ToUnixTimeSeconds().ToString(),q["from"].ToString());
            Assert.AreEqual(Start.AddMinutes(1).ToUnixTimeSeconds().ToString(),q["through"].ToString());Assert.AreEqual("50",q["limit"].ToString());
            OnRead?.Invoke();
            var result=new HttpResponseMessage(Status){Content=JsonContent.Create(Shape)};
            if(Proof!=null)result.Headers.Add("X-Intelliman-Guard",Proof);
            if(Account!=null)result.Headers.Add("X-Intelliman-Catalog-Account",Account);
            return Task.FromResult(result);
        }
    }
    [TestMethod]
    public async Task GuardedRoleLocalClientUsesOneReadOnlyProofAndRequiresCurrentDurableClaim()
    {
        var command=DispatchPostCommand.Create("route","rev",new RelayPost(new(SourceKind.WhatsApp,"source"),
            "fiction-id",Start,Start,"fiction",[]),[new("group","sender")]);
        var binding=CatalogDispatchBindings.BindingDigest("sender","group","100@g.us",Fingerprint);
        var target=TargetDeliveryLedger.Freeze(command,command.Destinations[0],"sender",binding);
        var claimed=TargetDeliveryLedger.Admit(TargetDeliveryLedger.Initial(target),Start,"claim").State;
        var uncertain=TargetDeliveryLedger.MarkUncertain(claimed,claimed.Version,"claim",Start,Receipt);
        var reserved=TargetDeliveryLedger.Reconcile(uncertain,uncertain.Version,Start.AddMinutes(1),
            new(HistoryStrength.Inconclusive,0,null)) with {StoreETag="tag"};
        var store=new Store(reserved);var clock=new Clock();
        var wire=new GuardWire();
        var services=new ServiceCollection();
        services.AddSingleton<TimeProvider>(clock);services.AddSingleton<ITargetDeliveryStore>(store);
        GuardedWahaTargetHistoryClient.Register(services,new string('c',64),"sender",Fingerprint,new Dictionary<string,string>{{"group","100@g.us"}});
        services.AddHttpClient(nameof(GuardedWahaTargetHistoryClient)).AddHttpMessageHandler(()=>wire);
        await using var host=services.BuildServiceProvider();await using var scope=host.CreateAsyncScope();
        var candidate=scope.ServiceProvider.GetRequiredService<ITargetHistory>();
        var req=TargetDeliveryLedger.HistoryRequest(reserved,clock.GetUtcNow());
        Assert.AreEqual(HistoryStrength.Absent,(await candidate.ReadAsync(req with{ExpectedProviderIdentity=null},default)).Strength);
        Assert.AreEqual(0,wire.Calls);
        Assert.AreEqual(HistoryStrength.ExactVerifiedIdentity,(await candidate.ReadAsync(req,default)).Strength);
        Assert.AreEqual(1,wire.Calls);
        wire.Proof="owned-v1";
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>candidate.ReadAsync(req,default));
        wire.Proof="history-proof-v1";wire.Account=new string('d',64);
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>candidate.ReadAsync(req,default));
        wire.Account=Fingerprint;wire.Status=HttpStatusCode.ServiceUnavailable;
        await Assert.ThrowsExactlyAsync<InvalidOperationException>(()=>candidate.ReadAsync(req,default));
        wire.Status=HttpStatusCode.OK;wire.Shape=new{inspectedEntries=51,exactIdentityFound=true};
        await Assert.ThrowsExactlyAsync<InvalidDataException>(()=>candidate.ReadAsync(req,default));
        wire.Shape=new{inspectedEntries=1,exactIdentityFound=true};
        wire.OnRead=()=>store.State=store.State with{Version=store.State.Version+1,StoreETag="changed"};
        Assert.AreEqual(HistoryStrength.Inconclusive,(await candidate.ReadAsync(req,default)).Strength);
        Assert.AreEqual(6,wire.Calls);
    }

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public void DurableDispatcherHistoryRequiresExplicitOptInAndExistingRouteBinding(string stage)
    {
        // Same cross-language raw receipt vector as the actual Node guard fixture.
        Assert.AreEqual("f3724abf4cca21063db0227d4fddb26ff63944774d5893d7e39802fe49dbc08e",
            Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(
                new[]{"NOWEB-v1","12345@g.us","fictional_receipt"}))));
        var builder=WebApplication.CreateSlimBuilder();
        var root=builder.Configuration.GetSection("Intelliman");
        root["Environment"]=stage;root["Relay:PublicationRecovery:Enabled"]="true";root["Dispatch:Enabled"]="true";
        root["WhatsApp:AccountAlias"]="sender";root["Destinations:group:GroupId"]="100@g.us";
        var services=builder.Services;
        services.AddDurableDispatchRuntime(root,Fingerprint);
        Assert.AreEqual(typeof(UnavailableWahaTargetHistory),services.Single(s=>s.ServiceType==typeof(ITargetHistory)).ImplementationType);
        Assert.IsFalse(services.Any(s=>s.ServiceType==typeof(IWahaRetainedTargetHistory)));
        root["Relay:HistoryRecovery:TargetEnabled"]="true";
        var invalid=new ServiceCollection();
        Assert.ThrowsExactly<InvalidOperationException>(()=>invalid.AddDurableDispatchRuntime(root,Fingerprint));
        var opted=new ServiceCollection();opted.AddDurableDispatchRuntime(root,Fingerprint,new string('c',64));
        Assert.IsTrue(opted.Any(s=>s.ServiceType==typeof(IWahaRetainedTargetHistory)));
        Assert.IsFalse(opted.Any(s=>s.ImplementationType==typeof(UnavailableWahaTargetHistory)));
    }
}
#endif
