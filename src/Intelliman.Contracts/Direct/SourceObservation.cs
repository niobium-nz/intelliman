using Niobium;

namespace Intelliman.Contracts.Direct;

public sealed class SourceObservation
{
    public const string Table = "SourceObservations";

    [EntityKey(EntityKeyKind.PartitionKey)]
    public string Source { get; init; } = null!;

    [EntityKey(EntityKeyKind.RowKey)]
    public string Post { get; init; } = null!;

    public DateTimeOffset ObservedAt { get; init; }

    public bool SkippedUnsupported { get; init; }

    public static (string Source, string Post) Identity(SourceIdentity source, string providerPostId)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(providerPostId);
        return (source.SourceKey, SourceIdentity.Digest(providerPostId));
    }

    public static SourceObservation Skipped(SourceIdentity source, string providerPostId, DateTimeOffset observedAt)
    {
        (string key, string id) = Identity(source, providerPostId);
        return new() { Source = key, Post = id, ObservedAt = observedAt.ToUniversalTime(), SkippedUnsupported = true };
    }

    public static SourceObservation For(RelayPost post)
    {
        (string source, string id) = Identity(post.Source, post.ProviderPostId);
        return new() { Source = source, Post = id, ObservedAt = post.ObservedAt.ToUniversalTime() };
    }
}
