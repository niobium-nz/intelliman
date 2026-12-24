using System.Collections.Immutable;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Serialization;
using Intelliman.Contracts.Direct;

namespace Intelliman.Core.Direct;

public enum TargetOperationKind { Text, Image }
public enum TargetState { Ready, Claimed, Uncertain, Complete }
public enum HistoryStrength { Absent, Inconclusive, ExactVerifiedIdentity }
public enum TargetAdmission { Claimed, Busy, NeedsHistory, Complete, RetryDeferred, Exhausted }

public sealed record TargetOperation(TargetOperationKind Kind, string TextSha256, string? MediaSha256, string? ContentType);

public sealed record FrozenTarget(string JobId, string TargetKey, string SnapshotSha256, string AccountAlias,
    string GroupAlias, string BindingSha256, ImmutableArray<TargetOperation> Operations);

public sealed record FrozenDispatchPlan(string JobId, string PlanSha256, ImmutableArray<FrozenTarget> Targets,
    string PayloadSha256, int PayloadLength);

public sealed record TargetReceipt(int Index, int Attempt, string ProviderIdentitySha256, bool FromHistory, Guid? RepairId = null);
public sealed record TargetRepairClaim(Guid RepairId,string GrantFingerprint,int OperationIndex,int GrantedAttempt,long ExpectedVersion);

public sealed record TargetDeliveryState(FrozenTarget Target, long Version, TargetState State, int Index, int Attempts,
    string? ClaimId, DateTimeOffset? ClaimExpiresAt, DateTimeOffset? ReconcileUntil,
    string? PendingProviderIdentity, HistoryStrength? LastHistory, ImmutableArray<TargetReceipt> Receipts)
{
    // Populated by a real adapter on read; not a provider message identifier.
    public string? StoreETag { get; init; }
    public TargetRepairClaim? LastRepairClaim { get; init; }
    // Distinguish an authenticated direct acceptance from an identifier that
    // merely accompanied an ambiguous result. Omitted for existing legacy rows.
    [JsonIgnore(Condition=JsonIgnoreCondition.WhenWritingDefault)]
    public bool PendingAcceptedReceipt { get; init; }
    // Legacy rows omit both fields and retain the historic attempt limit and
    // immediate Ready projection until their next actual ordinary claim.
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public TargetRetryPolicy? RetryPolicy { get; init; }
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public DateTimeOffset? RetryNotBefore { get; init; }
    [JsonIgnore]
    public int AttemptLimit => RetryPolicy?.AttemptLimit ?? TargetRetryPolicy.DefaultAttemptLimit;
}

// Implement atomic create-if-absent and atomic replacement conditioned on the version AND
// provider ETag of the read state. Return false on conflict; never upsert on transport uncertainty.
// All calls are scoped to one target entity. No provider send or queue operation is part of the store.
public interface ITargetDeliveryStore
{
    Task<FrozenDispatchPlan?> ReadPlanAsync(string jobId, CancellationToken token);
    Task<bool> TryCreatePlanAsync(FrozenDispatchPlan plan, CancellationToken token);
    Task<TargetDeliveryState?> ReadAsync(string jobId, string targetKey, CancellationToken token);
    Task<bool> TryCreateAsync(TargetDeliveryState initial, CancellationToken token);
    Task<bool> TryReplaceAsync(TargetDeliveryState expected, TargetDeliveryState replacement, CancellationToken token);
}

public sealed record TargetHistoryRequest(FrozenTarget Target, int OperationIndex, string? ExpectedProviderIdentity,
    DateTimeOffset FromInclusive, DateTimeOffset Deadline, int MaximumEntries);
public sealed record TargetHistoryEvidence(HistoryStrength Strength, int InspectedEntries, string? ProviderIdentitySha256);

// Contract only. An implementation must verify the owning sender, group, bounded lookback,
// supported provider operation identity and current claim before returning exact evidence.
// A content/time match alone is never exact, and lack of history is allowed.
public interface ITargetHistory
{
    Task<TargetHistoryEvidence> ReadAsync(TargetHistoryRequest request, CancellationToken token);
}

