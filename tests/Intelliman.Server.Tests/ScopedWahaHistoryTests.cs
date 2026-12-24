#if INTELLIMAN_WAHA_HISTORY
using System.Text.Json;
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
}
#endif
