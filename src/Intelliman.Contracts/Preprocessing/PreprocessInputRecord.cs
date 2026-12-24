using Niobium;

namespace Intelliman.Contracts.Preprocessing;

public sealed record PreprocessInputRecord
{
    public const string Table = "PreprocessInputs";
    [EntityKey(EntityKeyKind.PartitionKey)] public string Source { get; init; } = null!;
    [EntityKey(EntityKeyKind.RowKey)] public string Post { get; init; } = null!;
    [EntityKey(EntityKeyKind.ETag)] public string? ETag { get; init; }
    public int SchemaVersion { get; init; } = 1;
    public required string JobId { get; init; }
    public int State { get; init; }
    public string IntentJson { get; init; } = null!;
}

public sealed record RewriteResultRecord
{
    public const string Table = "RewriteResults";
    public const string Partition = "rewrite-v1";
    [EntityKey(EntityKeyKind.PartitionKey)] public string Scope { get; init; } = Partition;
    [EntityKey(EntityKeyKind.RowKey)] public string JobId { get; init; } = null!;
    public int SchemaVersion { get; init; } = 1;
    public string PayloadSha256 { get; init; } = null!;
    public int PayloadLength { get; init; }
}

public sealed record PreprocessInputCursor
{
    public const string Partition = "recovery";
    public const string Row = "preprocess-input-v1";
    [EntityKey(EntityKeyKind.PartitionKey)] public string Scope { get; init; } = Partition;
    [EntityKey(EntityKeyKind.RowKey)] public string Cursor { get; init; } = Row;
    [EntityKey(EntityKeyKind.ETag)] public string? ETag { get; init; }
    public int SchemaVersion { get; init; } = 1;
    public long Version { get; init; }
    public string? Continuation { get; init; }
}
