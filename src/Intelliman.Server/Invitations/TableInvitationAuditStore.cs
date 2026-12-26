using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using Azure;
using Azure.Data.Tables;
using Intelliman.Core.Invitations;

namespace Intelliman.Server.Invitations;

// Preserve opaque conditional tokens exactly; never normalize an untrusted
// receipt or let a wildcard reach a conditional mutation.
internal static class InvitationStorageToken
{
    internal static bool IsExact(string? token)
        => !string.IsNullOrWhiteSpace(token) && token != "*" && token == token.Trim();

    internal static bool IsExact(ETag tag)
        => tag != default && tag != ETag.All && IsExact(tag.ToString());
}

internal sealed class TableInvitationAuditStore(TableClient table,string owningScope) : IInvitationAuditStore
{
    private static readonly JsonSerializerOptions Json=new(JsonSerializerDefaults.Web)
    {UnmappedMemberHandling=JsonUnmappedMemberHandling.Disallow,AllowDuplicateProperties=false};
    private static string Key(Guid id)=>id==Guid.Empty?throw new InvalidOperationException("Invalid invitation ID."):"audit-"+id.ToString("D");
    private string Env(string environment)=>environment==owningScope && environment is ("TEST" or "PROD")?environment:throw new InvalidOperationException("Invalid invitation environment.");
    private static string Tag(ETag tag)
    {
        string token=tag.ToString();
        return InvitationStorageToken.IsExact(tag)
            ?token:throw new InvalidOperationException("Missing conditional invitation token.");
    }
    private static string Content(InvitationAudit audit)=>JsonSerializer.Serialize(audit with {StoreETag=null},Json);
    private TableEntity Audit(InvitationAudit audit)=>new(Env(audit.Environment),Key(audit.CommandId))
    {["Schema"]=1,["AuditJson"]=Content(audit),["Version"]=audit.Version};
    private async Task<TableEntity?> Row(string env,string key,CancellationToken token)
    {
        var response=await table.GetEntityIfExistsAsync<TableEntity>(Env(env),key,cancellationToken:token);
        return response.HasValue?response.Value:null;
    }
    public async Task<InvitationAudit?> ReadAsync(string environment,Guid commandId,CancellationToken token)
    {
        var row=await Row(environment,Key(commandId),token);if(row==null)return null;
        if(row.PartitionKey!=environment||row.RowKey!=Key(commandId)||row.GetInt32("Schema")!=1
            ||row.GetString("AuditJson") is not {Length:<=30000} data)throw new InvalidOperationException("Invalid invitation audit.");
        var model=JsonSerializer.Deserialize<InvitationAudit>(data,Json)??throw new InvalidOperationException("Invalid invitation audit.");
        if(model.CommandId!=commandId||model.Environment!=environment||model.Version!=row.GetInt64("Version")||model.StoreETag!=null)
            throw new InvalidOperationException("Invalid invitation audit.");
        return model with {StoreETag=Tag(row.ETag)};
    }
    public async Task<bool> TryCreateAsync(InvitationAudit initial,CancellationToken token)
    {
        if(initial.Version!=0||initial.Attempts!=0||initial.StoreETag!=null)throw new InvalidOperationException("Invalid initial invitation.");
        try{await table.AddEntityAsync(Audit(initial),token);return true;}
        catch(RequestFailedException e)when(e.Status==409){return false;}
    }
    private static void Transition(InvitationAudit expected,InvitationAudit replacement)
    {
        if(expected.Environment!=replacement.Environment||expected.CommandId!=replacement.CommandId
            ||expected.RequestCommitment!=replacement.RequestCommitment||expected.RecipientCommitment!=replacement.RecipientCommitment
            ||expected.Binding!=replacement.Binding||expected.Producer!=replacement.Producer||expected.KeyVersion!=replacement.KeyVersion
            ||expected.ConsentReference!=replacement.ConsentReference||expected.CreatedAt!=replacement.CreatedAt||expected.ExpiresAt!=replacement.ExpiresAt
            ||replacement.Version!=expected.Version+1||!InvitationStorageToken.IsExact(expected.StoreETag))
            throw new InvalidOperationException("Invalid invitation transition.");
    }
    public async Task<bool> TryReplaceAsync(InvitationAudit expected,InvitationAudit replacement,CancellationToken token)
    {
        Transition(expected,replacement);
        if(replacement.State==InviteState.Submitting||expected.State is not (InviteState.Ready or InviteState.Submitting)
            ||replacement.Attempts!=expected.Attempts)
            throw new InvalidOperationException("Invalid transition; submission requires atomic quota reservation.");
        try{await table.UpdateEntityAsync(Audit(replacement),new ETag(expected.StoreETag!),TableUpdateMode.Replace,token);return true;}
        catch(RequestFailedException e)when(e.Status is 404 or 412){return false;}
    }
    private static string CounterKey(string lane,string scope,DateTimeOffset hour)
        => "quota-"+lane+"-"+Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(scope)))+"-"+hour.ToString("yyyyMMddHH",System.Globalization.CultureInfo.InvariantCulture);
    public async Task<InviteReserveStatus> TryReserveAsync(InvitationAudit expected,InvitationAudit claimed,DateTimeOffset utcHour,
        int producerLimit,int groupLimit,CancellationToken token)
    {
        Transition(expected,claimed);
        if(expected.State!=InviteState.Ready||expected.Attempts!=0||claimed.State!=InviteState.Submitting||claimed.Attempts!=1
            ||claimed.Binding==null||producerLimit is <1 or >20||groupLimit is <1 or >20
            ||utcHour.Offset!=TimeSpan.Zero||utcHour.Ticks%TimeSpan.TicksPerHour!=0)
            throw new InvalidOperationException("Invalid invitation quota claim.");
        var env=expected.Environment;
        var producer=CounterKey("producer",claimed.Producer,utcHour);
        var group=CounterKey("group",claimed.Binding.BindingDigest,utcHour);
        List<TableTransactionAction> actions=[new(TableTransactionActionType.UpdateReplace,Audit(claimed),new ETag(expected.StoreETag!))];
        foreach(var (key,limit) in new[]{(producer,producerLimit),(group,groupLimit)})
        {
            var previous=await Row(env,key,token);
            if(previous!=null&&(previous.PartitionKey!=env||previous.RowKey!=key
                ||previous.GetDateTimeOffset("Hour") is not { } hour||hour.Offset!=TimeSpan.Zero||hour!=utcHour))
                throw new InvalidOperationException("Invalid invitation counter identity.");
            string? previousTag=previous==null?null:Tag(previous.ETag);
            int count=previous==null?0:previous.GetInt32("Count")??throw new InvalidOperationException("Invalid invitation counter.");
            if(count<0||count>20)throw new InvalidOperationException("Invalid invitation counter.");
            if(count>=limit)return InviteReserveStatus.RateLimited;
            var next=new TableEntity(env,key){["Count"]=count+1,["Hour"]=utcHour};
            actions.Add(previous==null?new(TableTransactionActionType.Add,next):new(TableTransactionActionType.UpdateReplace,next,new ETag(previousTag!)));
        }
        try{await table.SubmitTransactionAsync(actions,token);return InviteReserveStatus.Reserved;}
        catch(RequestFailedException e)when(e.Status is 404 or 409 or 412){return InviteReserveStatus.Conflict;}
    }
}
