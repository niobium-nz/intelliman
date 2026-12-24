using Niobium;

namespace Intelliman.Contracts.Direct;

// Provider storage boundary: one conditional entity per logical job + frozen target.
public sealed record TargetDeliveryRecord
{
    public const string Table = "TargetDeliveries";
    public const int CurrentSchema = 1;
    [EntityKey(EntityKeyKind.PartitionKey)]
    public string JobId { get; init; } = null!;
    [EntityKey(EntityKeyKind.RowKey)]
    public string TargetKey { get; init; } = null!;
    [EntityKey(EntityKeyKind.ETag)]
    public string? ETag { get; init; }
    public int SchemaVersion { get; init; }
    public string SnapshotSha256 { get; init; } = null!;
    // Frozen operation descriptors and bounded evidence encoded by the eventual adapter.
    public string StateJson { get; init; } = null!;
}

// Immutable job-level admission manifest. Protect against re-keying targets under
// changed routing before any per-target entity is created.
public sealed record DispatchTargetManifest
{
    public const string Row = "manifest";
    [EntityKey(EntityKeyKind.PartitionKey)]
    public string JobId { get; init; } = null!;
    [EntityKey(EntityKeyKind.RowKey)]
    public string RowKey { get; init; } = Row;
    [EntityKey(EntityKeyKind.ETag)]
    public string? ETag { get; init; }
    public int SchemaVersion { get; init; }
    public string PlanSha256 { get; init; } = null!;
    public string PlanJson { get; init; } = null!;
}
