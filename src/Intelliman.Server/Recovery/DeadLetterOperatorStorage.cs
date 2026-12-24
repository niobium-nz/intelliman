using Azure;
using Azure.Data.Tables;
using Azure.Storage.Blobs;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Recovery;
using Intelliman.Core.Direct;
using Niobium;
using Niobium.Database.StorageTable;
using Niobium.File;

namespace Intelliman.Server.Recovery;

// Existing Niobium repositories with a deliberately narrow managed identity
// client factory. Only the repair-intent table admits create-if-absent.
internal sealed class DeadLetterOperatorTableFactory(TableServiceClient client) : IAzureTableClientFactory
{
    public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions, string table,
        string? partition = null, CancellationToken cancellationToken = default)
    {
        cancellationToken.ThrowIfCancellationRequested();
        if (table is not (PublicationIntent.Table or TargetDeliveryRecord.Table or DeadLetterRepairIntent.Table)
            || permissions.Any(p => p != DatabasePermissions.Query
                && !(table == DeadLetterRepairIntent.Table && p == DatabasePermissions.Add)))
            throw new InvalidOperationException("Operator Table scope denied.");
        return Task.FromResult(client);
    }
}

// Reuse BlobPublicationPayloadStore's exact content-address/hash/length checks,
// while ensuring this private operator has no Blob write/list API.
internal sealed class DeadLetterOperatorFiles(BlobServiceClient client) : IFileService
{
    public async Task<Stream?> GetAsync(string partition, string filename, bool createIfNotExist = true,
        CancellationToken cancellationToken = default)
    {
        if (createIfNotExist || partition != MediaReference.Container
            || !System.Text.RegularExpressions.Regex.IsMatch(filename, @"\A/publication/v1/[0-9a-f]{64}\z"))
            throw new InvalidOperationException("Operator Blob scope denied.");
        try
        {
            var result = await client.GetBlobContainerClient(partition).GetBlobClient(filename)
                .DownloadStreamingAsync(cancellationToken: cancellationToken);
            if (result.Value.Details.ContentLength is < 1 or > PublicationIntentTransitions.MaximumPayloadBytes)
            {
                await result.Value.Content.DisposeAsync();
                throw new InvalidDataException("Publication exceeds read bound.");
            }
            return result.Value.Content;
        }
        catch (RequestFailedException error) when (error.Status == 404) { return null; }
    }

    public IAsyncEnumerable<string> GetPartitionsAsync(string? prefix = null, CancellationToken cancellationToken = default) => throw new NotSupportedException();
    public IAsyncEnumerable<string> ListAsync(string partition, string? prefix = null, bool createIfNotExist = true, CancellationToken cancellationToken = default) => throw new NotSupportedException();
    public Task PutAsync(string partition, string filename, Stream stream, bool replaceIfExist = false, IDictionary<string,string>? tags = null, bool createIfNotExist = true, CancellationToken cancellationToken = default) => throw new NotSupportedException();
    public Task TagAsync(string partition, string filename, IDictionary<string,string> tags, CancellationToken cancellationToken = default) => throw new NotSupportedException();
    public Task DeleteAsync(string partition, IEnumerable<string> filename, bool ignoreIfNotExist = true, bool createIfNotExist = true, CancellationToken cancellationToken = default) => throw new NotSupportedException();
}
