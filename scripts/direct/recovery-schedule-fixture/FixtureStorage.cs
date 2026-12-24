using Azure;
using Azure.Core;
using Azure.Data.Tables;
using Azure.Storage.Blobs;
using Azure.Storage.Blobs.Models;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Server.Direct;
using Microsoft.Extensions.Logging.Abstractions;
using Niobium;
using Niobium.Database.StorageTable;
using Niobium.File;
using System.Text.RegularExpressions;

internal sealed class FixtureStorage(Manifest manifest,TokenCredential credential)
{
    // The product scanner calls GetTableClient(logical) itself. The fixture-only
    // override *always* returns the one nonce-owned physical table, never the
    // original PublicationIntents, and the actual identity cannot access it.
    internal sealed class MappedTables(Manifest m,TokenCredential cred) :
        TableServiceClient(new Uri("https://intellimanstdtest.table.core.windows.net"),cred,
            new TableClientOptions{Retry={MaxRetries=0}})
    {
        public override TableClient GetTableClient(string tableName)
        {
            if(tableName!=PublicationIntent.Table&&tableName!=m.PublicationTable)
                throw new InvalidOperationException("Fixture Table scope denied.");
            return base.GetTableClient(m.PublicationTable);
        }
    }
    private readonly MappedTables tables=new(manifest,credential);
    private readonly BlobServiceClient blobs=new(new Uri("https://intellimanstdtest.blob.core.windows.net"),credential,
        new BlobClientOptions{Retry={MaxRetries=0}});
    private sealed class Factory(MappedTables client,Manifest m) : IAzureTableClientFactory
    {
        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions,string table,
            string? partition=null,CancellationToken cancellationToken=default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            if((table!=PublicationIntent.Table&&table!=m.PublicationTable)||
                permissions.Any(p=>p is not(DatabasePermissions.Query or DatabasePermissions.Add or DatabasePermissions.Update)))
                throw new InvalidOperationException("Fixture Table scope denied.");
            return Task.FromResult<TableServiceClient>(client);
        }
    }
    private CloudTableRepository<T> Repo<T>() where T:class,new()
        =>new(new Factory(tables,manifest),NullLogger<CloudTableRepository<T>>.Instance){TableName=manifest.PublicationTable};
    internal TablePublicationIntentStore Publications()=>new(Repo<PublicationIntent>());
    internal BlobPublicationPayloadStore Payloads()=>new(new Files(blobs,manifest));
    internal TablePublicationScanStore Scanner()=>new(new Factory(tables,manifest),Repo<PublicationScanCursor>());
    internal async Task CheckInventoryAsync(HashSet<(string,string)> expectedKeys,HashSet<string> payloadHashes,CancellationToken token)
    {
        var keys=new HashSet<(string,string)>();
        await foreach(var row in tables.GetTableClient(manifest.PublicationTable).QueryAsync<TableEntity>(
            maxPerPage:Math.Max(1,expectedKeys.Count+1),select:["PartitionKey","RowKey"],cancellationToken:token))
            if(!keys.Add((row.PartitionKey,row.RowKey))||keys.Count>expectedKeys.Count)
                throw new InvalidDataException("Unexpected synthetic Table inventory.");
        if(!keys.SetEquals(expectedKeys))throw new InvalidDataException("Missing synthetic Table inventory.");
        var paths=new HashSet<string>();
        await foreach(var b in blobs.GetBlobContainerClient(manifest.Container).GetBlobsAsync(cancellationToken:token))
            if(!paths.Add(b.Name)||paths.Count>payloadHashes.Count)throw new InvalidDataException("Unexpected synthetic Blob inventory.");
        if(!paths.SetEquals(payloadHashes.Select(x=>"publication/v1/"+x)))throw new InvalidDataException("Missing synthetic Blob inventory.");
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
