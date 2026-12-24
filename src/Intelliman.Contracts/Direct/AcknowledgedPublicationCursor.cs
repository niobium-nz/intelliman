using Niobium;

namespace Intelliman.Contracts.Direct;

public sealed record AcknowledgedPublicationCursor
{
    public const string Partition = "recovery";
    public const string Row = "acknowledged-materialization-v1";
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
