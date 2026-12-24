using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Preprocessing;
using Intelliman.Core.Direct;
using Intelliman.Core.Preprocessing;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class PreprocessRuntimeCustodyTests
{
    private static DateTimeOffset Now => new(2026, 12, 24, 0, 0, 0, TimeSpan.Zero);

    [TestMethod]
    public async Task FailedBrokerSignalLeavesInputForIndependentCloudProcessing()
    {
        var f = new Fixture();
        Assert.IsNull(f.Routes.Select(f.Direct));
        f.FailSignal = true;
        Assert.IsFalse(await f.Outbox.SignalAsync(f.Input, default));
        Assert.AreEqual(1, f.Signals);
        Assert.IsNotNull(f.Row);
        Assert.AreEqual(PublicationIntent.Ready, f.Row.Intent.State);
        var processor = f.Processor();
        bool done = await processor.ProcessAsync(f.Key, null, async (frozen, token) =>
        {
            await f.Rewrite.PrepareAsync(frozen, f.Profile, token);
        }, default);
        Assert.IsTrue(done);
        Assert.AreEqual(PublicationIntent.Acknowledged, f.Row!.Intent.State);
        Assert.AreEqual(1, f.Rewriter.Calls);
        Assert.IsTrue(await processor.ProcessAsync(f.Key, f.Input, (_, _) =>
            throw new AssertFailedException("Already completed input must not be rewritten."), default));
        Assert.AreEqual(1, f.Rewriter.Calls);
    }

    [TestMethod]
    public async Task DispatcherRejectsOriginalAndChangedOutputButAcceptsExactSavedRewrite()
    {
        var f = new Fixture();
        Assert.IsTrue(await f.Outbox.SignalAsync(f.Input, default));
        var custody = new PreprocessDispatchCustody(f.Routes, f, f, f);
        await Assert.ThrowsAsync<InvalidDataException>(() => custody.VerifyAsync(f.Input.Original, default));
        var saved = await f.Rewrite.PrepareAsync(f.Input, f.Profile, default);
        await Assert.ThrowsAsync<InvalidDataException>(() => custody.VerifyAsync(f.Input.Original, default));
        await custody.VerifyAsync(saved.Dispatch, default);
        await custody.VerifyAsync(f.Direct, default);
        f.Saved = saved with { ProfileVersion = "other" };
        await Assert.ThrowsAsync<InvalidDataException>(() => custody.VerifyAsync(saved.Dispatch, default));
    }

    [TestMethod]
    public async Task CompareAndSwapAndExactQueueBodyAreRequiredBeforeRewrite()
    {
        var f = new Fixture();
        _ = await f.Outbox.CaptureAsync(f.Input, default);
        var altered = new PreprocessPostCommand(1, f.Input.Original, "caption", "v2");
        await Assert.ThrowsAsync<InvalidDataException>(() => f.Processor().ProcessAsync(f.Key, altered,
            (_, _) => throw new AssertFailedException("Wrong command reached provider."), default));
        f.RefuseReplace = true;
        Assert.IsFalse(await f.Processor().ProcessAsync(f.Key, f.Input,
            (_, _) => throw new AssertFailedException("Lost claim reached provider."), default));
        Assert.AreEqual(0, f.Rewriter.Calls);
    }

    [TestMethod]
    public async Task TransformedResultSurvivesLostHandoffAndIsNotRegenerated()
    {
        var f = new Fixture();
        _ = await f.Outbox.CaptureAsync(f.Input, default);
        await Assert.ThrowsAsync<IOException>(() => f.Processor().ProcessAsync(f.Key, f.Input, async (input, token) =>
        {
            await f.Rewrite.PrepareAsync(input, f.Profile, token);
            throw new IOException("Synthetic publication response lost.");
        }, default));
        Assert.AreEqual(1, f.Rewriter.Calls);
        Assert.AreEqual(PublicationIntent.Publishing, f.Row!.Intent.State);
        f.Clock.Now += TimeSpan.FromMinutes(2);
        Assert.IsTrue(await f.Processor().ProcessAsync(f.Key, f.Input, async (input, token) =>
        {
            await f.Rewrite.PrepareAsync(input, f.Profile, token);
        }, default));
        Assert.AreEqual(1, f.Rewriter.Calls);
    }

    [TestMethod]
    public async Task CorruptCapturedBytesRequireActionWithoutInvokingRewrite()
    {
        var f=new Fixture();
        _=await f.Outbox.CaptureAsync(f.Input,default);
        f.Blobs.Values.Single()[0]^=1;
        Assert.IsFalse(await f.Processor().ProcessAsync(f.Key,null,(_,_)=>throw new AssertFailedException("No provider"),default));
        Assert.AreEqual(PublicationIntent.ActionRequired,f.Row!.Intent.State);
        Assert.AreEqual(PublicationIntent.InvalidPayload,f.Row.Intent.Problem);
    }

    [TestMethod]
    public async Task InvalidOutputIsActionRequiredNotPassThrough()
    {
        var f = new Fixture();
        f.Rewriter.Text = "Missing required factual 15.";
        _ = await f.Outbox.CaptureAsync(f.Input, default);
        Assert.IsFalse(await f.Processor().ProcessAsync(f.Key, f.Input, async (input, token) =>
        {
            await f.Rewrite.PrepareAsync(input, f.Profile, token);
        }, default));
        Assert.AreEqual(PublicationIntent.ActionRequired, f.Row!.Intent.State);
        Assert.IsNull(f.Saved);
    }

    private sealed class Fixture : IPreprocessInputStore, IPublicationPayloadStore, IRewriteResults
    {
        public TestClock Clock { get; } = new() { Now = PreprocessRuntimeCustodyTests.Now };
        public Dictionary<string, byte[]> Blobs { get; } = [];
        public StoredPublicationIntent? Row { get; set; }
        public SavedRewrite? Saved { get; set; }
        public bool FailSignal { get; set; }
        public bool RefuseReplace { get; set; }
        public int Signals { get; set; }
        public Adapter Rewriter { get; } = new();
        public RewriteProfile Profile { get; } = new("caption","v1","Fixture instructions",100,["15 NZD"]);
        public EdgeRoutes Projection { get; }
        public PreprocessRoutes Routes { get; }
        public PreprocessPostCommand Input { get; }
        public DispatchPostCommand Direct { get; }
        public PublicationKey Key { get; }
        public VersionedRewrite Rewrite => new(Rewriter, this);
        public PreprocessSourceOutbox Outbox => new(this, this, (_,_) => Task.CompletedTask, (cmd, _) =>
        {
            Assert.AreEqual(Input.JobId, cmd.JobId);
            Signals++;
            return FailSignal ? Task.FromException(new IOException()) : Task.CompletedTask;
        }, Clock, Routes);

        public Fixture()
        {
            SourceIdentity ai = new(SourceKind.WhatsApp, "ai-source");
            SourceIdentity direct = new(SourceKind.FacebookPage, "direct-source");
            DirectRoute aiRoute = new(ai,"ai-route",["group"]);
            DirectRoute directRoute = new(direct,"direct-route",["group"]);
            Projection = new("rev1", [aiRoute,directRoute]);
            Routes = new(Projection, [new(aiRoute,"caption","v1")]);
            Input = Routes.Select(Projection.Route(new RelayPost(ai,"post",Now,Now,"Original fact 15 NZD", [])))!;
            Direct = Projection.Route(new RelayPost(direct,"post",Now,Now,"Direct text", []));
            var key = SourceObservation.Identity(Input.Original.Post.Source, Input.Original.Post.ProviderPostId);
            Key = new(key.Source,key.Post);
        }

        public PreprocessInputProcessor Processor() => new(this,this,Routes,Clock);
        public Task<StoredPublicationIntent?> ReadAsync(string source, string post, CancellationToken token)
            => Task.FromResult(Row?.Intent.Source == source && Row?.Intent.Post == post ? Row : null);
        public Task<bool> TryCreateAsync(PublicationIntent intent, CancellationToken token)
        {
            if (Row is not null) return Task.FromResult(false);
            Row = new(intent, "etag1");
            return Task.FromResult(true);
        }
        public Task<bool> TryReplaceAsync(string expectedETag, PublicationIntent replacement, CancellationToken token)
        {
            if (RefuseReplace || Row?.ETag != expectedETag) return Task.FromResult(false);
            Row = new(replacement,$"etag{replacement.Version}");
            return Task.FromResult(true);
        }
        public Task PutAsync(string sha256, ReadOnlyMemory<byte> bytes, CancellationToken token)
        {
            Blobs[sha256] = bytes.ToArray();
            return Task.CompletedTask;
        }
        public Task<byte[]> ReadAsync(string sha256, int maximumBytes, CancellationToken token)
            => Task.FromResult(Blobs[sha256].ToArray());
        public Task<SavedRewrite?> ReadAsync(string jobId, CancellationToken token) => Task.FromResult(Saved);
        public Task<bool> TryCreateAsync(string jobId, SavedRewrite result, CancellationToken token)
        {
            if (Saved is not null) return Task.FromResult(false);
            Saved = result;
            return Task.FromResult(true);
        }
    }
    private sealed class TestClock : TimeProvider
    {
        public DateTimeOffset Now { get; set; }
        public override DateTimeOffset GetUtcNow() => Now;
    }
    private sealed class Adapter : IStructuredPostRewriter
    {
        public int Calls { get; set; }
        public string Text { get; set; } = "Rewritten fact 15 NZD";
        public Task<RewriteText?> RewriteAsync(RelayPost original, RewriteProfile profile, CancellationToken token)
        {
            Calls++;
            return Task.FromResult<RewriteText?>(new(Text));
        }
    }
}