public static class TargetDeliveryLedger
{
    public const int MaximumOperations = 16;
    public const int MaximumTargets = 32;
    public const int MaximumPayloadBytes = 1024 * 1024;
    public const int MaximumHistoryEntries = 50;
    private static readonly TimeSpan ClaimWindow = TimeSpan.FromMinutes(1);
    private static readonly TimeSpan ReconciliationWindow = TimeSpan.FromMinutes(5);

    // The caller must resolve the entire command under the active routing revision and
    // verify the existing account binding before freezing. The digest is not authorization.
    public static FrozenTarget Freeze(DispatchPostCommand command, DestinationReference destination,
        string accountAlias, string bindingSha256)
    {
        ArgumentNullException.ThrowIfNull(command);
        ArgumentNullException.ThrowIfNull(destination);
        SourceIdentity.RequireAlias(accountAlias);
        RequireDigest(bindingSha256);
        if (!command.Destinations.Contains(destination)
            || (destination.AccountAlias != null && destination.AccountAlias != accountAlias))
        {
            throw new InvalidOperationException("Target does not match the resolved command.");
        }

        if (command.Post.Media.Count > MaximumOperations)
        {
            throw new InvalidOperationException("Operation budget exceeded.");
        }

        ImmutableArray<TargetOperation> operations = command.Post.Media.Count == 0
            ? [new(TargetOperationKind.Text, Hash(command.Post.Text), null, null)]
            : [.. command.Post.Media.Select((image, index) =>
                new TargetOperation(TargetOperationKind.Image, Hash(index == 0 ? command.Post.Text : ""),
                    image.Sha256, image.ContentType))];
        string targetKey = Hash(new[] { accountAlias, destination.DestinationId });
        string snapshot = Hash(new { Schema = 1, command.SchemaVersion, command.JobId, command.RouteId,
            command.ConfigurationVersion, command.Post.Source, command.Post.PostKey, command.Post.CreatedAt,
            command.Post.Permalink, Destinations = command.Destinations, accountAlias, bindingSha256, targetKey, operations });
        return new(command.JobId, targetKey, snapshot, accountAlias, destination.DestinationId, bindingSha256, operations);
    }

    // Create-if-absent this immutable job-level manifest before creating ANY target
    // row. Otherwise a changed legacy account alias could create an unrelated target
    // row for the same job. Resolve every destination before calling this function.
    public static FrozenDispatchPlan FreezePlan(DispatchPostCommand command, string accountAlias,
        IReadOnlyList<string> orderedBindingDigests)
    {
        ArgumentNullException.ThrowIfNull(command);
        ArgumentNullException.ThrowIfNull(orderedBindingDigests);
        if (command.Destinations.Count > MaximumTargets || orderedBindingDigests.Count != command.Destinations.Count
            || orderedBindingDigests.Distinct(StringComparer.Ordinal).Count() != orderedBindingDigests.Count)
        {
            throw new InvalidOperationException("Invalid resolved target plan.");
        }
        ImmutableArray<FrozenTarget> targets = [.. command.Destinations.Select((destination, index) =>
            Freeze(command, destination, accountAlias, orderedBindingDigests[index]))];
        byte[] payload = JsonSerializer.SerializeToUtf8Bytes(command, JsonSerializerOptions.Web);
        if (payload.Length > MaximumPayloadBytes)
        {
            throw new InvalidOperationException("Dispatch payload exceeds its bound.");
        }
        string payloadDigest = Convert.ToHexStringLower(SHA256.HashData(payload));
        return new(command.JobId, PlanDigest(payloadDigest, targets), targets, payloadDigest, payload.Length);
    }

    public static DispatchPostCommand ValidatePayload(FrozenDispatchPlan plan, ReadOnlySpan<byte> payload)
    {
        ValidatePlan(plan);
        if (payload.Length != plan.PayloadLength || Convert.ToHexStringLower(SHA256.HashData(payload)) != plan.PayloadSha256)
            throw new InvalidDataException("Dispatch payload does not match the frozen manifest.");
        DispatchPostCommand command = JsonSerializer.Deserialize<DispatchPostCommand>(payload, JsonSerializerOptions.Web)
            ?? throw new InvalidDataException("Missing dispatch payload.");
        FrozenDispatchPlan expected = FreezePlan(command, plan.Targets[0].AccountAlias,
            plan.Targets.Select(t => t.BindingSha256).ToArray());
        RequireSamePlan(plan, expected);
        return command;
    }

