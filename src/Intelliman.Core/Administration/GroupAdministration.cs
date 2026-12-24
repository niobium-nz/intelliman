using System.Collections.Immutable;
using System.Security.Cryptography;
using System.Text.Json;
using Intelliman.Contracts.Direct;

namespace Intelliman.Core.Administration;

public enum AdminOperation { ReadMembers, ReadPending, Approve, Remove }
public enum AdminRole { Member, Admin, SuperAdmin }
public enum AdminDecision { Eligible, AlreadyCompleted, Protected, PermissionDenied, NotPending, Accepted, Denied, Unknown }
public enum AdminAuditPhase { Planned, Submitting, Recorded }

public sealed record AdminActor(Guid TenantId, Guid SubjectId) { public override string ToString() => "AdminActor"; }
public sealed record AdminMember(string Id, string? VerifiedAlias, AdminRole Role) { public override string ToString() => "AdminMember"; }
public sealed record AdminScope(string Environment, string Revision, string AccountAlias, string GroupAlias,
    string GroupAddress, string SenderId, ImmutableArray<AdminActor> Operators,
    ImmutableArray<string> OwnerAdminIds) { public override string ToString() => "AdminScope"; }

// Trusted adapter assertions, never request body fields. Inventory must be complete,
// current and captured from the independently verified own runtime and exact group.
public sealed record AdminInventory(string Environment, string AccountAlias, string GroupAddress, string SenderId,
    DateTimeOffset ObservedAt, bool Complete, ImmutableArray<AdminMember> Members, ImmutableArray<string> Pending)
{ public override string ToString() => "AdminInventory"; }

public sealed record AdminCommand(Guid CommandId, string Environment, string Revision, string AccountAlias,
    string GroupAlias, AdminActor Actor, AdminOperation Operation, string Reason, ImmutableArray<string> ParticipantIds)
{ public override string ToString() => "AdminCommand"; }

public sealed record AdminTargetResult(string ParticipantId, AdminDecision Decision, string? ProviderId = null, int? StatusCode = null)
{ public override string ToString() => "AdminTargetResult"; }
public sealed record AdminProviderResult(string RequestedId, string? ProviderId, AdminDecision Decision, int? StatusCode)
{ public override string ToString() => "AdminProviderResult"; }
public sealed record AdminAudit(AdminCommand Command, string Fingerprint, string ScopeFingerprint, long Version,
    AdminAuditPhase Phase, DateTimeOffset RecordedAt, ImmutableArray<AdminTargetResult> Targets,
    DateTimeOffset? SubmittedAt = null, DateTimeOffset? CompletedAt = null, DateTimeOffset? SubmitUntil = null)
{ public override string ToString() => "AdminAudit"; }

public sealed record AdminPolicyStatus(int MinimumOwnerAdmins, int ConfiguredOwnerAdmins, int VerifiedOwnerAdmins,
    bool SenderAdminVerified, DateTimeOffset InventoryObservedAt);

// Durable implementation must use create-only command key (environment, command ID)
// and ETag/CAS for the exact audit version. No provider operation is part of this store.
public interface IGroupAdminAuditStore
{
    Task<AdminAudit?> ReadAsync(string environment, Guid commandId, CancellationToken token);
    Task<bool> TryCreateAsync(AdminAudit record, CancellationToken token);
    Task<bool> TryReplaceAsync(AdminAudit expected, AdminAudit replacement, CancellationToken token);
}

public static class GroupAdministration
{
    public const int MaximumBatch = 20;
    public const int MinimumOwnerAdmins = 2;
    private static readonly TimeSpan Freshness = TimeSpan.FromMinutes(1);
    private static readonly TimeSpan SubmissionWindow = TimeSpan.FromSeconds(30);
    public static TimeSpan ResultRecordingBudget => TimeSpan.FromSeconds(10);

