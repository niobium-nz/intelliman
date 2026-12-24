using System.Text;
using System.Text.Json;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Recovery;
using Intelliman.Core.Recovery;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class DeadLetterInspectionTests
{
    private static readonly DeadLetterScope Scope = new(DeploymentEnvironment.Test, "fixture-bus", RelayQueue.Dispatch);
    private static readonly DispatchPostCommand Command = DispatchPostCommand.Create("fixture", "rev1",
        new RelayPost(new SourceIdentity(SourceKind.WhatsApp, "fixture"), "opaque", DateTimeOffset.UnixEpoch,
            DateTimeOffset.UnixEpoch, "private-synthetic-marker", []), [new DestinationReference("fiction")]);
    private static byte[] Envelope(string source = "edge")
        => JsonSerializer.SerializeToUtf8Bytes(new
        {
            specversion = "1.0", type = "com.dapr.event.sent", id = "transport-not-job", source,
            pubsubname = "producer", topic = "dispatchpostcommand", datacontenttype = "application/json", data = Command
        }, new JsonSerializerOptions(JsonSerializerDefaults.Web));

    private static PeekedDeadLetter Valid(long seq = 21)
        => new(seq, Envelope(), "MaxDeliveryCountExceeded", 10, new string('e',64));
    private static DeadLetterInspection Inspector(Fixture fixture, DeadLetterScope? scope = null) =>
        new(scope ?? Scope, fixture, new DaprDispatchDeadLetterDecoder("edge", "producer"), fixture, fixture);

    [TestMethod]
    public void OnlyConfiguredExactEdgeAndRecoveryProducerPairsAreDecoded()
    {
        byte[] Body(string source,string component) => JsonSerializer.SerializeToUtf8Bytes(new
        {
            specversion = "1.0",type = "com.dapr.event.sent",id = "fixture",source,pubsubname = component,
            topic = "dispatchpostcommand",datacontenttype = "application/json",data = Command
        },JsonSerializerOptions.Web);
        var legacy = new DaprDispatchDeadLetterDecoder("edge","producer");
        var both = new DaprDispatchDeadLetterDecoder("edge","producer","intelliman-sender-test","intelliman-sender-test-bus");
        Assert.AreEqual(Command.JobId,legacy.DecodeJobId(Scope,Body("edge","producer")));
        Assert.IsNull(legacy.DecodeJobId(Scope,Body("intelliman-sender-test","intelliman-sender-test-bus")));
        Assert.AreEqual(Command.JobId,both.DecodeJobId(Scope,Body("intelliman-sender-test","intelliman-sender-test-bus")));
        Assert.IsNull(both.DecodeJobId(Scope,Body("edge","intelliman-sender-test-bus")));
        Assert.IsNull(both.DecodeJobId(Scope,Body("intelliman-sender-test","producer")));
        Assert.IsNull(both.DecodeJobId(Scope,Body("other","producer")));
        var three = new DaprDispatchDeadLetterDecoder("edge","producer","intelliman-sender-test","intelliman-sender-test-bus",
            "intelliman-preprocessor-test","intelliman-preprocessor-test-bus");
        Assert.AreEqual(Command.JobId,three.DecodeJobId(Scope,Body("intelliman-preprocessor-test","intelliman-preprocessor-test-bus")));
        Assert.IsNull(three.DecodeJobId(Scope,Body("edge","intelliman-preprocessor-test-bus")));
        Assert.IsNull(three.DecodeJobId(Scope,Body("intelliman-preprocessor-test","intelliman-sender-test-bus")));
    }

    [TestMethod]
    public async Task BoundedPeekReturnsOnlySafeEvidenceAndExplicitCursor()
    {
        Fixture f = new() { Rows = [Valid(), new(24, Encoding.UTF8.GetBytes("private-synthetic-malformed"),
            "private-synthetic-error", 3), new(30, Envelope("wrong"), "TTLExpiredException", 1)] };
        DeadLetterInspection inspector = Inspector(f);
        DeadLetterPage first = await inspector.InspectAsync(0, 2, default);
        Assert.AreEqual(2, f.Limit);
        Assert.AreEqual(Command.JobId, first.Items[0].JobId);
        Assert.AreEqual(DeadLetterKind.DeliveryLimit, first.Items[0].Kind);
        Assert.AreEqual(DeadLetterKind.Malformed, first.Items[1].Kind);
        Assert.AreEqual(25L, first.NextSequence);
        Assert.IsFalse(JsonSerializer.Serialize(first).Contains("private-synthetic", StringComparison.Ordinal));
        DeadLetterPage next = await inspector.InspectAsync(first.NextSequence!.Value, 2, default);
        Assert.HasCount(1, next.Items);
        Assert.IsNull(next.Items[0].JobId);
        Assert.AreEqual(31L, next.NextSequence);
        Assert.HasCount(0, (await inspector.InspectAsync(31, 2, default)).Items);
        await Assert.ThrowsAsync<ArgumentOutOfRangeException>(() => inspector.InspectAsync(0, 51, default));
    }

    [TestMethod]
    public async Task ReceiptAndExactEvidenceAndDurableVersionRequiredForExhaustedPreview()
    {
        Fixture f = new() { Rows = [Valid()] };
        DeadLetterInspection inspector = Inspector(f);
        DeadLetterEvidence evidence = (await inspector.InspectAsync(0, 1, default)).Items[0];
        DeadLetterRepairRequest request = new(evidence, RepairAction.ResumeExhausted, "fixture-receipt");
        f.State = new(Command.JobId, evidence.BodySha256!, 7, RecoveryDisposition.Exhausted, false, new string('f',64));
        await Assert.ThrowsAsync<UnauthorizedAccessException>(() => inspector.PreviewRepairAsync(request, default));
        f.Authorized = request;
        DeadLetterRepairPreview preview = await inspector.PreviewRepairAsync(request, default);
        Assert.AreEqual(7L, preview.RecoveryVersion);
        Assert.AreEqual(Command.JobId, preview.FrozenJobId);
        Assert.HasCount(1, f.Rows);
        f.State = f.State with { BodySha256 = new string('a', 64) };
        await Assert.ThrowsAsync<InvalidOperationException>(() => inspector.PreviewRepairAsync(request, default));
        f.Rows = [Valid(22)];
        await Assert.ThrowsAsync<InvalidOperationException>(() => inspector.PreviewRepairAsync(request, default));
    }

    [TestMethod]
    public async Task UncertainDeliveryCannotBeReplayedAndMalformedCannotBecomeDispatch()
    {
        Fixture f = new() { Rows = [Valid()] };
        DeadLetterInspection inspector = Inspector(f);
        DeadLetterEvidence evidence = (await inspector.InspectAsync(0, 1, default)).Items[0];
        DeadLetterRepairRequest request = new(evidence, RepairAction.ResumeExhausted, "fixture");
        f.State = new(Command.JobId, evidence.BodySha256!, 1, RecoveryDisposition.Exhausted, true, new string('f',64));
        f.Authorized = request;
        await Assert.ThrowsAsync<InvalidOperationException>(() => inspector.PreviewRepairAsync(request, default));
        request = request with { Action = RepairAction.ReconcileUncertain };
        f.Authorized = request;
        Assert.AreEqual(RepairAction.ReconcileUncertain, (await inspector.PreviewRepairAsync(request, default)).Action);
        f.Rows = [new(24, Encoding.UTF8.GetBytes("invalid"), "Invalid", 10, new string('e',64))];
        evidence = (await inspector.InspectAsync(0, 1, default)).Items[0];
        request = new(evidence, RepairAction.ResumeExhausted, "fixture");
        f.Authorized = request;
        await Assert.ThrowsAsync<InvalidOperationException>(() => inspector.PreviewRepairAsync(request, default));
        request = request with { Action = RepairAction.InspectMalformed };
        f.Authorized = request;
        Assert.IsNull((await inspector.PreviewRepairAsync(request, default)).FrozenJobId);
        Assert.HasCount(1, f.Rows);
    }

    [TestMethod]
    public async Task ScopeOversizeAndBrokenTransportNeverAdmitRepair()
    {
        Fixture f = new() { Rows = [Valid()] };
        DeadLetterInspection inspector = Inspector(f);
        DeadLetterEvidence evidence = (await inspector.InspectAsync(0, 1, default)).Items[0];
        DeadLetterRepairRequest request = new(evidence with { Scope = new(DeploymentEnvironment.Prod,
            "other", RelayQueue.Dispatch) }, RepairAction.ResumeExhausted, "fixture");
        f.Authorized = request;
        await Assert.ThrowsAsync<InvalidOperationException>(() => inspector.PreviewRepairAsync(request, default));
        f.Rows = [new(21, new byte[DeadLetterInspection.MaximumBody + 1], "Unknown", 1)];
        evidence = (await inspector.InspectAsync(0, 1, default)).Items[0];
        Assert.IsNull(evidence.BodySha256);
        Assert.IsNull(evidence.JobId);
        request = new(evidence, RepairAction.InspectMalformed, "fixture");
        f.Authorized = request;
        await Assert.ThrowsAsync<InvalidOperationException>(() => inspector.PreviewRepairAsync(request, default));
        f.Rows = [Valid(), Valid()];
        await Assert.ThrowsAsync<InvalidDataException>(() => inspector.InspectAsync(0, 2, default));
    }

    private sealed class Fixture : IDeadLetterPeekTransport, IDeadLetterRecoveryState, IDeadLetterReceiptVerifier
    {
        public IReadOnlyList<PeekedDeadLetter> Rows = [];
        public int Limit;
        public FrozenRecoveryState? State;
        public DeadLetterRepairRequest? Authorized;
        public Task<IReadOnlyList<PeekedDeadLetter>> PeekAsync(DeadLetterScope scope, long fromSequenceNumber,
            int maximumMessages, CancellationToken cancellationToken)
        {
            Assert.AreEqual(Scope, scope);
            Limit = maximumMessages;
            return Task.FromResult<IReadOnlyList<PeekedDeadLetter>>(Rows.Where(row => row.SequenceNumber >= fromSequenceNumber)
                .Take(maximumMessages).ToArray());
        }
        public Task<FrozenRecoveryState?> ReadAsync(DeadLetterEvidence evidence, ReadOnlyMemory<byte> body, CancellationToken cancellationToken)
            => Task.FromResult(State);
        public Task<bool> AuthorizesAsync(DeadLetterRepairRequest request, CancellationToken cancellationToken)
            => Task.FromResult(request == Authorized);
    }
}
