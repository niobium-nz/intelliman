using System.Text.Json;
using System.Text.Json.Serialization;
using Azure;
using Azure.Data.Tables;
using Intelliman.Core.Administration;

namespace Intelliman.Server.Administration;

internal sealed class TableGroupAdminAuditStore(TableClient table, string owningScope) : IGroupAdminAuditStore
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web)
    { UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow, AllowDuplicateProperties = false };
    private string Key(string environment, Guid id) => environment == owningScope
        && environment is "TEST" or "PROD" && id != Guid.Empty
        ? id.ToString("D") : throw new InvalidOperationException("Invalid audit identity.");
    private static string Encode(AdminAudit audit)
    {
        var json = JsonSerializer.Serialize(audit, Json);
        if (json.Length > 30_000) throw new InvalidOperationException("Audit exceeds storage limit.");
        return json;
    }
    private TableEntity Entity(AdminAudit audit) => new(audit.Command.Environment, Key(audit.Command.Environment, audit.Command.CommandId))
    { ["AuditJson"] = Encode(audit), ["Version"] = audit.Version, ["Schema"] = 1 };
    private static bool ValidConditionalTag(ETag tag)
    {
        string token = tag.ToString();
        return tag != default && tag != ETag.All && !string.IsNullOrWhiteSpace(token) && token == token.Trim();
    }
    private AdminAudit Decode(TableEntity entity, string environment, Guid id)
    {
        if (entity.PartitionKey != environment || entity.RowKey != Key(environment,id) || !ValidConditionalTag(entity.ETag)
            || entity.GetInt32("Schema") != 1 || entity.GetString("AuditJson") is not { Length: <= 30_000 } json)
            throw new InvalidOperationException("Audit custody is invalid.");
        var result = JsonSerializer.Deserialize<AdminAudit>(json, Json) ?? throw new InvalidOperationException("Audit unavailable.");
        if (result.Command.Environment != environment || result.Command.CommandId != id || entity.GetInt64("Version") != result.Version)
            throw new InvalidOperationException("Audit custody is invalid.");
        GroupAdministration.RequireSameCommand(result, result.Command, result.Command.Actor);
        return result;
    }
    private async Task<(TableEntity Entity, AdminAudit Audit)?> ReadCoreAsync(string environment, Guid id, CancellationToken token)
    {
        var result = await table.GetEntityIfExistsAsync<TableEntity>(environment, Key(environment,id), cancellationToken:token);
        return result.HasValue && result.Value is {} entity ? (entity,Decode(entity,environment,id)) : null;
    }
    public async Task<AdminAudit?> ReadAsync(string environment, Guid commandId, CancellationToken token)
        => (await ReadCoreAsync(environment,commandId,token))?.Audit;
    public async Task<bool> TryCreateAsync(AdminAudit record, CancellationToken token)
    {
        if (record.Version != 0) throw new InvalidOperationException("Expected initial audit.");
        try { await table.AddEntityAsync(Entity(record),token); return true; }
        catch(RequestFailedException e) when(e.Status == 409) { return false; }
    }
    public async Task<bool> TryReplaceAsync(AdminAudit expected, AdminAudit replacement, CancellationToken token)
    {
        GroupAdministration.RequireSameCommand(expected,replacement.Command,replacement.Command.Actor);
        if(replacement.Version != expected.Version+1 || replacement.ScopeFingerprint != expected.ScopeFingerprint)
            throw new InvalidOperationException("Invalid audit transition.");
        var prior = await ReadCoreAsync(expected.Command.Environment,expected.Command.CommandId,token);
        if(prior == null || Encode(prior.Value.Audit) != Encode(expected)) return false;
        try { await table.UpdateEntityAsync(Entity(replacement),prior.Value.Entity.ETag,TableUpdateMode.Replace,token); return true; }
        catch(RequestFailedException e) when(e.Status is 404 or 412) { return false; }
    }
}
