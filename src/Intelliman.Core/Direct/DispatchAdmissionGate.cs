using Intelliman.Contracts.Direct;

namespace Intelliman.Core.Direct;

// This permit is issued before the target claim. Its exact version/ETag and
// claim ID bind it to one conditional target transition; expiry is checked
// before and after that transition. It is not a second delivery ledger.
public sealed record DispatchAdmissionPermit(string JobId, string TargetKey, long TargetVersion,
    string TargetETag, string ClaimId, DateTimeOffset ExpiresAt);

public interface IDispatchAdmissionGate
{
    Task<DispatchAdmissionPermit?> TryGrantAsync(DispatchPostCommand command, StoredPublicationIntent publication,
        FrozenDispatchPlan plan, TargetDeliveryState target, string claimId, Guid? repairId, CancellationToken token);
}
