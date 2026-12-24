using Intelliman.Core.Direct;

namespace Intelliman.Core.Recovery;

// Resume is an ordinary same-job targeted invocation, not replay and never an
// attempt-cap reset. Actual admission still uses the normal gate/target CAS.
public sealed class OperatorJobResume(ReplayOriginalReader originals,IReplayAuditStore audits,DurableDispatchCoordinator coordinator,TimeProvider clock)
{
    public async Task<DurableDispatchTargetResult> ResumeAsync(RecoveryScope scope,RecoveryActor actor,Guid actionId,string reason,
        string source,string job,string target,CancellationToken token)
    {
        var original=await originals.ReadAsync(scope,actor,source,job,target,token);
        var action=new RecoveryAction(actionId,scope.Environment,scope.AccountAlias,actor,RecoveryActionKind.ResumeJob,reason,job,target);
        var prior=await audits.ReadAuditAsync(scope,actionId,token);
        if(prior==null)
        {
            var gate=await audits.ReadGateAsync(scope,token)??throw new InvalidOperationException("Recovery gate unavailable.");
            var (next,audit)=OperatorRecovery.Apply(scope,actor,gate,action,original.Observation(scope.Environment),clock.GetUtcNow());
            try{_=await audits.TryApplyAsync(gate,next,audit,token);}catch(Exception)when(!token.IsCancellationRequested){/* exact readback */}
            prior=await audits.ReadAuditAsync(scope,actionId,token);
        }
        if(prior==null)throw new InvalidOperationException("Resume audit unconfirmed.");
        OperatorRecovery.RequireSameAction(prior,action,scope,actor);
        if(prior.OriginalJobId!=job||prior.FrozenPlanDigest!=original.Plan.PlanSha256||prior.NewReplayRequestId!=null)
            throw new InvalidOperationException("Resume audit differs.");
        return await coordinator.RunSelectedAsync(original.Command,target,token);
    }
}
