using System.Collections.Immutable;
using System.Security.Cryptography;
using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;

namespace Intelliman.Core.Recovery;

public enum RecoveryRole { Reader, Sender }
public enum RecoveryObservedSession { Unavailable, Stopped, Starting, Working, AuthenticationNeeded }
public enum RecoveryJobState { Unavailable, Pending, InFlight, Uncertain, ProviderAccepted, ActionRequired }
public enum RecoveryActionKind { PauseAdmission, ResumeAdmission, ResumeJob, RequestReplay }

public sealed record RecoveryActor(Guid TenantId, Guid SubjectId)
{ public override string ToString() => "RecoveryActor"; }
public sealed record RecoveryScope(string Environment, RecoveryRole Role, string AccountAlias,
    ImmutableArray<RecoveryActor> Operators, ImmutableArray<string> SourceKeys)
{ public override string ToString() => "RecoveryScope"; }

// Observations, never user-supplied claim fields. Actual provider identity/session
// ownership must have been verified by the role-specific adapter.
public sealed record RecoverySessionObservation(string Environment, RecoveryRole Role, string AccountAlias,
    DateTimeOffset ObservedAt, bool OwningIdentityVerified, RecoveryObservedSession State)
{ public override string ToString() => "RecoverySessionObservation"; }

public sealed record RecoveryJobObservation(string Environment, PublicationIntent? Publication, FrozenDispatchPlan? Plan,
    ImmutableArray<TargetDeliveryState> Targets, DateTimeOffset ObservedAt)
{ public override string ToString() => "RecoveryJobObservation"; }
public sealed record RecoverySourceObservation(string Environment, string SourceKey, DateTimeOffset ReadAt,
    bool StorageReadVerified, SourceObservation? LastPost, FacebookPollProgress? LastPagePoll);
public sealed record RecoverySourceStatus(bool Available, DateTimeOffset? LastObservedAt, bool? LastPostSkipped,
    DateTimeOffset? LastPagePollCompletedAt);
public sealed record RecoveryJobStatus(RecoveryJobState State, int TotalTargets, int CompletedTargets,
    int InFlightTargets, int UncertainTargets, int UnknownTargets, DateTimeOffset ObservedAt);

public sealed record RecoveryGate(string Environment, string AccountAlias, long Version, bool Paused = true)
{
    public string? StoreETag { get; init; }
    public override string ToString() => "RecoveryGate";
}

// A grant is admitted before pause by an atomic gate-version update+permit create.
// Only a successful target claim CAS with that one-time permit can start work.
public sealed record RecoveryPermit(string Environment, string AccountAlias, Guid PermitId, long GateVersion,
    string JobId, string TargetKey, long TargetVersion, string TargetETag, string SourceKey, DateTimeOffset GrantedAt, DateTimeOffset ExpiresAt)
{ public override string ToString() => "RecoveryPermit"; }

public sealed record RecoveryAction(Guid ActionId, string Environment, string AccountAlias, RecoveryActor Actor,
    RecoveryActionKind Kind, string Reason, string? JobId = null, string? TargetKey = null, string? ReplayEvidenceSha256 = null)
{ public override string ToString() => "RecoveryAction"; }
public sealed record RecoveryActionAudit(RecoveryAction Action, string Fingerprint, long GateVersion,
    DateTimeOffset RecordedAt, string? OriginalJobId, string? FrozenPlanDigest, Guid? NewReplayRequestId)
{ public override string ToString() => "RecoveryActionAudit"; }

// No Table/queue implementation yet. Atomically compare the actual gate ETag and
// create the permit/action in the same account partition, never claim cross-partition
// atomicity with TargetDeliveryState. Replay/resume consumers must deduplicate audit IDs.
public interface IRecoveryControlStore
{
    Task<bool> TryApplyAsync(RecoveryGate expected, RecoveryGate replacement, RecoveryActionAudit audit, CancellationToken token);
    Task<bool> TryGrantAsync(RecoveryGate expected, RecoveryGate replacement, RecoveryPermit permit, CancellationToken token);
}

public static class OperatorRecovery
{
    private static readonly TimeSpan Freshness = TimeSpan.FromMinutes(1);
    private static readonly TimeSpan PermitWindow = TimeSpan.FromSeconds(20);

