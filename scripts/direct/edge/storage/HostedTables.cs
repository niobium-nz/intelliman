// IM-109 (#15). Constrain the released repositories to this trial's two rows.
using Azure;
using Azure.Data.Tables;
using Intelliman.Contracts.Direct;
using Niobium;
using Niobium.Database.StorageTable;
using static Intelliman.EdgeStorageCheck.StorageCheck;

namespace Intelliman.EdgeStorageCheck;

internal sealed class HostedTables : TableServiceClient, IAzureTableClientFactory
{
    private readonly TrialRow observation;
    private readonly TrialRow progress;

    internal HostedTables(TableServiceClient tables, SourceIdentity source)
    {
        var post = SourceObservation.Identity(source, HostedPage.PostId);
        var page = FacebookPollProgress.For(source);
        observation = new(tables.GetTableClient(SourceObservation.Table), post.Source, post.Post, false);
        progress = new(tables.GetTableClient(FacebookPollProgress.Table), page.Page, page.Checkpoint, true);
    }

    public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions,
        string table, string? partition = null, CancellationToken cancellationToken = default)
        => Task.FromResult<TableServiceClient>(this);

    public override TableClient GetTableClient(string tableName) => tableName switch
    {
        SourceObservation.Table => observation,
        FacebookPollProgress.Table => progress,
        _ => throw new InvalidDataException()
    };

    internal async Task<bool> AbsentAsync(CancellationToken token)
        => !await observation.PresentAsync(token) & !await progress.PresentAsync(token);

    internal async Task RemoveAsync(CancellationToken token)
    {
        await progress.RemoveAsync(2, token);
        await observation.RemoveAsync(1, token);
    }

    // The base client has no connection. Only these point operations can reach Azure.
    private sealed class TrialRow(TableClient inner, string partition, string row, bool checkpoint) : TableClient
    {
        private ETag? version;
        private int writes;

        public Task<bool> PresentAsync(CancellationToken token) => HasRowAsync(inner, partition, row, token);

        public override async Task<NullableResponse<T>> GetEntityIfExistsAsync<T>(string partitionKey,
            string rowKey, IEnumerable<string>? select = null, CancellationToken cancellationToken = default)
        {
            Require(partitionKey == partition && rowKey == row);
            var result = await inner.GetEntityIfExistsAsync<T>(partition, row, select, cancellationToken);
            Require(version is null
                ? !result.HasValue
                : result.HasValue && Exact(result.GetRawResponse().Headers.ETag) == version);
            return result;
        }

        public override async Task<Response> UpsertEntityAsync<T>(T entity,
            TableUpdateMode mode = TableUpdateMode.Merge, CancellationToken cancellationToken = default)
        {
            Require(entity.PartitionKey == partition && entity.RowKey == row && mode == TableUpdateMode.Merge);
            // Refuse overwrites even if a conflicting writer appeared after preflight.
            Response saved = ++writes switch
            {
                1 => await inner.AddEntityAsync(entity, cancellationToken),
                2 when checkpoint => await inner.UpdateEntityAsync(entity, Exact(version), mode, cancellationToken),
                _ => throw new InvalidDataException()
            };
            version = Exact(saved.Headers.ETag);
            return saved;
        }

        internal async Task RemoveAsync(int expected, CancellationToken token)
        {
            Require(writes == expected);
            Response removed = await inner.DeleteEntityAsync(partition, row, Exact(version), token);
            Require(removed.Status == 204);
        }
    }
}
