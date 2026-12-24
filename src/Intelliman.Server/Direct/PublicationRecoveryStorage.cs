using Azure;
using Azure.Data.Tables;
using System.Net;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Niobium;
using Niobium.Database.StorageTable;

namespace Intelliman.Server.Direct;

// Existing generic repository omits continuations on an empty page. Use
// its existing authorized Table factory for only this bounded fixed query;
// point reads and all transitions still use the conditional repository.
internal sealed class TablePublicationScanStore(IAzureTableClientFactory factory,
    IRepository<PublicationScanCursor> cursors) : IPublicationScanStore
{
    public async Task<PublicationScanCursor?> ReadCursorAsync(CancellationToken token)
    {
        var state = await cursors.RetrieveAsync(PublicationScanCursor.Partition, PublicationScanCursor.Row,
            cancellationToken: token);
        PublicationRecovery.Validate(state);
        return state;
    }
    public async Task<PublicationScanPage> ReadPageAsync(string? continuation, int limit, CancellationToken token)
    {
        PublicationRecovery.ValidateContinuation(continuation);
        if (limit is < 1 or > 100) throw new ArgumentOutOfRangeException(nameof(limit));
        var service = await factory.CreateClientAsync([DatabasePermissions.Query], PublicationIntent.Table,
            cancellationToken: token);
        TableClient table = service.GetTableClient(PublicationIntent.Table);
        string filter = TableClient.CreateQueryFilter($"State eq {PublicationIntent.Ready} or State eq {PublicationIntent.Publishing}");
        await using var pages = table.QueryAsync<TableEntity>(filter, maxPerPage: limit,
            select: ["PartitionKey", "RowKey"], cancellationToken: token)
            .AsPages(continuation, limit).GetAsyncEnumerator(token);
        if (!await pages.MoveNextAsync()) return new([], null);
        var page = pages.Current;
        PublicationRecovery.ValidateContinuation(page.ContinuationToken);
        return new(page.Values.Select(row => new PublicationKey(row.PartitionKey, row.RowKey)).ToArray(),
            page.ContinuationToken);
    }
    public async Task<bool> TryAdvanceAsync(PublicationScanCursor? expected, string? continuation,
        CancellationToken token)
    {
        PublicationRecovery.Validate(expected);
        PublicationRecovery.ValidateContinuation(continuation);
        var next = new PublicationScanCursor { ETag = expected?.ETag,
            Version = checked((expected?.Version ?? 0) + 1), Continuation = continuation };
        try
        {
            if (expected is null)
                _ = await cursors.CreateAsync([next], replaceIfExist: false, cancellationToken: token);
            else
                _ = await cursors.UpdateAsync([next], preconditionCheck: true, mergeIfExists: false,
                    cancellationToken: token);
            return true;
        }
        catch (RequestFailedException ex) when (ex.Status is 409 or 412)
        {
            return false;
        }
        catch (HttpRequestException ex) when (ex.StatusCode is HttpStatusCode.Conflict or HttpStatusCode.PreconditionFailed)
        {
            return false;
        }
    }
}
