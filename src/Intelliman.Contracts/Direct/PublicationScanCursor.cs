using Niobium;

namespace Intelliman.Contracts.Direct;

// A single environment-owned continuation over the fixed active-state query.
// It shares the publication table; its row deliberately has no State property.
public sealed record PublicationScanCursor
{
    public const string Partition = "recovery";
    public const string Row = "publication-v1";
    [EntityKey(EntityKeyKind.PartitionKey)]
    public string PartitionKey { get; init; } = Partition;
    [EntityKey(EntityKeyKind.RowKey)]
    public string RowKey { get; init; } = Row;
    [EntityKey(EntityKeyKind.ETag)]
    public string? ETag { get; init; }
    public int SchemaVersion { get; init; } = 1;
    public long Version { get; init; }
    public string? Continuation { get; init; }
}