    public static AdminPolicyStatus RequireQuery(AdminScope scope, AdminActor authenticatedActor, AdminOperation operation,
        AdminInventory inventory, DateTimeOffset now)
    {
        if (operation is not (AdminOperation.ReadMembers or AdminOperation.ReadPending))
            throw new ArgumentException("Expected a read operation.");
        _ = RequireAccess(scope, authenticatedActor, inventory, now);
        return new(MinimumOwnerAdmins, scope.OwnerAdminIds.Length, scope.OwnerAdminIds.Length, true, inventory.ObservedAt);
    }

    // Audit before any provider mutation; caller passes a verified authenticated actor,
    // never trusts the Actor field in a request or queued command by itself.
    public static AdminAudit Plan(AdminScope scope, AdminActor authenticatedActor, AdminCommand command,
        AdminInventory inventory, DateTimeOffset now)
    {
        ValidateCommand(scope, authenticatedActor, command);
        ImmutableArray<AdminTargetResult> targets;
        try
        {
            var members = RequireAccess(scope, authenticatedActor, inventory, now);
            targets = Evaluate(scope, command, inventory, members);
        }
        catch (InvalidOperationException)
        {
            targets = [.. command.ParticipantIds.Select(id => new AdminTargetResult(id, AdminDecision.PermissionDenied))];
        }
        return new(command, Fingerprint(command), ScopeFingerprint(scope), 0,
            targets.Any(t => t.Decision == AdminDecision.Eligible) ? AdminAuditPhase.Planned : AdminAuditPhase.Recorded,
            now, targets, CompletedAt: targets.Any(t => t.Decision == AdminDecision.Eligible) ? null : now);
    }

    // Read the existing audit on duplicate command ID before planning new work.
    // Return it as saved; unknown/submitting outcomes never authorize replay.
    public static void RequireSameCommand(AdminAudit saved, AdminCommand command, AdminActor authenticatedActor)
    {
        if (authenticatedActor != command.Actor || saved.Command.Environment != command.Environment
            || saved.Command.CommandId != command.CommandId || saved.Fingerprint != Fingerprint(command))
            throw new InvalidOperationException("Administration command identity conflict.");
    }

    // A command's opaque group binding and configured owner set are immutable
    // even when an alias/revision is unintentionally reused. Do not expose a
    // historical receipt through a different binding or act on its behalf.
    public static void RequireCurrentScope(AdminAudit saved, AdminScope scope, AdminActor actor)
    {
        ValidateCommand(scope, actor, saved.Command);
        RequireSameCommand(saved, saved.Command, actor);
        if (saved.ScopeFingerprint != ScopeFingerprint(scope))
            throw new InvalidOperationException("Administration audit scope differs.");
    }

    // A crashed or lost-response claim is never an invitation to resubmit.
    // Keep it visible while the original submission and result-write budgets
    // permit an in-flight caller to record a result; after both expire the
    // same authorized command can settle remaining eligible targets Unknown.
    public static AdminAudit? RecoverExpiredClaim(AdminAudit saved, AdminScope scope,
        AdminActor actor, DateTimeOffset now)
    {
        RequireCurrentScope(saved, scope, actor);
        if (saved.Phase != AdminAuditPhase.Submitting) return null;
        if (saved.SubmittedAt is not { } submitted || saved.SubmitUntil is not { } deadline
            || deadline <= submitted || deadline - submitted > SubmissionWindow || now.Offset != TimeSpan.Zero)
            throw new InvalidOperationException("Administration claim deadline invalid.");
        return now - deadline >= ResultRecordingBudget
            ? MarkUnknown(saved, saved.Version, now)
            : null;
    }

