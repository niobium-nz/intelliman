using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class PublicationOutboxTests
{
    private static readonly TimeSpan Lease = TimeSpan.FromMinutes(1);
    private static readonly DateTimeOffset Now = new(2026, 12, 24, 0, 0, 0, TimeSpan.Zero);
    private static DispatchPostCommand Command(string revision = "r1")
        => DispatchPostCommand.Create("route", revision,
            new RelayPost(new SourceIdentity(SourceKind.WhatsApp, "source"), "opaque/id", Now, Now,
                "synthetic text", [MediaReference.Create("image/jpeg", [255, 216, 255, 1])]),
            [new DestinationReference("group", "sender")]);

    [TestMethod]
    public async Task BlobAndTableFailuresNeverReturnCaptureAcknowledgment()
    {
        Fixture fixture = new();
        fixture.FailMedia = true;
        await Assert.ThrowsAsync<IOException>(() => fixture.Outbox().CaptureAsync(Command(), default));
        Assert.IsNull(fixture.Row);
        fixture.FailMedia = false;
        fixture.FailBlob = true;
        await Assert.ThrowsAsync<IOException>(() => fixture.Outbox().CaptureAsync(Command(), default));
        Assert.IsNull(fixture.Row);
        fixture.FailBlob = false;
        fixture.FailCreate = true;
        await Assert.ThrowsAsync<IOException>(() => fixture.Outbox().CaptureAsync(Command(), default));
        Assert.IsNull(fixture.Row);
        Assert.HasCount(1, fixture.Blobs);
        fixture.FailCreate = false;
        PublicationIntent durable = await fixture.Outbox().CaptureAsync(Command(), default);
        Assert.AreEqual(PublicationIntent.Ready, durable.State);
        Assert.AreEqual(durable, fixture.Row!.Intent);
    }

    [TestMethod]
    public async Task RestartReusesFrozenCommandAndRetriesUnknownHandoff()
    {
        Fixture fixture = new();
        PublicationIntent captured = await fixture.Outbox().CaptureAsync(Command(), default);
        Assert.AreEqual(captured, await fixture.Outbox().CaptureAsync(Command("r2"), default));
        fixture.FailPublish = true;
        await Assert.ThrowsAsync<IOException>(() => fixture.Outbox().TryPublishAsync(captured.Source, captured.Post, Lease, default));
        Assert.AreEqual(PublicationIntent.Publishing, fixture.Row!.Intent.State);
        fixture.FailPublish = false;
        Assert.IsFalse(await fixture.Outbox().TryPublishAsync(captured.Source, captured.Post, Lease, default));
        fixture.Clock.Advance(Lease);
        Assert.IsTrue(await fixture.Outbox().TryPublishAsync(captured.Source, captured.Post, Lease, default));
        Assert.AreEqual(PublicationIntent.Acknowledged, fixture.Row!.Intent.State);
        Assert.AreEqual(2, fixture.Row.Intent.Attempts);
        Assert.HasCount(2, fixture.Published);
        Assert.IsTrue(fixture.Published.All(command => command.JobId == captured.JobId && command.ConfigurationVersion == "r1"));
        Assert.IsFalse(await fixture.Outbox().TryPublishAsync(captured.Source, captured.Post, Lease, default));
    }

    [TestMethod]
    public async Task AcknowledgmentWriteFailureAllowsSameJobAfterExpiry()
    {
        Fixture fixture = new();
        PublicationIntent captured = await fixture.Outbox().CaptureAsync(Command(), default);
        fixture.FailAck = true;
        await Assert.ThrowsAsync<IOException>(() => fixture.Outbox().TryPublishAsync(captured.Source, captured.Post, Lease, default));
        Assert.HasCount(1, fixture.Published);
        Assert.AreEqual(PublicationIntent.Publishing, fixture.Row!.Intent.State);
        fixture.FailAck = false;
        fixture.Clock.Advance(Lease);
        Assert.IsTrue(await fixture.Outbox().TryPublishAsync(captured.Source, captured.Post, Lease, default));
        Assert.HasCount(2, fixture.Published);
        Assert.AreEqual(fixture.Published[0].JobId, fixture.Published[1].JobId);
    }

    [TestMethod]
    public async Task CorruptOrMissingPayloadAndLosingClaimNeverPublish()
    {
        Fixture fixture = new();
        PublicationIntent captured = await fixture.Outbox().CaptureAsync(Command(), default);
        fixture.LoseClaim = true;
        Assert.IsFalse(await fixture.Outbox().TryPublishAsync(captured.Source, captured.Post, Lease, default));
        Assert.IsEmpty(fixture.Published);
        fixture.LoseClaim = false;
        fixture.Blobs[captured.PayloadSha256][0] ^= 1;
        await Assert.ThrowsAsync<InvalidDataException>(() => fixture.Outbox().TryPublishAsync(captured.Source, captured.Post, Lease, default));
        Assert.IsEmpty(fixture.Published);
        fixture.Clock.Advance(Lease);
        fixture.Blobs.Clear();
        await Assert.ThrowsAsync<IOException>(() => fixture.Outbox().TryPublishAsync(captured.Source, captured.Post, Lease, default));
        Assert.IsEmpty(fixture.Published);
    }

    [TestMethod]
    public async Task RepointedRoutingRevisionCannotRepublishFrozenSelection()
    {
        Fixture fixture = new();
        DispatchPostCommand command = Command();
        PublicationIntent captured = await fixture.Outbox().CaptureAsync(command, default);
        EdgeRoutes changed = new("r2", [DirectRoute.ForReferences(command.Post.Source, "route", command.Destinations)]);
        EdgeRoutes repointed = new("r1", [new DirectRoute(command.Post.Source, "route", ["another"])]);
        await Assert.ThrowsAsync<InvalidDataException>(() => fixture.Outbox().TryPublishAsync(captured.Source,
            captured.Post, Lease, default, changed.Admits));
        fixture.Clock.Advance(Lease);
        await Assert.ThrowsAsync<InvalidDataException>(() => fixture.Outbox().TryPublishAsync(captured.Source,
            captured.Post, Lease, default, repointed.Admits));
        Assert.IsEmpty(fixture.Published);
        fixture.Clock.Advance(Lease);
        EdgeRoutes exact = new("r1", [DirectRoute.ForReferences(command.Post.Source, "route", command.Destinations)]);
        Assert.IsTrue(await fixture.Outbox().TryPublishAsync(captured.Source, captured.Post, Lease, default, exact.Admits));
        Assert.AreEqual(command.JobId, fixture.Published.Single().JobId);
    }

    private sealed class Fixture : IPublicationIntentStore, IPublicationPayloadStore
    {
        internal StoredPublicationIntent? Row;
        internal Dictionary<string, byte[]> Blobs { get; } = [];
        internal List<DispatchPostCommand> Published { get; } = [];
        internal ManualClock Clock { get; } = new();
        internal bool FailMedia, FailBlob, FailCreate, FailPublish, FailAck, LoseClaim;
        private int sequence;

        internal PublicationOutbox Outbox() => new(this, this, (_, _) =>
        {
            if (FailMedia) throw new IOException("synthetic media failure");
            return Task.CompletedTask;
        }, (command, _) =>
        {
            Published.Add(command); // Simulates acceptance followed by a lost response.
            if (FailPublish) throw new IOException("synthetic ambiguous response");
            return Task.CompletedTask;
        }, Clock);

        public Task<StoredPublicationIntent?> ReadAsync(string source, string post, CancellationToken token)
            => Task.FromResult(Row);
        public Task<bool> TryCreateAsync(PublicationIntent intent, CancellationToken token)
        {
            if (FailCreate) throw new IOException("synthetic create failure");
            if (Row is not null) return Task.FromResult(false);
            Row = new(intent, (++sequence).ToString());
            return Task.FromResult(true);
        }
        public Task<bool> TryReplaceAsync(string expectedETag, PublicationIntent replacement, CancellationToken token)
        {
            if (LoseClaim || Row?.ETag != expectedETag) return Task.FromResult(false);
            if (FailAck && replacement.State == PublicationIntent.Acknowledged) throw new IOException("synthetic ack failure");
            Row = new(replacement, (++sequence).ToString());
            return Task.FromResult(true);
        }
        public Task PutAsync(string sha256, ReadOnlyMemory<byte> bytes, CancellationToken token)
        {
            if (FailBlob) throw new IOException("synthetic blob failure");
            Blobs[sha256] = bytes.ToArray();
            return Task.CompletedTask;
        }
        public Task<byte[]> ReadAsync(string sha256, int maximumBytes, CancellationToken token)
        {
            if (!Blobs.TryGetValue(sha256, out byte[]? bytes)) throw new IOException("synthetic missing blob");
            return Task.FromResult(bytes.ToArray());
        }
    }

    private sealed class ManualClock : TimeProvider
    {
        private DateTimeOffset now = Now;
        public override DateTimeOffset GetUtcNow() => now;
        internal void Advance(TimeSpan elapsed) => now += elapsed;
    }
}
