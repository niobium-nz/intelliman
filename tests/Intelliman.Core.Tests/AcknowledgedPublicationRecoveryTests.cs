using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class AcknowledgedPublicationRecoveryTests
{
    private static readonly DateTimeOffset Start = new(2026, 12, 25, 0, 0, 0, TimeSpan.Zero);
    private static readonly string Receipt = new('e',64);

    private sealed class Clock : TimeProvider
    {
        public DateTimeOffset Now = Start;
        public override DateTimeOffset GetUtcNow() => Now;
    }

    private sealed class Fixture : IPublicationIntentStore, IPublicationPayloadStore, ITargetDeliveryStore,
        IDispatchBindingResolver, IDurableDispatchTransport, ITargetHistory
    {
        public readonly Clock Clock = new();
        public readonly DispatchPostCommand Command;
        public readonly byte[] Payload;
        public PublicationIntent Intent;
        public FrozenDispatchPlan? Plan;
        public readonly Dictionary<string, TargetDeliveryState> Rows = [];
        public readonly List<(string Group, int Index)> Calls = [];
        public int HistoryCalls, BindingReads, PayloadReads;
        public string Revision = "revision";
        public string Binding = new('a',64);
        public bool Verified = true;
        public bool FailSecondCreate = false;
        public bool LoseClaimResponse = false;
        public bool LoseAckResponse = false;
        public bool RefuseAckWrite = false;
        public bool ReplaceWithForeignClaim = false;
        public Func<DispatchSubmissionRequest, DispatchSubmissionResult>? Submit = null;
        public TargetHistoryEvidence Evidence = new(HistoryStrength.Absent, 0, null);

        public Fixture(bool album = false)
        {
            Command = DispatchPostCommand.Create("route", Revision,
                new(new(SourceKind.WhatsApp, "source"), "post", Start, Start, "fixture",
                    album ? [new(new string('c',64), "image/jpeg"), new(new string('d',64), "image/png")] : []),
                [new("one", "sender"), new("two", "sender")]);
            Payload = JsonSerializer.SerializeToUtf8Bytes(Command, JsonSerializerOptions.Web);
            Intent = PublicationIntentTransitions.Claim(PublicationIntentTransitions.Create(Command, Payload, Start), Start, TimeSpan.FromMinutes(1))!;
        }

        public DurableDispatchCoordinator Coordinator() => new(this, this, this, this, this, this, Clock);
        public Task<StoredPublicationIntent?> ReadAsync(string source, string post, CancellationToken token)
            => Task.FromResult<StoredPublicationIntent?>(Intent.Source == source && Intent.Post == post ? new(Intent, "publication-etag") : null);
        public Task<bool> TryCreateAsync(PublicationIntent intent, CancellationToken token) => throw new NotSupportedException();
        public Task<bool> TryReplaceAsync(string expectedETag, PublicationIntent replacement, CancellationToken token) => throw new NotSupportedException();
        public Task PutAsync(string sha256, ReadOnlyMemory<byte> bytes, CancellationToken token) => throw new NotSupportedException();
        public Task<byte[]> ReadAsync(string sha256, int maximumBytes, CancellationToken token) { PayloadReads++; return Task.FromResult(Payload); }
        public Task<FrozenDispatchPlan?> ReadPlanAsync(string jobId, CancellationToken token) => Task.FromResult(Plan);
        public Task<bool> TryCreatePlanAsync(FrozenDispatchPlan plan, CancellationToken token)
        {
            if (Plan != null) return Task.FromResult(false);
            Plan = plan;
            return Task.FromResult(true);
        }
        Task<TargetDeliveryState?> ITargetDeliveryStore.ReadAsync(string jobId, string targetKey, CancellationToken token)
            => Task.FromResult(Rows.GetValueOrDefault(targetKey));
        public Task<bool> TryCreateAsync(TargetDeliveryState initial, CancellationToken token)
        {
            if (FailSecondCreate && initial.Target.GroupAlias == "two") return Task.FromResult(false);
            return Task.FromResult(Rows.TryAdd(initial.Target.TargetKey, initial with { StoreETag = Guid.NewGuid().ToString("N") }));
        }
        public Task<bool> TryReplaceAsync(TargetDeliveryState old, TargetDeliveryState next, CancellationToken token)
        {
            var saved = Rows[old.Target.TargetKey];
            if (saved.StoreETag != old.StoreETag || saved.Version != old.Version) return Task.FromResult(false);
            _ = TargetDeliveryLedger.RequireTransition(old, next);
            if (next.State == TargetState.Claimed && ReplaceWithForeignClaim)
            {
                next = TargetDeliveryLedger.Admit(old, Clock.Now, "foreign-claim").State;
                Rows[old.Target.TargetKey] = next with { StoreETag = Guid.NewGuid().ToString("N") };
                return Task.FromResult(false);
            }
            if (next.Index > old.Index && RefuseAckWrite) return Task.FromResult(false);
            Rows[old.Target.TargetKey] = next with { StoreETag = Guid.NewGuid().ToString("N") };
            if ((next.State == TargetState.Claimed && LoseClaimResponse) || (next.Index > old.Index && LoseAckResponse))
                throw new IOException("fixture lost response");
            return Task.FromResult(true);
        }
        public Task<VerifiedDispatchRoute> ResolveAsync(DispatchPostCommand command, CancellationToken token)
        { BindingReads++; return Task.FromResult(new VerifiedDispatchRoute(Revision, "route", command.Post.Source,
                [new("sender", "one", Binding, Verified), new("sender", "two", new string('b',64), Verified)])); }
        public Task<DispatchSubmissionResult> SubmitAsync(DispatchSubmissionRequest request, CancellationToken token)
        {
            Assert.AreEqual(2, Rows.Count);
            Assert.AreEqual(request.ClaimId, Rows[request.Target.TargetKey].ClaimId);
            Assert.IsTrue(request.SubmitDeadline < Rows[request.Target.TargetKey].ClaimExpiresAt);
            Calls.Add((request.Target.GroupAlias, request.OperationIndex));
            return Task.FromResult(Submit?.Invoke(request)
                ?? new(DispatchSubmissionOutcome.ProviderAccepted, request.Target.BindingSha256, Receipt));
        }
        public Task<TargetHistoryEvidence> ReadAsync(TargetHistoryRequest request, CancellationToken token)
        {
            HistoryCalls++;
            Assert.AreEqual(50, request.MaximumEntries);
            return Task.FromResult(Evidence);
        }
    }

    [TestMethod]
    public async Task LostFirstDispatchMaterializesAllTargetsAndCompletedScanNeverReconsultsProvider()
    {
        var f = new Fixture();
        f.Intent = PublicationIntentTransitions.Acknowledge(f.Intent, Start);
        var scan = new Scan(f);
        var recovery = new AcknowledgedPublicationRecovery(scan, f, f, f, f.Coordinator());
        Assert.IsNull(f.Plan);
        var result = await recovery.SweepAsync(2, 2, default);
        Assert.AreEqual(1, result.Materialized);
        Assert.AreEqual(0, result.Unresolved);
        Assert.HasCount(2, f.Rows);
        Assert.HasCount(2, f.Calls);
        int reads = f.BindingReads, payloads = f.PayloadReads;
        var repeat = await recovery.SweepAsync(2, 2, default);
        Assert.AreEqual(1, repeat.Existing);
        Assert.AreEqual(reads, f.BindingReads);
        Assert.AreEqual(payloads, f.PayloadReads);
        Assert.HasCount(2, f.Calls);
    }

    [TestMethod]
    public async Task PartialTargetCrashIsRecoveredOnlyAfterCurrentRouteAndAllRowsVerified()
    {
        var f = new Fixture { FailSecondCreate = true };
        f.Intent = PublicationIntentTransitions.Acknowledge(f.Intent, Start);
        var scan = new Scan(f);
        var recovery = new AcknowledgedPublicationRecovery(scan, f, f, f, f.Coordinator());
        var partial = await recovery.SweepAsync(2, 1, default);
        Assert.AreEqual(1, partial.Unresolved);
        Assert.HasCount(1, f.Rows);
        Assert.HasCount(0, f.Calls);
        f.FailSecondCreate = false;
        f.Revision = "changed";
        var wrong = await recovery.SweepAsync(2, 1, default);
        Assert.AreEqual(1, wrong.Unresolved);
        Assert.HasCount(1, f.Rows);
        Assert.HasCount(0, f.Calls);
        f.Revision = "revision";
        var fixedResult = await recovery.SweepAsync(2, 1, default);
        Assert.AreEqual(1, fixedResult.Materialized);
        Assert.HasCount(2, f.Rows);
        Assert.HasCount(2, f.Calls);
    }

    private sealed class Scan(Fixture f) : IAcknowledgedPublicationScan
    {
        private AcknowledgedPublicationCursor? cursor;
        public Task<AcknowledgedPublicationCursor?> ReadCursorAsync(CancellationToken token) => Task.FromResult(cursor);
        public Task<PublicationScanPage> ReadPageAsync(string? continuation, int limit, CancellationToken token)
            => Task.FromResult(new PublicationScanPage([new(f.Intent.Source, f.Intent.Post)], null));
        public Task<bool> TryAdvanceAsync(AcknowledgedPublicationCursor? expected, string? continuation, CancellationToken token)
        {
            cursor = new AcknowledgedPublicationCursor { Version = (expected?.Version ?? 0) + 1,
                ETag = "fixture", Continuation = continuation };
            return Task.FromResult(true);
        }
    }
}
