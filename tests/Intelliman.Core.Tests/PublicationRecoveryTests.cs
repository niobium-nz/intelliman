using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class PublicationRecoveryTests
{
    [TestMethod]
    public async Task EmptyContinuationSurvivesRestartAndOneFailedRowCannotStarveLaterRows()
    {
        Fixture fixture = new();
        var a = await fixture.Outbox().CaptureAsync(fixture.Command("a"), default);
        var b = await fixture.Outbox().CaptureAsync(fixture.Command("b"), default);
        fixture.FailingJob = a.JobId;
        fixture.Pages["initial"] = new([], "next");
        fixture.Pages["next"] = new([new(a.Source, a.Post), new(b.Source, b.Post)], null);
        var first = await fixture.Recovery().SweepAsync(1, 2, default);
        Assert.AreEqual(new PublicationRecoveryReceipt(1, 0, 0, 0, false, false), first);
        Assert.AreEqual("next", fixture.Cursor!.Continuation);
        // New process/sweep object, same external conditional stores.
        var second = await fixture.Recovery().SweepAsync(1, 2, default);
        Assert.AreEqual(new PublicationRecoveryReceipt(1, 2, 1, 1, false, true), second);
        Assert.IsNull(fixture.Cursor!.Continuation);
        Assert.AreEqual(PublicationIntent.Publishing, fixture.Rows[(a.Source, a.Post)].Intent.State);
        Assert.AreEqual(PublicationIntent.Acknowledged, fixture.Rows[(b.Source, b.Post)].Intent.State);
        fixture.Clock.Now += TimeSpan.FromMinutes(2);
        fixture.FailingJob = null;
        var third = await fixture.Recovery().SweepAsync(2, 2, default);
        Assert.AreEqual(new PublicationRecoveryReceipt(2, 2, 1, 0, false, true), third);
        Assert.AreEqual(PublicationIntent.Acknowledged, fixture.Rows[(a.Source, a.Post)].Intent.State);
        Assert.AreEqual(2, fixture.Published.Count(x => x == a.JobId));
        Assert.AreEqual(1, fixture.Published.Count(x => x == b.JobId));
    }

    [TestMethod]
    public async Task CursorConflictStopsSweepAndClaimStillPreventsDuplicate()
    {
        Fixture fixture = new() { LoseCursor = true };
        var a = await fixture.Outbox().CaptureAsync(fixture.Command("a"), default);
        fixture.Pages["initial"] = new([new(a.Source,a.Post)], "next");
        Assert.IsTrue((await fixture.Recovery().SweepAsync(2, 2, default)).CursorConflict);
        Assert.IsNull(fixture.Cursor);
        fixture.LoseCursor = false;
        fixture.Pages["initial"] = new([new(a.Source,a.Post)], null);
        Assert.IsTrue((await fixture.Recovery().SweepAsync(2, 2, default)).ReachedEnd);
        Assert.HasCount(1, fixture.Published);
    }

    private sealed class Fixture : IPublicationIntentStore, IPublicationPayloadStore, IPublicationScanStore
    {
        internal Dictionary<(string,string),StoredPublicationIntent> Rows { get; } = [];
        private readonly Dictionary<string,byte[]> payloads = [];
        internal Dictionary<string,PublicationScanPage> Pages { get; } = [];
        internal List<string> Published { get; } = [];
        internal PublicationScanCursor? Cursor { get; private set; }
        internal bool LoseCursor { get; set; }
        internal string? FailingJob { get; set; }
        private int sequence;
        internal TestClock Clock { get; } = new();
        internal DispatchPostCommand Command(string id) => DispatchPostCommand.Create("route", "revision",
            new RelayPost(new SourceIdentity(SourceKind.WhatsApp, "source"), id, Clock.Now, Clock.Now, "fictional", []),
            [new DestinationReference("group")]);
        internal PublicationOutbox Outbox() => new(this,this,(_,_)=>Task.CompletedTask,(command,_)=>{
            Published.Add(command.JobId);
            if (command.JobId == FailingJob) throw new IOException("synthetic unknown broker response");
            return Task.CompletedTask;
        },Clock);
        internal PublicationRecovery Recovery() => new(this,Outbox(),command=>command.ConfigurationVersion=="revision");
        public Task<StoredPublicationIntent?> ReadAsync(string source,string post,CancellationToken token)
            => Task.FromResult(Rows.GetValueOrDefault((source,post)));
        public Task<bool> TryCreateAsync(PublicationIntent value,CancellationToken token)
            => Task.FromResult(Rows.TryAdd((value.Source,value.Post),new(value,(++sequence).ToString())));
        public Task<bool> TryReplaceAsync(string expectedETag,PublicationIntent value,CancellationToken token)
        {
            if (Rows.GetValueOrDefault((value.Source,value.Post))?.ETag != expectedETag)
                return Task.FromResult(false);
            Rows[(value.Source,value.Post)]=new(value,(++sequence).ToString());
            return Task.FromResult(true);
        }
        public Task PutAsync(string sha256,ReadOnlyMemory<byte> bytes,CancellationToken token)
        {
            payloads[sha256]=bytes.ToArray(); return Task.CompletedTask;
        }
        public Task<byte[]> ReadAsync(string sha256,int maximumBytes,CancellationToken token)
            => Task.FromResult(payloads[sha256].ToArray());
        public Task<PublicationScanCursor?> ReadCursorAsync(CancellationToken token)=>Task.FromResult(Cursor);
        public Task<PublicationScanPage> ReadPageAsync(string? continuation,int limit,CancellationToken token)
            => Task.FromResult(Pages[continuation??"initial"]);
        public Task<bool> TryAdvanceAsync(PublicationScanCursor? expected,string? continuation,CancellationToken token)
        {
            if (LoseCursor || expected != Cursor) return Task.FromResult(false);
            Cursor=new(){Version=(Cursor?.Version??0)+1,ETag=(++sequence).ToString(),Continuation=continuation};
            return Task.FromResult(true);
        }
    }
    private sealed class TestClock : TimeProvider
    {
        internal DateTimeOffset Now { get; set; } = new(2026,12,24,0,0,0,TimeSpan.Zero);
        public override DateTimeOffset GetUtcNow()=>Now;
    }
}
