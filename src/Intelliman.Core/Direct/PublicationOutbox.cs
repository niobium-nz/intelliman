using System.Security.Cryptography;
using System.Text.Json;
using Intelliman.Contracts.Direct;

namespace Intelliman.Core.Direct;

// A future adapter must pass the actual storage ETag, not substitute the logical version.
public sealed record StoredPublicationIntent
{
    public StoredPublicationIntent(PublicationIntent intent, string eTag)
    {
        if (string.IsNullOrWhiteSpace(eTag) || eTag == "*")
            throw new InvalidDataException("Conditional publication storage requires a real ETag.");
        Intent = intent with { ETag = null };
        ETag = eTag;
    }
    public PublicationIntent Intent { get; }
    public string ETag { get; }
}

public interface IPublicationIntentStore
{
    Task<StoredPublicationIntent?> ReadAsync(string source, string post, CancellationToken token);
    Task<bool> TryCreateAsync(PublicationIntent intent, CancellationToken token);
    Task<bool> TryReplaceAsync(string expectedETag, PublicationIntent replacement, CancellationToken token);
}

public interface IPublicationPayloadStore
{
    // Put must acknowledge durable bytes at the deterministic content-addressed path.
    Task PutAsync(string sha256, ReadOnlyMemory<byte> bytes, CancellationToken token);
    // Return no more than the supplied bound; absence/corruption is not a valid publication.
    Task<byte[]> ReadAsync(string sha256, int maximumBytes, CancellationToken token);
}

public sealed record PublicationRetryPolicy
{
    public static PublicationRetryPolicy Default { get; } = new(5, TimeSpan.FromSeconds(30), TimeSpan.FromMinutes(10));
    public PublicationRetryPolicy(int attemptLimit, TimeSpan initialBackoff, TimeSpan maximumBackoff)
    {
        if (attemptLimit is < 1 or > 20 || initialBackoff < TimeSpan.FromSeconds(1)
            || maximumBackoff < initialBackoff || maximumBackoff > TimeSpan.FromHours(1))
            throw new ArgumentOutOfRangeException(nameof(attemptLimit));
        AttemptLimit = attemptLimit;
        InitialBackoff = initialBackoff;
        MaximumBackoff = maximumBackoff;
    }
    public int AttemptLimit { get; }
    public TimeSpan InitialBackoff { get; }
    public TimeSpan MaximumBackoff { get; }
    public TimeSpan Delay(int attempt)
    {
        if (attempt < 1) throw new ArgumentOutOfRangeException(nameof(attempt));
        return TimeSpan.FromTicks((long)Math.Min(MaximumBackoff.Ticks,
            InitialBackoff.Ticks * Math.Pow(2, Math.Min(attempt - 1, 20))));
    }
}

public static class PublicationIntentTransitions
{
    public const int MaximumPayloadBytes = 1024 * 1024;

    public static PublicationIntent Create(DispatchPostCommand command, ReadOnlySpan<byte> payload, DateTimeOffset now)
    {
        if (payload.Length == 0 || payload.Length > MaximumPayloadBytes)
            throw new InvalidDataException("Publication payload exceeds its permitted bound.");
        var key = SourceObservation.Identity(command.Post.Source, command.Post.ProviderPostId);
        PublicationIntent intent = new()
        {
            Source = key.Source, Post = key.Post, JobId = command.JobId, PayloadLength = payload.Length,
            PayloadSha256 = Convert.ToHexStringLower(SHA256.HashData(payload)), State = PublicationIntent.Ready,
            SchemaVersion = PublicationIntent.CurrentSchema, Version = 1, CapturedAt = now,
            NextAttemptAt = now
        };
        Validate(intent);
        Decode(intent, payload);
        return intent;
    }

