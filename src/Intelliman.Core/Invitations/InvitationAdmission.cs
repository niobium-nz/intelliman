using System.Collections.Immutable;
using System.Security.Cryptography;
using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Invitations;

namespace Intelliman.Core.Invitations;

public enum InviteMode { ExistingLink, NativeRecipientInvite }
public enum InviteState { Ready, Submitting, Accepted, Disabled, Unauthorized, Ambiguous, UnknownDestination,
    Repointed, Expired, PolicyRefused, ProviderRefused, RateLimited, AlreadyMember, InvalidContact, OptedOut, Unknown }
public enum InviteContactState { VerifiedNonMember, VerifiedMember, Invalid, Uncertain }
public enum InviteProviderDecision { Accepted, Refused, Unknown }
public enum InviteReserveStatus { Reserved, Conflict, RateLimited }

public sealed record InviteBinding(string AccountAlias, string DestinationId, string BindingDigest,
    string? ExistingLinkDigest, bool Enabled, InviteMode Mode)
{ public override string ToString() => "InviteBinding"; }

// Trusted config, not user JSON. No raw group ID or invite URL in this model.
public sealed record InvitationPolicy(string Environment, ImmutableArray<InviteBinding> Bindings,
    ImmutableArray<(string Producer, string Account, string Destination)> Producers,
    bool Enabled = false, int ProducerHourlyLimit = 5, int GroupHourlyLimit = 5)
{ public override string ToString() => "InvitationPolicy"; }

// Verified by trusted upstream authorization service before admission; never a
// caller-asserted boolean. The consent identifies the exact owner-enabled binding.
public sealed record InvitationConsent(string Environment, string Producer, string RecipientCommitment,
    string BindingDigest, string ConsentReference, DateTimeOffset VerifiedAt, DateTimeOffset ExpiresAt,
    bool AuthorizedToInvite, bool ExplicitConsent, bool OptedOut)
{ public override string ToString() => "InvitationConsent"; }

public sealed record InvitationRuntimeProof(string Environment, string AccountAlias, string BindingDigest,
    string? ExistingLinkDigest, string RecipientCommitment, DateTimeOffset ObservedAt, bool OwningSenderVerified,
    bool CanInvite, InviteContactState Contact, bool TemporarilyUnavailable = false)
{ public override string ToString() => "InvitationRuntimeProof"; }

public sealed record InvitationAudit(string Environment, Guid CommandId, string Producer, string RequestCommitment,
    string RecipientCommitment, string KeyVersion, InviteBinding? Binding, string? ConsentReference,
    DateTimeOffset CreatedAt, DateTimeOffset ExpiresAt, InviteState State, long Version, int Attempts,
    int PreflightDeferrals, DateTimeOffset? SubmitUntil = null, string? ProviderReceiptDigest = null, DateTimeOffset? ClaimedAt = null)
{
    // Actual storage token from a point read, never synthesized from Version.
    public string? StoreETag { get; init; }
    public override string ToString() => "InvitationAudit";
}

// Durable store contract: all writes are create-only or compare-and-swap on the
// actual read ETag + model version. Reserve also charges both quotas atomically in
// the same environment partition; a conflict is NOT authority to submit.
public interface IInvitationAuditStore
{
    Task<InvitationAudit?> ReadAsync(string environment, Guid commandId, CancellationToken token);
    Task<bool> TryCreateAsync(InvitationAudit initial, CancellationToken token);
    Task<bool> TryReplaceAsync(InvitationAudit expected, InvitationAudit replacement, CancellationToken token);
    Task<InviteReserveStatus> TryReserveAsync(InvitationAudit expected, InvitationAudit claimed,
        DateTimeOffset utcHour, int producerLimit, int groupLimit, CancellationToken token);
}

// Future adapter: one verified private invite operation only. The adapter owns
// fixed message construction and private contact/link resolution. It receives no
// arbitrary group address, caller copy, or batch, and must not add a participant.
public interface IPrivateInvitationProvider
{
    Task<InvitationProviderResult> SubmitOnceAsync(InviteWhatsAppGroupMemberCommand command,
        InvitationAudit claimed, CancellationToken token);
}

public sealed record InvitationProviderResult(InviteProviderDecision Decision, string? ReceiptDigest)
{ public override string ToString() => "InvitationProviderResult"; }

