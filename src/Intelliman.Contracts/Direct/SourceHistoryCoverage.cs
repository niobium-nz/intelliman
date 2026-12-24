using Niobium;

namespace Intelliman.Contracts.Direct;

// Retained-history coverage, never a claim that deleted or unseen upstream posts existed or did not exist.
[Flags]
public enum HistoryGap
{
    None = 0,
    ProviderCoverageUnknown = 1,
    UnverifiedTimestamp = 2,
    MissingMedia = 4,
    PersistenceUnconfirmed = 8,
    PageBudget = 16,
    ItemBudget = 32,
    TimeBudget = 64,
    PaginationIncomplete = 128,
    SourceMismatch = 256,
    ProviderUnavailable = 512,
    ConflictingEvidence = 1024
}

public sealed record SourceHistoryCoverage
{
    public const string Table = "SourceHistoryCoverage";
    public const int CurrentSchema = 1;
    [EntityKey(EntityKeyKind.PartitionKey)]
    public string Source { get; init; } = null!;
    [EntityKey(EntityKeyKind.RowKey)]
    public string Attempt { get; init; } = null!;
    [EntityKey(EntityKeyKind.ETag)]
    public string? ETag { get; init; }
    public int SchemaVersion { get; init; }
    public DateTimeOffset WindowStartUtc { get; init; }
    public DateTimeOffset WindowEndUtc { get; init; }
    public DateTimeOffset CompletedAtUtc { get; init; }
    public int Pages { get; init; }
    public int Inspected { get; init; }
    public int AlreadyKnown { get; init; }
    public int Captured { get; init; }
    public int SkippedUnsupported { get; init; }
    public int UnresolvedItems { get; init; }
    public int UnverifiedTimes { get; init; }
    // Store primitive bitmask for Azure Table compatibility.
    public int GapFlags { get; init; }
    public bool VerifiedRetainedWindow { get; init; }
}

public sealed record SourceHistoryWatermark
{
    public const string Table = "SourceHistoryWatermarks";
    [EntityKey(EntityKeyKind.PartitionKey)]
    public string Source { get; init; } = null!;
    [EntityKey(EntityKeyKind.RowKey)]
    public string Checkpoint { get; init; } = "history-v1";
    [EntityKey(EntityKeyKind.ETag)]
    public string? ETag { get; init; }
    public int SchemaVersion { get; init; } = SourceHistoryCoverage.CurrentSchema;
    public DateTimeOffset WatchStartUtc { get; init; }
    public DateTimeOffset CoveredThroughUtc { get; init; }

    public static SourceHistoryWatermark Start(SourceIdentity source, DateTimeOffset watchStartUtc)
    {
        if (watchStartUtc == default || watchStartUtc.Offset != TimeSpan.Zero)
            throw new ArgumentException("Reconciliation requires an explicit UTC watch start.");
        return new() { Source = source.SourceKey, WatchStartUtc = watchStartUtc, CoveredThroughUtc = watchStartUtc };
    }

    // Persist the attempt before conditionally updating the watermark using its actual Table ETag.
    public SourceHistoryWatermark Advance(SourceHistoryCoverage evidence)
    {
        if (SchemaVersion != SourceHistoryCoverage.CurrentSchema || evidence.SchemaVersion != SchemaVersion
            || Source != evidence.Source || evidence.WindowStartUtc < WatchStartUtc
            || evidence.WindowStartUtc > CoveredThroughUtc || evidence.WindowEndUtc <= evidence.WindowStartUtc
            || evidence.WindowStartUtc.Offset != TimeSpan.Zero || evidence.WindowEndUtc.Offset != TimeSpan.Zero)
            throw new InvalidDataException("Coverage evidence does not match the configured source/window.");
        if (!evidence.VerifiedRetainedWindow || evidence.GapFlags != 0 || evidence.UnresolvedItems != 0
            || evidence.UnverifiedTimes != 0 || evidence.WindowEndUtc <= CoveredThroughUtc)
            return this;
        return this with { CoveredThroughUtc = evidence.WindowEndUtc };
    }
}
