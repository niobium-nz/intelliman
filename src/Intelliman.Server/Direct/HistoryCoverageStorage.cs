using Azure;
using System.Net;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Niobium;

namespace Intelliman.Server.Direct;

// Narrow conditional adapter on the existing Niobium storage abstraction.
// No table creation, unconditional Save or external provider request.
internal sealed class TableHistoryCoverageStore(IRepository<SourceHistoryWatermark> watermarks,
    IRepository<SourceHistoryCoverage> attempts) : IHistoryCoverageStore
{
    public Task<SourceHistoryWatermark?> ReadWatermarkAsync(string source, CancellationToken token)
        => watermarks.RetrieveAsync(source, "history-v1", cancellationToken: token);
    public Task<SourceHistoryCoverage?> ReadCoverageAsync(string source, string attempt, CancellationToken token)
        => attempts.RetrieveAsync(source, attempt, cancellationToken: token);
    public Task<bool> TryCreateWatermarkAsync(SourceHistoryWatermark value, CancellationToken token)
    {
        if (value.ETag is not null || value.CoveredThroughUtc != value.WatchStartUtc)
            throw new InvalidOperationException("Expected initial history watermark.");
        return CreateAsync(watermarks, value, token);
    }
    public Task<bool> TryCreateCoverageAsync(SourceHistoryCoverage evidence, CancellationToken token)
    {
        HistoryCoveragePersistence.Validate(evidence);
        if (evidence.ETag is not null) throw new InvalidOperationException("Expected immutable first history attempt.");
        return CreateAsync(attempts, evidence, token);
    }
    public async Task<bool> TryAdvanceWatermarkAsync(SourceHistoryWatermark expected, SourceHistoryWatermark next,
        CancellationToken token)
    {
        HistoryCoveragePersistence.ValidateWatermark(expected, next);
        HistoryCoveragePersistence.ValidateWatermark(next, expected);
        if (expected.ETag != next.ETag || next.CoveredThroughUtc <= expected.CoveredThroughUtc)
            throw new InvalidOperationException("Expected forward conditional history update.");
        try
        {
            _ = await watermarks.UpdateAsync([next], preconditionCheck: true, mergeIfExists: false,
                cancellationToken: token);
            return true;
        }
        catch (RequestFailedException e) when (e.Status == 412) { return false; }
        catch (HttpRequestException e) when (e.StatusCode == HttpStatusCode.PreconditionFailed) { return false; }
    }
    private static async Task<bool> CreateAsync<T>(IRepository<T> repository, T value, CancellationToken token) where T:class
    {
        try
        {
            _ = await repository.CreateAsync([value], replaceIfExist:false,cancellationToken:token);
            return true;
        }
        catch (RequestFailedException e) when (e.Status == 409 && e.ErrorCode == "EntityAlreadyExists") { return false; }
        catch (HttpRequestException e) when (e.StatusCode == HttpStatusCode.Conflict
            && e.InnerException is RequestFailedException { ErrorCode:"EntityAlreadyExists" }) { return false; }
    }
}