public sealed class InvitationAdmission
{
    private const int MaximumPreflightDeferrals = 2;
    private static readonly TimeSpan Freshness = TimeSpan.FromSeconds(30);
    internal static readonly TimeSpan FinalRecordBudget = TimeSpan.FromSeconds(10);
    private readonly byte[] key;
    private readonly string keyVersion;

    public InvitationAdmission(ReadOnlySpan<byte> commitmentKey, string keyVersion)
    {
        if (commitmentKey.Length < 32)
            throw new ArgumentException("Expected a protected invitation commitment key.");
        this.key = commitmentKey.ToArray();
        this.keyVersion = SourceIdentity.RequireAlias(keyVersion);
    }

    // A secret-key commitment avoids publishing a brute-forceable plain number hash.
    // The key/version is environment private, retained while audit records remain.
    public string RecipientCommitment(string environment, InviteWhatsAppGroupMemberCommand command)
        => Commit(new[] { "invitation-recipient-v1", environment, command.MobileNumber });

    private string RequestCommitment(string environment, string producer, InviteWhatsAppGroupMemberCommand command)
        => Commit(new { Schema = "invitation-request-v1", environment, producer, command });

    private string Commit<T>(T value) => Convert.ToHexStringLower(HMACSHA256.HashData(key, JsonSerializer.SerializeToUtf8Bytes(value)));
    private static bool Digest(string? value) => value is { Length: 64 } && value.All(char.IsAsciiHexDigitLower);

    public InvitationAudit Capture(InvitationPolicy policy, string authenticatedProducer,
        InviteWhatsAppGroupMemberCommand command, InvitationConsent? consent, DateTimeOffset now)
    {
        ValidatePolicy(policy);
        SourceIdentity.RequireAlias(authenticatedProducer);
        if (now.Offset != TimeSpan.Zero)
            throw new ArgumentException("Expected UTC clock.");
        string recipient = RecipientCommitment(policy.Environment, command);
        var matches = Resolve(policy, command);
        InviteBinding? binding = matches.Length == 1 ? matches[0] : null;
        InviteState state = !policy.Enabled ? InviteState.Disabled
            : now < command.CreatedAt || now >= command.ExpiresAt ? InviteState.Expired
            : !policy.Producers.Any(p => p.Producer == authenticatedProducer) ? InviteState.Unauthorized
            : matches.Length > 1 ? InviteState.Ambiguous
            : binding == null ? InviteState.UnknownDestination
            : !binding.Enabled || binding.Mode != InviteMode.ExistingLink || !Digest(binding.ExistingLinkDigest) ? InviteState.PolicyRefused
            : !Allowed(policy, authenticatedProducer, binding) ? InviteState.Unauthorized
            : ConsentState(consent, policy.Environment, authenticatedProducer, recipient, binding, now);
        DateTimeOffset expiry = state == InviteState.Ready && consent!.ExpiresAt < command.ExpiresAt
            ? consent.ExpiresAt : command.ExpiresAt;
        return new(policy.Environment, command.CommandId, authenticatedProducer,
            RequestCommitment(policy.Environment, authenticatedProducer, command), recipient, keyVersion,
            binding, state == InviteState.Ready ? consent!.ConsentReference : null,
            now, expiry, state, 0, 0, 0);
    }

    public void RequireSameCommand(InvitationAudit saved, string environment, string authenticatedProducer,
        InviteWhatsAppGroupMemberCommand command)
    {
        if (saved.Environment != environment || saved.CommandId != command.CommandId
            || saved.Producer != authenticatedProducer || saved.KeyVersion != keyVersion
            || saved.RequestCommitment != RequestCommitment(environment, authenticatedProducer, command)
            || saved.RecipientCommitment != RecipientCommitment(environment, command))
            throw new InvalidOperationException("Invitation command identity conflict.");
    }

    // A deferred command can outlive its original grant or group binding. Decide
    // these refusals locally before consulting the issuer and again at reservation.
    internal static InviteState? ScopeRefusal(InvitationAudit current, InvitationPolicy policy,
        string authenticatedProducer, InviteWhatsAppGroupMemberCommand command, DateTimeOffset now)
    {
        if (!policy.Enabled) return InviteState.Disabled;
        if (now >= current.ExpiresAt) return InviteState.Expired;
        var matches = Resolve(policy, command);
        if (matches.Length != 1 || matches[0] != current.Binding) return InviteState.Repointed;
        if (!Allowed(policy, authenticatedProducer, matches[0])) return InviteState.Unauthorized;
        return null;
    }