    public static void Validate(PublicationIntent intent)
    {
        bool digest(string? value) => value is { Length: 64 } && value.All(char.IsAsciiHexDigitLower);
        bool utc(DateTimeOffset value) => value != default && value.Offset == TimeSpan.Zero;
        bool hasClaim = intent.ClaimId is not null && Guid.TryParseExact(intent.ClaimId, "N", out _)
            && intent.ClaimExpiresAt is { } expiry && utc(expiry) && expiry > intent.CapturedAt;
        bool noClaim = intent.ClaimId is null && intent.ClaimExpiresAt is null;
        bool noProblem = intent.Problem is null && intent.ActionRequiredAt is null;
        if (intent.SchemaVersion != PublicationIntent.CurrentSchema || string.IsNullOrWhiteSpace(intent.Source)
            || !digest(intent.Post) || !digest(intent.JobId) || !digest(intent.PayloadSha256)
            || intent.PayloadLength is < 1 or > MaximumPayloadBytes || intent.Version < 1 || intent.Attempts < 0
            || !utc(intent.CapturedAt) || !utc(intent.NextAttemptAt) || intent.NextAttemptAt < intent.CapturedAt
            || !(intent.State switch
            {
                PublicationIntent.Ready => noClaim && noProblem && intent.AcknowledgedAt is null,
                PublicationIntent.Publishing => hasClaim && noProblem && intent.Attempts > 0 && intent.AcknowledgedAt is null,
                PublicationIntent.Acknowledged => noClaim && intent.Attempts > 0
                    && noProblem && intent.AcknowledgedAt is { } ack && utc(ack) && ack >= intent.CapturedAt,
                PublicationIntent.ActionRequired => noClaim && intent.Attempts > 0 && intent.AcknowledgedAt is null
                    && intent.Problem is PublicationIntent.RouteChanged or PublicationIntent.InvalidPayload or PublicationIntent.AttemptsExhausted
                    && intent.ActionRequiredAt is { } blocked && utc(blocked) && blocked >= intent.CapturedAt,
                _ => false
            }))
            throw new InvalidDataException("Invalid publication intent state.");
    }

    public static DispatchPostCommand Decode(PublicationIntent intent, ReadOnlySpan<byte> payload)
    {
        Validate(intent);
        if (payload.Length != intent.PayloadLength
            || Convert.ToHexStringLower(SHA256.HashData(payload)) != intent.PayloadSha256)
            throw new InvalidDataException("Publication payload does not match its durable reference.");
        var command = JsonSerializer.Deserialize<DispatchPostCommand>(payload, JsonSerializerOptions.Web)
            ?? throw new InvalidDataException("Missing publication command.");
        var key = SourceObservation.Identity(command.Post.Source, command.Post.ProviderPostId);
        if (key.Source != intent.Source || key.Post != intent.Post || command.JobId != intent.JobId)
            throw new InvalidDataException("Publication payload identity mismatch.");
        return command;
    }

    public static bool IsDue(PublicationIntent current, DateTimeOffset now)
        => current.State is PublicationIntent.Ready or PublicationIntent.Publishing
            && current.NextAttemptAt <= now
            && (current.State != PublicationIntent.Publishing || current.ClaimExpiresAt <= now);

    public static PublicationIntent? Claim(PublicationIntent current, DateTimeOffset now, TimeSpan lease,
        PublicationRetryPolicy? policy = null)
    {
        Validate(current);
        if (now.Offset != TimeSpan.Zero || now < current.CapturedAt || lease <= TimeSpan.Zero)
            throw new ArgumentOutOfRangeException(nameof(now));
        policy ??= PublicationRetryPolicy.Default;
        if (!IsDue(current, now) || current.Attempts >= policy.AttemptLimit)
            return null;
        PublicationIntent next = current with
        {
            State = PublicationIntent.Publishing, Version = checked(current.Version + 1),
            Attempts = checked(current.Attempts + 1), ClaimId = Guid.NewGuid().ToString("N"),
            ClaimExpiresAt = now + lease,
            NextAttemptAt = now + TimeSpan.FromTicks(Math.Max(lease.Ticks, policy.Delay(current.Attempts + 1).Ticks))
        };
        Validate(next);
        return next;
    }

    public static PublicationIntent RequireAction(PublicationIntent claim, DateTimeOffset now, int problem)
    {
        Validate(claim);
        if (claim.State != PublicationIntent.Publishing || now.Offset != TimeSpan.Zero || now < claim.CapturedAt)
            throw new InvalidOperationException("Expected a persisted publication claim.");
        PublicationIntent next = claim with
        {
            State = PublicationIntent.ActionRequired, Version = checked(claim.Version + 1),
            ClaimId = null, ClaimExpiresAt = null, Problem = problem, ActionRequiredAt = now
        };
        Validate(next);
        return next;
    }

    public static PublicationIntent Acknowledge(PublicationIntent claim, DateTimeOffset now)
    {
        Validate(claim);
        if (claim.State != PublicationIntent.Publishing || now.Offset != TimeSpan.Zero || now < claim.CapturedAt)
            throw new InvalidOperationException("Only a current publishing claim may record handoff evidence.");
        var next = claim with
        {
            State = PublicationIntent.Acknowledged, Version = checked(claim.Version + 1),
            ClaimId = null, ClaimExpiresAt = null, AcknowledgedAt = now
        };
        Validate(next);
        return next;
    }
}

