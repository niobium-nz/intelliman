using Intelliman.Contracts.Direct;
using Niobium.Facebook;

namespace Intelliman.Core.Direct;

public sealed class PageSelection
{
    public PageSelection(string sourceId, string pageId, string? pageUrl, DateTimeOffset startUtc)
    {
        Source = new SourceIdentity(SourceKind.FacebookPage, sourceId);
        if (string.IsNullOrWhiteSpace(pageId) || !pageId.All(char.IsAsciiDigit) || pageId.Length > 32
            || startUtc == default || startUtc.Offset != TimeSpan.Zero)
        {
            throw new ArgumentException("Expected a numeric Page ID and an explicit UTC start.");
        }

        PageId = pageId;
        Address = pageUrl ?? pageId;
        StartUtc = startUtc;
    }

    public SourceIdentity Source { get; }
    public string PageId { get; }
    public string Address { get; }
    public DateTimeOffset StartUtc { get; }
}

public sealed record PagePollResult(int Batches, int Published, int Known, int Unsupported, int UnverifiedTimes);

public sealed class PagePoller(IFacebookPageReader reader, EdgeRoutes routes, ImageWriter images,
    SourceTracking tracking, Func<DispatchPostCommand, CancellationToken, Task> publish, TimeProvider clock)
{
    public async Task<PagePollResult> PollAsync(PageSelection page, int batchLimit, CancellationToken token)
    {
        ArgumentOutOfRangeException.ThrowIfNegativeOrZero(batchLimit);
        int batches = 0;
        int published = 0;
        int known = 0;
        int unsupported = 0;
        int unverified = 0;
        DateTimeOffset? previous = await tracking.LastCompletedAsync(page.Source, token);
        bool complete = false;
        await foreach (FacebookPostBatch batch in reader.ReadAsync(page.Address, token))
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
                if (entry.PublishedAt < page.StartUtc)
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

                List<MediaReference> media = [];
                foreach (FacebookPhoto photo in entry.Photos)
                {
                    FacebookImage image = await reader.DownloadAsync(photo, token);
                    media.Add(await images.StoreAsync(image.ContentType, image.Bytes.ToArray(), token));
                }

                RelayPost post = new(page.Source, entry.Id, entry.PublishedAt, clock.GetUtcNow(),
                    entry.Text, media, entry.Permalink);
                DispatchPostCommand command = routes.Route(post);
                await publish(command, token);
                await tracking.RecordAsync(post, token);
                published++;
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
        return new PagePollResult(batches, published, known, unsupported, unverified);
    }
}
