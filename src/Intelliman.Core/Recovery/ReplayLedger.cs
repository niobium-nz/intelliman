using System.Collections.Immutable;
using System.Security.Cryptography;
using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;

namespace Intelliman.Core.Recovery;

public sealed record ReplayRequest(Guid ReplayId,string Environment,string AccountAlias,RecoveryActor Actor,string Reason,
    string OriginalSource,string OriginalPost,string OriginalJobId,string TargetKey,string PublicationETag,
    string PlanSha256,string TargetSnapshotSha256,long OriginalTargetVersion,string OriginalTargetETag,int OperationCount,
    string EvidenceSha256)
{
    public override string ToString()=>nameof(ReplayRequest);
}
public enum ReplayExecutionPhase { Ready,Claimed,Complete,Uncertain,ActionRequired,AwaitingCustody }
public sealed record ReplayReceipt(int OperationIndex,string ProviderIdentitySha256);
public sealed record ReplayExecutionState(ReplayRequest Request,long Version,ReplayExecutionPhase State,int NextOperation,
    ImmutableArray<ReplayReceipt> Receipts,string? ClaimId=null,DateTimeOffset? ClaimExpiresAt=null,string? PendingProviderIdentity=null)
{
    public string? StoreETag { get; init; }
    public Guid ReplayId=>Request.ReplayId;
    public string Environment=>Request.Environment;
    public string AccountAlias=>Request.AccountAlias;
    public string JobId=>Request.OriginalJobId;
    public string TargetKey=>Request.TargetKey;
    public override string ToString()=>nameof(ReplayExecutionState);
}
public sealed record ReplayAdmissionPermit(Guid ReplayId,string JobId,string TargetKey,long ReplayVersion,string ReplayETag,
    string ClaimId,DateTimeOffset ExpiresAt);
public interface IReplayAdmissionGate
{
    Task<ReplayAdmissionPermit?> TryGrantAsync(DispatchPostCommand command,StoredPublicationIntent publication,FrozenDispatchPlan plan,
        TargetDeliveryState originalTarget,ReplayExecutionState replay,string claimId,CancellationToken token);
}
public interface IReplayExecutionStore
{
    Task<ReplayExecutionState?> ReadAsync(RecoveryScope scope,Guid replayId,CancellationToken token);
    Task<bool> TryCreateAsync(ReplayExecutionState initial,CancellationToken token);
    Task<bool> TryReplaceAsync(ReplayExecutionState expected,ReplayExecutionState replacement,CancellationToken token);
}

