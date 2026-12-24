namespace Intelliman.Core.Direct;

// The installed private supervisor admits no history GET, and the pinned
// NOWEB session deliberately has no durable history store. Absence here means
// no usable evidence, NOT an observed empty provider history or failed delivery.
// No WAHA HTTP client, credential, URL, or provider request is present.
public sealed class UnavailableWahaTargetHistory : ITargetHistory
{
    public Task<TargetHistoryEvidence> ReadAsync(TargetHistoryRequest request, CancellationToken token)
    {
        ArgumentNullException.ThrowIfNull(request);
        token.ThrowIfCancellationRequested();
        if (request.MaximumEntries is < 1 or > TargetDeliveryLedger.MaximumHistoryEntries
            || request.FromInclusive > request.Deadline)
            throw new ArgumentException("Invalid history bounds.");
        return Task.FromResult(new TargetHistoryEvidence(HistoryStrength.Absent, 0, null));
    }
}
