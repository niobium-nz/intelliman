using Intelliman.Contracts.Direct;

namespace Intelliman.Core.Direct;

public interface IHistoryCoverageStore
{
    Task<SourceHistoryWatermark?> ReadWatermarkAsync(string source, CancellationToken token);
    Task<bool> TryCreateWatermarkAsync(SourceHistoryWatermark value, CancellationToken token);
    Task<bool> TryAdvanceWatermarkAsync(SourceHistoryWatermark expected, SourceHistoryWatermark next, CancellationToken token);
    Task<SourceHistoryCoverage?> ReadCoverageAsync(string source, string attempt, CancellationToken token);
    Task<bool> TryCreateCoverageAsync(SourceHistoryCoverage evidence, CancellationToken token);
}

public sealed record HistoryCoverageReceipt(SourceHistoryCoverage Attempt, DateTimeOffset CoveredThroughUtc,
    bool WatermarkAdvanced);

// The immutable attempt is stored/read back before the conditional watermark
// write. A gap cannot move the retained coverage watermark. Storage uncertainty
// is never represented as a complete scan.
public sealed class HistoryCoveragePersistence(IHistoryCoverageStore store)
{
    private static readonly int AllGaps = Enum.GetValues<HistoryGap>().Aggregate(0, (a, b) => a | (int)b);

    public static void Validate(SourceHistoryCoverage evidence)
    {
        if (evidence.SchemaVersion != SourceHistoryCoverage.CurrentSchema || !Guid.TryParseExact(evidence.Attempt, "N", out _)
            || evidence.WindowStartUtc.Offset != TimeSpan.Zero || evidence.WindowEndUtc.Offset != TimeSpan.Zero
            || evidence.CompletedAtUtc.Offset != TimeSpan.Zero || evidence.WindowStartUtc == default
            || evidence.WindowEndUtc <= evidence.WindowStartUtc || evidence.CompletedAtUtc < evidence.WindowEndUtc
            || evidence.Pages < 0 || evidence.Inspected < 0 || evidence.AlreadyKnown < 0 || evidence.Captured < 0
            || evidence.SkippedUnsupported < 0 || evidence.UnresolvedItems < 0 || evidence.UnverifiedTimes < 0
            || (long)evidence.AlreadyKnown + evidence.Captured + evidence.SkippedUnsupported + evidence.UnresolvedItems > evidence.Inspected
            || (evidence.GapFlags & ~AllGaps) != 0 || !evidence.VerifiedRetainedWindow && evidence.GapFlags == 0)
            throw new InvalidDataException("Invalid retained history evidence.");
    }

    public static void ValidateWatermark(SourceHistoryWatermark value, SourceHistoryWatermark required)
    {
        if (value.Source != required.Source || value.Checkpoint != required.Checkpoint || value.SchemaVersion != required.SchemaVersion
            || value.WatchStartUtc != required.WatchStartUtc || value.CoveredThroughUtc < value.WatchStartUtc
            || value.CoveredThroughUtc.Offset != TimeSpan.Zero || string.IsNullOrWhiteSpace(value.ETag) || value.ETag=="*")
            throw new InvalidDataException("History watermark or watch start changed.");
    }

    public async Task<SourceHistoryWatermark> LoadAsync(SourceIdentity source, DateTimeOffset watchStart, CancellationToken token)
    {
        var initial = SourceHistoryWatermark.Start(source, watchStart);
        var stored = await store.ReadWatermarkAsync(initial.Source, token);
        if (stored is null)
        {
            try { _ = await store.TryCreateWatermarkAsync(initial, token); }
            catch (Exception error) when (error is not OperationCanceledException)
            {
                // Read the exact key after an unknown result. A missing row
                // is still failure; no local checkpoint is substituted.
            }
            stored = await store.ReadWatermarkAsync(initial.Source, token)
                ?? throw new IOException("Unconfirmed history watermark.");
        }
        ValidateWatermark(stored, initial);
        return stored;
    }

    public async Task<HistoryCoverageReceipt> PersistAsync(SourceIdentity source, DateTimeOffset watchStart,
        SourceHistoryCoverage evidence, CancellationToken token)
    {
        Validate(evidence);
        var current = await LoadAsync(source, watchStart, token);
        if (evidence.Source != current.Source || evidence.WindowStartUtc < current.WatchStartUtc || evidence.ETag is not null)
            throw new InvalidDataException("History attempt does not match the configured source.");
        var stored = await store.ReadCoverageAsync(evidence.Source, evidence.Attempt, token);
        if (stored is null)
        {
            try { _ = await store.TryCreateCoverageAsync(evidence, token); }
            catch (Exception error) when (error is not OperationCanceledException) { }
            stored = await store.ReadCoverageAsync(evidence.Source, evidence.Attempt, token)
                ?? throw new IOException("Unconfirmed history attempt.");
        }
        Validate(stored);
        if (string.IsNullOrWhiteSpace(stored.ETag) || stored.ETag=="*"
            || stored with { ETag = null } != evidence)
            throw new InvalidDataException("History attempt readback changed.");

        bool advanced = false;
        for(int i=0; i<3; i++)
        {
            if (!stored.VerifiedRetainedWindow || stored.GapFlags != 0 || stored.UnresolvedItems != 0
                || stored.UnverifiedTimes != 0 || stored.WindowStartUtc > current.CoveredThroughUtc)
                break;
            var next = current.Advance(stored);
            if (next == current) break;
            try { _ = await store.TryAdvanceWatermarkAsync(current, next, token); }
            catch (Exception error) when (error is not OperationCanceledException) { }
            var readback = await LoadAsync(source, watchStart, token);
            if (readback.CoveredThroughUtc < current.CoveredThroughUtc)
                throw new InvalidDataException("History watermark regressed.");
            advanced |= readback.CoveredThroughUtc > current.CoveredThroughUtc;
            current = readback;
            if (current.CoveredThroughUtc >= next.CoveredThroughUtc) break;
        }
        return new(stored with { ETag = null }, current.CoveredThroughUtc, advanced);
    }
}
