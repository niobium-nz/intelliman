using System.Net;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using Azure;
using Azure.Data.Tables;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Core.Recovery;
using Niobium;
using Niobium.Database.StorageTable;

namespace Intelliman.Server.Recovery;

// Reuses the existing scoped Niobium storage factory. Mixed Table row
// transactions are intentional: updating a pause gate and creating its
// permit/audit separately cannot establish a coherent admission boundary.
internal interface IRecoveryGateControl : IRecoveryControlStore
{
    Task<RecoveryGate?> ReadGateAsync(RecoveryScope scope, CancellationToken token);
    Task<RecoveryActionAudit?> ReadAuditAsync(RecoveryScope scope, Guid actionId, CancellationToken token);
}

internal sealed class TableRecoveryControlStore(IAzureTableClientFactory factory,RecoveryScope owningScope)
    : IRecoveryGateControl
{
    internal const string Table = "RecoveryControl";
    private const int MaximumPropertyBytes = 60 * 1024;
    private const string GateRow = "gate";
    private static readonly JsonSerializerOptions Json = new(JsonSerializerOptions.Web)
    {
        UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow, AllowDuplicateProperties = false
    };

    internal static string Partition(RecoveryScope scope)
    {
        if (scope.Environment is not ("TEST" or "PROD") || scope.Role != RecoveryRole.Sender)
            throw new InvalidOperationException("Wrong recovery control scope.");
        return $"{scope.Environment}-sender-{SourceIdentity.RequireAlias(scope.AccountAlias)}";
    }
    private string OwnerPartition()
    {
        if(owningScope.Operators.IsDefaultOrEmpty||owningScope.Operators.Any(a=>a.TenantId==Guid.Empty||a.SubjectId==Guid.Empty)
            ||owningScope.SourceKeys.IsDefault)
            throw new InvalidOperationException("Recovery control owning scope denied.");
        return Partition(owningScope);
    }

    private string RequireOwnedScope(RecoveryScope scope)
    {
        if(!ReferenceEquals(scope,owningScope))
            throw new InvalidOperationException("Recovery control owning scope denied.");
        return OwnerPartition();
    }

    private string RequireOwnedGate(RecoveryGate gate)
    {
        if(gate.Environment!=owningScope.Environment||gate.AccountAlias!=owningScope.AccountAlias)
            throw new InvalidOperationException("Recovery control owning gate denied.");
        return OwnerPartition();
    }

    private bool OwnsSource(string sourceKey)
        => owningScope.SourceKeys.Contains(sourceKey,StringComparer.Ordinal);

    private async Task<TableClient> ClientAsync(string partition, DatabasePermissions[] permissions, CancellationToken token)
        => (await factory.CreateClientAsync(permissions, Table, partition, token)).GetTableClient(Table);
    private static ETag Tag(string? value)
        => !string.IsNullOrWhiteSpace(value) && value.Trim() == value && value != "*" && value.Length <= 512
            ? new(value) : throw new InvalidDataException("Recovery control requires an authoritative ETag.");
    private static string Encode<T>(T value)
    {
        string result = JsonSerializer.Serialize(value, Json);
        if (Encoding.Unicode.GetByteCount(result) > MaximumPropertyBytes)
            throw new InvalidDataException("Recovery control record exceeds storage bound.");
        return result;
    }
    private static T Decode<T>(TableEntity entity)
    {
        string value = entity.GetString("StateJson") ?? throw new InvalidDataException("Missing recovery control state.");
        if (Encoding.Unicode.GetByteCount(value) > MaximumPropertyBytes)
            throw new InvalidDataException("Recovery control record exceeds storage bound.");
        return JsonSerializer.Deserialize<T>(value, Json) ?? throw new InvalidDataException("Invalid recovery control state.");
    }
    private static TableEntity Entity<T>(string partition, string row, T value) => new(partition, row)
        { ["SchemaVersion"] = 1, ["StateJson"] = Encode(value) };
    private static async Task<TableEntity?> ReadAsync(TableClient table, string partition, string row, CancellationToken token)
    {
        NullableResponse<TableEntity> result = await table.GetEntityIfExistsAsync<TableEntity>(partition, row, cancellationToken: token);
        if (!result.HasValue)
            return null;
        TableEntity entry = result.Value!;
        if (entry.PartitionKey != partition || entry.RowKey != row || entry.GetInt32("SchemaVersion") != 1)
            throw new InvalidDataException("Recovery control record scope differs.");
        _ = Tag(entry.ETag.ToString());
        return entry;
    }

    public async Task<RecoveryGate?> ReadGateAsync(RecoveryScope scope, CancellationToken token)
    {
        string partition = RequireOwnedScope(scope);
        var table = await ClientAsync(partition, [DatabasePermissions.Query], token);
        var entry = await ReadAsync(table, partition, GateRow, token);
        if (entry is null) return null;
        var state = Decode<RecoveryGate>(entry);
        if (state.Environment != scope.Environment || state.AccountAlias != scope.AccountAlias
            || state.Version < 0 || state.StoreETag != null)
            throw new InvalidDataException("Invalid recovery gate.");
        return state with { StoreETag = entry.ETag.ToString() };
    }

    // Deployment initialization, not a runtime fallback. An existing gate is
    // never overwritten or implicitly unpaused after restart.
    internal async Task<bool> TryInitializeAsync(RecoveryScope scope, bool paused, CancellationToken token)
    {
        string partition = RequireOwnedScope(scope);
        if(!paused)throw new InvalidOperationException("Recovery gate initialization must be paused.");
        var table = await ClientAsync(partition, [DatabasePermissions.Add], token);
        try
        {
            await table.AddEntityAsync(Entity(partition, GateRow, new RecoveryGate(scope.Environment, scope.AccountAlias, 0, paused)), token);
            return true;
        }
        catch (RequestFailedException e) when (e.Status == 409) { return false; }
    }

    public async Task<RecoveryActionAudit?> ReadAuditAsync(RecoveryScope scope, Guid actionId, CancellationToken token)
    {
        string partition = RequireOwnedScope(scope);
        if(actionId==Guid.Empty)throw new InvalidOperationException("Recovery audit identity denied.");
        var table = await ClientAsync(partition, [DatabasePermissions.Query], token);
        var row = await ReadAsync(table, partition, "action-" + actionId.ToString("N"), token);
        if (row is null) return null;
        var audit = Decode<RecoveryActionAudit>(row);
        if (audit.Action.ActionId != actionId || audit.Action.Environment != scope.Environment
            || audit.Action.AccountAlias != scope.AccountAlias || audit.GateVersion < 1)
            throw new InvalidDataException("Invalid recovery audit record.");
        return audit;
    }

    public Task<bool> TryApplyAsync(RecoveryGate expected, RecoveryGate replacement, RecoveryActionAudit audit, CancellationToken token)
    {
        OperatorRecovery.Authorize(owningScope,audit.Action.Actor);
        if (audit.Action.ActionId == Guid.Empty || audit.Action.Environment != expected.Environment
            || audit.Action.AccountAlias != expected.AccountAlias || audit.GateVersion != replacement.Version)
            throw new InvalidOperationException("Recovery audit differs from gate transition.");
        return ReplaceAndCreateAsync(expected, replacement, "action-" + audit.Action.ActionId.ToString("N"), audit, token);
    }

    public Task<bool> TryGrantAsync(RecoveryGate expected, RecoveryGate replacement, RecoveryPermit permit, CancellationToken token)
    {
        if (permit.PermitId == Guid.Empty || permit.Environment != expected.Environment
            || permit.AccountAlias != expected.AccountAlias || permit.GateVersion != replacement.Version
            || !OwnsSource(permit.SourceKey)||expected.Paused || replacement.Paused)
            throw new InvalidOperationException("Recovery permit differs from gate transition.");
        return ReplaceAndCreateAsync(expected, replacement, "permit-" + permit.PermitId.ToString("N"), permit, token);
    }

    internal sealed record DispatchGrant(DispatchAdmissionPermit Permit, Guid PermitId, long GateVersion,
        string SourceKey, DateTimeOffset AdmittedAt, Guid? RepairId);

    internal Task<bool> TryGrantDispatchAsync(RecoveryGate expected, RecoveryGate replacement,
        DispatchGrant grant, CancellationToken token)
    {
        if (grant.PermitId == Guid.Empty || grant.GateVersion != replacement.Version || !OwnsSource(grant.SourceKey)||expected.Paused || replacement.Paused
            || grant.AdmittedAt.Offset != TimeSpan.Zero || grant.Permit.ExpiresAt <= grant.AdmittedAt)
            throw new InvalidOperationException("Dispatch grant is not an admitted gate transition.");
        return ReplaceAndCreateAsync(expected, replacement, "dispatch-" + grant.PermitId.ToString("N"), grant, token);
    }

    internal sealed record ReplayGrant(ReplayAdmissionPermit Permit,Guid PermitId,long GateVersion,string SourceKey,
        string PublicationETag,long OriginalTargetVersion,string OriginalTargetETag,string EvidenceSha256,DateTimeOffset AdmittedAt);

    internal Task<bool> TryGrantReplayAsync(RecoveryGate expected,RecoveryGate replacement,ReplayGrant grant,CancellationToken token)
    {
        if(grant.PermitId==Guid.Empty||grant.Permit.ReplayId==Guid.Empty||grant.GateVersion!=replacement.Version||!OwnsSource(grant.SourceKey)
            ||expected.Paused||replacement.Paused||grant.AdmittedAt.Offset!=TimeSpan.Zero
            ||grant.Permit.ExpiresAt<=grant.AdmittedAt||!ReplayLedger.Digest(grant.EvidenceSha256)
            ||!ReplayLedger.Tag(grant.Permit.ReplayETag)||!ReplayLedger.Tag(grant.PublicationETag)
            ||!ReplayLedger.Tag(grant.OriginalTargetETag)||grant.OriginalTargetVersion<0)
            throw new InvalidOperationException("Replay grant is not the admitted exact gate transition.");
        return ReplaceAndCreateAsync(expected,replacement,"replay-"+grant.PermitId.ToString("N"),grant,token);
    }

    private async Task<bool> ReplaceAndCreateAsync<T>(RecoveryGate expected, RecoveryGate replacement, string newRow,
        T record, CancellationToken token)
    {
        string partition = RequireOwnedGate(expected);
        if (RequireOwnedGate(replacement) != partition || replacement.Version != checked(expected.Version + 1)
            || replacement.StoreETag != expected.StoreETag || expected.Version < 0)
            throw new InvalidOperationException("Recovery gate transition mismatch.");
        var tag = Tag(expected.StoreETag);
        var table = await ClientAsync(partition, [DatabasePermissions.Update, DatabasePermissions.Add], token);
        TableEntity gate = Entity(partition, GateRow, replacement with { StoreETag = null });
        TableEntity added = Entity(partition, newRow, record);
        try
        {
            await table.SubmitTransactionAsync([
                new(TableTransactionActionType.UpdateReplace, gate, tag),
                new(TableTransactionActionType.Add, added)], token);
            return true;
        }
        catch (RequestFailedException e) when (e.Status is 409 or 412) { return false; }
        catch (HttpRequestException e) when (e.StatusCode is HttpStatusCode.Conflict or HttpStatusCode.PreconditionFailed)
        { return false; }
    }
}

