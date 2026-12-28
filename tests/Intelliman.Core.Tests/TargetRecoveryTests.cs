using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class TargetRecoveryTests
{
    private static readonly DateTimeOffset Start = new(2026, 12, 25, 0, 0, 0, TimeSpan.Zero);
    private static readonly string Receipt = new('e',64);

    [TestMethod]
    public void CompletedHistoryEvidenceDefersAutomaticWorkUntilTheReconciliationDeadline()
    {
        var f = new Fixture();
        FrozenTarget target = TargetDeliveryLedger.FreezePlan(f.Command, "sender", [new('a',64), new('b',64)]).Targets[0];
        var claimed = TargetDeliveryLedger.Admit(TargetDeliveryLedger.Initial(target), Start, "claim").State;
        var uncertain = TargetDeliveryLedger.MarkUncertain(claimed, claimed.Version, claimed.ClaimId!, Start, null);
        Assert.IsTrue(TargetRecoveryIndex.From(uncertain).Due(Start));
        var observed = TargetDeliveryLedger.Reconcile(uncertain, uncertain.Version, Start, new(HistoryStrength.Absent, 0, null));
        Assert.IsFalse(TargetRecoveryIndex.From(observed).Due(Start));
        Assert.IsTrue(TargetRecoveryIndex.From(observed).Due(observed.ReconcileUntil!.Value));
    }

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
        public int HistoryCalls;
        public string Revision = "revision";
        public string Binding = new('a',64);
        public bool Verified = true;
        public bool FailSecondCreate = false;
        public bool LoseClaimResponse = false;
        public bool LoseAckResponse = false;
        public bool RefuseAckWrite = false;
        public bool ReplaceWithForeignClaim = false;
        public Func<DispatchSubmissionRequest, DispatchSubmissionResult>? Submit;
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
        public Task<byte[]> ReadAsync(string sha256, int maximumBytes, CancellationToken token) => Task.FromResult(Payload);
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
            => Task.FromResult(new VerifiedDispatchRoute(Revision, "route", command.Post.Source,
                [new("sender", "one", Binding, Verified), new("sender", "two", new string('b',64), Verified)]));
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
    public async Task AcknowledgedPublicationResumesOnlyUnfinishedTargetAfterEdgeDisconnect()
    {
        var f = new Fixture();
        f.Submit = request => request.Target.GroupAlias == "one"
            ? new(DispatchSubmissionOutcome.ProvenBeforeSubmitFailure)
            : new(DispatchSubmissionOutcome.ProviderAccepted, request.Target.BindingSha256, Receipt);
        var first = await f.Coordinator().RunAsync(f.Command, default);
        Assert.IsFalse(first.AllProviderAccepted);
        f.Intent = PublicationIntentTransitions.Acknowledge(f.Intent, Start);
        Assert.AreEqual(PublicationIntent.Acknowledged, f.Intent.State);
        f.Submit = null;
        var scan = new Scan(f);
        var recovery = new TargetRecovery(scan, f, f, f, f.Coordinator(), f.Clock);
        Assert.AreEqual(0,(await recovery.SweepAsync(2,2,default)).Jobs);
        Assert.HasCount(2,f.Calls);
        f.Clock.Now=Start.AddSeconds(29);
        Assert.AreEqual(0,(await recovery.SweepAsync(2,2,default)).Jobs);
        f.Clock.Now=Start.AddSeconds(30);
        var result = await recovery.SweepAsync(2, 2, default);
        Assert.AreEqual(1, result.Complete);
        Assert.AreEqual(1, result.Jobs);
        CollectionAssert.AreEqual(new[] { ("one",0), ("two",0), ("one",0) }, f.Calls);
        Assert.IsTrue(f.Rows.Values.All(state => state.State == TargetState.Complete));
        Assert.AreEqual(0, (await recovery.SweepAsync(2, 2, default)).Jobs);
        Assert.HasCount(3, f.Calls);
    }

    [TestMethod]
    public async Task PersistedDirectReceiptsFinalizeWithoutAnyWorkingSenderOrNewProviderCall()
    {
        var f=new Fixture{RefuseAckWrite=true};
        _=await f.Coordinator().RunAsync(f.Command,default);
        Assert.IsTrue(f.Rows.Values.All(x=>x.PendingAcceptedReceipt));
        Assert.HasCount(2,f.Calls);
        f.Intent=PublicationIntentTransitions.Acknowledge(f.Intent,Start);
        f.Clock.Now=Start.AddMinutes(7);
        f.RefuseAckWrite=false;
        f.Verified=false; // existing provider route resolver is unavailable
        var recovery=new TargetRecovery(new Scan(f),f,f,f,f.Coordinator(),f.Clock);
        Assert.AreEqual(1,(await recovery.SweepAsync(1,2,default)).Unresolved);
        var done=await recovery.SweepAsync(1,2,default);
        Assert.AreEqual(1,done.Complete);
        Assert.IsTrue(f.Rows.Values.All(x=>x.State==TargetState.Complete));
        Assert.HasCount(2,f.Calls);
        Assert.AreEqual(0,f.HistoryCalls);
    }

    private static async Task<Fixture> InterruptedFanoutAsync(string accepted)
    {
        var f = new Fixture { RefuseAckWrite = true };
        f.Submit = request => request.Target.GroupAlias == accepted
            ? new(DispatchSubmissionOutcome.ProviderAccepted, request.Target.BindingSha256, Receipt)
            : new(DispatchSubmissionOutcome.ProvenBeforeSubmitFailure);
        _ = await f.Coordinator().RunAsync(f.Command, default);
        f.Intent = PublicationIntentTransitions.Acknowledge(f.Intent, Start);
        f.Clock.Now = Start.AddMinutes(7);
        f.RefuseAckWrite = false;
        f.Verified = false;
        return f;
    }

    [TestMethod]
    [DataRow("one", false, 2)]
    [DataRow("two", false, 2)]
    [DataRow("two", true, 2)]
    [DataRow("two", false, 1)]
    public async Task UnavailableSenderDoesNotHideAcceptedReceiptOnSibling(string accepted, bool lostResponse, int pageSize)
    {
        var f = await InterruptedFanoutAsync(accepted);
        f.LoseAckResponse = lostResponse;
        var recovery = new TargetRecovery(new Scan(f), f, f, f, f.Coordinator(), f.Clock);
        var pending = f.Rows.Values.Single(row => row.PendingAcceptedReceipt);
        var retry = f.Rows.Values.Single(row => row.State == TargetState.Ready);

        var result = await recovery.SweepAsync(2, pageSize, default);
        Assert.AreEqual(new TargetRecoveryReceipt(2 / pageSize, 2, 1, 0, 1, false, true), result);
        var finalized = f.Rows[pending.Target.TargetKey];
        Assert.AreEqual(TargetState.Complete, finalized.State);
        Assert.AreEqual(Receipt, finalized.Receipts.Single().ProviderIdentitySha256);
        Assert.IsFalse(finalized.Receipts.Single().FromHistory);
        Assert.AreEqual(retry, f.Rows[retry.Target.TargetKey]);
        Assert.HasCount(2, f.Calls);
        Assert.AreEqual(0, f.HistoryCalls);

        f.Verified = true;
        f.Submit = null;
        Assert.AreEqual(1, (await recovery.SweepAsync(1, 2, default)).Complete);
        CollectionAssert.AreEqual(new[] { ("one", 0), ("two", 0), (retry.Target.GroupAlias, 0) }, f.Calls);
        Assert.AreEqual(finalized, f.Rows[pending.Target.TargetKey]);
    }

    [TestMethod]
    public async Task ExhaustedOrUnacknowledgedDoesNotSubmitAndOtherTargetIsNotLost()
    {
        var f = new Fixture();
        f.Submit = request => new(DispatchSubmissionOutcome.ProvenBeforeSubmitFailure);
        _ = await f.Coordinator().RunAsync(f.Command, default);
        var scan = new Scan(f);
        var recovery = new TargetRecovery(scan, f, f, f, f.Coordinator(), f.Clock);
        var blocked = await recovery.SweepAsync(1, 2, default);
        Assert.AreEqual(0, blocked.Jobs);
        Assert.HasCount(2, f.Calls);
        f.Intent = PublicationIntentTransitions.Acknowledge(f.Intent, Start);
        // Exhaust only target one by durable transitions; leave the other eligible.
        var one = f.Rows.Values.Single(state => state.Target.GroupAlias == "one");
        while (one.Attempts < DurableDispatchCoordinator.MaximumAttemptsPerOperation)
        {
            if (one.RetryNotBefore is { } due) f.Clock.Now=due;
            var claim = TargetDeliveryLedger.Admit(one, f.Clock.Now, Guid.NewGuid().ToString("N")).State;
            one = TargetDeliveryLedger.RefuseBeforeSubmit(claim, claim.Version, claim.ClaimId!, f.Clock.Now)
                with { StoreETag = Guid.NewGuid().ToString("N") };
        }
        f.Rows[one.Target.TargetKey] = one;
        Assert.IsFalse(TargetRecoveryIndex.From(one).Due(f.Clock.Now));
        f.Submit = null;
        var done = await recovery.SweepAsync(1, 2, default);
        Assert.AreEqual(1, done.Jobs);
        Assert.AreEqual(1, done.Unresolved);
        CollectionAssert.AreEqual(new[] { ("one",0), ("two",0), ("two",0) }, f.Calls);
    }

    [TestMethod]
    public async Task InterruptedDispatchCountsOnceAtThePageLimitAndReceiptResumesIndependently()
    {
        var f = await InterruptedFanoutAsync("two");
        var scan = new Scan(f);
        var recovery = new TargetRecovery(scan, f, f, f, f.Coordinator(), f.Clock);

        Assert.AreEqual(new TargetRecoveryReceipt(1, 1, 1, 0, 1, false, false),
            await recovery.SweepAsync(1, 1, default));
        Assert.IsTrue(f.Rows.Values.Any(row => row.PendingAcceptedReceipt));
        Assert.AreEqual(new TargetRecoveryReceipt(1, 1, 1, 0, 1, false, true),
            await recovery.SweepAsync(1, 1, default));
        Assert.AreEqual(TargetState.Complete, f.Rows.Values.Single(row => row.Target.GroupAlias == "two").State);
        Assert.AreEqual(0, f.HistoryCalls);
        Assert.HasCount(2, f.Calls);
    }

    [TestMethod]
    [DataRow(true)]
    [DataRow(false)]
    public async Task InterruptedDispatchRequiresFreshAcknowledgmentAndConfirmedReceiptWrite(bool withdrawAcknowledgment)
    {
        var f = new Fixture { RefuseAckWrite = true };
        f.Submit = request => request.Target.GroupAlias == "one"
            ? new(DispatchSubmissionOutcome.ProvenBeforeSubmitFailure)
            : new(DispatchSubmissionOutcome.ProviderAccepted, request.Target.BindingSha256, Receipt);
        _ = await f.Coordinator().RunAsync(f.Command, default);
        var publishing = f.Intent;
        f.Intent = PublicationIntentTransitions.Acknowledge(publishing, Start);
        f.Clock.Now = Start.AddMinutes(7);
        f.Verified = false;
        f.RefuseAckWrite = !withdrawAcknowledgment;
        var scan = new Scan(f, () =>
        {
            if (withdrawAcknowledgment) f.Intent = publishing;
        });
        var recovery = new TargetRecovery(scan, f, f, f, f.Coordinator(), f.Clock);
        var pending = f.Rows.Values.Single(row => row.PendingAcceptedReceipt);

        var result = await recovery.SweepAsync(2, 1, default);
        Assert.AreEqual(new TargetRecoveryReceipt(2, 2, 1, 0, 1, false, true), result);
        Assert.AreEqual(pending, f.Rows[pending.Target.TargetKey]);
        Assert.AreEqual(0, f.HistoryCalls);
        Assert.HasCount(2, f.Calls);
    }

    private sealed class Scan(Fixture f, Action? nextPage = null) : ITargetRecoveryScan
    {
        private TargetRecoveryCursor? cursor;
        public Task<TargetRecoveryCursor?> ReadCursorAsync(CancellationToken token) => Task.FromResult(cursor);
        public Task<TargetRecoveryPage> ReadPageAsync(DateTimeOffset cutoff, string? continuation, int limit, CancellationToken token)
        {
            if (continuation is not null) nextPage?.Invoke();
            var keys = f.Rows.Values.Where(row => TargetRecoveryIndex.From(row).Due(cutoff))
                .Select(row => new TargetRecoveryKey(row.Target.JobId, row.Target.TargetKey))
                .OrderBy(key => key.TargetKey, StringComparer.Ordinal)
                .Where(key => string.CompareOrdinal(key.TargetKey, continuation) > 0).ToArray();
            return Task.FromResult(new TargetRecoveryPage(keys.Take(limit).ToArray(),
                keys.Length > limit ? keys[limit - 1].TargetKey : null));
        }
        public Task<bool> TryAdvanceAsync(TargetRecoveryCursor? expected, DateTimeOffset cutoff, string? continuation, CancellationToken token)
        {
            cursor = new TargetRecoveryCursor { Version = (expected?.Version ?? 0) + 1, ETag = "fixture", Continuation = continuation,
                Cutoff = continuation is null ? null : cutoff };
            return Task.FromResult(true);
        }
    }
}
