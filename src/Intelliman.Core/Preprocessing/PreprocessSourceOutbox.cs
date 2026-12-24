using System.Security.Cryptography;
using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Preprocessing;
using Intelliman.Core.Direct;

namespace Intelliman.Core.Preprocessing;

// Keep source input custody distinct from the downstream Dispatch publication store.
// The same CAS/lease transitions are reused, but acknowledgment here means the saved
// rewritten output and its dispatch intent exist, never a provider or phone receipt.
public interface IPreprocessInputStore : IPublicationIntentStore { }

public sealed record PreprocessRoute(DirectRoute Route, string ProfileId, string ProfileVersion);

public sealed class PreprocessRoutes(EdgeRoutes routes, IEnumerable<PreprocessRoute> configured)
{
    private readonly Dictionary<string, PreprocessRoute> selected = configured.ToDictionary(
        x => SourceIdentity.RequireAlias(x.Route.RouteId), StringComparer.Ordinal);

    public bool IsSelectedRoute(string routeId) => selected.ContainsKey(routeId);
    public bool IsSelected(DispatchPostCommand command) => IsSelectedRoute(command.RouteId);
    public PreprocessPostCommand? Select(DispatchPostCommand command)
    {
        if (!routes.Admits(command)) throw new InvalidDataException("Current source route does not admit this post.");
        if (!selected.TryGetValue(command.RouteId, out var route)) return null;
        if (route.Route.Source != command.Post.Source || !route.Route.Destinations.SequenceEqual(command.Destinations))
            throw new InvalidDataException("Preprocess route projection differs.");
        return new(1, command, route.ProfileId, route.ProfileVersion);
    }

    public bool Admits(PreprocessPostCommand command)
        => routes.Admits(command.Original) &&
            Select(command.Original) is { } expected &&
            expected.ProfileId == command.ProfileId && expected.ProfileVersion == command.ProfileVersion;
}

public sealed class PreprocessSourceOutbox(IPreprocessInputStore inputs, IPublicationPayloadStore payloads,
    Func<MediaReference, CancellationToken, Task> verifyMedia,
    Func<PreprocessPostCommand, CancellationToken, Task> publish, TimeProvider clock,
    PreprocessRoutes routes)
{
    public static byte[] Encode(PreprocessPostCommand command) => JsonSerializer.SerializeToUtf8Bytes(command, JsonSerializerOptions.Web);

    public static PreprocessPostCommand Decode(PublicationIntent input, ReadOnlySpan<byte> bytes)
    {
        PublicationIntentTransitions.Validate(input);
        if (bytes.Length != input.PayloadLength || Convert.ToHexStringLower(SHA256.HashData(bytes)) != input.PayloadSha256)
            throw new InvalidDataException("Frozen preprocess input digest differs.");
        var result = JsonSerializer.Deserialize<PreprocessPostCommand>(bytes, JsonSerializerOptions.Web)
            ?? throw new InvalidDataException("Missing preprocess input.");
        var key = Identity(result);
        if (key.Source != input.Source || key.Post != input.Post || result.JobId != input.JobId)
            throw new InvalidDataException("Frozen preprocess input identity differs.");
        return result;
    }

    private static (string Source, string Post) Identity(PreprocessPostCommand command)
        => SourceObservation.Identity(command.Original.Post.Source, command.Original.Post.ProviderPostId);

    public async Task<StoredPublicationIntent> CaptureAsync(PreprocessPostCommand command, CancellationToken token)
    {
        if (!routes.Admits(command)) throw new InvalidDataException("Preprocess route is not current.");
        var key = Identity(command);
        if (await inputs.ReadAsync(key.Source, key.Post, token) is { } existing)
            return await VerifyFrozenAsync(existing, token);
        byte[] bytes = Encode(command);
        var now = clock.GetUtcNow();
        PublicationIntent input = new()
        {
            Source = key.Source, Post = key.Post, JobId = command.JobId,
            PayloadLength = bytes.Length, PayloadSha256 = Convert.ToHexStringLower(SHA256.HashData(bytes)),
            SchemaVersion = PublicationIntent.CurrentSchema, State = PublicationIntent.Ready,
            Version = 1, CapturedAt = now, NextAttemptAt = now
        };
        _ = Decode(input, bytes);
        foreach (var media in command.Original.Post.Media) await verifyMedia(media, token);
        await payloads.PutAsync(input.PayloadSha256, bytes, token);
        _ = await inputs.TryCreateAsync(input, token);
        var winner = await inputs.ReadAsync(key.Source, key.Post, token)
            ?? throw new InvalidDataException("Preprocess input custody not confirmed.");
        return await VerifyFrozenAsync(winner, token);
    }

    public async Task<bool> SignalAsync(PreprocessPostCommand command, CancellationToken token)
    {
        // A failed broker call never loses captured input. Its owning cloud
        // recovery scan uses the exact saved payload even with Edge offline.
        StoredPublicationIntent stored = await CaptureAsync(command, token);
        if (stored.Intent.State == PublicationIntent.Acknowledged) return true;
        if (stored.Intent.State == PublicationIntent.ActionRequired) return false;
        var frozen = await ReadAsync(stored, token);
        if (!routes.Admits(frozen)) return false;
        try { await publish(frozen, token); return true; }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { throw; }
        catch (Exception) { return false; }
    }

    private async Task<StoredPublicationIntent> VerifyFrozenAsync(StoredPublicationIntent stored, CancellationToken token)
    {
        _ = await ReadAsync(stored, token);
        return stored;
    }

    public async Task<PreprocessPostCommand> ReadAsync(StoredPublicationIntent stored, CancellationToken token)
        => Decode(stored.Intent, await payloads.ReadAsync(stored.Intent.PayloadSha256, stored.Intent.PayloadLength, token));
}