internal sealed class TableDispatchAdmissionGate(TableRecoveryControlStore store, RecoveryScope scope,
    EdgeRoutes routes, TimeProvider clock) : IDispatchAdmissionGate
{
    public async Task<DispatchAdmissionPermit?> TryGrantAsync(DispatchPostCommand command, StoredPublicationIntent publication,
        FrozenDispatchPlan plan, TargetDeliveryState target, string claimId, Guid? repairId, CancellationToken token)
    {
        // Coordinator already reopened immutable payload. Recheck only the
        // exact admitted scope, frozen target and conditional ownership here.
        var intent = publication.Intent;
        PublicationIntentTransitions.Validate(intent);
        TargetDeliveryLedger.ValidatePlan(plan);
        TargetDeliveryLedger.ValidateState(target);
        if (!routes.Admits(command) || intent.JobId != command.JobId || plan.JobId != command.JobId
            || intent.PayloadSha256 != plan.PayloadSha256 || intent.PayloadLength != plan.PayloadLength
            || intent.State is not (PublicationIntent.Publishing or PublicationIntent.Acknowledged)
            || !scope.SourceKeys.Contains(intent.Source, StringComparer.Ordinal)
            || scope.Role != RecoveryRole.Sender || target.Target.AccountAlias != scope.AccountAlias
            || string.IsNullOrWhiteSpace(target.StoreETag) || target.StoreETag == "*"
            || string.IsNullOrWhiteSpace(claimId) || claimId.Length > 128)
            return null;
        var selected = plan.Targets.SingleOrDefault(t => t.TargetKey == target.Target.TargetKey);
        if (selected is null) return null;
        TargetDeliveryLedger.RequireSameSnapshot(target, selected);
        var current = await store.ReadGateAsync(scope, token);
        if (current is null || current.Paused) return null;
        DateTimeOffset now = clock.GetUtcNow();
        // The exact ordinary admission respects the frozen cap and persisted
        // due time. Explicit repair has a distinct exhausted-Ready path; the
        // coordinator owns exact durable repair approval, not this pause gate.
        if (repairId is null && TargetDeliveryLedger.Admit(target, now, claimId).Admission != TargetAdmission.Claimed)
            return null;
        if (repairId == Guid.Empty || repairId is not null &&
            (target.State != TargetState.Ready || !TargetDeliveryLedger.IsExhausted(target)))
            return null;
        var permit = new DispatchAdmissionPermit(command.JobId, target.Target.TargetKey,
            target.Version, target.StoreETag, claimId, now.AddSeconds(20));
        var next = current with { Version = checked(current.Version + 1) };
        var grant = new TableRecoveryControlStore.DispatchGrant(permit, Guid.NewGuid(), next.Version, intent.Source, now, repairId);
        return await store.TryGrantDispatchAsync(current, next, grant, token) && clock.GetUtcNow() < permit.ExpiresAt
            ? permit : null;
    }
}