    public static void Authorize(RecoveryScope scope, RecoveryActor actor)
    {
        ValidateScope(scope);
        if (!scope.Operators.Contains(actor))
            throw new InvalidOperationException("Recovery access denied.");
    }

    public static RecoveryObservedSession InspectSession(RecoveryScope scope, RecoveryActor actor,
        RecoverySessionObservation? observation, DateTimeOffset now)
    {
        Authorize(scope, actor);
        if (observation == null || !Matches(scope, observation) || !observation.OwningIdentityVerified
            || !Fresh(observation.ObservedAt, now) || !Enum.IsDefined(observation.State))
            return RecoveryObservedSession.Unavailable;
        return observation.State;
    }

    public static RecoverySourceStatus InspectSource(RecoveryScope scope, RecoveryActor actor,
        RecoverySourceObservation observation, DateTimeOffset now)
    {
        Authorize(scope, actor);
        if (observation.Environment != scope.Environment || !scope.SourceKeys.Contains(observation.SourceKey, StringComparer.Ordinal))
            throw new InvalidOperationException("Source outside recovery scope.");
        if (!observation.StorageReadVerified || !Fresh(observation.ReadAt, now))
            return new(false, null, null, null);
        if ((observation.LastPost is { } post && (post.Source != observation.SourceKey || post.ObservedAt > observation.ReadAt))
            || (observation.LastPagePoll is { } page && (page.Page != observation.SourceKey || page.Checkpoint != "latest"
                || page.CompletedAt > observation.ReadAt)))
            throw new InvalidOperationException("Source observation identity mismatch.");
        return new(true, observation.LastPost?.ObservedAt, observation.LastPost?.SkippedUnsupported, observation.LastPagePoll?.CompletedAt);
    }

    public static RecoveryJobStatus InspectJob(RecoveryScope scope, RecoveryActor actor,
        RecoveryJobObservation observation, DateTimeOffset now)
    {
        Authorize(scope, actor);
        return InspectJobCore(scope, observation, now);
    }

    private static RecoveryJobStatus InspectJobCore(RecoveryScope scope, RecoveryJobObservation observation, DateTimeOffset now)
    {
        if (scope.Role != RecoveryRole.Sender || observation.Environment != scope.Environment
            || !Fresh(observation.ObservedAt, now) || observation.Publication == null)
            return new(RecoveryJobState.Unavailable, 0, 0, 0, 0, 0, observation.ObservedAt);
        PublicationIntentTransitions.Validate(observation.Publication);
        if (!scope.SourceKeys.Contains(observation.Publication.Source, StringComparer.Ordinal))
            throw new InvalidOperationException("Job outside recovery scope.");
        if (observation.Plan == null)
            return new(observation.Publication.State == PublicationIntent.ActionRequired
                ? RecoveryJobState.ActionRequired : RecoveryJobState.Pending, 0, 0, 0, 0, 0, observation.ObservedAt);
        FrozenDispatchPlan plan = observation.Plan;
        TargetDeliveryLedger.ValidatePlan(plan);
        if (plan.JobId != observation.Publication.JobId || plan.PayloadSha256 != observation.Publication.PayloadSha256
            || plan.PayloadLength != observation.Publication.PayloadLength || plan.Targets.Any(t => t.AccountAlias != scope.AccountAlias)
            || observation.Targets.IsDefault || observation.Targets.Select(t => t.Target.TargetKey).Distinct().Count() != observation.Targets.Length)
            throw new InvalidOperationException("Job manifest is not verified in this scope.");
        int complete = 0, active = 0, uncertain = 0, requiresAction = 0;
        foreach (TargetDeliveryState state in observation.Targets)
        {
            TargetDeliveryLedger.ValidateState(state);
            FrozenTarget target = plan.Targets.SingleOrDefault(t => t.TargetKey == state.Target.TargetKey)
                ?? throw new InvalidOperationException("Unknown delivery target.");
            TargetDeliveryLedger.RequireSameSnapshot(state, target);
            if (state.StoreETag == null || state.StoreETag == "*")
                throw new InvalidOperationException("Target state is not authoritative.");
            if (state.State == TargetState.Complete) complete++;
            else if (TargetRequiresAction(state, now)) requiresAction++;
            else if (state.State == TargetState.Uncertain || (state.State == TargetState.Claimed && now >= state.ClaimExpiresAt)) uncertain++;
            else if (state.State == TargetState.Claimed) active++;
        }
        int unknown = plan.Targets.Length - observation.Targets.Length;
        RecoveryJobState result = unknown > 0 ? RecoveryJobState.Unavailable
            : complete == plan.Targets.Length ? RecoveryJobState.ProviderAccepted
            : observation.Publication.State == PublicationIntent.ActionRequired || requiresAction > 0 ? RecoveryJobState.ActionRequired
            : uncertain > 0 ? RecoveryJobState.Uncertain : active > 0 ? RecoveryJobState.InFlight : RecoveryJobState.Pending;
        return new(result, plan.Targets.Length, complete, active, uncertain, unknown, observation.ObservedAt);
    }

