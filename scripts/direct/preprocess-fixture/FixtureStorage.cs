#if !FIXTURE_OFFLINE
using Azure;
using Azure.Core;
using Azure.Data.Tables;
using Azure.Storage.Blobs;
using Azure.Storage.Blobs.Models;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Preprocessing;
using Intelliman.Core.Direct;
using Intelliman.Core.Preprocessing;
using Intelliman.Server.Direct;
using Intelliman.Server.Preprocessing;
using Microsoft.Extensions.Logging.Abstractions;
using Niobium;
using Niobium.Database.StorageTable;
using Niobium.File;
using System.Text.RegularExpressions;

internal sealed class FixtureStorage(Manifest manifest,TokenCredential credential,string role)
{
    private readonly TableServiceClient tables=new(new Uri("https://intellimanstdtest.table.core.windows.net"),credential,new TableClientOptions {Retry={MaxRetries=0,NetworkTimeout=TimeSpan.FromSeconds(15)}});
    private readonly BlobServiceClient blobs=new(new Uri("https://intellimanstdtest.blob.core.windows.net"),credential,new BlobClientOptions {Retry={MaxRetries=0,NetworkTimeout=TimeSpan.FromSeconds(15)}});
    private string[] Allowed=>role=="edge"?[manifest.InputTable]:role is "worker" or "dispatcher"?manifest.Tables:throw new InvalidOperationException("Fixture role denied");
    internal IAzureTableClientFactory Factory()=>new ScopeFactory(tables,Allowed,role);
    private sealed class ScopeFactory(TableServiceClient client,string[] allowed,string role):IAzureTableClientFactory
    {
        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions,string table,string? partition=null,CancellationToken cancellationToken=default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            if(!allowed.Contains(table,StringComparer.Ordinal)||!permissions.Any()||permissions.Any(p=>p!=DatabasePermissions.Query&&(role=="dispatcher"||p is not(DatabasePermissions.Add or DatabasePermissions.Update))))throw new InvalidOperationException("Fixture Table scope denied");return Task.FromResult(client);
        }
    }
    internal CloudTableRepository<T> Repo<T>(string logical) where T:class,new()=>new(Factory(),NullLogger<CloudTableRepository<T>>.Instance){TableName=manifest.Table(logical)};
    internal TablePreprocessInputStore Inputs()=>new(Repo<PreprocessInputRecord>(PreprocessInputRecord.Table));
    internal TablePublicationIntentStore Dispatch()=>new(Repo<PublicationIntent>(PublicationIntent.Table));
    internal TableRewriteResults Results()=>new(Repo<RewriteResultRecord>(RewriteResultRecord.Table),Payloads());
    internal IFileService Files()=>new FileMap(blobs,manifest,role);
    internal BlobPublicationPayloadStore Payloads()=>new(Files());
    internal async Task RequireEmptyAsync(CancellationToken token)
    {
        foreach(string table in Allowed)await foreach(var row in tables.GetTableClient(table).QueryAsync<TableEntity>(maxPerPage:1,cancellationToken:token))throw new InvalidOperationException("Fixture Table not empty");
        await foreach(var blob in blobs.GetBlobContainerClient(manifest.Container).GetBlobsAsync(cancellationToken:token))throw new InvalidOperationException("Fixture Blob not empty");
    }
    internal async Task VerifyInventoryAsync(Dictionary<string,HashSet<(string Partition,string Row)>> expected,Dictionary<string,byte[]> payloads,CancellationToken token)
    {
        FixtureProgram.Check(role=="dispatcher"&&expected.Count==3&&payloads.Count==4,"fixture exact inventory");
        foreach(var entry in expected)
        {
            var actual=new HashSet<(string,string)>();await foreach(var row in tables.GetTableClient(manifest.Table(entry.Key)).QueryAsync<TableEntity>(maxPerPage:entry.Value.Count+1,cancellationToken:token))
            {FixtureProgram.Check(row.ETag.ToString() is {Length:>0} and not "*"&&actual.Add((row.PartitionKey,row.RowKey))&&actual.Count<=entry.Value.Count,"exact raw Table keys/ETag");}
            FixtureProgram.Check(actual.SetEquals(entry.Value),"exact Table rows");
        }
        var names=new HashSet<string>();await foreach(var blob in blobs.GetBlobContainerClient(manifest.Container).GetBlobsAsync(cancellationToken:token)){FixtureProgram.Check(names.Add(blob.Name)&&names.Count<=4,"exact Blob inventory");}
        FixtureProgram.Check(names.SetEquals(payloads.Keys.Select(h=>"publication/v1/"+h)),"exact content addresses");foreach(var kv in payloads)FixtureProgram.Check((await Payloads().ReadAsync(kv.Key,kv.Value.Length,token)).AsSpan().SequenceEqual(kv.Value),"physical Blob bytes");
    }
    private sealed class FileMap(BlobServiceClient service,Manifest manifest,string role):IFileService
    {
        private BlobClient Locate(string partition,string filename,bool create){if(create||partition!=MediaReference.Container||!Regex.IsMatch(filename,@"\A/publication/v1/[0-9a-f]{64}\z"))throw new InvalidOperationException("Fixture Blob scope denied");return service.GetBlobContainerClient(manifest.Container).GetBlobClient(filename.TrimStart('/'));}
        public async Task<Stream?> GetAsync(string partition,string filename,bool createIfNotExist=true,CancellationToken cancellationToken=default){try{var result=await Locate(partition,filename,createIfNotExist).DownloadStreamingAsync(cancellationToken:cancellationToken);if(result.Value.Details.ContentLength is <1 or >PublicationIntentTransitions.MaximumPayloadBytes){await result.Value.Content.DisposeAsync();throw new InvalidDataException("Fixture Blob outside bound");}return result.Value.Content;}catch(RequestFailedException e)when(e.Status==404){return null;}}
        public async Task PutAsync(string partition,string filename,Stream stream,bool replaceIfExist=false,IDictionary<string,string>? tags=null,bool createIfNotExist=true,CancellationToken cancellationToken=default){if(role=="dispatcher"||replaceIfExist||tags!=null)throw new InvalidOperationException("Fixture Blob write denied");await Locate(partition,filename,createIfNotExist).UploadAsync(stream,new BlobUploadOptions{Conditions=new BlobRequestConditions{IfNoneMatch=ETag.All}},cancellationToken);}
        public IAsyncEnumerable<string> GetPartitionsAsync(string? prefix=null,CancellationToken cancellationToken=default)=>throw new NotSupportedException();
        public IAsyncEnumerable<string> ListAsync(string partition,string? prefix=null,bool createIfNotExist=true,CancellationToken cancellationToken=default)=>throw new NotSupportedException();
        public Task TagAsync(string partition,string filename,IDictionary<string,string> tags,CancellationToken cancellationToken=default)=>throw new NotSupportedException();
        public Task DeleteAsync(string partition,IEnumerable<string> filename,bool ignoreIfNotExist=true,bool createIfNotExist=true,CancellationToken cancellationToken=default)=>throw new NotSupportedException();
    }
}
#endif