    // Must win durable CAS before the first external mutation. Re-evaluate live
    // permissions/owner inventory just before taking that claim. Already-completed
    // or protected outcomes cannot become eligible on this retry.
    public static AdminAudit Reserve(AdminAudit planned, long expectedVersion, AdminScope scope,
        AdminActor authenticatedActor, AdminInventory inventory, DateTimeOffset now)
    {
        if (planned.Phase != AdminAuditPhase.Planned || planned.Version != expectedVersion
            || planned.ScopeFingerprint != ScopeFingerprint(scope) || now < planned.RecordedAt)
            throw new InvalidOperationException("Stale or changed administration scope.");
        RequireSameCommand(planned, planned.Command, authenticatedActor);
        ValidateCommand(scope, authenticatedActor, planned.Command);
        ImmutableArray<AdminTargetResult> reevaluated;
        try
        {
            var members = RequireAccess(scope, authenticatedActor, inventory, now);
            reevaluated = Evaluate(scope, planned.Command, inventory, members);
        }
        catch (InvalidOperationException)
        {
            // A revoked permission, changed account, stale/incomplete inventory
            // or missing redundancy cannot authorize any planned mutation.
            reevaluated = [.. planned.Targets.Select(t => t with { Decision = AdminDecision.PermissionDenied })];
        }
        ImmutableArray<AdminTargetResult> results = [.. planned.Targets.Select((old, index) =>
            old.Decision == AdminDecision.Eligible ? reevaluated[index] : old)];
        bool submit = results.Any(t => t.Decision == AdminDecision.Eligible);
        return planned with { Version = checked(planned.Version + 1), Targets = results,
            Phase = submit ? AdminAuditPhase.Submitting : AdminAuditPhase.Recorded,
            SubmittedAt = submit ? now : null, CompletedAt = submit ? null : now,
            SubmitUntil = submit ? Min(now + SubmissionWindow, inventory.ObservedAt + Freshness) : null };
    }

    // Only the exact reserved operation IDs may be handed to the selected provider.
    public static ImmutableArray<string> SubmissionIds(AdminAudit claimed, DateTimeOffset now)
    {
        if (claimed.SubmittedAt == null || claimed.SubmitUntil == null || now < claimed.SubmittedAt || now >= claimed.SubmitUntil)
            throw new InvalidOperationException("Administration submission window expired.");
        return ClaimedIds(claimed);
    }

    private static ImmutableArray<string> ClaimedIds(AdminAudit claimed)
        => claimed.Phase == AdminAuditPhase.Submitting
            ? [.. claimed.Targets.Where(t => t.Decision == AdminDecision.Eligible).Select(t => t.ParticipantId)]
            : throw new InvalidOperationException("Administration has not been claimed.");

    private static DateTimeOffset Min(DateTimeOffset a, DateTimeOffset b) => a < b ? a : b;

    // Acceptance below is provider acknowledgement, not independent membership
    // readback. Missing/ambiguous evidence never becomes accepted.
    public static AdminAudit Record(AdminAudit claimed, long expectedVersion,
        IReadOnlyList<AdminProviderResult> provider, DateTimeOffset now)
    {
        if (claimed.Phase != AdminAuditPhase.Submitting || claimed.Version != expectedVersion
            || claimed.SubmittedAt == null || now < claimed.SubmittedAt)
            throw new InvalidOperationException("Stale administration claim.");
        ArgumentNullException.ThrowIfNull(provider);
        var expected = ClaimedIds(claimed);
        var rows = provider.Count <= MaximumBatch ? provider.ToArray() : [];
        bool foreign = provider.Count > MaximumBatch || rows.Any(r => r == null || !expected.Contains(r.RequestedId));
        ImmutableArray<AdminTargetResult> result = [.. claimed.Targets.Select(t =>
        {
            if (t.Decision != AdminDecision.Eligible)
                return t;
            AdminProviderResult[] matching = foreign ? [] : rows.Where(r => r.RequestedId == t.ParticipantId).ToArray();
            if (matching.Length != 1)
                return t with { Decision = AdminDecision.Unknown };
            AdminProviderResult row = matching[0];
            bool identity = row.ProviderId != null && ValidId(row.ProviderId)
                && MatchId(row.ProviderId) == MatchId(t.ParticipantId);
            if (identity && row.Decision == AdminDecision.Accepted && row.StatusCode == 200)
                return t with { Decision = AdminDecision.Accepted, ProviderId = row.ProviderId, StatusCode = row.StatusCode };
            // Request-wide 401/403 has no individual identity. It establishes
            // refusal, not the reason or membership state.
            if (row.Decision == AdminDecision.Denied && row.StatusCode is >= 400 and < 500
                && (identity || (row.ProviderId == null && row.StatusCode is 401 or 403)))
                return t with { Decision = AdminDecision.Denied, ProviderId = row.ProviderId, StatusCode = row.StatusCode };
            return t with { Decision = AdminDecision.Unknown };
        })];
        return claimed with { Version = checked(claimed.Version + 1), Phase = AdminAuditPhase.Recorded,
            Targets = result, CompletedAt = now };
    }