public static class ReplayLedger
{
    public static string Evidence(ReplayRequest request)
        => Convert.ToHexStringLower(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(request with { EvidenceSha256="" })));
    public static bool Digest(string? value)=>value is { Length:64 }&&value.All(char.IsAsciiHexDigitLower);
    public static bool Tag(string? value)=>!string.IsNullOrWhiteSpace(value)&&value!="*"&&value.Length<=512&&value.Trim()==value;
    public static bool Eligible(TargetDeliveryState target,DateTimeOffset now)
        => !target.PendingAcceptedReceipt && (target.State==TargetState.Complete || target.State==TargetState.Uncertain
            && target.Attempts>=DurableDispatchCoordinator.MaximumAttemptsPerOperation && now>=target.ReconcileUntil);

    public static void ValidateRequest(ReplayRequest r)
    {
        if(r.ReplayId==Guid.Empty||r.Environment!="TEST"||r.Actor.TenantId==Guid.Empty||r.Actor.SubjectId==Guid.Empty
            ||string.IsNullOrWhiteSpace(r.Reason)||r.Reason.Length>512||r.Reason.Any(char.IsControl)
            ||!Digest(r.OriginalPost)||!Digest(r.OriginalJobId)||!Digest(r.TargetKey)||!Tag(r.PublicationETag)
            ||!Digest(r.PlanSha256)||!Digest(r.TargetSnapshotSha256)||r.OriginalTargetVersion<0||!Tag(r.OriginalTargetETag)
            ||r.OperationCount is <1 or >TargetDeliveryLedger.MaximumOperations||r.EvidenceSha256!=Evidence(r)
            ||!(r.OriginalSource.StartsWith("1-",StringComparison.Ordinal)||r.OriginalSource.StartsWith("2-",StringComparison.Ordinal)))
            throw new InvalidDataException("Invalid replay request.");
        SourceIdentity.RequireAlias(r.AccountAlias);SourceIdentity.RequireAlias(r.OriginalSource[2..]);
    }
    public static ReplayExecutionState Initial(ReplayRequest request)
    { ValidateRequest(request);return new(request,0,ReplayExecutionPhase.Ready,0,[]); }
    public static void Validate(ReplayExecutionState state)
    {
        ValidateRequest(state.Request);
        if(state.Version<0||state.NextOperation<0||state.NextOperation>state.Request.OperationCount||state.Receipts.IsDefault
            ||state.Receipts.Length!=state.NextOperation||(state.State==ReplayExecutionPhase.Complete)!=(state.NextOperation==state.Request.OperationCount)
            ||state.Receipts.Where((r,i)=>r.OperationIndex!=i||!Digest(r.ProviderIdentitySha256)).Any()
            ||(state.PendingProviderIdentity!=null&&!Digest(state.PendingProviderIdentity)))
            throw new InvalidDataException("Invalid replay state.");
        bool noClaim=state.ClaimId==null&&state.ClaimExpiresAt==null;
        bool valid=state.State switch
        {
            ReplayExecutionPhase.Claimed=>state.ClaimId is {Length:>0 and <=128}&&state.ClaimExpiresAt is {Offset:var offset}
                &&offset==TimeSpan.Zero&&state.PendingProviderIdentity==null,
            ReplayExecutionPhase.Uncertain=>noClaim,
            ReplayExecutionPhase.Ready or ReplayExecutionPhase.Complete or ReplayExecutionPhase.ActionRequired=>noClaim&&state.PendingProviderIdentity==null,
            _=>false
        };
        if(!valid||(state.Version==0&&(state.State!=ReplayExecutionPhase.Ready||state.NextOperation!=0)))
            throw new InvalidDataException("Invalid replay claim.");
    }
    public static ReplayExecutionState Claim(ReplayExecutionState state,string claimId,DateTimeOffset now)
    {
        Validate(state);
        if(state.State!=ReplayExecutionPhase.Ready||string.IsNullOrWhiteSpace(claimId)||claimId.Length>128||now.Offset!=TimeSpan.Zero)
            throw new InvalidOperationException("Replay operation cannot be admitted.");
        return state with {Version=checked(state.Version+1),State=ReplayExecutionPhase.Claimed,ClaimId=claimId,ClaimExpiresAt=now.AddMinutes(1)};
    }
    public static ReplayExecutionState Observe(ReplayExecutionState claim,string claimId,DateTimeOffset now,DispatchSubmissionResult result,string binding)
    {
        Validate(claim);
        if(claim.State!=ReplayExecutionPhase.Claimed||claim.ClaimId!=claimId||now>=claim.ClaimExpiresAt||now.Offset!=TimeSpan.Zero)
            throw new InvalidOperationException("Replay claim expired or superseded.");
        bool verified=result.VerifiedBindingSha256==binding&&Digest(result.VerifiedProviderIdentitySha256);
        if(result.Outcome==DispatchSubmissionOutcome.ProviderAccepted&&verified)
        {
            int next=claim.NextOperation+1;
            return claim with {Version=checked(claim.Version+1),NextOperation=next,
                State=next==claim.Request.OperationCount?ReplayExecutionPhase.Complete:ReplayExecutionPhase.Ready,
                Receipts=claim.Receipts.Add(new(claim.NextOperation,result.VerifiedProviderIdentitySha256!)),ClaimId=null,ClaimExpiresAt=null};
        }
        bool refused=result.Outcome==DispatchSubmissionOutcome.ProvenBeforeSubmitFailure&&result.VerifiedProviderIdentitySha256==null;
        return claim with {Version=checked(claim.Version+1),State=refused?ReplayExecutionPhase.ActionRequired:ReplayExecutionPhase.Uncertain,
            PendingProviderIdentity=verified?result.VerifiedProviderIdentitySha256:null,ClaimId=null,ClaimExpiresAt=null};
    }
    public static ReplayExecutionState Expire(ReplayExecutionState claim,DateTimeOffset now)
    {
        Validate(claim);
        if(claim.State!=ReplayExecutionPhase.Claimed||now<claim.ClaimExpiresAt||now.Offset!=TimeSpan.Zero)
            throw new InvalidOperationException("Replay claim is not expired.");
        return claim with {Version=checked(claim.Version+1),State=ReplayExecutionPhase.Uncertain,ClaimId=null,ClaimExpiresAt=null};
    }
    public static bool Exact(ReplayExecutionState a,ReplayExecutionState b)
        => JsonSerializer.SerializeToUtf8Bytes(a with {StoreETag=null}).AsSpan()
            .SequenceEqual(JsonSerializer.SerializeToUtf8Bytes(b with {StoreETag=null}));
    public static void RequireTransition(ReplayExecutionState expected,ReplayExecutionState replacement)
    {
        Validate(expected);Validate(replacement);
        ReplayExecutionState? allowed=null;
        if(expected.State==ReplayExecutionPhase.Ready&&replacement.State==ReplayExecutionPhase.Claimed)
            allowed=Claim(expected,replacement.ClaimId!,replacement.ClaimExpiresAt!.Value.AddMinutes(-1));
        else if(expected.State==ReplayExecutionPhase.Claimed)
        {
            var before=expected.ClaimExpiresAt!.Value.AddTicks(-1);
            if(replacement.NextOperation==expected.NextOperation+1)
                allowed=Observe(expected,expected.ClaimId!,before,new(DispatchSubmissionOutcome.ProviderAccepted,"binding",replacement.Receipts[^1].ProviderIdentitySha256),"binding");
            else if(replacement.State==ReplayExecutionPhase.ActionRequired)
                allowed=Observe(expected,expected.ClaimId!,before,new(DispatchSubmissionOutcome.ProvenBeforeSubmitFailure),"binding");
            else if(replacement.State==ReplayExecutionPhase.Uncertain)
                allowed=Observe(expected,expected.ClaimId!,before,new(DispatchSubmissionOutcome.Unknown,"binding",replacement.PendingProviderIdentity),"binding");
        }
        if(allowed==null||!Exact(allowed,replacement)||expected.StoreETag!=replacement.StoreETag)
            throw new InvalidOperationException("Invalid replay ledger transition.");
    }
}
