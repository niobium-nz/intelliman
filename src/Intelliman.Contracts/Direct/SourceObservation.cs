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

    public static SourceObservation For(RelayPost post) => new()
    {
        Source = post.Source.SourceKey,
        Post = post.PostKey,
        ObservedAt = post.ObservedAt.ToUniversalTime()
    };
}
