using Intelliman.Core.Direct;

namespace Intelliman.Core.Recovery;

public interface IReplayAuditStore
{
    Task<RecoveryGate?> ReadGateAsync(RecoveryScope scope,CancellationToken token);
    Task<RecoveryActionAudit?> ReadAuditAsync(RecoveryScope scope,Guid actionId,CancellationToken token);
    Task<bool> TryApplyAsync(RecoveryGate expected,RecoveryGate replacement,RecoveryActionAudit audit,CancellationToken token);
}
public sealed record ReplayPreview(Guid ReplayId,string OriginalJobId,string TargetKey,int OperationCount,
    string EvidenceSha256,RecoveryJobState OriginalStatus);
public sealed record ReplayStatus(Guid ReplayId,string? OriginalJobId,string? TargetKey,ReplayExecutionPhase State,
    int? AcceptedOperations,int? TotalOperations,bool Ambiguous,DateTimeOffset? ClaimExpiresAt=null,bool CustodyRecorded=true);

public sealed class ReplayAdmission(ReplayOriginalReader originals,IReplayAuditStore audits,IReplayExecutionStore store,TimeProvider clock)
{
    private static void RequireIntent(Guid replayId,string reason)
    {
        if(replayId==Guid.Empty||string.IsNullOrWhiteSpace(reason)||reason.Length>512||reason.Any(char.IsControl))
            throw new InvalidOperationException("Invalid replay selection.");
    }

