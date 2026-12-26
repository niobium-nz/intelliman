using Intelliman.Core.Direct;

namespace Intelliman.Core.Recovery;

// Deliberate replay uses the original immutable command/target and a *separate*
// durable replay claim. Original publication/target state is never mutated.
// No broker publication, provider post-ID forgery or ordinary retry path.
public sealed class ReplayExecutionCoordinator(ReplayOriginalReader originals,IReplayAuditStore audits,IReplayExecutionStore store,
    IDispatchBindingResolver bindings,IDurableDispatchTransport transport,IReplayAdmissionGate gate,TimeProvider clock)
{
    private static readonly TimeSpan OperationBudget=TimeSpan.FromSeconds(20);
    private static readonly TimeSpan PersistenceBudget=TimeSpan.FromSeconds(15);
    public const int OperationsPerInvocation=3;

    public async Task<ReplayStatus> RunAsync(RecoveryScope scope,RecoveryActor actor,Guid replayId,CancellationToken token)
    {
        originals.RequireScope(scope,actor);
        if(replayId==Guid.Empty)throw new InvalidOperationException("Invalid replay identity.");
        var state=await ReadAsync(scope,replayId,token);
        if(state.Request.Actor!=actor)throw new InvalidOperationException("Replay actor differs.");
        await ReplayAdmission.RequireAuditAsync(audits,scope,state.Request,token);
        // A restarted or concurrent caller does not own an existing claim.
        // Terminal results never go through provider or configured route reads.
        if(state.State==ReplayExecutionPhase.Claimed)
        {
            if(clock.GetUtcNow()>=state.ClaimExpiresAt)
                state=await ReplaceReadAsync(scope,state,ReplayLedger.Expire(state,clock.GetUtcNow()),token)
                    ??await ReadAsync(scope,replayId,token);
            return ReplayAdmission.Status(state,clock.GetUtcNow());
        }
        if(state.State!=ReplayExecutionPhase.Ready)return ReplayAdmission.Status(state,clock.GetUtcNow());
        for(int operation=0;operation<OperationsPerInvocation;operation++)
        {
            token.ThrowIfCancellationRequested();
            var req=state.Request;
            var original=await originals.ReadAsync(scope,actor,req.OriginalSource,req.OriginalJobId,req.TargetKey,token,req.OriginalPost);
            var current=ReplayAdmission.Build(scope,actor,replayId,req.Reason,original,clock.GetUtcNow());
            if(current!=req)throw new InvalidOperationException("Replay original ownership changed.");
            var route=await bindings.ResolveAsync(original.Command,token);
            if(route.ConfigurationVersion!=original.Command.ConfigurationVersion||route.RouteId!=original.Command.RouteId
                ||route.Source!=original.Command.Post.Source||route.Bindings.IsDefaultOrEmpty
                ||route.Bindings.Length!=original.Command.Destinations.Count
                ||route.Bindings.Any(b=>!b.OwningIdentityVerified||b.AccountAlias!=scope.AccountAlias)
                ||!route.Bindings.Select(b=>b.GroupAlias).SequenceEqual(original.Command.Destinations.Select(d=>d.DestinationId)))
                throw new InvalidOperationException("Replay current route ownership differs.");
            TargetDeliveryLedger.RequireSamePlan(original.Plan,TargetDeliveryLedger.FreezePlan(original.Command,scope.AccountAlias,
                route.Bindings.Select(b=>b.BindingSha256).ToArray()));
            string claimId=Guid.NewGuid().ToString("N");
            var permit=await gate.TryGrantAsync(original.Command,original.Publication,original.Plan,original.Target,state,claimId,token);
            if(!ValidPermit(permit,state,claimId,clock.GetUtcNow()))return ReplayAdmission.Status(state,clock.GetUtcNow());
            var claim=ReplayLedger.Claim(state,claimId,clock.GetUtcNow());
            var admitted=await ReplaceReadAsync(scope,state,claim,token);
            if(admitted==null)return ReplayAdmission.Status(await ReadAsync(scope,replayId,token),clock.GetUtcNow());
            var now=clock.GetUtcNow();
            var deadline=now+OperationBudget;
            if(permit!.ExpiresAt<deadline)deadline=permit.ExpiresAt;
            DispatchSubmissionResult result;
            if(deadline<=now||admitted.ClaimExpiresAt<=deadline+PersistenceBudget)
                result=new(DispatchSubmissionOutcome.ProvenBeforeSubmitFailure);
            else
            {
                var budget=deadline-now;
                using var callBudget=new CancellationTokenSource(budget,clock);
                using var call=CancellationTokenSource.CreateLinkedTokenSource(token,callBudget.Token);
                try
                {
                    result=await transport.SubmitAsync(new(original.Command,original.Target.Target,admitted.NextOperation,claimId,deadline),call.Token)
                        .WaitAsync(budget,clock,token);
                }
                catch(Exception){result=new(DispatchSubmissionOutcome.Unknown);}
            }
            using var cleanup=new CancellationTokenSource(PersistenceBudget,clock);
            now=clock.GetUtcNow();
            if(now>=admitted.ClaimExpiresAt)
            {
                var expired=ReplayLedger.Expire(admitted,now);
                state=await ReplaceReadAsync(scope,admitted,expired,cleanup.Token)??await ReadAsync(scope,replayId,cleanup.Token);
                return ReplayAdmission.Status(state,clock.GetUtcNow());
            }
            var outcome=ReplayLedger.Observe(admitted,claimId,now,result,original.Target.Target.BindingSha256);
            var recorded=await ReplaceReadAsync(scope,admitted,outcome,cleanup.Token);
            if(recorded==null)
            {
                var read=await ReadAsync(scope,replayId,cleanup.Token);
                if(ReplayLedger.Exact(read,admitted)&&read.StoreETag==admitted.StoreETag&&clock.GetUtcNow()<admitted.ClaimExpiresAt)
                    recorded=await ReplaceReadAsync(scope,read,outcome,cleanup.Token);
                if(recorded==null)
                {
                    read=await ReadAsync(scope,replayId,cleanup.Token);
                    if(outcome.NextOperation>admitted.NextOperation&&ReplayLedger.Exact(read,admitted)
                        &&read.StoreETag==admitted.StoreETag&&clock.GetUtcNow()<admitted.ClaimExpiresAt)
                    {
                        var uncertain=ReplayLedger.Observe(read,claimId,clock.GetUtcNow(),
                            new(DispatchSubmissionOutcome.Unknown,original.Target.Target.BindingSha256,result.VerifiedProviderIdentitySha256),
                            original.Target.Target.BindingSha256);
                        read=await ReplaceReadAsync(scope,read,uncertain,cleanup.Token)??await ReadAsync(scope,replayId,cleanup.Token);
                    }
                    return ReplayAdmission.Status(read,clock.GetUtcNow());
                }
            }
            state=recorded;
            if(state.State!=ReplayExecutionPhase.Ready)return ReplayAdmission.Status(state,clock.GetUtcNow());
        }
        return ReplayAdmission.Status(state,clock.GetUtcNow());
    }

    private static bool ValidPermit(ReplayAdmissionPermit? permit,ReplayExecutionState row,string claimId,DateTimeOffset now)
        => permit!=null&&permit.ReplayId==row.ReplayId&&permit.JobId==row.JobId&&permit.TargetKey==row.TargetKey
            &&permit.ReplayVersion==row.Version&&permit.ReplayETag==row.StoreETag&&permit.ClaimId==claimId
            &&permit.ExpiresAt.Offset==TimeSpan.Zero&&permit.ExpiresAt>now;

    private async Task<ReplayExecutionState> ReadAsync(RecoveryScope scope,Guid id,CancellationToken token)
    {
        var row=await store.ReadAsync(scope,id,token)??throw new InvalidOperationException("Replay custody missing.");
        ReplayLedger.Validate(row);
        if(row.ReplayId!=id||row.Environment!=scope.Environment||row.AccountAlias!=scope.AccountAlias
            ||!scope.SourceKeys.Contains(row.Request.OriginalSource,StringComparer.Ordinal)||!ReplayLedger.Tag(row.StoreETag))
            throw new InvalidOperationException("Replay custody scope differs.");
        return row;
    }

    private async Task<ReplayExecutionState?> ReplaceReadAsync(RecoveryScope scope,ReplayExecutionState previous,
        ReplayExecutionState replacement,CancellationToken token)
    {
        try{_=await store.TryReplaceAsync(previous,replacement,token);}catch(Exception)when(!token.IsCancellationRequested){/* exact readback */}
        var row=await ReadAsync(scope,previous.ReplayId,token);
        return ReplayLedger.Exact(row,replacement)&&row.StoreETag!=previous.StoreETag?row:null;
    }
}
