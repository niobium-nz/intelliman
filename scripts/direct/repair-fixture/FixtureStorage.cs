using Azure;
using Azure.Core;
using Azure.Data.Tables;
using Azure.Storage.Blobs;
using Azure.Storage.Blobs.Models;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Recovery;
using Intelliman.Server.Direct;
using Intelliman.Server.Recovery;
using Microsoft.Extensions.Logging.Abstractions;
using Niobium;
using Niobium.Database.StorageTable;
using Niobium.File;
using System.Text.RegularExpressions;

internal sealed class FixtureStorage(Manifest manifest, TokenCredential credential)
{
    private readonly TableServiceClient tables = new(new Uri("https://intellimanstdtest.table.core.windows.net"), credential,
        new TableClientOptions { Retry = { MaxRetries = 0 } });
    private readonly BlobServiceClient blobs = new(new Uri("https://intellimanstdtest.blob.core.windows.net"), credential,
        new BlobClientOptions { Retry = { MaxRetries = 0 } });
    private string Map(string logical) => manifest.Table(logical);

    private sealed class Factory(TableServiceClient client, Manifest expected) : IAzureTableClientFactory
    {
        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions, string table,
            string? partition = null, CancellationToken cancellationToken = default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            if (!expected.Tables.Contains(table, StringComparer.Ordinal) ||
                permissions.Any(p => p is not (DatabasePermissions.Query or DatabasePermissions.Add or DatabasePermissions.Update)))
                throw new InvalidOperationException("Fixture Table scope denied.");
            return Task.FromResult(client);
        }
    }

    private CloudTableRepository<T> Repo<T>(string logical) where T : class, new()
        => new(new Factory(tables,manifest), NullLogger<CloudTableRepository<T>>.Instance)
        { TableName = Map(logical) };

    internal TablePublicationIntentStore Publications() => new(Repo<PublicationIntent>(PublicationIntent.Table));
    internal TableTargetDeliveryStore Targets() => new(Repo<DispatchTargetManifest>(TargetDeliveryRecord.Table),
        Repo<TargetDeliveryRecord>(TargetDeliveryRecord.Table));
    internal TableDeadLetterRepairIntentStore Repairs() => new(Repo<DeadLetterRepairIntent>(DeadLetterRepairIntent.Table));
    internal BlobPublicationPayloadStore Payloads() => new(new Files(blobs,manifest));

    internal async Task RequireEmptyAsync(CancellationToken token)
    {
        foreach(string physical in manifest.Tables)
        {
            var table=tables.GetTableClient(physical);
            await foreach(var row in table.QueryAsync<TableEntity>(maxPerPage:1,cancellationToken:token))
                throw new InvalidOperationException("Fixture Table not empty.");
        }
        await foreach(var _ in blobs.GetBlobContainerClient(manifest.Container).GetBlobsAsync(cancellationToken:token))
            throw new InvalidOperationException("Fixture container not empty.");
    }

    // Bounded inventory of our nonce-only tables/container, not application
    // inventory. Prove the later cleanup can contain only exact synthetic rows.
    internal async Task RequireExactRetainedAsync(Dictionary<string,HashSet<(string Partition,string Row)>> expected,
        HashSet<string> payloadHashes,CancellationToken token)
    {
        if(expected.Count!=3||payloadHashes.Count!=2)throw new InvalidOperationException("Fixture retained manifest differs.");
        foreach(var entry in expected)
        {
            var actual=new HashSet<(string,string)>();
            await foreach(var row in tables.GetTableClient(Map(entry.Key)).QueryAsync<TableEntity>(
                maxPerPage:entry.Value.Count+1,select:["PartitionKey","RowKey"],cancellationToken:token))
                if(!actual.Add((row.PartitionKey,row.RowKey))||actual.Count>entry.Value.Count)
                    throw new InvalidDataException("Unexpected fixture retained Table row.");
            if(!actual.SetEquals(entry.Value))throw new InvalidDataException("Fixture retained Table keys differ.");
        }
        var names=new HashSet<string>(StringComparer.Ordinal);
        await foreach(var blob in blobs.GetBlobContainerClient(manifest.Container).GetBlobsAsync(cancellationToken:token))
            if(!names.Add(blob.Name)||names.Count>payloadHashes.Count)throw new InvalidDataException("Unexpected fixture retained Blob.");
        if(!names.SetEquals(payloadHashes.Select(x=>"publication/v1/"+x)))throw new InvalidDataException("Fixture retained Blob paths differ.");
        Console.WriteLine("PASS phase B: exactly 2 synthetic publication rows, 4 target/manifest rows, 1 repair row, 2 immutable payload Blobs.");
    }

    // Fixture-only physical map. Product BlobPublicationPayloadStore remains
    // responsible for exact hash/length/byte readback. No logical media account.
    private sealed class Files(BlobServiceClient service, Manifest expected) : IFileService
    {
        private BlobClient Locate(string partition,string filename,bool create)
        {
            if(create || partition != MediaReference.Container ||
                !Regex.IsMatch(filename, @"\A/publication/v1/[0-9a-f]{64}\z"))
                throw new InvalidOperationException("Fixture Blob scope denied.");
            return service.GetBlobContainerClient(expected.Container).GetBlobClient(filename.TrimStart('/'));
        }
        public async Task<Stream?> GetAsync(string partition,string filename,bool createIfNotExist=true,CancellationToken cancellationToken=default)
        {
            var blob=Locate(partition,filename,createIfNotExist);
            try
            {
                var result=await blob.DownloadStreamingAsync(cancellationToken:cancellationToken);
                if(result.Value.Details.ContentLength is <1 or >Intelliman.Core.Direct.PublicationIntentTransitions.MaximumPayloadBytes)
                {await result.Value.Content.DisposeAsync();throw new InvalidDataException("Fixture Blob outside bound.");}
                return result.Value.Content;
            }
            catch(RequestFailedException e) when(e.Status==404){return null;}
        }
        public async Task PutAsync(string partition,string filename,Stream stream,bool replaceIfExist=false,IDictionary<string,string>? tags=null,
            bool createIfNotExist=true,CancellationToken cancellationToken=default)
        {
            if(replaceIfExist||tags!=null)throw new InvalidOperationException("Fixture Blob replacement denied.");
            await Locate(partition,filename,createIfNotExist).UploadAsync(stream,new BlobUploadOptions{Conditions=new BlobRequestConditions{IfNoneMatch=ETag.All}},
                cancellationToken);
        }
        public IAsyncEnumerable<string> GetPartitionsAsync(string? prefix=null,CancellationToken cancellationToken=default)=>throw new NotSupportedException();
        public IAsyncEnumerable<string> ListAsync(string partition,string? prefix=null,bool createIfNotExist=true,CancellationToken cancellationToken=default)=>throw new NotSupportedException();
        public Task TagAsync(string partition,string filename,IDictionary<string,string> tags,CancellationToken cancellationToken=default)=>throw new NotSupportedException();
        public Task DeleteAsync(string partition,IEnumerable<string> filename,bool ignoreIfNotExist=true,bool createIfNotExist=true,CancellationToken cancellationToken=default)=>throw new NotSupportedException();
    }
}
