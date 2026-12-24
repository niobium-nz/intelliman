using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Niobium.File;
using Niobium.SNS.Facebook;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class HistoryReconciliationTests
{
    private static readonly DateTimeOffset Start = new(2026, 12, 24, 0, 0, 0, TimeSpan.Zero);
    private static readonly DateTimeOffset End = Start.AddMinutes(10);
    private static readonly SourceIdentity Source = new(SourceKind.WhatsApp, "selected");
    private static readonly HistoryWindow Window = new(Start, Start, End, 3, 20, TimeSpan.FromMinutes(1));

    [TestMethod]
    public async Task KnownLiveIdentityAndRepeatedHistoryAreNotCapturedTwice()
    {
        Fixture fixture = new();
        fixture.Stored.Add(SourceObservation.Identity(Source, "opaque/live"));
        SourceHistoryCoverage coverage = await fixture.Scan(Window,
            new HistoryPage(Source, [fixture.Entry("before", Start.AddSeconds(-1)), fixture.Entry("opaque/live", Start),
                fixture.Entry("new", Start.AddMinutes(1))], true),
            new HistoryPage(Source, [fixture.Entry("new", Start.AddMinutes(1)), fixture.Entry("after", End)], false,
                VerifiedRetainedWindow: true));
        Assert.AreEqual(1, coverage.AlreadyKnown);
        Assert.AreEqual(1, coverage.Captured);
        Assert.HasCount(2, fixture.Stored);
        Assert.AreEqual(0, coverage.GapFlags);
        var watermark = SourceHistoryWatermark.Start(Source, Start);
        Assert.AreEqual(End, watermark.Advance(coverage).CoveredThroughUtc);
        Assert.AreEqual(5, coverage.Inspected);
    }

    [TestMethod]
    public async Task MissingMediaUnknownTimesAndUnverifiedProviderKeepWholeIntervalOpen()
    {
        Fixture fixture = new();
        SourceHistoryCoverage coverage = await fixture.Scan(Window, new HistoryPage(Source,
            [fixture.Entry("missing-image", Start, HistoryRecovery.MissingMedia), fixture.Entry("unknown-time", null),
             fixture.Entry("next", Start.AddSeconds(1))], false, UnverifiedTimes: 1));
        HistoryGap flags = (HistoryGap)coverage.GapFlags;
        Assert.IsTrue(flags.HasFlag(HistoryGap.MissingMedia));
        Assert.IsTrue(flags.HasFlag(HistoryGap.UnverifiedTimestamp));
        Assert.IsTrue(flags.HasFlag(HistoryGap.ProviderCoverageUnknown));
        Assert.AreEqual(1, coverage.Captured);
        Assert.AreEqual(2, coverage.UnresolvedItems);
        Assert.AreEqual(2, coverage.UnverifiedTimes);
        Assert.AreEqual(Start, SourceHistoryWatermark.Start(Source, Start).Advance(coverage).CoveredThroughUtc);
        Assert.AreEqual(Start, coverage.WindowStartUtc);
        Assert.AreEqual(End, coverage.WindowEndUtc);
    }

    [TestMethod]
    public async Task BoundsAndRepeatedCursorNeverReadAnotherPageOrAdvance()
    {
        Fixture fixture = new();
        var bounded = new HistoryWindow(Start, Start, End, 1, 1, TimeSpan.FromMinutes(1));
        SourceHistoryCoverage coverage = await fixture.Scan(bounded,
            new HistoryPage(Source, [fixture.Entry("one", Start), fixture.Entry("two", Start)], true),
            new HistoryPage(Source, [fixture.Entry("three", Start)], false, VerifiedRetainedWindow: true));
        Assert.AreEqual(1, fixture.Reads);
        Assert.AreEqual(1, coverage.Captured);
        Assert.IsTrue(((HistoryGap)coverage.GapFlags).HasFlag(HistoryGap.ItemBudget));
        Assert.AreEqual(Start, SourceHistoryWatermark.Start(Source, Start).Advance(coverage).CoveredThroughUtc);
        Fixture repeated = new();
        var cursor = await repeated.Scan(Window, new HistoryPage(Source, [], true, EphemeralCursor: "same"),
            new HistoryPage(Source, [], false, VerifiedRetainedWindow: true, EphemeralCursor: "same"));
        Assert.IsTrue(((HistoryGap)cursor.GapFlags).HasFlag(HistoryGap.PaginationIncomplete));
        Assert.IsFalse(cursor.VerifiedRetainedWindow);
    }

    [TestMethod]
    public async Task PersistenceAmbiguityAndSourceMismatchCannotClaimCapture()
    {
        Fixture fixture = new();
        var uncertain = await fixture.Scan(Window, new HistoryPage(Source,
            [fixture.Entry("one", Start, HistoryRecovery.PersistenceUnconfirmed), fixture.Entry("later", Start)], false,
            VerifiedRetainedWindow: true));
        Assert.AreEqual(0, uncertain.Captured);
        Assert.IsTrue(((HistoryGap)uncertain.GapFlags).HasFlag(HistoryGap.PersistenceUnconfirmed));
        Assert.AreEqual(Start, SourceHistoryWatermark.Start(Source, Start).Advance(uncertain).CoveredThroughUtc);
        var wrong = await fixture.Scan(Window, new HistoryPage(new SourceIdentity(SourceKind.WhatsApp, "other"),
            [fixture.Entry("not-selected", Start)], false, VerifiedRetainedWindow: true));
        Assert.IsTrue(((HistoryGap)wrong.GapFlags).HasFlag(HistoryGap.SourceMismatch));
        Assert.IsEmpty(fixture.Stored);
    }

    [TestMethod]
    public async Task PageAdapterReusesPinnedIdAndSamePostIdentityWithoutRetentionPromise()
    {
        PageSelection page = new("page", "123", null, Start);
        var reader = new FixturePageReader();
        Fixture fixture = new();
        fixture.Stored.Add(SourceObservation.Identity(page.Source, "live"));
        var adapter = new PageHistoryReader(reader, new ImageWriter(new NoFiles()), (post, _) =>
        {
            fixture.Stored.Add(SourceObservation.Identity(post.Source, post.ProviderPostId));
            Assert.AreEqual("recover", post.ProviderPostId);
            Assert.AreEqual(Start.AddMinutes(1), post.CreatedAt);
            return Task.CompletedTask;
        }, (_, _, _, _) => throw new AssertFailedException("Unexpected skip"), new FixedClock());
        var reconciler = new HistoryReconciler(new FixedClock(), fixture.Known);
        var result = await reconciler.ReconcileAsync(page.Source, Window, adapter.ReadAsync(page, Window), default);
        Assert.AreEqual(1, reader.Reads);
        Assert.AreEqual(1, result.AlreadyKnown);
        Assert.AreEqual(1, result.Captured);
        Assert.IsTrue(((HistoryGap)result.GapFlags).HasFlag(HistoryGap.ProviderCoverageUnknown));
        Assert.AreEqual(Start, SourceHistoryWatermark.Start(page.Source, Start).Advance(result).CoveredThroughUtc);
        Assert.HasCount(2, fixture.Stored);
    }

    [TestMethod]
    public async Task APageWithUnavailableAttachmentIsNotRecoveredAsCaptionOnly()
    {
        PageSelection page = new("page", "123", null, Start);
        var reader = new FixturePageReader(includeUnavailable: true);
        Fixture fixture = new();
        fixture.Stored.Add(SourceObservation.Identity(page.Source, "live"));
        var adapter = new PageHistoryReader(reader, new ImageWriter(new NoFiles()), (post, _) =>
        {
            Assert.AreEqual("recover", post.ProviderPostId);
            fixture.Stored.Add(SourceObservation.Identity(post.Source, post.ProviderPostId));
            return Task.CompletedTask;
        }, (_, _, _, _) => throw new AssertFailedException("Unavailable media must remain unresolved."), new FixedClock());
        var result = await new HistoryReconciler(new FixedClock(), fixture.Known).ReconcileAsync(page.Source, Window,
            adapter.ReadAsync(page, Window), default);
        Assert.AreEqual(1, result.Captured);
        Assert.AreEqual(1, result.UnresolvedItems);
        Assert.IsFalse(fixture.Stored.Contains(SourceObservation.Identity(page.Source, "missing")));
        Assert.IsTrue(((HistoryGap)result.GapFlags).HasFlag(HistoryGap.MissingMedia));
    }

    [TestMethod]
    public async Task StalledProviderAfterCapturedPrefixLeavesTimeBudgetGapInsteadOfVerifiedCoverage()
    {
        Fixture fixture = new();
        var bounded = new HistoryWindow(Start, Start, End, 3, 20, TimeSpan.FromSeconds(1));
        async IAsyncEnumerable<HistoryPage> Stalled(
            [System.Runtime.CompilerServices.EnumeratorCancellation] CancellationToken token = default)
        {
            yield return new HistoryPage(Source, [fixture.Entry("prefix", Start)], true);
            await Task.Delay(Timeout.InfiniteTimeSpan, token);
            throw new AssertFailedException("Provider should be canceled by the bounded scan.");
        }
        var coverage = await new HistoryReconciler(new FixedClock(), fixture.Known).ReconcileAsync(Source, bounded,
            Stalled(), default);
        Assert.AreEqual(1, coverage.Captured);
        Assert.AreEqual(1, coverage.Pages);
        Assert.HasCount(1, fixture.Stored);
        Assert.IsFalse(coverage.VerifiedRetainedWindow);
        Assert.IsTrue(((HistoryGap)coverage.GapFlags).HasFlag(HistoryGap.TimeBudget));
        Assert.IsTrue(((HistoryGap)coverage.GapFlags).HasFlag(HistoryGap.ProviderCoverageUnknown));
        Assert.AreEqual(Start, SourceHistoryWatermark.Start(Source, Start).Advance(coverage).CoveredThroughUtc);
    }

    [TestMethod]
    public async Task OperatorCancellationOfStalledScanDoesNotManufactureTerminalCoverage()
    {
        Fixture fixture = new();
        using CancellationTokenSource stop = new();
        TaskCompletionSource stalled = new(TaskCreationOptions.RunContinuationsAsynchronously);
        async IAsyncEnumerable<HistoryPage> Stalled(
            [System.Runtime.CompilerServices.EnumeratorCancellation] CancellationToken token = default)
        {
            yield return new HistoryPage(Source, [fixture.Entry("prefix", Start)], true);
            stalled.TrySetResult();
            await Task.Delay(Timeout.InfiniteTimeSpan, token);
            throw new AssertFailedException("Canceled reader must exit.");
        }
        Task<SourceHistoryCoverage> receipt = new HistoryReconciler(new FixedClock(), fixture.Known)
            .ReconcileAsync(Source, Window, Stalled(), stop.Token);
        await stalled.Task.WaitAsync(TimeSpan.FromSeconds(5));
        stop.Cancel();
        await Assert.ThrowsAsync<OperationCanceledException>(async () => { _ = await receipt; });
        Assert.HasCount(1, fixture.Stored);
    }

    [TestMethod]
    public void CannotAdvanceAcrossAnUnscannedIntervalOrBeforeConfiguredStart()
    {
        var watermark = SourceHistoryWatermark.Start(Source, Start);
        Assert.Throws<ArgumentException>(() => new HistoryWindow(Start, Start.AddSeconds(-1), End, 1, 1, TimeSpan.FromMinutes(1)));
        Assert.Throws<InvalidDataException>(() => watermark.Advance(new SourceHistoryCoverage
        {
            Source = watermark.Source, SchemaVersion = SourceHistoryCoverage.CurrentSchema,
            WindowStartUtc = Start.AddSeconds(1), WindowEndUtc = End, VerifiedRetainedWindow = true
        }));
    }

    private sealed class FixedClock : TimeProvider
    {
        public override DateTimeOffset GetUtcNow() => End;
    }

    private sealed class Fixture
    {
        internal HashSet<(string Source, string Post)> Stored { get; } = [];
        internal int Reads;
        internal Task<bool> Known(SourceIdentity source, string id, CancellationToken token)
            => Task.FromResult(Stored.Contains(SourceObservation.Identity(source, id)));
        internal HistoryEntry Entry(string id, DateTimeOffset? time, HistoryRecovery outcome = HistoryRecovery.Captured)
            => new(id, time, _ =>
            {
                if (outcome is HistoryRecovery.Captured or HistoryRecovery.SkippedUnsupported)
                    Stored.Add(SourceObservation.Identity(Source, id));
                return Task.FromResult(outcome);
            });
        internal Task<SourceHistoryCoverage> Scan(HistoryWindow window, params HistoryPage[] pages)
            => new HistoryReconciler(new FixedClock(), Known).ReconcileAsync(Source, window, Enumerate(pages), default);
        private async IAsyncEnumerable<HistoryPage> Enumerate(IEnumerable<HistoryPage> pages)
        {
            foreach (var page in pages)
            {
                Reads++;
                await Task.Yield();
                yield return page;
            }
        }
    }

    private sealed class FixturePageReader(bool includeUnavailable = false) : IFacebookPageReader
    {
        internal int Reads;
        public IAsyncEnumerable<FacebookPostBatch> ReadAsync(string page, CancellationToken cancellationToken = default)
            => throw new AssertFailedException("No Page lookup.");
        public async IAsyncEnumerable<FacebookPostBatch> ReadByIdAsync(string pageId,
            [System.Runtime.CompilerServices.EnumeratorCancellation] CancellationToken cancellationToken = default)
        {
            Assert.AreEqual("123", pageId);
            Reads++;
            await Task.Yield();
            List<FacebookPublication> posts = [
                new FacebookPublication("before", Start.AddSeconds(-1), "https://www.facebook.com/123/posts/1","old", [], false),
                new FacebookPublication("live", Start, "https://www.facebook.com/123/posts/2","known", [], false),
                new FacebookPublication("recover", Start.AddMinutes(1), "https://www.facebook.com/123/posts/3","fixture", [], false)
            ];
            if (includeUnavailable)
                posts.Add(new FacebookPublication("missing", Start.AddMinutes(2),
                    "https://www.facebook.com/123/posts/4", "caption without original attachment", [], true));
            yield return new FacebookPostBatch(pageId, posts, false);
        }
        public Task<FacebookImage> DownloadAsync(FacebookPhoto photo, CancellationToken cancellationToken = default)
            => throw new AssertFailedException("No media download for text fixtures.");
    }

    private sealed class NoFiles : IFileService
    {
        public IAsyncEnumerable<string> GetPartitionsAsync(string? prefix = null, CancellationToken cancellationToken = default)
            => throw new AssertFailedException("No Blob calls.");
        public IAsyncEnumerable<string> ListAsync(string partition, string? prefix = null, bool createIfNotExist = true,
            CancellationToken cancellationToken = default) => throw new AssertFailedException("No Blob calls.");
        public Task<Stream?> GetAsync(string partition, string filename, bool createIfNotExist = true,
            CancellationToken cancellationToken = default) => throw new AssertFailedException("No Blob calls.");
        public Task PutAsync(string partition, string filename, Stream stream, bool replaceIfExist = false,
            IDictionary<string, string>? tags = null, bool createIfNotExist = true, CancellationToken cancellationToken = default)
            => throw new AssertFailedException("No Blob calls.");
        public Task TagAsync(string partition, string filename, IDictionary<string, string> tags,
            CancellationToken cancellationToken = default) => throw new AssertFailedException("No Blob calls.");
        public Task DeleteAsync(string partition, IEnumerable<string> filename, bool ignoreIfNotExist = true,
            bool createIfNotExist = true, CancellationToken cancellationToken = default) => throw new AssertFailedException("No Blob calls.");
    }
}
