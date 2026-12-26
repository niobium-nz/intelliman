#if INTELLIMAN_WAHA_HISTORY
using Intelliman.Core.Direct;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Direct;

// Registered only for the explicit owning hosted target-history capability. The role-local
// caller owns the durable reservation and exact immutable binding. The private
// guard verifies the selected live account and returns an identity-only proof.
internal sealed class ScopedWahaTargetHistory(IWahaRetainedTargetHistory reader,ITargetDeliveryStore store,
    string accountAlias,string fingerprint,IReadOnlyDictionary<string,string> allowedGroups,TimeProvider clock) : ITargetHistory
{
    public async Task<TargetHistoryEvidence> ReadAsync(TargetHistoryRequest request,CancellationToken token)
    {
        var target=request.Target;
        if(request.MaximumEntries is <1 or >TargetDeliveryLedger.MaximumHistoryEntries
            ||request.ExpectedProviderIdentity is not {Length:64} identity||!identity.All(char.IsAsciiHexDigitLower)
            ||target.AccountAlias!=accountAlias||!allowedGroups.TryGetValue(target.GroupAlias,out string? group)
            ||target.BindingSha256!=CatalogDispatchBindings.BindingDigest(accountAlias,target.GroupAlias,group,fingerprint)
            ||clock.GetUtcNow()>=request.Deadline)
            return new(HistoryStrength.Absent,0,null);
        var state=await store.ReadAsync(target.JobId,target.TargetKey,token);
        if(state==null||string.IsNullOrWhiteSpace(state.StoreETag)||state.StoreETag=="*"
            ||state.PendingAcceptedReceipt||state.State!=TargetState.Uncertain||state.LastHistory!=HistoryStrength.Inconclusive
            ||state.Index!=request.OperationIndex||state.PendingProviderIdentity!=identity)
            return new(HistoryStrength.Absent,0,null);
        TargetDeliveryLedger.RequireSameSnapshot(state,target);
        var authoritative=TargetDeliveryLedger.HistoryRequest(state,clock.GetUtcNow());
        if(authoritative.OperationIndex!=request.OperationIndex||authoritative.ExpectedProviderIdentity!=request.ExpectedProviderIdentity
            ||authoritative.FromInclusive!=request.FromInclusive||authoritative.Deadline!=request.Deadline
            ||authoritative.MaximumEntries!=request.MaximumEntries)
            return new(HistoryStrength.Absent,0,null);
        var end=clock.GetUtcNow();
        if(end>request.Deadline)end=request.Deadline;
        if(end<=request.FromInclusive)return new(HistoryStrength.Absent,0,null);
        var result=await reader.ReadKnownOutboundAsync(group,fingerprint,identity,request.FromInclusive,end,
            request.MaximumEntries,token);
        if(result.InspectedEntries<0||result.InspectedEntries>request.MaximumEntries)
            return new(HistoryStrength.Inconclusive,0,null);
        var current=await store.ReadAsync(target.JobId,target.TargetKey,token);
        if(current==null||current.Version!=state.Version||current.StoreETag!=state.StoreETag
            ||current.State!=TargetState.Uncertain||current.PendingProviderIdentity!=identity
            ||current.PendingAcceptedReceipt||current.LastHistory!=HistoryStrength.Inconclusive||current.Index!=request.OperationIndex
            ||clock.GetUtcNow()>=request.Deadline)
            return new(HistoryStrength.Inconclusive,result.InspectedEntries,null);
        TargetDeliveryLedger.RequireSameSnapshot(current,target);
        return result.ExactIdentityFound&&result.InspectedEntries>0
            ? new(HistoryStrength.ExactVerifiedIdentity,result.InspectedEntries,identity)
            : new(HistoryStrength.Inconclusive,result.InspectedEntries,null);
    }
}
#endif