    // Provider preflight is read-only and must finish before attempting quota reservation.
    // A changed binding or consent cannot be replaced under the same command ID.
    public InvitationAudit Prepare(InvitationAudit current, long expectedVersion, InvitationPolicy policy,
        string authenticatedProducer, InviteWhatsAppGroupMemberCommand command, InvitationConsent? consent,
        InvitationRuntimeProof? proof, DateTimeOffset now)
    {
        ValidatePolicy(policy);
        RequireSameCommand(current, policy.Environment, authenticatedProducer, command);
        if (current.State != InviteState.Ready || current.Version != expectedVersion || current.Attempts != 0
            || now.Offset != TimeSpan.Zero || now < current.CreatedAt)
            throw new InvalidOperationException("Invitation is not eligible for a new claim.");
        InviteState state = AdmitState();
        if (state == InviteState.Ready) // only bounded, proven pre-submit deferral
        {
            return current with { Version = checked(current.Version + 1), PreflightDeferrals = current.PreflightDeferrals + 1 };
        }
        if (state == InviteState.Submitting)
        {
            return current with { Version = checked(current.Version + 1), State = state, Attempts = 1,
                SubmitUntil = Min(Min(now + Freshness, proof!.ObservedAt + Freshness),
                    Min(current.ExpiresAt, consent!.ExpiresAt)), ClaimedAt = now };
        }
        return current with { Version = checked(current.Version + 1), State = state };

        InviteState AdmitState()
        {
            if (ScopeRefusal(current, policy, authenticatedProducer, command, now) is { } refusal)
                return refusal;
            InviteBinding binding = current.Binding!;
            InviteState consentState = ConsentState(consent, policy.Environment, authenticatedProducer,
                current.RecipientCommitment, binding, now);
            if (consentState != InviteState.Ready) return consentState;
            if (consent!.ConsentReference != current.ConsentReference) return InviteState.Unauthorized;
            if (proof == null || proof.TemporarilyUnavailable)
                return current.PreflightDeferrals < MaximumPreflightDeferrals ? InviteState.Ready : InviteState.Unknown;
            if (proof.Environment != policy.Environment || proof.AccountAlias != binding.AccountAlias || proof.BindingDigest != binding.BindingDigest
                || proof.ExistingLinkDigest != binding.ExistingLinkDigest || proof.RecipientCommitment != current.RecipientCommitment
                || proof.ObservedAt.Offset != TimeSpan.Zero || proof.ObservedAt > now || now - proof.ObservedAt >= Freshness
                || !proof.OwningSenderVerified || !proof.CanInvite)
                return InviteState.PolicyRefused;
            return proof.Contact switch
            {
                InviteContactState.VerifiedMember => InviteState.AlreadyMember,
                InviteContactState.Invalid => InviteState.InvalidContact,
                InviteContactState.VerifiedNonMember => InviteState.Submitting,
                _ => InviteState.Unknown
            };
        }
    }

    public static void RequireSubmission(InvitationAudit claimed, DateTimeOffset now)
    {
        if (claimed.State != InviteState.Submitting || claimed.Attempts != 1 || claimed.SubmitUntil == null || claimed.ClaimedAt == null
            || now.Offset != TimeSpan.Zero || now < claimed.ClaimedAt || now >= claimed.SubmitUntil)
            throw new InvalidOperationException("Invitation submission authority expired or absent.");
    }

    public static InvitationAudit Record(InvitationAudit claimed, long expectedVersion, InvitationProviderResult result)
    {
        if (claimed.State != InviteState.Submitting || claimed.Attempts != 1 || claimed.Version != expectedVersion)
            throw new InvalidOperationException("Stale invitation result.");
        InviteState state = result.Decision switch
        {
            InviteProviderDecision.Accepted when Digest(result.ReceiptDigest) => InviteState.Accepted,
            InviteProviderDecision.Refused when result.ReceiptDigest == null => InviteState.ProviderRefused,
            _ => InviteState.Unknown
        };
        return claimed with { Version = checked(claimed.Version + 1), State = state,
            ProviderReceiptDigest = state == InviteState.Accepted ? result.ReceiptDigest : null, SubmitUntil = null };
    }