public sealed class PreprocessInputProcessor(IPreprocessInputStore inputs, IPublicationPayloadStore payloads,
    PreprocessRoutes routes, TimeProvider clock, PublicationRetryPolicy? policy = null)
{
    private readonly PublicationRetryPolicy retry = policy ?? PublicationRetryPolicy.Default;
    private static readonly TimeSpan Lease = TimeSpan.FromMinutes(2);

    // The handler and periodic scan share the same CAS claim. The callback
    // must create and verify the immutable rewritten dispatch before returning.
    public async Task<bool> ProcessAsync(PublicationKey key, PreprocessPostCommand? delivered,
        Func<PreprocessPostCommand, CancellationToken, Task> process, CancellationToken token)
    {
        var row = await inputs.ReadAsync(key.Source, key.Post, token)
            ?? throw new InvalidDataException("No durable preprocess input.");
        var current = row.Intent;
        if (current.Source != key.Source || current.Post != key.Post)
            throw new InvalidDataException("Preprocess storage returned an unexpected input.");
        PublicationIntentTransitions.Validate(current);
        if (delivered is not null)
        {
            byte[] deliveredBytes=PreprocessSourceOutbox.Encode(delivered);
            if(deliveredBytes.Length!=current.PayloadLength ||
                Convert.ToHexStringLower(SHA256.HashData(deliveredBytes))!=current.PayloadSha256)
                throw new InvalidDataException("Queue input differs from captured input.");
        }
        if (current.State == PublicationIntent.Acknowledged) return true;
        var now = clock.GetUtcNow();
        if (!PublicationIntentTransitions.IsDue(current, now)) return false;
        if (current.Attempts >= retry.AttemptLimit)
        {
            _ = await inputs.TryReplaceAsync(row.ETag,
                PublicationIntentTransitions.RequireAction(current, now, PublicationIntent.AttemptsExhausted), token);
            return false;
        }
        var proposed = PublicationIntentTransitions.Claim(current, now, Lease, retry);
        if (proposed is null || !await inputs.TryReplaceAsync(row.ETag, proposed, token)) return false;
        var verified = await inputs.ReadAsync(key.Source, key.Post, token);
        if (verified is null || verified.Intent != proposed) return false;
        PreprocessPostCommand frozen;
        try
        {
            frozen=PreprocessSourceOutbox.Decode(proposed,
                await payloads.ReadAsync(proposed.PayloadSha256,proposed.PayloadLength,token));
        }
        catch(Exception error) when(error is InvalidDataException or JsonException or ArgumentException)
        {
            _=await inputs.TryReplaceAsync(verified.ETag,
                PublicationIntentTransitions.RequireAction(proposed,clock.GetUtcNow(),PublicationIntent.InvalidPayload),token);
            return false;
        }
        if (!routes.Admits(frozen))
        {
            _ = await inputs.TryReplaceAsync(verified.ETag,
                PublicationIntentTransitions.RequireAction(proposed, clock.GetUtcNow(), PublicationIntent.RouteChanged), token);
            return false;
        }
        var remaining = proposed.ClaimExpiresAt!.Value - clock.GetUtcNow();
        if (remaining <= TimeSpan.FromSeconds(2)) return false;
        using var bounded = new CancellationTokenSource(remaining - TimeSpan.FromSeconds(1), clock);
        using var linked = CancellationTokenSource.CreateLinkedTokenSource(token, bounded.Token);
        try
        {
            await process(frozen, linked.Token);
            linked.Token.ThrowIfCancellationRequested();
        }
        catch (Exception error) when (error is InvalidDataException or InvalidRewriteException or ArgumentException or JsonException)
        {
            _ = await inputs.TryReplaceAsync(verified.ETag,
                PublicationIntentTransitions.RequireAction(proposed, clock.GetUtcNow(), PublicationIntent.InvalidPayload), token);
            return false;
        }
        if (clock.GetUtcNow() >= proposed.ClaimExpiresAt) return false;
        return await inputs.TryReplaceAsync(verified.ETag,
            PublicationIntentTransitions.Acknowledge(proposed, clock.GetUtcNow()), token);
    }
}

public sealed class PreprocessDispatchCustody(PreprocessRoutes routes, IPreprocessInputStore inputs,
    IPublicationPayloadStore payloads, IRewriteResults results)
{
    public async Task VerifyAsync(DispatchPostCommand command, CancellationToken token)
    {
        // No AI/provider call in Dispatcher; only immutable stored evidence.
        var selected = routes.Select(command);
        if (selected is null) return;
        var key = SourceObservation.Identity(command.Post.Source, command.Post.ProviderPostId);
        var stored = await inputs.ReadAsync(key.Source, key.Post, token)
            ?? throw new InvalidDataException("Preprocess dispatch has no saved input.");
        var original = PreprocessSourceOutbox.Decode(stored.Intent,
            await payloads.ReadAsync(stored.Intent.PayloadSha256, stored.Intent.PayloadLength, token));
        if (!routes.Admits(original) || original.JobId != command.JobId)
            throw new InvalidDataException("Preprocess dispatch route or frozen profile differs.");
        var saved = await results.ReadAsync(command.JobId, token)
            ?? throw new InvalidDataException("Preprocess dispatch has no saved rewrite.");
        VersionedRewrite.VerifyDispatch(saved, original, command);
    }
}