    // On crash/cancellation/ambiguous response, preserve the claimed operation,
    // record unknown after private reconciliation; never automatically resubmit.
    public static AdminAudit MarkUnknown(AdminAudit claimed, long expectedVersion, DateTimeOffset now)
        => Record(claimed, expectedVersion, [], now);

    private static ImmutableArray<AdminTargetResult> Evaluate(AdminScope scope, AdminCommand command,
        AdminInventory inventory, Dictionary<string, AdminMember> members)
    {
        var owners = scope.OwnerAdminIds.Select(id => members[MatchId(id)]).ToHashSet();
        AdminMember sender = members[MatchId(scope.SenderId)];
        HashSet<string> pending = inventory.Pending.Select(MatchId).ToHashSet(StringComparer.Ordinal);
        return [.. command.ParticipantIds.Select(id =>
        {
            string key = MatchId(id);
            members.TryGetValue(key, out var member);
            AdminDecision decision = command.Operation switch
            {
                AdminOperation.Remove when scope.OwnerAdminIds.Any(owner => MatchId(owner) == key)
                    || MatchId(scope.SenderId) == key || (member != null && (owners.Contains(member) || member == sender))
                    => AdminDecision.Protected,
                AdminOperation.Remove when member == null => AdminDecision.AlreadyCompleted,
                // Only the primary inventory identity may be submitted; a verified
                // alias protects the owner but is not a second mutation target.
                AdminOperation.Remove when MatchId(member.Id) != key => AdminDecision.Unknown,
                AdminOperation.Remove => AdminDecision.Eligible,
                AdminOperation.Approve when member != null => AdminDecision.AlreadyCompleted,
                AdminOperation.Approve when pending.Contains(key) => AdminDecision.Eligible,
                AdminOperation.Approve => AdminDecision.NotPending,
                _ => throw new InvalidOperationException("Unsupported administration operation.")
            };
            return new AdminTargetResult(id, decision);
        })];
    }

    private static Dictionary<string, AdminMember> RequireAccess(AdminScope scope, AdminActor actor,
        AdminInventory inventory, DateTimeOffset now)
    {
        ValidateScope(scope);
        if (!scope.Operators.Contains(actor) || !ValidId(inventory.SenderId) || inventory.Environment != scope.Environment
            || inventory.AccountAlias != scope.AccountAlias || inventory.GroupAddress != scope.GroupAddress
            || MatchId(inventory.SenderId) != MatchId(scope.SenderId) || !inventory.Complete
            || now.Offset != TimeSpan.Zero || inventory.ObservedAt.Offset != TimeSpan.Zero
            || inventory.ObservedAt > now || now - inventory.ObservedAt >= Freshness
            || inventory.Members.IsDefault || inventory.Pending.IsDefault)
            throw new InvalidOperationException("Administration access not verified.");
        Dictionary<string, AdminMember> members = new(StringComparer.Ordinal);
        foreach (var member in inventory.Members)
        {
            if (!ValidId(member.Id) || !Enum.IsDefined(member.Role)
                || !members.TryAdd(MatchId(member.Id), member))
                throw new InvalidOperationException("Ambiguous participant inventory.");
            if (member.VerifiedAlias != null && (!ValidId(member.VerifiedAlias)
                || (MatchId(member.VerifiedAlias) != MatchId(member.Id) && !members.TryAdd(MatchId(member.VerifiedAlias), member))))
                throw new InvalidOperationException("Ambiguous participant alias.");
        }
        if (inventory.Pending.Any(id => !ValidId(id)) || inventory.Pending.Select(MatchId).Distinct().Count() != inventory.Pending.Length)
            throw new InvalidOperationException("Ambiguous pending inventory.");
        if (!members.TryGetValue(MatchId(scope.SenderId), out var sender) || !IsAdmin(sender))
            throw new InvalidOperationException("Sender administrator permission is unavailable.");
        var owners = scope.OwnerAdminIds.Select(id => members.GetValueOrDefault(MatchId(id))).ToArray();
        if (owners.Any(o => o == null || !IsAdmin(o)) || owners.Distinct().Count() < MinimumOwnerAdmins
            || owners.Distinct().Count() != owners.Length)
            throw new InvalidOperationException("Owner administrator redundancy is not verified.");
        return members;
    }