// No automatic in-memory replay: a durable claim is always recovered from the store.
// A successful queue call is evidence of handoff, not WhatsApp phone receipt.
public sealed class PublicationOutbox(
    IPublicationIntentStore intents, IPublicationPayloadStore payloads,
    Func<MediaReference, CancellationToken, Task> verifyMedia,
    Func<DispatchPostCommand, CancellationToken, Task> publish,
    TimeProvider clock,
    PublicationRetryPolicy? retry = null)
{
    private readonly PublicationRetryPolicy retryPolicy = retry ?? PublicationRetryPolicy.Default;
    public async Task<PublicationIntent> CaptureAsync(DispatchPostCommand command, CancellationToken token)
    {
        var key = SourceObservation.Identity(command.Post.Source, command.Post.ProviderPostId);
        if (await intents.ReadAsync(key.Source, key.Post, token) is { } existing)
            return CheckIdentity(existing.Intent, key);
        byte[] bytes = JsonSerializer.SerializeToUtf8Bytes(command, JsonSerializerOptions.Web);
        var intent = PublicationIntentTransitions.Create(command, bytes, clock.GetUtcNow());
        foreach (MediaReference media in command.Post.Media)
            await verifyMedia(media, token);
        await payloads.PutAsync(intent.PayloadSha256, bytes, token);
        if (await intents.TryCreateAsync(intent, token))
            return intent;
        // Another capture won: preserve its original frozen route and payload.
        var winner = await intents.ReadAsync(key.Source, key.Post, token)
            ?? throw new InvalidDataException("Unconfirmed durable publication intent.");
        return CheckIdentity(winner.Intent, key);
    }

    public async Task<bool> TryPublishAsync(string source, string post, TimeSpan lease, CancellationToken token,
        Func<DispatchPostCommand, bool>? permits = null)
    {
        var row = await intents.ReadAsync(source, post, token);
        if (row is null)
            return false;
        var current = CheckIdentity(row.Intent, (source, post));
        DateTimeOffset now = clock.GetUtcNow();
        if (PublicationIntentTransitions.IsDue(current, now) && current.Attempts >= retryPolicy.AttemptLimit)
        {
            await intents.TryReplaceAsync(row.ETag,
                PublicationIntentTransitions.RequireAction(current, now, PublicationIntent.AttemptsExhausted), token);
            return false;
        }
        var claim = PublicationIntentTransitions.Claim(current, now, lease, retryPolicy);
        if (claim is null || !await intents.TryReplaceAsync(row.ETag, claim, token))
            return false;
        var claimed = await intents.ReadAsync(source, post, token);
        if (claimed?.Intent != claim)
            return false;
        DispatchPostCommand command;
        try
        {
            byte[] bytes = await payloads.ReadAsync(claim.PayloadSha256, claim.PayloadLength, token);
            command = PublicationIntentTransitions.Decode(claim, bytes);
            foreach (MediaReference media in command.Post.Media)
                await verifyMedia(media, token);
        }
        catch (Exception error) when (error is InvalidDataException or JsonException or ArgumentException)
        {
            await intents.TryReplaceAsync(claimed.ETag,
                PublicationIntentTransitions.RequireAction(claim, clock.GetUtcNow(), PublicationIntent.InvalidPayload), token);
            throw;
        }
        if (permits is not null && !permits(command))
        {
            await intents.TryReplaceAsync(claimed.ETag,
                PublicationIntentTransitions.RequireAction(claim, clock.GetUtcNow(), PublicationIntent.RouteChanged), token);
            throw new InvalidDataException("Frozen publication route is not admitted by the current routing revision.");
        }
        // An expired claim must not deliberately start a new send. If the call
        // itself outlives the lease, the successor may publish the same job.
        if (clock.GetUtcNow() >= claim.ClaimExpiresAt)
            return false;
        await publish(command, token);
        return await intents.TryReplaceAsync(claimed.ETag,
            PublicationIntentTransitions.Acknowledge(claim, clock.GetUtcNow()), token);
    }

    private static PublicationIntent CheckIdentity(PublicationIntent intent, (string Source, string Post) key)
    {
        PublicationIntentTransitions.Validate(intent);
        if (intent.Source != key.Source || intent.Post != key.Post)
            throw new InvalidDataException("Unexpected publication intent identity.");
        return intent;
    }
}
