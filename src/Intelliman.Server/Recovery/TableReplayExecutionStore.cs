using System.Net;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using Azure;
using Azure.Data.Tables;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Recovery;
using Intelliman.Core.Recovery;
using Niobium;
using Niobium.Database.StorageTable;

namespace Intelliman.Server.Recovery;

internal sealed class TableReplayExecutionStore(IRepository<ReplayExecutionRecord> repository):IReplayExecutionStore
{
    private static readonly JsonSerializerOptions Json=new(JsonSerializerDefaults.Web)
    { UnmappedMemberHandling=JsonUnmappedMemberHandling.Disallow,AllowDuplicateProperties=false };
    private const int MaximumPropertyBytes=60*1024;
    internal static string Partition(string environment,string account)
    {
        if(environment!="TEST")throw new InvalidOperationException("Replay limited to TEST.");
        return environment+"-sender-"+SourceIdentity.RequireAlias(account);
    }
    public async Task<ReplayExecutionState?> ReadAsync(RecoveryScope scope,Guid replayId,CancellationToken token)
    {
        if(scope.Role!=RecoveryRole.Sender||replayId==Guid.Empty)throw new InvalidOperationException("Replay lookup scope denied.");
        string partition=Partition(scope.Environment,scope.AccountAlias),key=replayId.ToString("N");
        var row=await repository.RetrieveAsync(partition,key,cancellationToken:token);
        if(row==null)return null;
        if(row.ScopeKey!=partition||row.ReplayKey!=key||row.SchemaVersion!=1||!ReplayLedger.Tag(row.ETag)
            ||row.StateJson==null||Encoding.Unicode.GetByteCount(row.StateJson)>MaximumPropertyBytes)
            throw new InvalidDataException("Invalid replay row.");
        var state=JsonSerializer.Deserialize<ReplayExecutionState>(row.StateJson,Json)??throw new InvalidDataException("Missing replay state.");
        ReplayLedger.Validate(state);
        if(state.StoreETag!=null||state.ReplayId!=replayId||state.Environment!=scope.Environment||state.AccountAlias!=scope.AccountAlias
            ||!scope.SourceKeys.Contains(state.Request.OriginalSource,StringComparer.Ordinal))
            throw new InvalidDataException("Replay row identity differs.");
        return state with {StoreETag=row.ETag};
    }
    public async Task<bool> TryCreateAsync(ReplayExecutionState initial,CancellationToken token)
    {
        ReplayLedger.Validate(initial);
        if(initial.Version!=0||initial.StoreETag!=null)throw new InvalidOperationException("Expected new replay custody.");
        try{_=await repository.CreateAsync([Encode(initial,null)],replaceIfExist:false,cancellationToken:token);return true;}
        catch(RequestFailedException e)when(e.Status==409&&e.ErrorCode=="EntityAlreadyExists"){return false;}
        catch(HttpRequestException e)when(e.StatusCode==HttpStatusCode.Conflict&&e.InnerException is RequestFailedException{ErrorCode:"EntityAlreadyExists"}){return false;}
    }
    public async Task<bool> TryReplaceAsync(ReplayExecutionState expected,ReplayExecutionState replacement,CancellationToken token)
    {
        ReplayLedger.RequireTransition(expected,replacement);
        if(!ReplayLedger.Tag(expected.StoreETag))throw new InvalidDataException("Replay conditional ETag unavailable.");
        try{_=await repository.UpdateAsync([Encode(replacement,expected.StoreETag)],preconditionCheck:true,mergeIfExists:false,cancellationToken:token);return true;}
        catch(RequestFailedException e)when(e.Status==412){return false;}
        catch(HttpRequestException e)when(e.StatusCode==HttpStatusCode.PreconditionFailed){return false;}
    }
    private static ReplayExecutionRecord Encode(ReplayExecutionState state,string? etag)
    {
        string json=JsonSerializer.Serialize(state with {StoreETag=null},Json);
        if(Encoding.Unicode.GetByteCount(json)>MaximumPropertyBytes)throw new InvalidDataException("Replay record exceeds Table bound.");
        return new(){ScopeKey=Partition(state.Environment,state.AccountAlias),ReplayKey=state.ReplayId.ToString("N"),
            ETag=etag,SchemaVersion=1,StateJson=json};
    }
}

// Point lookup by exact authorized partition + job; no full queue or global
// publication query, no assumption about chronological hashed RowKey.
internal sealed class TableReplayOriginalLocator(IAzureTableClientFactory factory):IReplayOriginalLocator
{
    public async Task<string?> FindPostAsync(RecoveryScope scope,string sourceKey,string jobId,CancellationToken token)
    {
        if(scope.Environment!="TEST"||scope.Role!=RecoveryRole.Sender||!scope.SourceKeys.Contains(sourceKey,StringComparer.Ordinal)
            ||!ReplayLedger.Digest(jobId))throw new InvalidOperationException("Original lookup scope denied.");
        var client=(await factory.CreateClientAsync([DatabasePermissions.Query],PublicationIntent.Table,sourceKey,token)).GetTableClient(PublicationIntent.Table);
        string filter=TableClient.CreateQueryFilter($"PartitionKey eq {sourceKey} and JobId eq {jobId}");
        await using var pages=client.QueryAsync<TableEntity>(filter,maxPerPage:2,select:["PartitionKey","RowKey","JobId"],cancellationToken:token)
            .AsPages(pageSizeHint:2).GetAsyncEnumerator(token);
        if(!await pages.MoveNextAsync())return null;
        var page=pages.Current;
        if(page.Values.Count>1||!string.IsNullOrEmpty(page.ContinuationToken))
            throw new InvalidOperationException("Original job lookup incomplete or ambiguous.");
        if(page.Values.Count==0)return null;
        var row=page.Values.Single();
        if(row.PartitionKey!=sourceKey||row.GetString("JobId")!=jobId||!ReplayLedger.Digest(row.RowKey))
            throw new InvalidDataException("Original job lookup identity mismatch.");
        return row.RowKey;
    }
}

internal sealed class ReplayAuditStore(IRecoveryGateControl store):IReplayAuditStore
{
    public Task<RecoveryGate?> ReadGateAsync(RecoveryScope scope,CancellationToken token)=>store.ReadGateAsync(scope,token);
    public Task<RecoveryActionAudit?> ReadAuditAsync(RecoveryScope scope,Guid id,CancellationToken token)=>store.ReadAuditAsync(scope,id,token);
    public Task<bool> TryApplyAsync(RecoveryGate expected,RecoveryGate replacement,RecoveryActionAudit audit,CancellationToken token)
        =>store.TryApplyAsync(expected,replacement,audit,token);
}
