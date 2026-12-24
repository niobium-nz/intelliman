using Intelliman.Contracts.Direct;
using Intelliman.Core.Preprocessing;
using Niobium;

namespace Intelliman.Core.Direct;

// Resolve within a single observation/poll scope. A new domain alone proves nothing was stored.
public sealed class SourceTracking(
    IDomainRepository<ObservationDomain, SourceObservation> observations,
    IDomainRepository<PollDomain, FacebookPollProgress> polls,
    IPublicationIntentStore? intents = null, IPreprocessInputStore? preprocess = null)
{
    public Task<bool> WasObservedAsync(RelayPost post, CancellationToken token)
        => WasObservedAsync(post.Source, post.ProviderPostId, token);

    public async Task<bool> WasObservedAsync(SourceIdentity source, string providerPostId, CancellationToken token)
    {
        var key = SourceObservation.Identity(source, providerPostId);
        ObservationDomain domain = await observations.GetAsync(key.Source, key.Post, cancellationToken: token);
        if (await domain.TryGetEntityAsync(token) is not null)
            return true; // Historical legacy observations and unsupported skips.
        var stored = intents is null ? null : await intents.ReadAsync(key.Source, key.Post, token);
        var input = preprocess is null ? null : await preprocess.ReadAsync(key.Source, key.Post, token);
        if (input is not null)
        {
            PublicationIntentTransitions.Validate(input.Intent);
            if (input.Intent.Source != key.Source || input.Intent.Post != key.Post)
                throw new InvalidDataException("Unexpected durable preprocess input.");
            // A saved transformed dispatch can coexist with its captured input.
            return true;
        }
        if (stored is null)
            return false;
        PublicationIntentTransitions.Validate(stored.Intent);
        if (stored.Intent.Source != key.Source || stored.Intent.Post != key.Post)
            throw new InvalidDataException("Unexpected durable source identity.");
        return true; // Captured, not necessarily broker-acknowledged.
    }

    public Task RecordAsync(RelayPost post, CancellationToken token)
        => SaveAsync(SourceObservation.For(post), token);

    public Task SkipUnsupportedAsync(SourceIdentity source, string providerPostId, DateTimeOffset now, CancellationToken token)
        => SaveAsync(SourceObservation.Skipped(source, providerPostId, now), token);

    private async Task SaveAsync(SourceObservation record, CancellationToken token)
    {
        ObservationDomain domain = await observations.GetAsync(record.Source, record.Post, cancellationToken: token);
        await domain.RecordAsync(record, token);
    }

    public async Task<DateTimeOffset?> LastCompletedAsync(SourceIdentity source, CancellationToken token)
    {
        PollDomain domain = await LoadPollAsync(FacebookPollProgress.For(source), token);
        return (await domain.TryGetEntityAsync(token))?.CompletedAt;
    }

    public async Task CompleteAsync(SourceIdentity source, DateTimeOffset completedAt, CancellationToken token)
    {
        FacebookPollProgress progress = FacebookPollProgress.For(source);
        PollDomain domain = await LoadPollAsync(progress, token);
        await domain.CompleteAsync(progress, completedAt, token);
    }

    private Task<PollDomain> LoadPollAsync(FacebookPollProgress progress, CancellationToken token)
        => polls.GetAsync(progress.Page, progress.Checkpoint, cancellationToken: token);
}

public sealed class ObservationDomain(Lazy<IRepository<SourceObservation>> repository,
    IEnumerable<IDomainEventHandler<IDomain<SourceObservation>>> handlers)
    : GenericDomain<SourceObservation>(repository, handlers)
{
    internal Task RecordAsync(SourceObservation observation, CancellationToken token)
        => SaveAsync([observation], force: true, cancellationToken: token);
}

public sealed class PollDomain(Lazy<IRepository<FacebookPollProgress>> repository,
    IEnumerable<IDomainEventHandler<IDomain<FacebookPollProgress>>> handlers)
    : GenericDomain<FacebookPollProgress>(repository, handlers)
{
    internal async Task CompleteAsync(FacebookPollProgress progress, DateTimeOffset completedAt, CancellationToken token)
    {
        if (completedAt == default || (await TryGetEntityAsync(token))?.CompletedAt >= completedAt)
        {
            throw new ArgumentOutOfRangeException(nameof(completedAt));
        }

        progress.CompletedAt = completedAt.ToUniversalTime();
        await SaveAsync([progress], force: true, cancellationToken: token);
    }
}
