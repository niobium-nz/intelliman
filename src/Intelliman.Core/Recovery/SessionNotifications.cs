using System.Collections.Immutable;
using System.Security.Cryptography;
using System.Text.Json;

namespace Intelliman.Core.Recovery;

public enum SessionNoticeKind { AuthenticationNeeded, AuthenticationRecovered, MaintenanceReminder }
public enum SessionNoticeState { Ready, Claimed, HandedOff, Uncertain, Exhausted }

public sealed record SessionMonitor(string Environment, RecoveryRole Role, string AccountAlias, long Version,
    long IncidentSequence, bool AuthenticationIncidentOpen, RecoveryObservedSession LastObservedState,
    DateTimeOffset? LastObservedAt, string? PolicyRevision = null, long? LastReminderSlot = null)
{
    public string? StoreETag { get; init; }
    public override string ToString() => "SessionMonitor";
}

// Configured service-maintenance cadence, never a provider authentication expiry.
public sealed record SessionMaintenancePolicy(string Revision, DateTimeOffset AnchorUtc, int IntervalDays);
public sealed record SessionNotice(string NoticeId, string Environment, RecoveryRole Role, string AccountAlias,
    SessionNoticeKind Kind, long IncidentSequence, RecoveryObservedSession ObservedState, DateTimeOffset? ObservedAt,
    DateTimeOffset? PolicyDueAt, DateTimeOffset CreatedAt, DateTimeOffset ExpiresAt, SessionNoticeState State,
    long Version, int Attempts, DateTimeOffset NextAttemptAt, Guid? ClaimId = null, DateTimeOffset? ClaimExpiresAt = null,
    string? HandoffReceiptDigest = null, DateTimeOffset? ClaimedAt = null)
{
    public string? StoreETag { get; init; }
    public override string ToString() => "SessionNotice";
}

// Same scoped account partition: monitor compare-and-swap and new deterministic
// notice rows create-only in one Table transaction. Dedupe known intent IDs;
// on unclear writes point-read to recover, never generate new incident IDs.
public interface ISessionNoticeStore
{
    Task<SessionMonitor?> ReadMonitorAsync(RecoveryScope scope, CancellationToken token);
    Task<SessionNotice?> ReadNoticeAsync(RecoveryScope scope, string noticeId, CancellationToken token);
    Task<bool> TryObserveAsync(SessionMonitor expected, SessionMonitor replacement, IReadOnlyList<SessionNotice> intents, CancellationToken token);
    Task<bool> TryReplaceNoticeAsync(SessionNotice expected, SessionNotice replacement, CancellationToken token);
}

// Future adapter uses the configured independent Niobium.Notification service
// and the stable notice ID as its handoff correlation/dedup key. No email send here.
public interface ISessionNoticeHandoff
{
    Task<string?> HandoffAsync(SessionNotice durableClaim, CancellationToken token);
}

public static class SessionNotifications
{
    private const int MaximumAttempts = 3;
    private static readonly TimeSpan NoticeLifetime = TimeSpan.FromDays(2);
    private static readonly TimeSpan ClaimWindow = TimeSpan.FromMinutes(1);

    public static (SessionMonitor Monitor, ImmutableArray<SessionNotice> Intents) Observe(RecoveryScope scope,
        SessionMonitor monitor, RecoverySessionObservation? observation, SessionMaintenancePolicy? maintenance,
        DateTimeOffset now)
    {
        if (scope.Environment is not ("TEST" or "PROD") || !Enum.IsDefined(scope.Role)
            || scope.Environment != monitor.Environment || scope.Role != monitor.Role || scope.AccountAlias != monitor.AccountAlias
            || now.Offset != TimeSpan.Zero || monitor.Version < 0 || monitor.IncidentSequence < 0
            || monitor.LastObservedAt > now)
            throw new InvalidOperationException("Invalid session-monitor scope or clock.");
        var current = monitor;
        List<SessionNotice> intents = [];
        if (observation != null && OperatorRecovery.Matches(scope, observation)
            && OperatorRecovery.Fresh(observation.ObservedAt, now)
            && Enum.IsDefined(observation.State) && (monitor.LastObservedAt == null || observation.ObservedAt > monitor.LastObservedAt))
        {
            var state = observation.OwningIdentityVerified ? observation.State : RecoveryObservedSession.Unavailable;
            current = current with { LastObservedAt = observation.ObservedAt, LastObservedState = state };
            if (state == RecoveryObservedSession.AuthenticationNeeded && !monitor.AuthenticationIncidentOpen)
            {
                current = current with { AuthenticationIncidentOpen = true, IncidentSequence = checked(monitor.IncidentSequence + 1) };
                intents.Add(Create(current, SessionNoticeKind.AuthenticationNeeded, now));
            }
            else if (state == RecoveryObservedSession.Working && monitor.AuthenticationIncidentOpen)
            {
                current = current with { AuthenticationIncidentOpen = false };
                intents.Add(Create(current, SessionNoticeKind.AuthenticationRecovered, now));
            }
        }
        // Unavailable, paused/stopped, starting or contradictory identity evidence
        // never opens/closes an authentication incident by inference.
        if (maintenance != null)
        {
            ValidatePolicy(maintenance);
            if (now >= maintenance.AnchorUtc)
            {
                long slot = (long)((now - maintenance.AnchorUtc).TotalDays / maintenance.IntervalDays);
                if (current.PolicyRevision != maintenance.Revision || current.LastReminderSlot == null || slot > current.LastReminderSlot)
                {
                    current = current with { PolicyRevision = maintenance.Revision, LastReminderSlot = slot };
                    DateTimeOffset due = maintenance.AnchorUtc.AddDays(checked(slot * maintenance.IntervalDays));
                    intents.Add(Create(current, SessionNoticeKind.MaintenanceReminder, now, due, maintenance.Revision, slot));
                }
            }
        }
        bool changed = current != monitor;
        return (changed ? current with { Version = checked(monitor.Version + 1) } : monitor, [.. intents]);
    }

