using Azure;
using Azure.Data.Tables;
using System.Net;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Niobium;
using Niobium.Database.StorageTable;

namespace Intelliman.Server.Direct;

internal sealed class TableTargetRecoveryScan(IAzureTableClientFactory factory,
    IRepository<TargetRecoveryCursor> cursors) : ITargetRecoveryScan
{
    public async Task<TargetRecoveryCursor?> ReadCursorAsync(CancellationToken token)
    {
        var cursor = await cursors.RetrieveAsync(TargetRecoveryCursor.Partition, TargetRecoveryCursor.Row, cancellationToken: token);
        TargetRecovery.Validate(cursor);
        return cursor;
    }

    public async Task<TargetRecoveryPage> ReadPageAsync(DateTimeOffset cutoff, string? continuation, int limit,
        CancellationToken token)
    {
        PublicationRecovery.ValidateContinuation(continuation);
        if (cutoff.Offset != TimeSpan.Zero || limit is < 1 or > 100)
            throw new ArgumentOutOfRangeException(nameof(limit));
        var service = await factory.CreateClientAsync([DatabasePermissions.Query], TargetDeliveryRecord.Table, cancellationToken: token);
        TableClient table = service.GetTableClient(TargetDeliveryRecord.Table);
        string filter = TableClient.CreateQueryFilter($"RecoveryEligible eq {true} and RecoveryNotBefore le {cutoff} and RecoveryUntil gt {cutoff}");
        await using var pages = table.QueryAsync<TableEntity>(filter, maxPerPage: limit,
            select: ["PartitionKey", "RowKey"], cancellationToken: token).AsPages(continuation, limit).GetAsyncEnumerator(token);
        if (!await pages.MoveNextAsync()) return new([], null);
        var page = pages.Current;
        PublicationRecovery.ValidateContinuation(page.ContinuationToken);
        return new(page.Values.Select(row => new TargetRecoveryKey(row.PartitionKey, row.RowKey)).ToArray(), page.ContinuationToken);
    }

    public async Task<bool> TryAdvanceAsync(TargetRecoveryCursor? expected, DateTimeOffset cutoff,
        string? continuation, CancellationToken token)
    {
        TargetRecovery.Validate(expected);
        PublicationRecovery.ValidateContinuation(continuation);
        if (cutoff.Offset != TimeSpan.Zero || (expected?.Cutoff is { } existing && existing != cutoff))
            throw new InvalidDataException("Target recovery cutoff changed mid-scan.");
        var next = new TargetRecoveryCursor { ETag = expected?.ETag, Version = checked((expected?.Version ?? 0) + 1),
            Continuation = continuation, Cutoff = continuation is null ? null : cutoff };
        try
        {
            if (expected is null)
                _ = await cursors.CreateAsync([next], replaceIfExist: false, cancellationToken: token);
            else
                _ = await cursors.UpdateAsync([next], preconditionCheck: true, mergeIfExists: false, cancellationToken: token);
            return true;
        }
        catch (RequestFailedException ex) when (ex.Status is 409 or 412) { return false; }
        catch (HttpRequestException ex) when (ex.StatusCode is HttpStatusCode.Conflict or HttpStatusCode.PreconditionFailed)
        { return false; }
    }
}
