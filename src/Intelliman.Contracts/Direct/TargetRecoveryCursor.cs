using Niobium;

namespace Intelliman.Contracts.Direct;

public sealed record TargetRecoveryCursor
{
    public const string Partition = "recovery";
    public const string Row = "targets-v1";
    [EntityKey(EntityKeyKind.PartitionKey)]
    public string PartitionKey { get; init; } = Partition;
    [EntityKey(EntityKeyKind.RowKey)]
    public string RowKey { get; init; } = Row;
    [EntityKey(EntityKeyKind.ETag)]
    public string? ETag { get; init; }
    public int SchemaVersion { get; init; } = 1;
    public long Version { get; init; }
    public string? Continuation { get; init; }
    public DateTimeOffset? Cutoff { get; init; }
}