    public static void ValidatePlan(FrozenDispatchPlan plan)
    {
        ArgumentNullException.ThrowIfNull(plan);
        RequireDigest(plan.JobId);
        RequireDigest(plan.PayloadSha256);
        if (plan.PayloadLength is < 1 or > MaximumPayloadBytes || plan.Targets.IsDefaultOrEmpty
            || plan.Targets.Length > MaximumTargets || plan.Targets.Any(t => t is null))
            throw new InvalidDataException("Invalid dispatch plan bounds.");
        foreach (FrozenTarget target in plan.Targets)
        {
            ValidateTarget(target);
            if (target.JobId != plan.JobId || target.AccountAlias != plan.Targets[0].AccountAlias
                || !target.Operations.SequenceEqual(plan.Targets[0].Operations))
                throw new InvalidDataException("Inconsistent dispatch plan.");
        }
        if (plan.Targets.Select(t => t.TargetKey).Distinct(StringComparer.Ordinal).Count() != plan.Targets.Length
            || plan.Targets.Select(t => t.BindingSha256).Distinct(StringComparer.Ordinal).Count() != plan.Targets.Length
            || plan.PlanSha256 != PlanDigest(plan.PayloadSha256, plan.Targets))
            throw new InvalidDataException("Invalid dispatch plan digest.");
    }

    private static string PlanDigest(string payloadDigest, ImmutableArray<FrozenTarget> targets)
        => Hash(new { payloadDigest, targets = targets.Select(t => t.SnapshotSha256).ToArray() });

    public static void ValidateTarget(FrozenTarget target)
    {
        RequireDigest(target.JobId);
        RequireDigest(target.SnapshotSha256);
        RequireDigest(target.BindingSha256);
        SourceIdentity.RequireAlias(target.AccountAlias);
        SourceIdentity.RequireAlias(target.GroupAlias);
        if (target.TargetKey != Hash(new[] { target.AccountAlias, target.GroupAlias })
            || target.Operations.IsDefaultOrEmpty || target.Operations.Length > MaximumOperations)
            throw new InvalidDataException("Invalid frozen target.");
        foreach (TargetOperation operation in target.Operations)
        {
            RequireDigest(operation.TextSha256);
            if (operation.Kind == TargetOperationKind.Image)
            {
                RequireDigest(operation.MediaSha256!);
                if (operation.ContentType is not ("image/jpeg" or "image/png"))
                    throw new InvalidDataException("Invalid image operation.");
            }
            else if (operation.Kind != TargetOperationKind.Text || target.Operations.Length != 1
                || operation.MediaSha256 != null || operation.ContentType != null)
                throw new InvalidDataException("Invalid text operation.");
        }
        if (target.Operations.Skip(1).Any(o => o.TextSha256 != Hash("")))
            throw new InvalidDataException("Invalid subsequent album caption.");
    }

