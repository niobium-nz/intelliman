using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class TargetDeliveryLedgerTests
{
    private static readonly DateTimeOffset Start = new(2026, 12, 25, 0, 0, 0, TimeSpan.Zero);
    private static readonly string Binding = new('a', 64);
    private static readonly string Receipt = new('b', 64);

    private static DispatchPostCommand Command(string post = "source-one", bool album = false)
        => DispatchPostCommand.Create("route", "revision", new RelayPost(new(SourceKind.WhatsApp, "source"), post,
            Start, Start, "identical content", album ? [new(new string('c', 64), "image/jpeg"), new(new string('d', 64), "image/png")] : []),
            [new("first", "sender"), new("second", "sender")]);

    private static TargetDeliveryState Claim(TargetDeliveryState state, string id, DateTimeOffset now)
    {
        var result = TargetDeliveryLedger.Admit(state, now, id);
        Assert.AreEqual(TargetAdmission.Claimed, result.Admission);
        return result.State;
    }

    [TestMethod]
    public void PartialFanoutSkipsCompletedTargetAndKeepsUnfinishedEligible()
    {
        DispatchPostCommand message = Command();
        FrozenTarget first = TargetDeliveryLedger.Freeze(message, message.Destinations[0], "sender", Binding);
        FrozenTarget second = TargetDeliveryLedger.Freeze(message, message.Destinations[1], "sender", Binding);
        TargetDeliveryState a = Claim(TargetDeliveryLedger.Initial(first), "one", Start);
        TargetDeliveryState b = Claim(TargetDeliveryLedger.Initial(second), "two", Start);
        a = TargetDeliveryLedger.Acknowledge(a, a.Version, "one", Start, Receipt);
        b = TargetDeliveryLedger.RefuseBeforeSubmit(b, b.Version, "two", Start);
        // Serialize and recreate both rows to exercise the persisted model shape.
        a = JsonSerializer.Deserialize<TargetDeliveryState>(JsonSerializer.Serialize(a))!;
        b = JsonSerializer.Deserialize<TargetDeliveryState>(JsonSerializer.Serialize(b))!;
        TargetDeliveryLedger.RequireSameSnapshot(a, first);
        Assert.AreEqual(TargetAdmission.Complete, TargetDeliveryLedger.Admit(a, Start, "three").Admission);
        Assert.AreEqual(TargetAdmission.Claimed, TargetDeliveryLedger.Admit(b, Start, "four").Admission);
        Assert.AreEqual(1, a.Receipts.Length);
        Assert.AreEqual(0, b.Receipts.Length);
    }

    [TestMethod]
    public void LegacyStateRetainsHistoricCapAndAdoptsDefaultAfterAttemptedProgress()
    {
        var cmd=Command();
        var target=TargetDeliveryLedger.Freeze(cmd,cmd.Destinations[0],"sender",Binding);
        var old=Claim(TargetDeliveryLedger.Initial(target),"legacy",Start);
        old=TargetDeliveryLedger.RefuseBeforeSubmit(old,old.Version,"legacy",Start);
        Assert.IsNull(old.RetryPolicy);
        Assert.IsNull(old.RetryNotBefore);
        Assert.AreEqual(3,old.AttemptLimit);
        Assert.IsTrue(TargetRecoveryIndex.From(old).Due(Start));
        var restored=JsonSerializer.Deserialize<TargetDeliveryState>(JsonSerializer.Serialize(old))!;
        var configured=new TargetRetryPolicy(9,1,2);
        var claim=TargetDeliveryLedger.Admit(restored,Start,"new",configured).State;
        Assert.AreEqual(TargetRetryPolicy.Default,claim.RetryPolicy);
        _=TargetDeliveryLedger.RequireTransition(restored,claim);
        var refused=TargetDeliveryLedger.RefuseBeforeSubmit(claim,claim.Version,"new",Start.AddSeconds(4));
        Assert.AreEqual(Start.AddSeconds(64),refused.RetryNotBefore);
        _=TargetDeliveryLedger.RequireTransition(claim,refused);
        Assert.AreEqual(TargetAdmission.RetryDeferred,TargetDeliveryLedger.Admit(refused,Start.AddSeconds(63),"too-soon",configured).Admission);
        Assert.AreEqual(TargetAdmission.Claimed,TargetDeliveryLedger.Admit(refused,Start.AddSeconds(64),"due",configured).Admission);
        Assert.AreEqual(configured,TargetDeliveryLedger.Admit(TargetDeliveryLedger.Initial(target),Start,"first",configured).State.RetryPolicy);
    }

    [TestMethod]
    public void PersistedDueIsBoundedToOwnedRefusalTimeAndPolicyCannotChangeOnClaim()
    {
        var cmd=Command();
        var target=TargetDeliveryLedger.Freeze(cmd,cmd.Destinations[0],"sender",Binding);
        var policy=new TargetRetryPolicy(2,5,10);
        var initial=TargetDeliveryLedger.Initial(target,policy);
        var claim=Claim(initial,"one",Start);
        var refused=TargetDeliveryLedger.RefuseBeforeSubmit(claim,claim.Version,"one",Start.AddSeconds(2));
        Assert.AreEqual(Start.AddSeconds(7),refused.RetryNotBefore);
        _=TargetDeliveryLedger.RequireTransition(claim,refused);
        Assert.ThrowsExactly<InvalidOperationException>(()=>TargetDeliveryLedger.RequireTransition(claim,refused with { RetryNotBefore=Start.AddSeconds(4) }));
        Assert.ThrowsExactly<InvalidOperationException>(()=>TargetDeliveryLedger.RequireTransition(claim,refused with { RetryNotBefore=Start.AddMinutes(2) }));
        Assert.ThrowsExactly<InvalidDataException>(()=>TargetDeliveryLedger.RequireTransition(claim,refused with { RetryNotBefore=null }));
        var next=Claim(refused,"two",Start.AddSeconds(7));
        Assert.ThrowsExactly<InvalidOperationException>(()=>TargetDeliveryLedger.RequireTransition(refused,next with { RetryPolicy=new(9,1,2) }));
        Assert.AreEqual(TimeSpan.FromSeconds(300),TargetRetryPolicy.Default.Delay(10));
        Assert.ThrowsExactly<ArgumentOutOfRangeException>(()=>new TargetRetryPolicy(0,1,2));
        Assert.ThrowsExactly<ArgumentOutOfRangeException>(()=>new TargetRetryPolicy(11,1,2));
        Assert.ThrowsExactly<ArgumentOutOfRangeException>(()=>new TargetRetryPolicy(3,31,30));
        Assert.ThrowsExactly<ArgumentOutOfRangeException>(()=>new TargetRetryPolicy(3,30,301));
    }

    [TestMethod]
    public void AlbumPersistsFirstImageBeforeSecondAndNeverRepeatsFirstOnRetry()
    {
        DispatchPostCommand message = Command(album: true);
        FrozenTarget target = TargetDeliveryLedger.Freeze(message, message.Destinations[0], "sender", Binding);
        Assert.AreEqual(TargetOperationKind.Image, target.Operations[0].Kind);
        Assert.AreNotEqual(target.Operations[0].TextSha256, target.Operations[1].TextSha256);
        TargetDeliveryState initial = Claim(TargetDeliveryLedger.Initial(target), "one", Start);
        TargetDeliveryState first = TargetDeliveryLedger.Acknowledge(initial, initial.Version, "one", Start, Receipt);
        TargetDeliveryState second = Claim(first, "two", Start);
        second = TargetDeliveryLedger.MarkUncertain(second, second.Version, "two", Start);
        Assert.AreEqual(TargetAdmission.NeedsHistory, TargetDeliveryLedger.Admit(second, Start.AddMinutes(2), "three").Admission);
        TargetDeliveryState retry = Claim(second, "three", Start.AddMinutes(6));
        Assert.AreEqual(1, retry.Index);
        Assert.AreEqual(1, retry.Receipts.Length);
        Assert.AreEqual(2, retry.Attempts);
    }

    [TestMethod]
    public void LostResultWithoutKnownProviderIdNeverProvesDeliveryByHistory()
    {
        DispatchPostCommand message = Command();
        TargetDeliveryState state = Claim(TargetDeliveryLedger.Initial(TargetDeliveryLedger.Freeze(message, message.Destinations[0], "sender", Binding)), "one", Start);
        TargetDeliveryState uncertain = TargetDeliveryLedger.MarkUncertain(state, state.Version, "one", Start);
        var request = TargetDeliveryLedger.HistoryRequest(uncertain, Start.AddMinutes(1));
        Assert.AreEqual(Start, request.FromInclusive);
        Assert.AreEqual(50, request.MaximumEntries);
        Assert.ThrowsExactly<InvalidOperationException>(() => TargetDeliveryLedger.Reconcile(uncertain, uncertain.Version, Start,
            new(HistoryStrength.ExactVerifiedIdentity, 1, Receipt)));
        TargetDeliveryState result = TargetDeliveryLedger.Reconcile(uncertain, uncertain.Version, Start.AddMinutes(1),
            new(HistoryStrength.Inconclusive, 50, null));
        Assert.AreEqual(uncertain.ReconcileUntil, result.ReconcileUntil);
        Assert.AreEqual(HistoryStrength.Inconclusive, result.LastHistory);
        Assert.AreEqual(TargetAdmission.Claimed, TargetDeliveryLedger.Admit(result, Start.AddMinutes(6), "two").Admission);
    }

    [TestMethod]
    public void VerifiedHistoryRequiresKnownExactIdentityAndCurrentVersion()
    {
        DispatchPostCommand message = Command();
        TargetDeliveryState state = Claim(TargetDeliveryLedger.Initial(TargetDeliveryLedger.Freeze(message, message.Destinations[0], "sender", Binding)), "one", Start);
        TargetDeliveryState uncertain = TargetDeliveryLedger.MarkUncertain(state, state.Version, "one", Start, Receipt);
        Assert.ThrowsExactly<InvalidOperationException>(() => TargetDeliveryLedger.Reconcile(uncertain, uncertain.Version, Start,
            new(HistoryStrength.ExactVerifiedIdentity, 1, Binding)));
        Assert.ThrowsExactly<InvalidOperationException>(() => TargetDeliveryLedger.Reconcile(uncertain, state.Version, Start,
            new(HistoryStrength.ExactVerifiedIdentity, 1, Receipt)));
        var complete = TargetDeliveryLedger.Reconcile(uncertain, uncertain.Version, Start,
            new(HistoryStrength.ExactVerifiedIdentity, 1, Receipt));
        Assert.AreEqual(TargetState.Complete, complete.State);
        Assert.IsTrue(complete.Receipts.Single().FromHistory);
    }

    [TestMethod]
    public void VerifiedDirectEvidenceSurvivesTheAttemptCapAndExpiredReconciliationWindow()
    {
        DispatchPostCommand command=Command();
        var target=TargetDeliveryLedger.Freeze(command,command.Destinations[0],"sender",Binding);
        var state=TargetDeliveryLedger.Initial(target);
        for(int i=0;i<DurableDispatchCoordinator.MaximumAttemptsPerOperation-1;i++)
        {
            var claim=Claim(state,"old-"+i,Start);
            state=TargetDeliveryLedger.RefuseBeforeSubmit(claim,claim.Version,claim.ClaimId!,Start);
        }
        var final=Claim(state,"accepted",Start);
        var evidence=TargetDeliveryLedger.PreserveAcceptedReceipt(final,final.Version,"accepted",Receipt);
        _=TargetDeliveryLedger.RequireTransition(final,evidence);
        evidence=JsonSerializer.Deserialize<TargetDeliveryState>(JsonSerializer.Serialize(evidence))!;
        Assert.IsTrue(evidence.PendingAcceptedReceipt);
        Assert.IsTrue(TargetRecoveryIndex.From(evidence).Due(Start.AddDays(1)));
        Assert.AreEqual(TargetAdmission.NeedsHistory,TargetDeliveryLedger.Admit(evidence,Start.AddDays(1),"must-not-send").Admission);
        Assert.ThrowsExactly<InvalidOperationException>(()=>TargetDeliveryLedger.HistoryRequest(evidence,Start));
        var complete=TargetDeliveryLedger.CompletePendingAcceptedReceipt(evidence);
        _=TargetDeliveryLedger.RequireTransition(evidence,complete);
        Assert.AreEqual(TargetState.Complete,complete.State);
        Assert.AreEqual(DurableDispatchCoordinator.MaximumAttemptsPerOperation,complete.Receipts.Single().Attempt);
        Assert.IsFalse(complete.Receipts.Single().FromHistory);
        Assert.IsFalse(complete.PendingAcceptedReceipt);
        Assert.IsFalse(TargetRecoveryIndex.From(complete).Due(Start.AddDays(1)));
    }

    [TestMethod]
    public void ExpiredClaimAndLateAckCannotSuppressNewAttempt()
    {
        DispatchPostCommand message = Command();
        TargetDeliveryState state = Claim(TargetDeliveryLedger.Initial(TargetDeliveryLedger.Freeze(message, message.Destinations[0], "sender", Binding)), "one", Start);
        Assert.AreEqual(TargetAdmission.Busy, TargetDeliveryLedger.Admit(state, Start, "two").Admission);
        var expired = TargetDeliveryLedger.Admit(state, Start.AddMinutes(1), "two");
        Assert.AreEqual(TargetAdmission.NeedsHistory, expired.Admission);
        Assert.AreEqual(TargetState.Uncertain, expired.State.State);
        var next = Claim(expired.State, "two", Start.AddMinutes(6));
        Assert.ThrowsExactly<InvalidOperationException>(() => TargetDeliveryLedger.Acknowledge(next, state.Version, "one", Start.AddMinutes(6), Receipt));
        Assert.ThrowsExactly<InvalidOperationException>(() => TargetDeliveryLedger.Acknowledge(state, state.Version, "one", Start.AddMinutes(1), Receipt));
    }

    [TestMethod]
    public void ManifestRefusesChangedLegacyAccountOrTargetBindingBeforeCreatingRows()
    {
        DispatchPostCommand legacy = DispatchPostCommand.Create("route", "revision", Command().Post, [new("first")]);
        FrozenDispatchPlan first = TargetDeliveryLedger.FreezePlan(legacy, "sender", [Binding]);
        FrozenDispatchPlan retry = TargetDeliveryLedger.FreezePlan(legacy, "sender", [Binding]);
        TargetDeliveryLedger.RequireSamePlan(first, retry);
        Assert.ThrowsExactly<InvalidOperationException>(() => TargetDeliveryLedger.RequireSamePlan(first,
            TargetDeliveryLedger.FreezePlan(legacy, "other", [Binding])));
        Assert.ThrowsExactly<InvalidOperationException>(() => TargetDeliveryLedger.RequireSamePlan(first,
            TargetDeliveryLedger.FreezePlan(legacy, "sender", [Receipt])));
    }

    [TestMethod]
    public void SameContentDoesNotCollapseDistinctSourcePostOrBindingChanges()
    {
        DispatchPostCommand one = Command();
        DispatchPostCommand two = Command("source-two");
        FrozenTarget a = TargetDeliveryLedger.Freeze(one, one.Destinations[0], "sender", Binding);
        FrozenTarget b = TargetDeliveryLedger.Freeze(two, two.Destinations[0], "sender", Binding);
        Assert.AreNotEqual(a.JobId, b.JobId);
        Assert.AreEqual(a.TargetKey, b.TargetKey);
        Assert.AreNotEqual(a.SnapshotSha256, b.SnapshotSha256);
        Assert.ThrowsExactly<InvalidOperationException>(() => TargetDeliveryLedger.RequireSameSnapshot(TargetDeliveryLedger.Initial(a),
            TargetDeliveryLedger.Freeze(one, one.Destinations[0], "sender", Receipt)));
        Assert.ThrowsExactly<InvalidOperationException>(() => TargetDeliveryLedger.Freeze(one, one.Destinations[0], "other", Binding));
    }
}
