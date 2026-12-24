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
        Assert.AreEqual(PublicationIntent.ActionRequired, fixture.Row!.Intent.State);
        Assert.AreEqual(PublicationIntent.InvalidPayload, fixture.Row.Intent.Problem);
        fixture.Clock.Advance(Lease);
        Assert.IsFalse(await fixture.Outbox().TryPublishAsync(captured.Source, captured.Post, Lease, default));
        Fixture missing = new();
        PublicationIntent absent = await missing.Outbox().CaptureAsync(Command(), default);
        missing.Blobs.Clear();
        await Assert.ThrowsAsync<IOException>(() => missing.Outbox().TryPublishAsync(absent.Source, absent.Post, Lease, default));
        Assert.IsEmpty(missing.Published);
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
        Assert.AreEqual(PublicationIntent.ActionRequired, fixture.Row!.Intent.State);
        Assert.AreEqual(PublicationIntent.RouteChanged, fixture.Row.Intent.Problem);
        Fixture other = new();
        var second = await other.Outbox().CaptureAsync(command, default);
        await Assert.ThrowsAsync<InvalidDataException>(() => other.Outbox().TryPublishAsync(second.Source,
            second.Post, Lease, default, repointed.Admits));
        Assert.IsEmpty(fixture.Published);
        Assert.IsEmpty(other.Published);
        Fixture permitted = new();
        var third = await permitted.Outbox().CaptureAsync(command, default);
        EdgeRoutes exact = new("r1", [DirectRoute.ForReferences(command.Post.Source, "route", command.Destinations)]);
        Assert.IsTrue(await permitted.Outbox().TryPublishAsync(third.Source, third.Post, Lease, default, exact.Admits));
        Assert.AreEqual(command.JobId, permitted.Published.Single().JobId);
    }

    [TestMethod]
    public async Task AmbiguousPublicationRetriesAreBoundedAndRetainActionRequired()
    {
        Fixture fixture = new() { FailPublish = true };
        var retry = new PublicationRetryPolicy(2, TimeSpan.FromSeconds(10), TimeSpan.FromSeconds(40));
        var captured = await fixture.Outbox(retry).CaptureAsync(Command(), default);
        TimeSpan lease = TimeSpan.FromSeconds(1);
        await Assert.ThrowsAsync<IOException>(() => fixture.Outbox(retry).TryPublishAsync(captured.Source, captured.Post, lease, default));
        fixture.Clock.Advance(TimeSpan.FromSeconds(9));
        Assert.IsFalse(await fixture.Outbox(retry).TryPublishAsync(captured.Source, captured.Post, lease, default));
        fixture.Clock.Advance(TimeSpan.FromSeconds(1));
        await Assert.ThrowsAsync<IOException>(() => fixture.Outbox(retry).TryPublishAsync(captured.Source, captured.Post, lease, default));
        fixture.Clock.Advance(TimeSpan.FromSeconds(20));
        Assert.IsFalse(await fixture.Outbox(retry).TryPublishAsync(captured.Source, captured.Post, lease, default));
        Assert.HasCount(2, fixture.Published);
        Assert.AreEqual(PublicationIntent.ActionRequired, fixture.Row!.Intent.State);
        Assert.AreEqual(PublicationIntent.AttemptsExhausted, fixture.Row.Intent.Problem);
        Assert.IsNull(fixture.Row.Intent.AcknowledgedAt);
        Assert.AreEqual(captured.JobId, fixture.Row.Intent.JobId);
        fixture.Clock.Advance(TimeSpan.FromDays(1));
        Assert.IsFalse(await fixture.Outbox(retry).TryPublishAsync(captured.Source, captured.Post, lease, default));
        Assert.HasCount(2, fixture.Published);
    }

    private sealed class Fixture : IPublicationIntentStore, IPublicationPayloadStore
    {
        internal StoredPublicationIntent? Row;
        internal Dictionary<string, byte[]> Blobs { get; } = [];
        internal List<DispatchPostCommand> Published { get; } = [];
        internal ManualClock Clock { get; } = new();
        internal bool FailMedia, FailBlob, FailCreate, FailPublish, FailAck, LoseClaim;
        private int sequence;

        internal PublicationOutbox Outbox(PublicationRetryPolicy? policy = null) => new(this, this, (_, _) =>
        {
            if (FailMedia) throw new IOException("synthetic media failure");
            return Task.CompletedTask;
        }, (command, _) =>
        {
            Published.Add(command); // Simulates acceptance followed by a lost response.
            if (FailPublish) throw new IOException("synthetic ambiguous response");
            return Task.CompletedTask;
        }, Clock, policy);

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