    private static SessionNotice Create(SessionMonitor monitor, SessionNoticeKind kind, DateTimeOffset now,
        DateTimeOffset? due = null, string? policyRevision = null, long? slot = null)
    {
        string id = Hash(new { Schema = 1, monitor.Environment, monitor.Role, monitor.AccountAlias, kind,
            Incident = kind == SessionNoticeKind.MaintenanceReminder ? 0 : monitor.IncidentSequence, policyRevision, slot });
        bool fresh = monitor.LastObservedAt is { } timestamp && OperatorRecovery.Fresh(timestamp, now);
        return new(id, monitor.Environment, monitor.Role, monitor.AccountAlias, kind, monitor.IncidentSequence,
            fresh ? monitor.LastObservedState : RecoveryObservedSession.Unavailable, fresh ? monitor.LastObservedAt : null,
            due, now, now + NoticeLifetime, SessionNoticeState.Ready, 0, 0, now);
    }

    private static void ValidatePolicy(SessionMaintenancePolicy policy)
    {
        Intelliman.Contracts.Direct.SourceIdentity.RequireAlias(policy.Revision);
        if (policy.AnchorUtc.Offset != TimeSpan.Zero || policy.AnchorUtc == default || policy.IntervalDays is < 1 or > 365)
            throw new ArgumentException("Invalid configured session maintenance cadence.");
    }

    // Return unchanged while a live claim exists. A crashed claim becomes uncertain,
    // not silently ready; claim expiry does not establish a failed Notification call.
    public static SessionNotice Advance(SessionNotice notice, Guid claimId, DateTimeOffset now)
    {
        if (now.Offset != TimeSpan.Zero || now < notice.CreatedAt)
            throw new ArgumentException("Invalid notification clock.");
        if (notice.State == SessionNoticeState.Claimed && now >= notice.ClaimExpiresAt)
            return notice with { Version = checked(notice.Version + 1), State = SessionNoticeState.Uncertain,
                ClaimId = null, ClaimExpiresAt = null, ClaimedAt = null };
        if (notice.State != SessionNoticeState.Ready)
            return notice;
        if (now >= notice.ExpiresAt || notice.Attempts >= MaximumAttempts)
            return notice with { Version = checked(notice.Version + 1), State = SessionNoticeState.Exhausted };
        if (now < notice.NextAttemptAt)
            return notice;
        if (claimId == Guid.Empty)
            throw new ArgumentException("Expected a fresh notification claim.");
        return notice with { Version = checked(notice.Version + 1), State = SessionNoticeState.Claimed,
            Attempts = checked(notice.Attempts + 1), ClaimId = claimId, ClaimExpiresAt = Min(now + ClaimWindow, notice.ExpiresAt), ClaimedAt = now };
    }

    public static SessionNotice RefuseBeforeHandoff(SessionNotice current, long version, Guid claimId, DateTimeOffset now)
    {
        RequireClaim(current, version, claimId, now);
        DateTimeOffset next = now + TimeSpan.FromMinutes(current.Attempts);
        return current with { Version = checked(current.Version + 1),
            State = current.Attempts >= MaximumAttempts || next >= current.ExpiresAt ? SessionNoticeState.Exhausted : SessionNoticeState.Ready,
            NextAttemptAt = next, ClaimId = null, ClaimExpiresAt = null, ClaimedAt = null };
    }

    public static SessionNotice Acknowledge(SessionNotice current, long version, Guid claimId, DateTimeOffset now, string receiptDigest)
    {
        RequireClaim(current, version, claimId, now);
        return HandedOff(current, receiptDigest);
    }

    public static SessionNotice MarkUncertain(SessionNotice current, long version, Guid claimId, DateTimeOffset now)
    {
        RequireClaim(current, version, claimId, now);
        return current with { Version = checked(current.Version + 1), State = SessionNoticeState.Uncertain,
            ClaimId = null, ClaimExpiresAt = null, ClaimedAt = null };
    }

