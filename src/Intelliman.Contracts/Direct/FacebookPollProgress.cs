using Niobium;

namespace Intelliman.Contracts.Direct;

public sealed class FacebookPollProgress
{
    public const string Table = "FacebookPollProgress";

    [EntityKey(EntityKeyKind.PartitionKey)]
    public string Page { get; init; } = null!;

    [EntityKey(EntityKeyKind.RowKey)]
    public string Checkpoint { get; init; } = "latest";

    public DateTimeOffset CompletedAt { get; set; }

    public static FacebookPollProgress For(SourceIdentity source)
        => source.Provider == SourceKind.FacebookPage
            ? new() { Page = source.SourceKey }
            : throw new ArgumentException("A Page source is required.", nameof(source));
}