    public static bool TargetRequiresAction(TargetDeliveryState target, DateTimeOffset now)
        => !target.PendingAcceptedReceipt && target.State != TargetState.Complete && target.Attempts >= DurableDispatchCoordinator.MaximumAttemptsPerOperation
            && (target.State == TargetState.Ready || target.State is TargetState.Uncertain or TargetState.Claimed && now >= target.ReconcileUntil);

    public static (RecoveryGate Gate, RecoveryActionAudit Audit) Apply(RecoveryScope scope, RecoveryActor actor,
        RecoveryGate gate, RecoveryAction action, RecoveryJobObservation? observation, DateTimeOffset now)
    {
        Authorize(scope, actor);
        ValidateGate(scope, gate);
        if (actor != action.Actor || action.Environment != scope.Environment || action.AccountAlias != scope.AccountAlias
            || action.ActionId == Guid.Empty || !Enum.IsDefined(action.Kind) || string.IsNullOrWhiteSpace(action.Reason)
            || action.Reason.Length > 512 || action.Reason.Any(char.IsControl) || now.Offset != TimeSpan.Zero
            || action.ReplayEvidenceSha256 is { } replayEvidence && (action.Kind != RecoveryActionKind.RequestReplay
                || replayEvidence.Length != 64 || !replayEvidence.All(char.IsAsciiHexDigitLower)))
            throw new InvalidOperationException("Recovery action denied.");
        string? original = null, manifest = null;
        Guid? replay = null;
        bool paused = gate.Paused;
        if (action.Kind is RecoveryActionKind.PauseAdmission or RecoveryActionKind.ResumeAdmission)
        {
            if (action.JobId != null || action.TargetKey != null)
                throw new InvalidOperationException("Gate action cannot retarget a job.");
            paused = action.Kind == RecoveryActionKind.PauseAdmission;
        }
        else
        {
            if (observation == null || action.JobId == null || action.TargetKey == null)
                throw new InvalidOperationException("Select the existing job and target.");
            RecoveryJobStatus status = InspectJob(scope, actor, observation, now);
            if (status.State == RecoveryJobState.Unavailable || observation.Plan?.JobId != action.JobId)
                throw new InvalidOperationException("Job state unavailable.");
            var target = observation.Targets.SingleOrDefault(t => t.Target.TargetKey == action.TargetKey)
                ?? throw new InvalidOperationException("Target state unavailable.");
            if (target.State == TargetState.Claimed)
                throw new InvalidOperationException("Reconcile the outstanding claim first.");
            original = observation.Plan.JobId;
            manifest = observation.Plan.PlanSha256;
            if (action.Kind == RecoveryActionKind.ResumeJob)
            {
                if (target.State == TargetState.Complete)
                    throw new InvalidOperationException("Completed target cannot be resumed.");
                // The same delivery state and identity remain; pause still applies.
                // No new queue command or provider action is made here.
            }
            else
            {
                if (target.PendingAcceptedReceipt || target.State is not (TargetState.Complete or TargetState.Uncertain)
                    || (target.State == TargetState.Uncertain && now < target.ReconcileUntil))
                    throw new InvalidOperationException("Replay is a deliberate new request, not an ordinary resume.");
                replay = action.ActionId;
            }
        }
        var next = gate with { Version = checked(gate.Version + 1), Paused = paused };
        return (next, new(action, Fingerprint(action), next.Version, now, original, manifest, replay));
    }

