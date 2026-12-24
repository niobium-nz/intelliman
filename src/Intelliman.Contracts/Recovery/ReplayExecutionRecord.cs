using Niobium;

namespace Intelliman.Contracts.Recovery;

// New deliberate replay custody. Never writes the original publication or target.
public sealed record ReplayExecutionRecord
{
    public const string Table = "OperatorReplayExecutions";
    [EntityKey(EntityKeyKind.PartitionKey)]
    public string ScopeKey { get; init; } = null!;
    [EntityKey(EntityKeyKind.RowKey)]
    public string ReplayKey { get; init; } = null!;
    [EntityKey(EntityKeyKind.ETag)]
    public string? ETag { get; init; }
    public int SchemaVersion { get; init; }
    public string StateJson { get; init; } = null!;
}
