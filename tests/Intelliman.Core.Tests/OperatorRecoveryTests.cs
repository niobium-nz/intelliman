using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Core.Recovery;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class OperatorRecoveryTests
{
    private static readonly DateTimeOffset Now = new(2026, 12, 25, 0, 0, 0, TimeSpan.Zero);
    private static readonly RecoveryActor Actor = new(Guid.NewGuid(), Guid.NewGuid());
    private static readonly RecoveryScope Scope = new("TEST", RecoveryRole.Sender, "sender", [Actor], ["1-source"]);
    private static readonly string Receipt = new('e', 64);

    private static RecoveryJobObservation Observation()
    {
        DispatchPostCommand command = DispatchPostCommand.Create("route", "revision", new(new(SourceKind.WhatsApp, "source"),
            "fixture-post", Now, Now, "fixture", []), [new("one", "sender"), new("two", "sender")]);
        byte[] bytes = JsonSerializer.SerializeToUtf8Bytes(command, JsonSerializerOptions.Web);
        PublicationIntent publication = PublicationIntentTransitions.Create(command, bytes, Now);
        FrozenDispatchPlan plan = TargetDeliveryLedger.FreezePlan(command, "sender", [new string('a', 64), new string('b', 64)]);
        return new("TEST", publication, plan, [.. plan.Targets.Select(t => TargetDeliveryLedger.Initial(t) with { StoreETag = "fixture-etag" })], Now);
    }

    private static RecoveryAction Action(RecoveryActionKind kind, string? job = null, string? target = null)
        => new(Guid.NewGuid(), "TEST", "sender", Actor, kind, "controlled fixture", job, target);

    [TestMethod]
    public void AuthoritativeJobRowsDistinguishUnavailableAcceptedAndUncertainty()
    {
        var observed = Observation();
        Assert.AreEqual(RecoveryJobState.Pending, OperatorRecovery.InspectJob(Scope, Actor, observed, Now).State);
        Assert.AreEqual(RecoveryJobState.Unavailable, OperatorRecovery.InspectJob(Scope, Actor,
            observed with { Targets = [observed.Targets[0]] }, Now).State);
        Assert.AreEqual(RecoveryJobState.Unavailable, OperatorRecovery.InspectJob(Scope, Actor,
            observed with { Environment = "PROD" }, Now).State);
        Assert.ThrowsExactly<InvalidOperationException>(() => OperatorRecovery.InspectJob(Scope with { SourceKeys = ["1-other"] }, Actor, observed, Now));
        Assert.ThrowsExactly<InvalidOperationException>(() => OperatorRecovery.InspectJob(Scope, Actor with { SubjectId = Guid.NewGuid() }, observed, Now));
        var claim = TargetDeliveryLedger.Admit(observed.Targets[0], Now, "claim").State;
        var uncertain = TargetDeliveryLedger.MarkUncertain(claim, claim.Version, "claim", Now);
        Assert.AreEqual(RecoveryJobState.Uncertain, OperatorRecovery.InspectJob(Scope, Actor,
            observed with { Targets = [uncertain, observed.Targets[1]] }, Now).State);
        var done = observed.Targets.Select(t =>
        {
            var c = TargetDeliveryLedger.Admit(t, Now, "claim").State;
            return TargetDeliveryLedger.Acknowledge(c, c.Version, "claim", Now, Receipt);
        }).ToArray();
        Assert.AreEqual(RecoveryJobState.ProviderAccepted, OperatorRecovery.InspectJob(Scope, Actor,
            observed with { Targets = [.. done] }, Now).State);
    }

    [TestMethod]
    public void ExhaustedWorkAndUnmaterializedPublicationAreNotSuccessful()
    {
        var observed = Observation();
        Assert.AreEqual(RecoveryJobState.Pending, OperatorRecovery.InspectJob(Scope, Actor,
            observed with { Plan = null, Targets = [] }, Now).State);
        var exhausted = observed.Targets[0];
        for (int i = 0; i < DurableDispatchCoordinator.MaximumAttemptsPerOperation; i++)
        {
            var claim = TargetDeliveryLedger.Admit(exhausted, Now, Guid.NewGuid().ToString("N")).State;
            exhausted = TargetDeliveryLedger.RefuseBeforeSubmit(claim, claim.Version, claim.ClaimId!, Now);
        }
        Assert.AreEqual(RecoveryJobState.ActionRequired, OperatorRecovery.InspectJob(Scope, Actor,
            observed with { Targets = [exhausted, observed.Targets[1]] }, Now).State);
    }

    [TestMethod]
    public void PauseLinearizesNewAdmissionButExistingClaimCanComplete()
    {
        var job = Observation();
        RecoveryGate gate = new("TEST", "sender", 0, false) { StoreETag = "gate-0" };
        var permit = OperatorRecovery.Grant(Scope, gate, job, job.Targets[0], Guid.NewGuid(), Now)!.Value;
        Assert.IsTrue(OperatorRecovery.PermitsTargetClaim(permit.Permit, Scope, job.Targets[0], Now));
        var paused = OperatorRecovery.Apply(Scope, Actor, permit.Gate, Action(RecoveryActionKind.PauseAdmission), null, Now).Gate;
        Assert.IsTrue(paused.Paused);
        Assert.IsNull(OperatorRecovery.Grant(Scope, paused, job, job.Targets[1], Guid.NewGuid(), Now));
        var claimed = TargetDeliveryLedger.Admit(job.Targets[0], Now, "claim").State;
        Assert.IsTrue(OperatorRecovery.MayCompleteAdmitted(claimed, claimed.Version, "claim", Now));
        Assert.IsFalse(OperatorRecovery.PermitsTargetClaim(permit.Permit, Scope, job.Targets[0], Now.AddSeconds(20)));
        Assert.IsFalse(OperatorRecovery.PermitsTargetClaim(permit.Permit, Scope, job.Targets[1], Now));
    }

    [TestMethod]
    public void ResumeRetainsOriginalIdentityReplayIsExplicitAndAudited()
    {
        var job = Observation();
        var gate = new RecoveryGate("TEST", "sender", 0, true) { StoreETag = "etag" };
        var resume = Action(RecoveryActionKind.ResumeJob, job.Plan!.JobId, job.Targets[0].Target.TargetKey);
        var outcome = OperatorRecovery.Apply(Scope, Actor, gate, resume, job, Now);
        Assert.AreEqual(job.Plan.JobId, outcome.Audit.OriginalJobId);
        Assert.IsNull(outcome.Audit.NewReplayRequestId);
        Assert.IsTrue(outcome.Gate.Paused);
        OperatorRecovery.RequireSameAction(outcome.Audit, resume, Scope, Actor);
        Assert.ThrowsExactly<InvalidOperationException>(() => OperatorRecovery.RequireSameAction(outcome.Audit,
            resume with { Reason = "changed" }, Scope, Actor));
        var claim = TargetDeliveryLedger.Admit(job.Targets[0], Now, "a").State;
        var done = TargetDeliveryLedger.Acknowledge(claim, claim.Version, "a", Now, Receipt);
        var completeJob = job with { Targets = [done, job.Targets[1]] };
        Assert.ThrowsExactly<InvalidOperationException>(() => OperatorRecovery.Apply(Scope, Actor, gate, resume, completeJob, Now));
        var replay = Action(RecoveryActionKind.RequestReplay, job.Plan.JobId, done.Target.TargetKey);
        var recorded = OperatorRecovery.Apply(Scope, Actor, gate, replay, completeJob, Now).Audit;
        Assert.AreEqual(replay.ActionId, recorded.NewReplayRequestId);
        Assert.AreEqual(job.Plan.JobId, recorded.OriginalJobId);
        Assert.AreEqual(job.Plan.PlanSha256, recorded.FrozenPlanDigest);
        Assert.ThrowsExactly<InvalidOperationException>(() => OperatorRecovery.Apply(Scope, Actor, gate,
            replay, job with { Targets = [claim, job.Targets[1]] }, Now));
    }

    [TestMethod]
    public void SourceStatusUsesScopedActualRowsAndMissingReadIsUnavailable()
    {
        var post = new SourceObservation { Source = "1-source", Post = new string('a',64), ObservedAt = Now.AddMinutes(-5) };
        var observed = new RecoverySourceObservation("TEST", "1-source", Now, true, post, null);
        var result = OperatorRecovery.InspectSource(Scope, Actor, observed, Now);
        Assert.IsTrue(result.Available);
        Assert.AreEqual(post.ObservedAt, result.LastObservedAt);
        Assert.IsFalse(OperatorRecovery.InspectSource(Scope, Actor, observed with { StorageReadVerified = false }, Now).Available);
        Assert.IsNull(OperatorRecovery.InspectSource(Scope, Actor, observed with { LastPost = null }, Now).LastObservedAt);
        Assert.ThrowsExactly<InvalidOperationException>(() => OperatorRecovery.InspectSource(Scope, Actor, observed with { SourceKey = "1-other" }, Now));
    }

    [TestMethod]
    public void ScopedSessionStatusDoesNotTreatWrongOrStaleIdentityAsWorking()
    {
        var state = new RecoverySessionObservation("TEST", RecoveryRole.Sender, "sender", Now, true, RecoveryObservedSession.Working);
        Assert.AreEqual(RecoveryObservedSession.Working, OperatorRecovery.InspectSession(Scope, Actor, state, Now));
        Assert.AreEqual(RecoveryObservedSession.Unavailable, OperatorRecovery.InspectSession(Scope, Actor,
            state with { OwningIdentityVerified = false }, Now));
        Assert.AreEqual(RecoveryObservedSession.Unavailable, OperatorRecovery.InspectSession(Scope, Actor, state, Now.AddMinutes(1)));
        Assert.AreEqual(RecoveryObservedSession.Unavailable, OperatorRecovery.InspectSession(Scope, Actor,
            state with { Environment = "PROD" }, Now));
    }
}