    private static bool IsAdmin(AdminMember member) => member.Role is AdminRole.Admin or AdminRole.SuperAdmin;
    private static bool ValidId(string? id) => id != null && id.Length <= 64 && System.Text.RegularExpressions.Regex.IsMatch(id,
        @"\A[0-9]{1,32}@(lid|c\.us|s\.whatsapp\.net)\z");
    private static string MatchId(string id) => id.EndsWith("@s.whatsapp.net", StringComparison.Ordinal)
        ? id[..^"@s.whatsapp.net".Length] + "@c.us" : id;
    private static string Fingerprint(AdminCommand command) => Hash(command);
    private static string ScopeFingerprint(AdminScope scope) => Hash(scope);
    private static string Hash<T>(T value) => Convert.ToHexStringLower(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(value)));

    public static void ValidateConfiguredScope(AdminScope scope) => ValidateScope(scope);

    private static void ValidateScope(AdminScope scope)
    {
        if (scope.Environment is not ("TEST" or "PROD") || !ValidId(scope.SenderId)
            || !System.Text.RegularExpressions.Regex.IsMatch(scope.GroupAddress, @"\A[0-9]{1,32}(-[0-9]{1,32})?@g\.us\z")
            || scope.Operators.IsDefaultOrEmpty || scope.Operators.Any(a => a == null || a.TenantId == Guid.Empty || a.SubjectId == Guid.Empty)
            || scope.Operators.Distinct().Count() != scope.Operators.Length || scope.OwnerAdminIds.IsDefault
            || scope.OwnerAdminIds.Length < MinimumOwnerAdmins || scope.OwnerAdminIds.Any(id => !ValidId(id))
            || scope.OwnerAdminIds.Select(MatchId).Distinct().Count() != scope.OwnerAdminIds.Length)
            throw new InvalidOperationException("Invalid administration scope.");
        SourceIdentity.RequireAlias(scope.Revision);
        SourceIdentity.RequireAlias(scope.AccountAlias);
        SourceIdentity.RequireAlias(scope.GroupAlias);
    }

    private static void ValidateCommand(AdminScope scope, AdminActor actor, AdminCommand command)
    {
        ValidateScope(scope);
        if (actor != command.Actor || !scope.Operators.Contains(actor) || command.CommandId == Guid.Empty
            || command.Environment != scope.Environment || command.Revision != scope.Revision
            || command.AccountAlias != scope.AccountAlias || command.GroupAlias != scope.GroupAlias
            || command.Operation is not (AdminOperation.Approve or AdminOperation.Remove)
            || string.IsNullOrWhiteSpace(command.Reason) || command.Reason.Length > 512 || command.Reason.Any(char.IsControl)
            || command.ParticipantIds.IsDefaultOrEmpty || command.ParticipantIds.Length > MaximumBatch
            || command.ParticipantIds.Any(id => !ValidId(id))
            || command.ParticipantIds.Select(MatchId).Distinct().Count() != command.ParticipantIds.Length)
            throw new InvalidOperationException("Administration command not authorized.");
    }
}
