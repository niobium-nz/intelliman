using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Preprocessing;
using Intelliman.Core.Preprocessing;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class VersionedRewriteTests
{
    private static readonly DateTimeOffset Now = new(2026, 12, 24, 0, 0, 0, TimeSpan.Zero);
    private static PreprocessPostCommand Command(string revision = "rev1", string version = "v1")
        => new(1, DispatchPostCommand.Create("route", revision,
            new RelayPost(new SourceIdentity(SourceKind.FacebookPage, "fiction"), "opaque/fiction", Now,
                Now.AddSeconds(1), "Original factual 15 NZD.", [
                    new MediaReference(new string('a', 64), "image/jpeg"),
                    new MediaReference(new string('b', 64), "image/png")],
                "https://www.facebook.com/123/posts/456"),
            [new DestinationReference("group-one", "test-sender"), new DestinationReference("group-two", "test-sender")]),
            "caption", version);

    private static RewriteProfile Profile(string version = "v1", string instructions = "Synthesize a caption.")
        => new("caption", version, instructions, 100, ["15 NZD"]);

    [TestMethod]
    public async Task TypedRewritePreservesOriginalFieldsAndUsesSavedWinnerOnRestart()
    {
        Store store = new();
        Adapter writer = new("Fixture revised price 15 NZD.");
        PreprocessPostCommand original = Command();
        // Verify new wire and legacy/scoped dispatch envelope round-trip with no provider.
        PreprocessPostCommand command = JsonSerializer.Deserialize<PreprocessPostCommand>(
            JsonSerializer.Serialize(original))!;
        SavedRewrite saved = await new VersionedRewrite(writer, store).PrepareAsync(command, Profile(), default);
        Assert.AreEqual(1, writer.Calls);
        Assert.AreEqual("v1", saved.ProfileVersion);
        Assert.AreEqual(original.JobId, saved.Dispatch.JobId);
        Assert.AreEqual(original.Original.ConfigurationVersion, saved.Dispatch.ConfigurationVersion);
        Assert.AreEqual(original.Original.Post.Source, saved.Dispatch.Post.Source);
        Assert.AreEqual(original.Original.Post.ProviderPostId, saved.Dispatch.Post.ProviderPostId);
        Assert.AreEqual(original.Original.Post.Permalink, saved.Dispatch.Post.Permalink);
        Assert.AreEqual(original.Original.Post.CreatedAt, saved.Dispatch.Post.CreatedAt);
        Assert.AreEqual(original.Original.Post.ObservedAt, saved.Dispatch.Post.ObservedAt);
        CollectionAssert.AreEqual(original.Original.Post.Media.Select(x => x.Sha256).ToArray(),
            saved.Dispatch.Post.Media.Select(x => x.Sha256).ToArray());
        CollectionAssert.AreEqual(original.Original.Destinations.ToArray(), saved.Dispatch.Destinations.ToArray());
        Assert.AreEqual("Fixture revised price 15 NZD.", saved.Dispatch.Post.Text);
        Adapter restart = new("Changed 15 NZD.");
        SavedRewrite again = await new VersionedRewrite(restart, store).PrepareAsync(Command(), Profile(), default);
        Assert.AreEqual(0, restart.Calls);
        Assert.AreEqual(saved, again);
    }

    [TestMethod]
    public async Task InvalidAndMissingTypedOutputsNeverPersistOrFallback()
    {
        foreach (string? text in new string?[] { null, "", "Removed price.", new string('x', 101) })
        {
            Store store = new();
            Adapter writer = new(text);
            await Assert.ThrowsAsync<InvalidRewriteException>(
                () => new VersionedRewrite(writer, store).PrepareAsync(Command(), Profile(), default));
            Assert.IsNull(store.Saved);
        }
    }

    [TestMethod]
    public async Task ChangedProfileOrRequestCannotSilentlyRegenerate()
    {
        Store store = new();
        Adapter writer = new("Revised 15 NZD.");
        VersionedRewrite flow = new(writer, store);
        await flow.PrepareAsync(Command(), Profile(), default);
        await Assert.ThrowsAsync<InvalidDataException>(() => flow.PrepareAsync(Command("rev2"), Profile(), default));
        await Assert.ThrowsAsync<InvalidDataException>(() => flow.PrepareAsync(Command(version:"v2"), Profile("v2"), default));
        await Assert.ThrowsAsync<InvalidDataException>(() => flow.PrepareAsync(Command(), Profile(instructions:"Changed instructions"), default));
        await Assert.ThrowsAsync<InvalidRewriteException>(() => flow.PrepareAsync(Command(), Profile("v2"), default));
        Assert.AreEqual(1, writer.Calls);
    }

    [TestMethod]
    public async Task ExistingSavedRewriteRefusesChangedProviderWithSameProfileVersion()
    {
        Store store=new();
        Adapter writer=new("Revised 15 NZD.");
        VersionedRewrite flow=new(writer,store);
        var original=new RewriteProfile("caption","v1","Fixture instructions",100,["15 NZD"],"OpenAI:model-a");
        SavedRewrite saved=await flow.PrepareAsync(Command(),original,default);
        Assert.AreEqual("OpenAI:model-a",saved.ProviderConfiguration);
        var changed=new RewriteProfile("caption","v1","Fixture instructions",100,["15 NZD"],"OpenAI:model-b");
        await Assert.ThrowsAsync<InvalidDataException>(()=>flow.PrepareAsync(Command(),changed,default));
        Assert.AreEqual(1,writer.Calls);
    }

    [TestMethod]
    public async Task AcceptedButLostWriteReusesPersistedResultAndCorruptionBlocksDispatch()
    {
        Store store = new() { FailAfterCreate = true };
        Adapter writer = new("Revised 15 NZD.");
        VersionedRewrite flow = new(writer, store);
        await Assert.ThrowsAsync<IOException>(() => flow.PrepareAsync(Command(), Profile(), default));
        Assert.IsNotNull(store.Saved);
        SavedRewrite saved = await flow.PrepareAsync(Command(), Profile(), default);
        Assert.AreEqual(1, writer.Calls);
        store.Saved = saved with { Dispatch = DispatchPostCommand.Create("route", "rev1", saved.Dispatch.Post,
            [new DestinationReference("other", "test-sender")]) };
        await Assert.ThrowsAsync<InvalidDataException>(() => flow.PrepareAsync(Command(), Profile(), default));
        Assert.AreEqual(1, writer.Calls);
    }

    [TestMethod]
    public async Task LosingConditionalCreateUsesWinnerRatherThanGeneratedCandidate()
    {
        Store winning = new();
        SavedRewrite winner = await new VersionedRewrite(new Adapter("First 15 NZD."), winning)
            .PrepareAsync(Command(), Profile(), default);
        Store losing = new() { InjectWinner = winner };
        SavedRewrite result = await new VersionedRewrite(new Adapter("Second 15 NZD."), losing)
            .PrepareAsync(Command(), Profile(), default);
        Assert.AreEqual(winner, result);
    }

    private sealed class Adapter(string? text) : IStructuredPostRewriter
    {
        public int Calls;
        public Task<RewriteText?> RewriteAsync(RelayPost original, RewriteProfile profile, CancellationToken cancellationToken)
        {
            Calls++;
            return Task.FromResult<RewriteText?>(text is null ? null : new(text));
        }
    }

    private sealed class Store : IRewriteResults
    {
        public SavedRewrite? Saved;
        public SavedRewrite? InjectWinner;
        public bool FailAfterCreate;
        public Task<SavedRewrite?> ReadAsync(string jobId, CancellationToken cancellationToken)
            => Task.FromResult(Saved);
        public Task<bool> TryCreateAsync(string jobId, SavedRewrite result, CancellationToken cancellationToken)
        {
            if (Saved is not null) return Task.FromResult(false);
            if (InjectWinner is not null)
            {
                Saved = InjectWinner;
                return Task.FromResult(false);
            }
            Saved = result;
            if (FailAfterCreate)
            {
                FailAfterCreate = false;
                throw new IOException("Synthetic lost acknowledgement.");
            }
            return Task.FromResult(true);
        }
    }
}
