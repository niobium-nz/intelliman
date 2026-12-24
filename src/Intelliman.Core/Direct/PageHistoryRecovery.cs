using Intelliman.Contracts.Direct;
using Intelliman.Core.Preprocessing;
using Niobium.SNS.Facebook;

namespace Intelliman.Core.Direct;

// Explicit, bounded Page gap recovery; no automatic extra paid polling or
// direct provider submission. Captured originals use the same publication
// outbox and source key as the live reader, and cloud recovery owns handoff.
public sealed class PageHistoryRecovery(IFacebookPageReader reader, ImageWriter images, SourceTracking tracking,
    EdgeRoutes routes, PublicationOutbox outbox, HistoryCoveragePersistence coverage, TimeProvider clock,
    PreprocessRoutes? selection = null, PreprocessSourceOutbox? preprocess = null)
{
    public async Task<HistoryCoverageReceipt> RecoverAsync(PageSelection page, HistoryWindow window,
        CancellationToken token)
    {
        if (page.TrialPostId is not null || page.WatchStartUtc != window.WatchStartUtc
            || window.ThroughUtc > clock.GetUtcNow())
            throw new ArgumentException("Expected the configured non-trial source, watch start and past window.");
        _ = await coverage.LoadAsync(page.Source, page.WatchStartUtc, token);
        var history = new PageHistoryReader(reader, images, async (post, cancellation) =>
        {
            DispatchPostCommand command = routes.Route(post);
            if (selection?.Select(command) is { } preprocessCommand)
            {
                if (preprocess is null) throw new InvalidOperationException("Preprocess input custody is not configured.");
                _ = await preprocess.CaptureAsync(preprocessCommand, cancellation);
            }
            else _ = await outbox.CaptureAsync(command, cancellation);
        }, tracking.SkipUnsupportedAsync, clock);
        var reconciler = new HistoryReconciler(clock, tracking.WasObservedAsync);
        SourceHistoryCoverage result = await reconciler.ReconcileAsync(page.Source, window,
            history.ReadAsync(page, window, token), token);
        return await coverage.PersistAsync(page.Source, page.WatchStartUtc, result, token);
    }
}