    private static InviteState ConsentState(InvitationConsent? consent, string environment, string producer,
        string recipient, InviteBinding binding, DateTimeOffset now)
    {
        if (consent == null || consent.Environment != environment || consent.Producer != producer
            || consent.RecipientCommitment != recipient || consent.BindingDigest != binding.BindingDigest
            || !Digest(consent.ConsentReference) || consent.VerifiedAt == default || consent.VerifiedAt.Offset != TimeSpan.Zero
            || consent.ExpiresAt.Offset != TimeSpan.Zero || consent.VerifiedAt > now || consent.ExpiresAt <= now
            || !consent.AuthorizedToInvite)
            return InviteState.Unauthorized;
        return consent.OptedOut ? InviteState.OptedOut : consent.ExplicitConsent ? InviteState.Ready : InviteState.Unauthorized;
    }

    private static InviteBinding[] Resolve(InvitationPolicy policy, InviteWhatsAppGroupMemberCommand command)
        => policy.Bindings.Where(b => b.DestinationId == command.DestinationId
            && (command.AccountAlias == null || b.AccountAlias == command.AccountAlias)).ToArray();

    private static bool Allowed(InvitationPolicy policy, string producer, InviteBinding binding)
        => policy.Producers.Contains((producer, binding.AccountAlias, binding.DestinationId));

    private static DateTimeOffset Min(DateTimeOffset a, DateTimeOffset b) => a < b ? a : b;

    private static void ValidatePolicy(InvitationPolicy policy)
    {
        if (policy.Environment is not ("TEST" or "PROD") || policy.Bindings.IsDefault || policy.Producers.IsDefault
            || policy.ProducerHourlyLimit is < 1 or > 20 || policy.GroupHourlyLimit is < 1 or > 20
            || policy.Bindings.Any(b => b == null || !Digest(b.BindingDigest)
                || (b.ExistingLinkDigest != null && !Digest(b.ExistingLinkDigest)) || !Enum.IsDefined(b.Mode))
            || policy.Bindings.Select(b => (b.AccountAlias, b.DestinationId)).Distinct().Count() != policy.Bindings.Length)
            throw new InvalidOperationException("Invalid invitation policy.");
        foreach (var binding in policy.Bindings)
        {
            SourceIdentity.RequireAlias(binding.AccountAlias);
            SourceIdentity.RequireAlias(binding.DestinationId);
        }
        foreach (var grant in policy.Producers)
        {
            SourceIdentity.RequireAlias(grant.Producer);
            SourceIdentity.RequireAlias(grant.Account);
            SourceIdentity.RequireAlias(grant.Destination);
        }
    }
}

// Only a confirmed winning reservation may be handed to a future provider
// runner. An existing Submitting row is never returned as fresh authority.
public sealed class InvitationCoordinator(InvitationAdmission admission, IInvitationAuditStore store)
{
    public async Task<InvitationAudit> CaptureAsync(InvitationPolicy policy, string authenticatedProducer,
        InviteWhatsAppGroupMemberCommand command, InvitationConsent? consent, DateTimeOffset now, CancellationToken token)
    {
        var existing = await FindAsync(policy, authenticatedProducer, command, token);
        return existing ?? await CreateAsync(policy, authenticatedProducer, command, consent, now, token);
    }

    internal async Task<InvitationAudit?> FindAsync(InvitationPolicy policy, string authenticatedProducer,
        InviteWhatsAppGroupMemberCommand command, CancellationToken token)
    {
        var existing = await store.ReadAsync(policy.Environment, command.CommandId, token);
        if (existing != null)
            admission.RequireSameCommand(existing, policy.Environment, authenticatedProducer, command);
        return existing;
    }