internal sealed class TableReplayAdmissionGate(TableRecoveryControlStore store,RecoveryScope scope,
    EdgeRoutes routes,IPublicationIntentStore publications,IPublicationPayloadStore payloads,ITargetDeliveryStore targets,
    IReplayExecutionStore replays,IReplayAuditStore audits,TimeProvider clock) : IReplayAdmissionGate
{
    public async Task<ReplayAdmissionPermit?> TryGrantAsync(DispatchPostCommand command,StoredPublicationIntent publication,
        FrozenDispatchPlan plan,TargetDeliveryState originalTarget,ReplayExecutionState replay,string claimId,CancellationToken token)
    {
        ReplayLedger.Validate(replay);
        TargetDeliveryLedger.ValidatePlan(plan);
        TargetDeliveryLedger.ValidateState(originalTarget);
        PublicationIntentTransitions.Validate(publication.Intent);
        var request=replay.Request;
        OperatorRecovery.Authorize(scope,request.Actor);
        DateTimeOffset now=clock.GetUtcNow();
        var intent=publication.Intent;
        if(scope.Environment is not ("TEST" or "PROD")||scope.Role!=RecoveryRole.Sender||request.Environment!=scope.Environment
            ||request.AccountAlias!=scope.AccountAlias||!scope.SourceKeys.Contains(intent.Source,StringComparer.Ordinal)
            ||!routes.Admits(command)||replay.State!=ReplayExecutionPhase.Ready||!ReplayLedger.Tag(replay.StoreETag)
            ||request.OriginalJobId!=command.JobId||plan.JobId!=command.JobId||intent.JobId!=command.JobId
            ||request.OriginalSource!=intent.Source||request.OriginalPost!=intent.Post
            ||request.PublicationETag!=publication.ETag||request.PlanSha256!=plan.PlanSha256
            ||request.TargetKey!=originalTarget.Target.TargetKey||originalTarget.Target.AccountAlias!=scope.AccountAlias
            ||request.TargetSnapshotSha256!=originalTarget.Target.SnapshotSha256
            ||request.OriginalTargetVersion!=originalTarget.Version||request.OriginalTargetETag!=originalTarget.StoreETag
            ||request.OperationCount!=originalTarget.Target.Operations.Length||!ReplayLedger.Eligible(originalTarget,now)
            ||intent.State is not(PublicationIntent.Publishing or PublicationIntent.Acknowledged)
            ||intent.PayloadSha256!=plan.PayloadSha256||intent.PayloadLength!=plan.PayloadLength
            ||string.IsNullOrWhiteSpace(claimId)||claimId.Length>128)
            return null;
        var selected=plan.Targets.SingleOrDefault(t=>t.TargetKey==request.TargetKey);
        if(selected is null)return null;
        TargetDeliveryLedger.RequireSameSnapshot(originalTarget,selected);

        // A deliberate replay is a separate custody row, so do not rely on
        // an original-target write as an ownership check. Reopen every exact
        // source/manifest/target/replay identity before issuing the gate permit.
        var source=await publications.ReadAsync(intent.Source,intent.Post,token);
        if(source is null||source.ETag!=publication.ETag||source.Intent!=intent)return null;
        byte[] bytes=await payloads.ReadAsync(intent.PayloadSha256,intent.PayloadLength,token);
        var frozen=PublicationIntentTransitions.Decode(intent,bytes);
        _=TargetDeliveryLedger.ValidatePayload(plan,bytes);
        if(!JsonSerializer.SerializeToUtf8Bytes(frozen).AsSpan().SequenceEqual(JsonSerializer.SerializeToUtf8Bytes(command)))
            return null;
        var manifest=await targets.ReadPlanAsync(command.JobId,token);
        if(manifest is null)return null;
        TargetDeliveryLedger.RequireSamePlan(plan,manifest);
        var target=await targets.ReadAsync(command.JobId,request.TargetKey,token);
        if(target is null||target.Version!=originalTarget.Version||target.StoreETag!=originalTarget.StoreETag
            ||!ReplayLedger.Eligible(target,clock.GetUtcNow()))return null;
        TargetDeliveryLedger.ValidateState(target);
        TargetDeliveryLedger.RequireSameSnapshot(target,selected);
        var actual=await replays.ReadAsync(scope,replay.ReplayId,token);
        if(actual is null||actual.StoreETag!=replay.StoreETag||!ReplayLedger.Exact(actual,replay))return null;
        var audit=await audits.ReadAuditAsync(scope,replay.ReplayId,token);
        if(audit is null||audit.NewReplayRequestId!=replay.ReplayId||audit.OriginalJobId!=command.JobId
            ||audit.FrozenPlanDigest!=plan.PlanSha256)return null;
        var action=new RecoveryAction(request.ReplayId,scope.Environment,scope.AccountAlias,request.Actor,
            RecoveryActionKind.RequestReplay,request.Reason,command.JobId,request.TargetKey,request.EvidenceSha256);
        OperatorRecovery.RequireSameAction(audit,action,scope,request.Actor);
        if(audit.Action.ReplayEvidenceSha256!=request.EvidenceSha256)return null;
        var current=await store.ReadGateAsync(scope,token);
        if(current is null||current.Paused)return null;
        now=clock.GetUtcNow();
        var permit=new ReplayAdmissionPermit(replay.ReplayId,command.JobId,request.TargetKey,replay.Version,
            replay.StoreETag!,claimId,now.AddSeconds(20));
        var next=current with { Version=checked(current.Version+1) };
        var grant=new TableRecoveryControlStore.ReplayGrant(permit,Guid.NewGuid(),next.Version,intent.Source,
            request.PublicationETag,request.OriginalTargetVersion,request.OriginalTargetETag,request.EvidenceSha256,now);
        return await store.TryGrantReplayAsync(current,next,grant,token)&&clock.GetUtcNow()<permit.ExpiresAt
            ? permit:null;
    }
}