    public static void RequireSameAction(RecoveryActionAudit audit, RecoveryAction action, RecoveryScope scope,
        RecoveryActor actor)
    {
        Authorize(scope, actor);
        if (action.Actor != actor || audit.Action.ActionId != action.ActionId || audit.Fingerprint != Fingerprint(action)
            || action.Environment != scope.Environment || action.AccountAlias != scope.AccountAlias)
            throw new InvalidOperationException("Recovery action identity conflict.");
    }

    public static (RecoveryGate Gate, RecoveryPermit Permit)? Grant(RecoveryScope scope, RecoveryGate gate,
        RecoveryJobObservation observation, TargetDeliveryState target, Guid permitId, DateTimeOffset now)
    {
        ValidateGate(scope, gate);
        TargetDeliveryLedger.ValidateState(target);
        RecoveryJobStatus status = InspectJobCore(scope, observation, now);
        if (status.State == RecoveryJobState.Unavailable || observation.Plan?.JobId != target.Target.JobId
            || !observation.Targets.Any(t => t.Target.TargetKey == target.Target.TargetKey && t.Version == target.Version
                && t.StoreETag == target.StoreETag && JsonSerializer.Serialize(t) == JsonSerializer.Serialize(target)))
            return null;
        if (gate.Paused || target.State != TargetState.Ready || target.Target.AccountAlias != scope.AccountAlias
            || target.StoreETag == null || target.StoreETag == "*" || permitId == Guid.Empty || now.Offset != TimeSpan.Zero)
            return null;
        var next = gate with { Version = checked(gate.Version + 1) };
        return (next, new(scope.Environment, gate.AccountAlias, permitId, next.Version, target.Target.JobId,
            target.Target.TargetKey, target.Version, target.StoreETag, observation.Publication!.Source, now, now + PermitWindow));
    }

    public static bool PermitsTargetClaim(RecoveryPermit permit, RecoveryScope scope, TargetDeliveryState target, DateTimeOffset now)
        => permit.Environment == scope.Environment && permit.AccountAlias == scope.AccountAlias
            && target.Target.AccountAlias == scope.AccountAlias && target.Target.JobId == permit.JobId
            && target.Target.TargetKey == permit.TargetKey && target.Version == permit.TargetVersion && target.StoreETag == permit.TargetETag
            && scope.Role == RecoveryRole.Sender && scope.SourceKeys.Contains(permit.SourceKey, StringComparer.Ordinal)
            && target.State == TargetState.Ready && now.Offset == TimeSpan.Zero && now >= permit.GrantedAt && now < permit.ExpiresAt;

    // Existing target claim completion does not re-read the pause gate. It still
    // requires the authoritative current per-target claim/version in #20.
    public static bool MayCompleteAdmitted(TargetDeliveryState target, long claimVersion, string claimId, DateTimeOffset now)
        => target.State == TargetState.Claimed && target.Version == claimVersion && target.ClaimId == claimId
            && now.Offset == TimeSpan.Zero && now < target.ClaimExpiresAt;

    internal static bool Matches(RecoveryScope scope, RecoverySessionObservation observation)
        => scope.Environment == observation.Environment && scope.Role == observation.Role && scope.AccountAlias == observation.AccountAlias;
    internal static bool Fresh(DateTimeOffset observed, DateTimeOffset now)
        => observed.Offset == TimeSpan.Zero && now.Offset == TimeSpan.Zero && observed <= now && now - observed < Freshness;

    private static string Fingerprint(RecoveryAction action)
        => Convert.ToHexStringLower(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(action)));

    private static void ValidateGate(RecoveryScope scope, RecoveryGate gate)
    {
        ValidateScope(scope);
        if (scope.Role != RecoveryRole.Sender || scope.Environment != gate.Environment || scope.AccountAlias != gate.AccountAlias || gate.Version < 0 || string.IsNullOrWhiteSpace(gate.StoreETag) || gate.StoreETag == "*")
            throw new InvalidOperationException("Wrong recovery gate.");
    }

    private static void ValidateScope(RecoveryScope scope)
    {
        if (scope.Environment is not ("TEST" or "PROD") || !Enum.IsDefined(scope.Role) || scope.Operators.IsDefaultOrEmpty
            || scope.Operators.Any(a => a.TenantId == Guid.Empty || a.SubjectId == Guid.Empty) || scope.SourceKeys.IsDefault)
            throw new InvalidOperationException("Invalid recovery scope.");
        SourceIdentity.RequireAlias(scope.AccountAlias);
    }
}
