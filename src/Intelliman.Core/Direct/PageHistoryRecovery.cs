using Intelliman.Contracts.Direct;
using Niobium.SNS.Facebook;

namespace Intelliman.Core.Direct;

// Explicit, bounded Page gap recovery; no automatic extra paid polling or
// direct provider submission. Captured originals use the same publication
// outbox and source key as the live reader, and cloud recovery owns handoff.
public sealed class PageHistoryRecovery(IFacebookPageReader reader, ImageWriter images, SourceTracking tracking,
    EdgeRoutes routes, PublicationOutbox outbox, HistoryCoveragePersistence coverage, TimeProvider clock)
{
    public async Task<HistoryCoverageReceipt> RecoverAsync(PageSelection page, HistoryWindow window,
        CancellationToken token)
    {
        if (page.TrialPostId is not null || page.WatchStartUtc != window.WatchStartUtc)
            throw new ArgumentException("Expected the configured non-trial source and watch start.");
        _ = await coverage.LoadAsync(page.Source, page.WatchStartUtc, token);
        var history = new PageHistoryReader(reader, images, async (post, cancellation) =>
        {
            _ = await outbox.CaptureAsync(routes.Route(post), cancellation);
        }, tracking.SkipUnsupportedAsync, clock);
        var reconciler = new HistoryReconciler(clock, tracking.WasObservedAsync);
        SourceHistoryCoverage result = await reconciler.ReconcileAsync(page.Source, window,
            history.ReadAsync(page, window, token), token);
        return await coverage.PersistAsync(page.Source, page.WatchStartUtc, result, token);
    }
}
