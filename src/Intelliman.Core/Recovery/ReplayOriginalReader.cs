using System.Collections.Immutable;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;

namespace Intelliman.Core.Recovery;

public interface IReplayOriginalLocator
{
    Task<string?> FindPostAsync(RecoveryScope scope,string sourceKey,string jobId,CancellationToken token);
}

public sealed record ReplayOriginal(StoredPublicationIntent Publication,DispatchPostCommand Command,FrozenDispatchPlan Plan,
    TargetDeliveryState Target,ImmutableArray<TargetDeliveryState> AllTargets,DateTimeOffset ObservedAt)
{
    public RecoveryJobObservation Observation(string environment)=>new(environment,Publication.Intent,Plan,AllTargets,ObservedAt);
}

// Exact source/job lookup followed by existing authoritative point reads. The
// configured route check has no provider I/O; execution re-resolves live binding.
public sealed class ReplayOriginalReader(IReplayOriginalLocator locator,IPublicationIntentStore publications,
    IPublicationPayloadStore payloads,ITargetDeliveryStore targets,Func<DispatchPostCommand,FrozenDispatchPlan,bool> ownsConfigured,TimeProvider clock)
{
    public async Task<ReplayOriginal> ReadAsync(RecoveryScope scope,RecoveryActor actor,string sourceKey,string jobId,
        string targetKey,CancellationToken token,string? postKey=null)
    {
        OperatorRecovery.Authorize(scope,actor);
        if(scope.Environment!="TEST"||scope.Role!=RecoveryRole.Sender||!scope.SourceKeys.Contains(sourceKey,StringComparer.Ordinal)
            ||!ReplayLedger.Digest(jobId)||!ReplayLedger.Digest(targetKey))
            throw new InvalidOperationException("Replay original scope denied.");
        string post=postKey??await locator.FindPostAsync(scope,sourceKey,jobId,token)
            ??throw new InvalidOperationException("Original publication not found.");
        if(!ReplayLedger.Digest(post))throw new InvalidOperationException("Invalid original post key.");
        var publication=await publications.ReadAsync(sourceKey,post,token)??throw new InvalidOperationException("Original publication missing.");
        var intent=publication.Intent;
        if(intent.Source!=sourceKey||intent.Post!=post||intent.JobId!=jobId
            ||intent.State is not(PublicationIntent.Publishing or PublicationIntent.Acknowledged))
            throw new InvalidOperationException("Original publication not admitted.");
        byte[] payload=await payloads.ReadAsync(intent.PayloadSha256,intent.PayloadLength,token);
        var command=PublicationIntentTransitions.Decode(intent,payload);
        var plan=await targets.ReadPlanAsync(jobId,token)??throw new InvalidOperationException("Original manifest missing.");
        _=TargetDeliveryLedger.ValidatePayload(plan,payload);
        if(plan.Targets.Any(t=>t.AccountAlias!=scope.AccountAlias)||!ownsConfigured(command,plan))
            throw new InvalidOperationException("Original route or owner differs.");
        var rows=ImmutableArray.CreateBuilder<TargetDeliveryState>();
        foreach(var frozen in plan.Targets)
        {
            var row=await targets.ReadAsync(jobId,frozen.TargetKey,token)??throw new InvalidOperationException("Original target row missing.");
            TargetDeliveryLedger.ValidateState(row);TargetDeliveryLedger.RequireSameSnapshot(row,frozen);
            if(!ReplayLedger.Tag(row.StoreETag))throw new InvalidOperationException("Original target ETag missing.");
            rows.Add(row);
        }
        var target=rows.SingleOrDefault(t=>t.Target.TargetKey==targetKey)??throw new InvalidOperationException("Original target out of scope.");
        return new(publication,command,plan,target,rows.ToImmutable(),clock.GetUtcNow());
    }
}
