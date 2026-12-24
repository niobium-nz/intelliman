namespace Intelliman.Core.Recovery;

// Only an adapter that proves it never invoked a downstream notification
// action may signal a known pre-handoff failure. An ordinary exception or
// timeout is uncertain.
public sealed class NoticeNotSubmittedException : Exception { }

public sealed class SessionNoticeDelivery(ISessionNoticeStore store, ISessionNoticeHandoff handoff, TimeProvider clock)
{
    public async Task<SessionNotice?> RunAsync(RecoveryScope scope, string noticeId, CancellationToken token)
    {
        var coordinator = new SessionNoticeCoordinator(store);
        var claim = await coordinator.TryClaimAsync(scope, noticeId, Guid.NewGuid(), clock.GetUtcNow(), token);
        if (claim == null)
            return await store.ReadNoticeAsync(scope, noticeId, token);
        string? receipt = null;
        bool notSubmitted = false;
        using (var budget = new CancellationTokenSource(TimeSpan.FromSeconds(20), clock))
        using (var linked = CancellationTokenSource.CreateLinkedTokenSource(token, budget.Token))
        {
            try
            {
                if (clock.GetUtcNow() >= claim.ClaimExpiresAt)
                    return claim;
                linked.Token.ThrowIfCancellationRequested();
                receipt = await handoff.HandoffAsync(claim, linked.Token).WaitAsync(TimeSpan.FromSeconds(20), clock, token);
            }
            catch (NoticeNotSubmittedException) { notSubmitted = true; }
            catch (Exception) { /* possibly accepted; preserve uncertainty */ }
        }
        // Bounded independent custody of the result after caller cancellation.
        // A lost conditional response is point-read, never another handoff.
        using var cleanup = new CancellationTokenSource(TimeSpan.FromSeconds(15), clock);
        DateTimeOffset now = clock.GetUtcNow();
        if (now >= claim.ClaimExpiresAt)
            return await store.ReadNoticeAsync(scope, noticeId, cleanup.Token);
        Guid claimId = claim.ClaimId!.Value;
        var next = receipt is { Length: 64 } && receipt.All(char.IsAsciiHexDigitLower)
            ? SessionNotifications.Acknowledge(claim, claim.Version, claimId, now, receipt)
            : notSubmitted ? SessionNotifications.RefuseBeforeHandoff(claim, claim.Version, claimId, now)
            : SessionNotifications.MarkUncertain(claim, claim.Version, claimId, now);
        try { _ = await store.TryReplaceNoticeAsync(claim, next, cleanup.Token); }
        catch (Exception) when (!cleanup.IsCancellationRequested) { /* response may have been lost */ }
        return await store.ReadNoticeAsync(scope, noticeId, cleanup.Token);
    }
}
