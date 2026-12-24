using Azure;
using Azure.Data.Tables;
using System.Net;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Niobium;
using Niobium.Database.StorageTable;

namespace Intelliman.Server.Direct;

internal sealed class TableAcknowledgedPublicationScan(IAzureTableClientFactory factory,
    IRepository<AcknowledgedPublicationCursor> cursors) : IAcknowledgedPublicationScan
{
    public async Task<AcknowledgedPublicationCursor?> ReadCursorAsync(CancellationToken token)
    {
        var cursor = await cursors.RetrieveAsync(AcknowledgedPublicationCursor.Partition, AcknowledgedPublicationCursor.Row,
            cancellationToken: token);
        AcknowledgedPublicationRecovery.Validate(cursor);
        return cursor;
    }
    public async Task<PublicationScanPage> ReadPageAsync(string? continuation, int limit, CancellationToken token)
    {
        PublicationRecovery.ValidateContinuation(continuation);
        if (limit is < 1 or > 100) throw new ArgumentOutOfRangeException(nameof(limit));
        var service = await factory.CreateClientAsync([DatabasePermissions.Query], PublicationIntent.Table, cancellationToken: token);
        TableClient table = service.GetTableClient(PublicationIntent.Table);
        string filter = TableClient.CreateQueryFilter($"State eq {PublicationIntent.Acknowledged}");
        await using var pages = table.QueryAsync<TableEntity>(filter, maxPerPage: limit,
            select: ["PartitionKey", "RowKey"], cancellationToken: token).AsPages(continuation, limit).GetAsyncEnumerator(token);
        if (!await pages.MoveNextAsync()) return new([], null);
        var page = pages.Current;
        PublicationRecovery.ValidateContinuation(page.ContinuationToken);
        return new(page.Values.Select(row => new PublicationKey(row.PartitionKey, row.RowKey)).ToArray(), page.ContinuationToken);
    }
    public async Task<bool> TryAdvanceAsync(AcknowledgedPublicationCursor? expected, string? continuation, CancellationToken token)
    {
        AcknowledgedPublicationRecovery.Validate(expected);
        PublicationRecovery.ValidateContinuation(continuation);
        var next = new AcknowledgedPublicationCursor { ETag = expected?.ETag,
            Version = checked((expected?.Version ?? 0) + 1), Continuation = continuation };
        try
        {
            if (expected is null)
                _ = await cursors.CreateAsync([next], replaceIfExist: false, cancellationToken: token);
            else
                _ = await cursors.UpdateAsync([next], preconditionCheck: true, mergeIfExists: false, cancellationToken: token);
            return true;
        }
        catch (RequestFailedException ex) when (ex.Status is 409 or 412) { return false; }
        catch (HttpRequestException ex) when (ex.StatusCode is HttpStatusCode.Conflict or HttpStatusCode.PreconditionFailed) { return false; }
    }
}
