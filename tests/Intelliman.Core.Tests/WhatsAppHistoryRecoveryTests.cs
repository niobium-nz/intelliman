#if INTELLIMAN_WAHA_HISTORY
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class WhatsAppHistoryRecoveryTests
{
    private static readonly DateTimeOffset Now=new(2026,12,25,0,0,0,TimeSpan.Zero);
    private static readonly SourceIdentity Source=new(SourceKind.WhatsApp,"source");
    private static readonly WhatsAppHistorySelection Config=new(Source,"reader","100@g.us",new string('a',64),Now.AddHours(-1));
    private sealed class Clock:TimeProvider{public override DateTimeOffset GetUtcNow()=>Now;}
    private sealed class Reader:IWahaRetainedReaderHistory
    {
        internal List<(int Offset,int Limit)> Calls=[];
        public Task<WahaRetainedPage> ReadInboundAsync(string group,string fingerprint,DateTimeOffset from,DateTimeOffset through,
            int offset,int limit,CancellationToken token=default)
        {
            Assert.AreEqual(Config.GroupAddress,group);Assert.AreEqual(Config.AccountFingerprint,fingerprint);
            Calls.Add((offset,limit));
            var rows=offset switch
            {
                0=>new WahaRetainedEntry[]{
                    new("live-id",from,"already known",WahaRetainedKind.Text),
                    new("new-id",from.AddSeconds(1),"fiction",WahaRetainedKind.Text),
                    new("media-id",from.AddSeconds(2),null,WahaRetainedKind.MediaUnavailable),
                    new("unverified-id",from.AddSeconds(3),null,WahaRetainedKind.Unverified),
                    new("end-id",through,"outside",WahaRetainedKind.Text)},
                25=>[],
                50=>new[]{new WahaRetainedEntry("later-visible",from.AddSeconds(4),"fiction",WahaRetainedKind.Text),
                    new WahaRetainedEntry("new-id",from.AddSeconds(1),"fiction",WahaRetainedKind.Text)},
                _=>throw new InvalidOperationException("Exceeded fixture page budget.")
            };
            return Task.FromResult(new WahaRetainedPage(offset,limit,rows));
        }
    }
    [TestMethod]
    public async Task ShortAndEmptyRetainedPagesDoNotEndOrAdvanceCoverageAndMediaRemainsUnresolved()
    {
        var reader=new Reader();List<RelayPost> durable=[];
        var window=new HistoryWindow(Config.WatchStartUtc,Config.WatchStartUtc,Now.AddMinutes(-1),3,100,TimeSpan.FromMinutes(1));
        var history=new WhatsAppHistoryReader(reader,(post,_)=>{durable.Add(post);return Task.CompletedTask;},new Clock());
        var liveKey=SourceObservation.Identity(Source,"live-id");
        var reconciler=new HistoryReconciler(new Clock(),(source,id,_)=>Task.FromResult(SourceObservation.Identity(source,id)==liveKey));
        var receipt=await reconciler.ReconcileAsync(Source,window,history.ReadAsync(Config,window),default);
        CollectionAssert.AreEqual(new[]{(0,25),(25,25),(50,25)},reader.Calls);
        CollectionAssert.AreEqual(new[]{"new-id","later-visible"},durable.Select(d=>d.ProviderPostId).ToArray());
        Assert.IsTrue(durable.All(d=>d.Media.Count==0));
        Assert.AreEqual(1,receipt.AlreadyKnown);
        Assert.AreEqual(2,receipt.Captured);Assert.AreEqual(2,receipt.UnresolvedItems);
        var flags=(HistoryGap)receipt.GapFlags;
        Assert.IsTrue(flags.HasFlag(HistoryGap.ProviderCoverageUnknown));Assert.IsTrue(flags.HasFlag(HistoryGap.PageBudget));
        Assert.IsTrue(flags.HasFlag(HistoryGap.MissingMedia));Assert.IsTrue(flags.HasFlag(HistoryGap.ConflictingEvidence));
        Assert.IsFalse(receipt.VerifiedRetainedWindow);
        var watermark=SourceHistoryWatermark.Start(Source,Config.WatchStartUtc);
        Assert.AreEqual(watermark,watermark.Advance(receipt));
    }
    [TestMethod]
    public async Task WrongWatchStartOrOversizedWindowRejectsWithNoProviderCalls()
    {
        var reader=new Reader();
        var h=new WhatsAppHistoryReader(reader,(_,_)=>throw new InvalidOperationException(),new Clock());
        var wrong=new HistoryWindow(Config.WatchStartUtc.AddSeconds(1),Config.WatchStartUtc.AddSeconds(1),Now,3,100,TimeSpan.FromMinutes(1));
        await Assert.ThrowsExactlyAsync<ArgumentException>(async()=>{await foreach(var _ in h.ReadAsync(Config,wrong)){}});
        var large=new HistoryWindow(Config.WatchStartUtc,Config.WatchStartUtc,Now,9,100,TimeSpan.FromMinutes(1));
        await Assert.ThrowsExactlyAsync<ArgumentException>(async()=>{await foreach(var _ in h.ReadAsync(Config,large)){}});
        Assert.AreEqual(0,reader.Calls.Count);
    }
}
#endif