    public static void ValidateState(TargetDeliveryState state)
    {
        ValidateTarget(state.Target);
        if (state.Version < 0 || state.Index < 0 || state.Index > state.Target.Operations.Length
            || state.Attempts < 0 || state.Receipts.IsDefault || state.Receipts.Length != state.Index
            || (state.LastHistory.HasValue && !Enum.IsDefined(state.LastHistory.Value)))
            throw new InvalidDataException("Invalid target state.");
        for (int i = 0; i < state.Receipts.Length; i++)
        {
            TargetReceipt receipt = state.Receipts[i];
            RequireDigest(receipt.ProviderIdentitySha256);
            if (receipt.Index != i || receipt.Attempt < 1 || receipt.RepairId == Guid.Empty)
                throw new InvalidDataException("Invalid operation receipt.");
        }
        if (state.LastRepairClaim is { } repair)
        {
            RequireDigest(repair.GrantFingerprint);
            if (repair.RepairId == Guid.Empty || repair.OperationIndex < 0 || repair.OperationIndex >= state.Target.Operations.Length
                || repair.OperationIndex > state.Index || repair.GrantedAttempt <= state.AttemptLimit
                || repair.ExpectedVersion < 0 || repair.ExpectedVersion >= state.Version
                || (repair.OperationIndex == state.Index && state.Attempts < repair.GrantedAttempt))
                throw new InvalidDataException("Invalid consumed repair claim.");
        }
        if (state.PendingProviderIdentity != null)
            RequireDigest(state.PendingProviderIdentity);
        if (state.PendingAcceptedReceipt && (state.State != TargetState.Uncertain
            || state.PendingProviderIdentity == null || state.LastHistory != null))
            throw new InvalidDataException("Verified acceptance must be preserved as exact pending receipt evidence.");
        if (state.RetryNotBefore is { } due && (due.Offset != TimeSpan.Zero || state.RetryPolicy == null
            || state.State != TargetState.Ready || state.Attempts == 0 || IsExhausted(state))
            || state.RetryPolicy != null && state.State == TargetState.Ready && state.Attempts > 0
            && !IsExhausted(state) && state.RetryNotBefore == null)
            throw new InvalidDataException("Invalid persisted target retry due time.");
        bool noClaim = state.ClaimId == null && state.ClaimExpiresAt == null;
        bool deadline = state.ReconcileUntil is { Offset: var offset } && offset == TimeSpan.Zero;
        bool valid = state.State switch
        {
            TargetState.Ready => noClaim && state.ReconcileUntil == null && state.PendingProviderIdentity == null,
            TargetState.Claimed => state.Attempts > 0 && state.ClaimId is { Length: > 0 and <= 128 }
                && state.ClaimExpiresAt is { Offset: var claimOffset } && claimOffset == TimeSpan.Zero
                && deadline && state.ReconcileUntil == state.ClaimExpiresAt + ReconciliationWindow
                && state.PendingProviderIdentity == null,
            TargetState.Uncertain => noClaim && deadline && state.Attempts > 0,
            TargetState.Complete => noClaim && state.ReconcileUntil == null && state.PendingProviderIdentity == null && state.Attempts == 0,
            _ => false
        };
        if (!valid || (state.State == TargetState.Complete) != (state.Index == state.Target.Operations.Length)
            || (state.Version == 0 && (state.Index != 0 || state.Attempts != 0 || state.State != TargetState.Ready)))
            throw new InvalidDataException("Invalid claim or completion state.");
    }

    public static void RequireSamePlan(FrozenDispatchPlan saved, FrozenDispatchPlan expected)
    {
        if (saved.JobId != expected.JobId || saved.PlanSha256 != expected.PlanSha256
            || saved.PayloadSha256 != expected.PayloadSha256 || saved.PayloadLength != expected.PayloadLength
            || saved.Targets.Length != expected.Targets.Length)
        {
            throw new InvalidOperationException("Frozen job manifest changed.");
        }
        for (int i = 0; i < saved.Targets.Length; i++)
        {
            RequireSameSnapshot(Initial(saved.Targets[i]), expected.Targets[i]);
        }
    }