    // An independent downstream readback must correlate the actual stable notice
    // ID. A hash-looking string by itself is not proof. No automatic uncertain resend.
    public static SessionNotice ConfirmReadback(SessionNotice current, long expectedVersion, string verifiedNoticeId, string receiptDigest)
    {
        if (current.State != SessionNoticeState.Uncertain || current.Version != expectedVersion || current.NoticeId != verifiedNoticeId)
            throw new InvalidOperationException("Notification readback is not correlated.");
        return HandedOff(current, receiptDigest);
    }

    private static SessionNotice HandedOff(SessionNotice current, string receiptDigest)
    {
        if (receiptDigest is not { Length: 64 } || !receiptDigest.All(char.IsAsciiHexDigitLower))
            throw new ArgumentException("Expected a verified notification handoff receipt digest.");
        return current with { Version = checked(current.Version + 1), State = SessionNoticeState.HandedOff,
            ClaimId = null, ClaimExpiresAt = null, ClaimedAt = null, HandoffReceiptDigest = receiptDigest };
    }

    private static void RequireClaim(SessionNotice current, long version, Guid claimId, DateTimeOffset now)
    {
        if (current.State != SessionNoticeState.Claimed || current.Version != version || current.ClaimId != claimId
            || now.Offset != TimeSpan.Zero || current.ClaimedAt == null || now >= current.ClaimExpiresAt || now < current.ClaimedAt)
            throw new InvalidOperationException("Notification claim expired or superseded.");
    }

    private static string Hash<T>(T data) => Convert.ToHexStringLower(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(data)));
    private static DateTimeOffset Min(DateTimeOffset a, DateTimeOffset b) => a < b ? a : b;
}

// Operates solely on the durable store. Claim readback must be exact and obtain
// the actual replacement ETag before authority can be returned to a handoff runner.
public sealed class SessionNoticeCoordinator(ISessionNoticeStore store)
{
    public async Task<SessionMonitor?> ObserveAsync(RecoveryScope scope, RecoverySessionObservation? observation,
        SessionMaintenancePolicy? maintenance, DateTimeOffset now, CancellationToken token)
    {
        var current = await store.ReadMonitorAsync(scope, token)
            ?? throw new InvalidDataException("Session monitor is not provisioned.");
        RequireTag(current.StoreETag);
        var (next, intents) = SessionNotifications.Observe(scope, current, observation, maintenance, now);
        if (next == current)
            return current;
        // A previously recorded maintenance revision/slot can become current again
        // after configuration rollback. Its deterministic notice already owns the
        // intent; do not re-add or reset it, or its duplicate would roll back an
        // unrelated authentication transition in the same Table transaction.
        List<SessionNotice> newIntents = [];
        foreach (var intent in intents)
        {
            if (intent.Kind == SessionNoticeKind.MaintenanceReminder)
            {
                var prior = await store.ReadNoticeAsync(scope, intent.NoticeId, token);
                if (prior != null)
                {
                    RequireTag(prior.StoreETag);
                    if (prior.NoticeId != intent.NoticeId || prior.Environment != scope.Environment
                        || prior.Role != scope.Role || prior.AccountAlias != scope.AccountAlias
                        || prior.Kind != SessionNoticeKind.MaintenanceReminder
                        || prior.PolicyDueAt != intent.PolicyDueAt)
                        throw new InvalidDataException("Existing maintenance notice ownership differs.");
                    // This immutable create-only identity remains in custody even if
                    // already claimed, handed off, uncertain or exhausted. The actual
                    // current monitor ETag still guards the remaining atomic writes.
                    continue;
                }
            }
            newIntents.Add(intent);
        }
        if (!await store.TryObserveAsync(current, next, newIntents, token))
            return null;
        return await store.ReadMonitorAsync(scope, token);
    }

    public async Task<SessionNotice?> TryClaimAsync(RecoveryScope scope, string noticeId, Guid claimId,
        DateTimeOffset now, CancellationToken token)
    {
        var current = await store.ReadNoticeAsync(scope, noticeId, token);
        if (current == null)
            return null;
        RequireTag(current.StoreETag);
        if (current.Environment != scope.Environment || current.Role != scope.Role || current.AccountAlias != scope.AccountAlias
            || current.NoticeId != noticeId)
            throw new InvalidDataException("Session notice outside scope.");
        var next = SessionNotifications.Advance(current, claimId, now);
        if (next == current)
            return null;
        if (!await store.TryReplaceNoticeAsync(current, next, token) || next.State != SessionNoticeState.Claimed)
            return null;
        var confirmed = await store.ReadNoticeAsync(scope, noticeId, token);
        if (confirmed == null || confirmed.StoreETag == current.StoreETag || string.IsNullOrWhiteSpace(confirmed.StoreETag)
            || confirmed.StoreETag == "*" || confirmed with { StoreETag = null } != next with { StoreETag = null })
            return null;
        return confirmed;
    }

    private static void RequireTag(string? value)
    {
        if (string.IsNullOrWhiteSpace(value) || value == "*")
            throw new InvalidDataException("Session notice requires conditional storage evidence.");
    }
}