    public async Task<ReplayPreview> PreviewAsync(RecoveryScope scope,RecoveryActor actor,Guid replayId,string reason,
        string source,string job,string target,CancellationToken token)
    {
        RequireIntent(replayId,reason);
        var original=await originals.ReadAsync(scope,actor,source,job,target,token);
        var request=Build(scope,actor,replayId,reason,original,clock.GetUtcNow());
        return new(replayId,job,target,request.OperationCount,request.EvidenceSha256,
            original.Target.State==TargetState.Complete?RecoveryJobState.ProviderAccepted:RecoveryJobState.ActionRequired);
    }
    public async Task<ReplayStatus> AdmitAsync(RecoveryScope scope,RecoveryActor actor,Guid replayId,string reason,
        string source,string job,string target,string expectedEvidence,CancellationToken token)
    {
        // Existing immutable custody readback is safe even after original
        // changes; never recreate or re-admit a conflicting replay ID.
        originals.RequireOriginalScope(scope,actor,source,job,target);
        RequireIntent(replayId,reason);
        if(!ReplayLedger.Digest(expectedEvidence))throw new InvalidOperationException("Invalid replay preview evidence.");
        var saved=await store.ReadAsync(scope,replayId,token);
        if(saved!=null)
        {
            RequireSame(saved,scope,actor,replayId,reason,source,job,target,expectedEvidence);
            await RequireAuditAsync(audits,scope,saved.Request,token);
            return Status(saved,clock.GetUtcNow());
        }
        var original=await originals.ReadAsync(scope,actor,source,job,target,token);
        var request=Build(scope,actor,replayId,reason,original,clock.GetUtcNow());
        if(request.EvidenceSha256!=expectedEvidence)throw new InvalidOperationException("Replay preview ownership changed.");
        var action=Action(request);
        var prior=await audits.ReadAuditAsync(scope,replayId,token);
        if(prior==null)
        {
            var gate=await audits.ReadGateAsync(scope,token)??throw new InvalidOperationException("Recovery gate unavailable.");
            var (next,audit)=OperatorRecovery.Apply(scope,actor,gate,action,original.Observation(scope.Environment),clock.GetUtcNow());
            try{_=await audits.TryApplyAsync(gate,next,audit,token);}catch(Exception)when(!token.IsCancellationRequested){/* exact audit readback */}
        }
        await RequireAuditAsync(audits,scope,request,token);
        // Audit precedes admission. A crash between tables leaves an audit
        // with no execution custody; repeating identical current preview can
        // create the row, conflicting new evidence cannot reuse its identity.
        try{_=await store.TryCreateAsync(ReplayLedger.Initial(request),token);}catch(Exception)when(!token.IsCancellationRequested){/* exact readback */}
        saved=await store.ReadAsync(scope,replayId,token)??throw new InvalidOperationException("Replay custody unconfirmed.");
        RequireSame(saved,scope,actor,replayId,reason,source,job,target,expectedEvidence);
        return Status(saved,clock.GetUtcNow());
    }
    public async Task<ReplayStatus?> ReadStatusAsync(RecoveryScope scope,RecoveryActor actor,Guid replayId,CancellationToken token)
    {
        originals.RequireScope(scope,actor);
        if(replayId==Guid.Empty)throw new InvalidOperationException("Invalid replay identity.");
        var row=await store.ReadAsync(scope,replayId,token);
        if(row==null)
        {
            // A committed audit without custody does not retain the original
            // source key. Current source ownership cannot be established from
            // it without the exact row; never project the audit's job/target.
            var audit=await audits.ReadAuditAsync(scope,replayId,token);
            if(audit==null||audit.Action.ActionId!=replayId)return null;
            OperatorRecovery.RequireSameAction(audit,audit.Action,scope,actor);
            if(audit.Action.Kind!=RecoveryActionKind.RequestReplay||audit.NewReplayRequestId!=replayId
                ||!ReplayLedger.Digest(audit.OriginalJobId)||audit.OriginalJobId!=audit.Action.JobId
                ||!ReplayLedger.Digest(audit.Action.TargetKey)||!ReplayLedger.Digest(audit.FrozenPlanDigest)
                ||!ReplayLedger.Digest(audit.Action.ReplayEvidenceSha256))
                return null;
            return new(replayId,null,null,ReplayExecutionPhase.AwaitingCustody,
                null,null,false,CustodyRecorded:false);
        }
        ReplayLedger.Validate(row);
        if(row.ReplayId!=replayId||row.Request.Actor!=actor||row.Environment!=scope.Environment||row.AccountAlias!=scope.AccountAlias
            ||!scope.SourceKeys.Contains(row.Request.OriginalSource,StringComparer.Ordinal)||!ReplayLedger.Tag(row.StoreETag))
            throw new InvalidOperationException("Replay custody scope differs.");
        await RequireAuditAsync(audits,scope,row.Request,token);
        return Status(row,clock.GetUtcNow());
    }
    internal static ReplayStatus Status(ReplayExecutionState row,DateTimeOffset now)=>new(row.ReplayId,row.JobId,row.TargetKey,row.State,
        row.NextOperation,row.Request.OperationCount,row.State==ReplayExecutionPhase.Uncertain
            ||row.State==ReplayExecutionPhase.Claimed&&now>=row.ClaimExpiresAt,row.ClaimExpiresAt);
    internal static async Task RequireAuditAsync(IReplayAuditStore audits,RecoveryScope scope,ReplayRequest request,CancellationToken token)
    {
        var audit=await audits.ReadAuditAsync(scope,request.ReplayId,token)??throw new InvalidOperationException("Missing replay action audit.");
        OperatorRecovery.RequireSameAction(audit,Action(request),scope,request.Actor);
        if(audit.NewReplayRequestId!=request.ReplayId||audit.OriginalJobId!=request.OriginalJobId||audit.FrozenPlanDigest!=request.PlanSha256
            ||audit.Action.ReplayEvidenceSha256!=request.EvidenceSha256)
            throw new InvalidOperationException("Replay audit differs.");
    }
    private static RecoveryAction Action(ReplayRequest request)=>new(request.ReplayId,request.Environment,request.AccountAlias,
        request.Actor,RecoveryActionKind.RequestReplay,request.Reason,request.OriginalJobId,request.TargetKey,request.EvidenceSha256);
    internal static ReplayRequest Build(RecoveryScope scope,RecoveryActor actor,Guid id,string reason,ReplayOriginal original,DateTimeOffset now)
    {
        if(!ReplayLedger.Eligible(original.Target,now))throw new InvalidOperationException("Replay requires completed or exhausted reconciled original operation.");
        var r=new ReplayRequest(id,scope.Environment,scope.AccountAlias,actor,reason,original.Publication.Intent.Source,
            original.Publication.Intent.Post,original.Command.JobId,original.Target.Target.TargetKey,original.Publication.ETag,
            original.Plan.PlanSha256,original.Target.Target.SnapshotSha256,original.Target.Version,original.Target.StoreETag!,
            original.Target.Target.Operations.Length,"");
        r=r with {EvidenceSha256=ReplayLedger.Evidence(r)};ReplayLedger.ValidateRequest(r);return r;
    }
    private static void RequireSame(ReplayExecutionState state,RecoveryScope scope,RecoveryActor actor,Guid id,string reason,
        string source,string job,string target,string evidence)
    {
        ReplayLedger.Validate(state);
        var r=state.Request;
        if(!ReplayLedger.Tag(state.StoreETag)||r.ReplayId!=id||r.Environment!=scope.Environment||r.AccountAlias!=scope.AccountAlias||r.Actor!=actor
            ||r.Reason!=reason||r.OriginalSource!=source||r.OriginalJobId!=job||r.TargetKey!=target||r.EvidenceSha256!=evidence)
            throw new InvalidOperationException("Replay identity conflict.");
    }
}