    // The caller may already have checked for an existing audit. Conditional
    // create and the exact winner verification still handle a concurrent first delivery.
    internal async Task<InvitationAudit> CreateAsync(InvitationPolicy policy, string authenticatedProducer,
        InviteWhatsAppGroupMemberCommand command, InvitationConsent? consent, DateTimeOffset now, CancellationToken token)
    {
        var initial = admission.Capture(policy, authenticatedProducer, command, consent, now);
        if (await store.TryCreateAsync(initial, token))
            return initial;
        var winner = await store.ReadAsync(policy.Environment, command.CommandId, token)
            ?? throw new InvalidDataException("Invitation creation is unconfirmed.");
        admission.RequireSameCommand(winner, policy.Environment, authenticatedProducer, command);
        return winner;
    }

    // A redelivery may inspect an old in-flight claim, but never becomes a
    // second submitter. Only after its original submit and final-record budgets
    // elapse may the exact still-Submitting row settle to Unknown by CAS.
    internal async Task FinalizeExpiredAsync(InvitationPolicy policy, string authenticatedProducer,
        InviteWhatsAppGroupMemberCommand command, InvitationAudit current, DateTimeOffset now, CancellationToken token)
    {
        if (current.State != InviteState.Submitting) return;
        admission.RequireSameCommand(current, policy.Environment, authenticatedProducer, command);
        if (current.Attempts != 1 || current.ClaimedAt is not {} claimedAt
            || current.SubmitUntil is not {} until || claimedAt.Offset != TimeSpan.Zero
            || until.Offset != TimeSpan.Zero || until <= claimedAt || now.Offset != TimeSpan.Zero
            || string.IsNullOrWhiteSpace(current.StoreETag) || current.StoreETag == "*")
            throw new InvalidDataException("Invitation submission custody is invalid.");
        if (now < until || now - until < InvitationAdmission.FinalRecordBudget) return;
        var unknown = InvitationAdmission.Record(current, current.Version, new(InviteProviderDecision.Unknown, null));
        if (await store.TryReplaceAsync(current, unknown, token)) return;
        var winner = await FindAsync(policy, authenticatedProducer, command, token)
            ?? throw new InvalidDataException("Invitation custody is unconfirmed.");
        // A real final receipt may have won the race. Never overwrite it or
        // infer success from an unexplained still-Submitting conditional loss.
        if (winner.State is InviteState.Submitting or InviteState.Ready)
            throw new InvalidDataException("Invitation custody is unconfirmed.");
    }

    public async Task<InvitationAudit?> TryClaimAsync(InvitationPolicy policy, string authenticatedProducer,
        InviteWhatsAppGroupMemberCommand command, InvitationConsent? consent, InvitationRuntimeProof? proof,
        DateTimeOffset now, CancellationToken token)
    {
        var current = await store.ReadAsync(policy.Environment, command.CommandId, token)
            ?? throw new InvalidDataException("Invitation audit was not captured.");
        admission.RequireSameCommand(current, policy.Environment, authenticatedProducer, command);
        if (current.State != InviteState.Ready)
            return null;
        if (string.IsNullOrWhiteSpace(current.StoreETag) || current.StoreETag == "*")
            throw new InvalidDataException("Invitation claim requires conditional storage evidence.");
        var next = admission.Prepare(current, current.Version, policy, authenticatedProducer, command, consent, proof, now);
        if (next.State != InviteState.Submitting)
        {
            _ = await store.TryReplaceAsync(current, next, token);
            return null;
        }
        var utcHour = new DateTimeOffset(now.Year, now.Month, now.Day, now.Hour, 0, 0, TimeSpan.Zero);
        InviteReserveStatus result = await store.TryReserveAsync(current, next, utcHour,
            policy.ProducerHourlyLimit, policy.GroupHourlyLimit, token);
        if (result == InviteReserveStatus.RateLimited)
        {
            _ = await store.TryReplaceAsync(current, current with { Version = checked(current.Version + 1), State = InviteState.RateLimited }, token);
            return null;
        }
        if (result != InviteReserveStatus.Reserved)
            return null;
        var confirmed = await store.ReadAsync(policy.Environment, command.CommandId, token);
        if (confirmed == null || string.IsNullOrWhiteSpace(confirmed.StoreETag) || confirmed.StoreETag == "*"
            || confirmed.StoreETag == current.StoreETag
            || confirmed with { StoreETag = null } != next with { StoreETag = null })
            return null;
        InvitationAdmission.RequireSubmission(confirmed, now);
        return confirmed;
    }
}