    private static string Hash<T>(T value) => Convert.ToHexStringLower(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(value)));
    private static void RequireDigest(string value)
    {
        if (value is not { Length: 64 } || !value.All(char.IsAsciiHexDigitLower))
        {
            throw new ArgumentException("Expected a digest.");
        }
    }

    public static TargetDeliveryState Initial(FrozenTarget target, TargetRetryPolicy? policy = null)
    {
        ArgumentNullException.ThrowIfNull(target);
        return new TargetDeliveryState(target, 0, TargetState.Ready, 0, 0, null, null, null, null, null, []) { RetryPolicy = policy };
    }

    public static void RequireSameSnapshot(TargetDeliveryState saved, FrozenTarget expected)
    {
        if (saved.Target.JobId != expected.JobId || saved.Target.TargetKey != expected.TargetKey
            || saved.Target.SnapshotSha256 != expected.SnapshotSha256
            || !saved.Target.Operations.SequenceEqual(expected.Operations)
            || saved.Target.AccountAlias != expected.AccountAlias || saved.Target.GroupAlias != expected.GroupAlias
            || saved.Target.BindingSha256 != expected.BindingSha256)
        {
            throw new InvalidOperationException("Frozen target changed.");
        }
    }

    public static bool IsExhausted(TargetDeliveryState state) => state.Attempts >= state.AttemptLimit;

    // No provider submission before this transition wins a durable compare-exchange.
    // If a claim expires (even if no request was made), it is uncertain until the fixed deadline.
    public static (TargetAdmission Admission, TargetDeliveryState State) Admit(TargetDeliveryState current,
        DateTimeOffset now, string claimId, TargetRetryPolicy? policy = null)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(claimId);
        if (current.State == TargetState.Complete)
        {
            return (TargetAdmission.Complete, current);
        }
        // A directly verified acceptance is not a new send opportunity,
        // even once the ordinary uncertainty deadline or attempt cap passes.
        if (current.PendingAcceptedReceipt) return (TargetAdmission.NeedsHistory,current);
        if (current.State == TargetState.Claimed && now < current.ClaimExpiresAt)
        {
            return (TargetAdmission.Busy, current);
        }
        if (current.State is TargetState.Claimed or TargetState.Uncertain && now < current.ReconcileUntil)
        {
            return (TargetAdmission.NeedsHistory, current.State == TargetState.Uncertain ? current
                : current with { Version = checked(current.Version + 1), State = TargetState.Uncertain, ClaimId = null,
                    ClaimExpiresAt = null });
        }
        // A legacy row that has already made progress keeps the historic cap;
        // an untouched legacy row can adopt the configured policy. Persist the
        // selected snapshot on the same claim CAS. The no-policy overload
        // remains available for reconstructing historic transitions.
        var selected = current.RetryPolicy ?? (policy == null ? null : current.Version == 0 ? policy : TargetRetryPolicy.Default);
        if (current.Attempts >= (selected?.AttemptLimit ?? TargetRetryPolicy.DefaultAttemptLimit))
            return (TargetAdmission.Exhausted, current);
        if (current.RetryNotBefore is { } retryDue && now < retryDue)
            return (TargetAdmission.RetryDeferred, current);
        return (TargetAdmission.Claimed, Claim(current, now, claimId, selected));
    }

    private static TargetDeliveryState Claim(TargetDeliveryState current, DateTimeOffset now, string claimId, TargetRetryPolicy? policy)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(claimId);
        if (current.ClaimId == claimId || now.Offset != TimeSpan.Zero)
            throw new InvalidOperationException("A new attempt needs a new UTC claim identity.");
        return current with {
            Version = checked(current.Version + 1), State = TargetState.Claimed, Attempts = checked(current.Attempts + 1),
            ClaimId = claimId, ClaimExpiresAt = now + ClaimWindow, ReconcileUntil = now + ClaimWindow + ReconciliationWindow,
            PendingProviderIdentity = null, LastHistory = null, RetryNotBefore = null, RetryPolicy = policy
        };
    }

    // A deliberate same-operation repair may add exactly one attempt to an
    // exhausted Ready row. Do not reset attempts or receipts. The immutable
    // grant's actor/owner/evidence is verified by coordinator before CAS.
    public static TargetDeliveryState AdmitRepair(TargetDeliveryState current, DateTimeOffset now,
        string claimId, TargetRepairClaim repair)
    {
        ValidateState(current);
        RequireDigest(repair.GrantFingerprint);
        if (current.State != TargetState.Ready || !IsExhausted(current)
            || repair.RepairId == Guid.Empty || repair.RepairId == current.LastRepairClaim?.RepairId
            || repair.OperationIndex != current.Index || repair.GrantedAttempt != checked(current.Attempts + 1)
            || repair.ExpectedVersion != current.Version)
            throw new InvalidOperationException("Repair grant does not match exhausted operation.");
        return Claim(current, now, claimId, current.RetryPolicy ?? TargetRetryPolicy.Default) with { LastRepairClaim = repair };
    }

    // A direct response is accepted only by an adapter that has independently verified
    // the selected engine's response identity; no synthetic/content-derived identity is valid.
    public static TargetDeliveryState Acknowledge(TargetDeliveryState current, long claimVersion, string claimId,
        DateTimeOffset now, string providerIdentitySha256)
    {
        RequireClaim(current, claimVersion, claimId, now);
        RequireDigest(providerIdentitySha256);
        return CompleteOperation(current, providerIdentitySha256, false);
    }

    // Use only for a proven failure before provider submission. Any ambiguity after
    // submission, including cancellation or lost acknowledgement, must use MarkUncertain.
    public static TargetDeliveryState RefuseBeforeSubmit(TargetDeliveryState current, long claimVersion, string claimId, DateTimeOffset now)
    {
        RequireClaim(current, claimVersion, claimId, now);
        if (now.Offset != TimeSpan.Zero || now < current.ClaimExpiresAt!.Value - ClaimWindow)
            throw new InvalidOperationException("Refusal time is outside the owned claim.");
        DateTimeOffset? retryDue = current.RetryPolicy is { } policy && !IsExhausted(current)
            ? now + policy.Delay(current.Attempts) : null;
        return current with { Version = checked(current.Version + 1), State = TargetState.Ready,
            ClaimId = null, ClaimExpiresAt = null, ReconcileUntil = null, PendingProviderIdentity = null,
            RetryNotBefore = retryDue };
    }

    public static TargetDeliveryState MarkUncertain(TargetDeliveryState current, long claimVersion, string claimId,
        DateTimeOffset now, string? verifiedProviderIdentitySha256 = null)
    {
        RequireClaim(current, claimVersion, claimId, now);
        if (verifiedProviderIdentitySha256 != null)
        {
            RequireDigest(verifiedProviderIdentitySha256);
        }
        return current with { Version = checked(current.Version + 1), State = TargetState.Uncertain, ClaimId = null,
            ClaimExpiresAt = null, PendingProviderIdentity = verifiedProviderIdentitySha256 };
    }

    // Only the actual owning transport's verified ProviderAccepted receipt
    // may be preserved this way. The same exact claimed ETag must win CAS,
    // including if its time window elapsed but no new owner changed the row.
    // This does not extend ownership or permit another provider call.
    public static TargetDeliveryState PreserveAcceptedReceipt(TargetDeliveryState current,long claimVersion,
        string claimId,string providerIdentitySha256)
    {
        ValidateState(current);
        RequireDigest(providerIdentitySha256);
        if(current.State!=TargetState.Claimed || current.Version!=claimVersion || current.ClaimId!=claimId)
            throw new InvalidOperationException("Acceptance evidence does not match the original claim.");
        return current with {Version=checked(current.Version+1),State=TargetState.Uncertain,
            ClaimId=null,ClaimExpiresAt=null,PendingProviderIdentity=providerIdentitySha256,
            PendingAcceptedReceipt=true,LastHistory=null};
    }

    public static TargetDeliveryState CompletePendingAcceptedReceipt(TargetDeliveryState state)
    {
        ValidateState(state);
        if(!state.PendingAcceptedReceipt)throw new InvalidOperationException("No durable direct acceptance to complete.");
        return CompleteOperation(state,state.PendingProviderIdentity!,false);
    }

    public static TargetHistoryRequest HistoryRequest(TargetDeliveryState current, DateTimeOffset now)
    {
        if (current.PendingAcceptedReceipt || current.State != TargetState.Uncertain || current.ReconcileUntil is not { } deadline || now >= deadline)
        {
            throw new InvalidOperationException("History window unavailable.");
        }
        return new(current.Target, current.Index, current.PendingProviderIdentity, deadline - ClaimWindow - ReconciliationWindow,
            deadline, MaximumHistoryEntries);
    }

    public static TargetDeliveryState Reconcile(TargetDeliveryState current, long expectedVersion, DateTimeOffset now,
        TargetHistoryEvidence evidence)
    {
        _ = HistoryRequest(current, now);
        if (expectedVersion != current.Version || evidence.InspectedEntries is < 0 or > MaximumHistoryEntries
            || !Enum.IsDefined(evidence.Strength))
        {
            throw new InvalidOperationException("Stale or invalid history evidence.");
        }
        if (evidence.Strength == HistoryStrength.ExactVerifiedIdentity)
        {
            if (evidence.InspectedEntries == 0 || current.PendingProviderIdentity == null
                || evidence.ProviderIdentitySha256 != current.PendingProviderIdentity)
            {
                throw new InvalidOperationException("Exact history requires a matching known provider identity.");
            }
            return CompleteOperation(current, current.PendingProviderIdentity, true);
        }
        if (evidence.ProviderIdentitySha256 != null)
        {
            throw new InvalidOperationException("Unverified history must not supply an identity.");
        }
        return current with { Version = checked(current.Version + 1), LastHistory = evidence.Strength };
    }

    // The storage boundary rejects fabricated state jumps, even when a caller supplies
    // a valid old ETag. The caller still must establish real time and provider evidence.
    public static TargetDeliveryState RequireTransition(TargetDeliveryState expected, TargetDeliveryState replacement)
    {
        ValidateState(expected);
        ValidateState(replacement);
        RequireSameSnapshot(expected, replacement.Target);
        TargetDeliveryState? candidate = null;
        if (replacement.State == TargetState.Claimed && replacement.ClaimExpiresAt is { } expiry)
        {
            candidate = replacement.LastRepairClaim != expected.LastRepairClaim && replacement.LastRepairClaim is { } repair
                ? AdmitRepair(expected,expiry - ClaimWindow,replacement.ClaimId!,repair)
                : Admit(expected, expiry - ClaimWindow, replacement.ClaimId!, replacement.RetryPolicy).State;
        }
        else if (expected.State == TargetState.Claimed && expected.ClaimExpiresAt is { } previousExpiry)
        {
            DateTimeOffset beforeExpiry = previousExpiry - ClaimWindow;
            if (replacement.State == TargetState.Uncertain)
                candidate = replacement.PendingAcceptedReceipt
                    ? PreserveAcceptedReceipt(expected,expected.Version,expected.ClaimId!,replacement.PendingProviderIdentity!)
                    : MarkUncertain(expected, expected.Version, expected.ClaimId!, beforeExpiry,replacement.PendingProviderIdentity);
            else if (replacement.Index == expected.Index + 1)
                candidate = Acknowledge(expected, expected.Version, expected.ClaimId!, beforeExpiry,
                    replacement.Receipts[^1].ProviderIdentitySha256);
            else if (replacement.State == TargetState.Ready)
            {
                // Recover the actual refusal clock from the persisted due time
                // and immutable delay, and validate it lies within the old claim.
                var refusedAt = replacement.RetryNotBefore is { } retry && expected.RetryPolicy is { } policy
                    ? retry - policy.Delay(expected.Attempts) : beforeExpiry;
                candidate = RefuseBeforeSubmit(expected, expected.Version, expected.ClaimId!, refusedAt);
            }
        }
        else if (expected.State == TargetState.Uncertain && expected.ReconcileUntil is { } deadline)
        {
            DateTimeOffset beforeDeadline = deadline - ReconciliationWindow;
            if (replacement.Index == expected.Index + 1)
                candidate = expected.PendingAcceptedReceipt ? CompletePendingAcceptedReceipt(expected)
                    : Reconcile(expected, expected.Version, beforeDeadline,
                        new(HistoryStrength.ExactVerifiedIdentity, 1, replacement.Receipts[^1].ProviderIdentitySha256));
            else if (replacement.State == TargetState.Uncertain && replacement.LastHistory is { } strength)
                candidate = Reconcile(expected, expected.Version, beforeDeadline,
                    new(strength, 0, null));
        }
        if (candidate == null || replacement.Version != checked(expected.Version + 1)
            || !JsonSerializer.SerializeToUtf8Bytes(candidate).AsSpan().SequenceEqual(JsonSerializer.SerializeToUtf8Bytes(replacement)))
            throw new InvalidOperationException("Invalid target delivery transition.");
        return candidate;
    }

    private static void RequireClaim(TargetDeliveryState current, long version, string claimId, DateTimeOffset now)
    {
        if (current.State != TargetState.Claimed || current.Version != version || current.ClaimId != claimId
            || now >= current.ClaimExpiresAt)
        {
            throw new InvalidOperationException("Claim expired or superseded.");
        }
    }

    private static TargetDeliveryState CompleteOperation(TargetDeliveryState current, string identity, bool history)
    {
        int index = checked(current.Index + 1);
        return current with { Version = checked(current.Version + 1), Index = index,
            State = index == current.Target.Operations.Length ? TargetState.Complete : TargetState.Ready,
            Receipts = current.Receipts.Add(new(current.Index, current.Attempts, identity, history,
                current.LastRepairClaim is { } repair && repair.OperationIndex == current.Index
                    && repair.GrantedAttempt == current.Attempts ? repair.RepairId : null)),
            Attempts = 0, ClaimId = null, ClaimExpiresAt = null, ReconcileUntil = null, RetryNotBefore = null,
            PendingProviderIdentity = null, PendingAcceptedReceipt=false,
            LastHistory = history ? HistoryStrength.ExactVerifiedIdentity : null };
    }
}
