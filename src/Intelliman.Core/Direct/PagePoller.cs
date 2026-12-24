using Intelliman.Contracts.Direct;
using Intelliman.Core.Preprocessing;
using Niobium.SNS.Facebook;

namespace Intelliman.Core.Direct;

public sealed class PageSelection
{
    public PageSelection(string sourceId, string pageId, string? pageUrl, DateTimeOffset watchStartUtc,
        string? trialPostId = null)
    {
        Source = new SourceIdentity(SourceKind.FacebookPage, sourceId);
        if (string.IsNullOrWhiteSpace(pageId) || !pageId.All(char.IsAsciiDigit) || pageId.Length > 32
            || watchStartUtc == default || watchStartUtc.Offset != TimeSpan.Zero
            || (trialPostId is not null && (trialPostId.Length is < 1 or > 256
                || trialPostId.Any(c => !char.IsAsciiLetterOrDigit(c) && c is not ('_' or '-' or '.' or ':')))))
        {
            throw new ArgumentException("Expected a numeric Page ID, an explicit UTC start and a valid post ID when trial mode is enabled.");
        }

        PageId = pageId;
        Address = pageUrl ?? pageId;
        WatchStartUtc = watchStartUtc;
        TrialPostId = trialPostId;
    }

    public SourceIdentity Source { get; }
    public string PageId { get; }
    public string Address { get; }
    public DateTimeOffset WatchStartUtc { get; }
    public string? TrialPostId { get; }
}

public sealed record PagePollResult(int Batches, int Published, int Known, int Unsupported, int UnverifiedTimes,
    int PersistedPending = 0);

public sealed class PagePoller(IFacebookPageReader reader, EdgeRoutes routes, ImageWriter images,
    SourceTracking tracking, Func<DispatchPostCommand, CancellationToken, Task> publish, TimeProvider clock,
    PublicationOutbox? durable = null, PreprocessRoutes? selection = null, PreprocessSourceOutbox? preprocess = null)
{
    public async Task<PagePollResult> PollAsync(PageSelection page, int batchLimit, CancellationToken token)
    {
        ArgumentOutOfRangeException.ThrowIfNegativeOrZero(batchLimit);
        if (page.TrialPostId is not null)
        {
            return await PollTrialAsync(page, batchLimit, token);
        }

        int batches = 0;
        int published = 0;
        int pending = 0;
        int known = 0;
        int unsupported = 0;
        int unverified = 0;
        DateTimeOffset? previous = await tracking.LastCompletedAsync(page.Source, token);
        bool complete = false;
        await foreach (FacebookPostBatch batch in reader.ReadByIdAsync(page.PageId, token))
        {
            token.ThrowIfCancellationRequested();
            if (batch.PageId != page.PageId)
            {
                throw new InvalidDataException("Public Page identity changed.");
            }

            batches++;
            unverified += batch.UnverifiedTimes;
            bool reachedBoundary = batch.Posts.Count > 0;
            foreach (FacebookPublication entry in batch.Posts)
            {
                if (entry.PublishedAt < page.WatchStartUtc)
                {
                    continue;
                }

                bool observed = await tracking.WasObservedAsync(page.Source, entry.Id, token);
                if (observed)
                {
                    known++;
                    // An earlier interrupted poll may have recorded just the first batch.
                    if (previous is null || entry.PublishedAt >= previous)
                    {
                        reachedBoundary = false;
                    }

                    continue;
                }

                reachedBoundary = false;
                bool empty = entry.Photos.Count == 0 && string.IsNullOrWhiteSpace(entry.Text);
                if (entry.UnsupportedMedia || empty)
                {
                    unsupported++;
                }

                if (empty)
                {
                    await tracking.SkipUnsupportedAsync(page.Source, entry.Id, clock.GetUtcNow(), token);
                    continue;
                }

                if (await ForwardAsync(page, entry, token) == SourcePublicationOutcome.Published)
                    published++;
                else
                    pending++;
            }

            // Do not mistake an author-filtered empty batch for the end of a feed.
            if (!batch.HasMore || reachedBoundary)
            {
                complete = true;
                break;
            }

            if (batches == batchLimit)
            {
                break;
            }
        }

        if (!complete)
        {
            throw new InvalidDataException("Page poll incomplete within the batch limit.");
        }

        await tracking.CompleteAsync(page.Source, clock.GetUtcNow(), token);
        return new PagePollResult(batches, published, known, unsupported, unverified, pending);
    }

    private async Task<PagePollResult> PollTrialAsync(PageSelection page, int batchLimit, CancellationToken token)
    {
        int batches = 0;
        int unverified = 0;
        await foreach (FacebookPostBatch batch in reader.ReadByIdAsync(page.PageId, token))
        {
            token.ThrowIfCancellationRequested();
            if (batch.PageId != page.PageId)
            {
                throw new InvalidDataException("Public Page identity changed.");
            }

            batches++;
            unverified += batch.UnverifiedTimes;
            FacebookPublication[] selected = batch.Posts.Where(entry => entry.Id == page.TrialPostId).Take(2).ToArray();
            if (selected.Length != 0)
            {
                if (selected.Length != 1 || selected[0].PublishedAt != page.WatchStartUtc
                    || selected[0].Photos.Count is < 1 or > 8)
                {
                    throw new InvalidDataException("The selected trial publication did not match.");
                }

                FacebookPublication entry = selected[0];
                if (await tracking.WasObservedAsync(page.Source, entry.Id, token))
                {
                    return new PagePollResult(batches, 0, 1, 0, unverified);
                }

                var outcome = await ForwardAsync(page, entry, token);
                // A targeted trial must not advance the ordinary timeline checkpoint.
                return new PagePollResult(batches, outcome == SourcePublicationOutcome.Published ? 1 : 0,
                    0, entry.UnsupportedMedia ? 1 : 0, unverified,
                    outcome == SourcePublicationOutcome.PersistedPending ? 1 : 0);
            }

            if (!batch.HasMore || batches == batchLimit)
            {
                break;
            }
        }

        throw new InvalidDataException("The selected trial publication was not found within the read budget.");
    }

    private async Task<SourcePublicationOutcome> ForwardAsync(PageSelection page, FacebookPublication entry, CancellationToken token)
    {
        List<MediaReference> media = [];
        foreach (FacebookPhoto photo in entry.Photos)
        {
            FacebookImage image = await reader.DownloadAsync(photo, token);
            media.Add(await images.StoreAsync(image.ContentType, image.Bytes.ToArray(), token));
        }

        RelayPost post = new(page.Source, entry.Id, entry.PublishedAt, clock.GetUtcNow(),
            entry.Text, media, entry.Permalink);
        DispatchPostCommand command = routes.Route(post);
        return await SourcePublication.ForwardAsync(command, tracking, routes, durable, publish, token, selection, preprocess);
    }
}
