using Intelliman.Contracts.Direct;
using Niobium.SNS;

namespace Intelliman.Core.Direct;

public sealed record HistoryWindow
{
    public HistoryWindow(DateTimeOffset watchStartUtc, DateTimeOffset fromUtc, DateTimeOffset throughUtc,
        int maxPages, int maxItems, TimeSpan maxDuration)
    {
        if (watchStartUtc == default || watchStartUtc.Offset != TimeSpan.Zero
            || fromUtc.Offset != TimeSpan.Zero || throughUtc.Offset != TimeSpan.Zero
            || fromUtc < watchStartUtc || throughUtc <= fromUtc || maxPages <= 0 || maxItems <= 0
            || maxDuration <= TimeSpan.Zero || maxDuration > TimeSpan.FromHours(24))
            throw new ArgumentException("Expected a bounded UTC reconciliation window at or after the watch start.");
        WatchStartUtc = watchStartUtc;
        FromUtc = fromUtc;
        ThroughUtc = throughUtc;
        MaxPages = maxPages;
        MaxItems = maxItems;
        MaxDuration = maxDuration;
    }
    public DateTimeOffset WatchStartUtc { get; }
    public DateTimeOffset FromUtc { get; }
    public DateTimeOffset ThroughUtc { get; }
    public int MaxPages { get; }
    public int MaxItems { get; }
    public TimeSpan MaxDuration { get; }
    // Half-open interval. A publication precisely at the end belongs to the next scan.
    public bool Contains(DateTimeOffset time) => FromUtc <= time && time < ThroughUtc;
}

public enum HistoryRecovery
{
    Captured,
    SkippedUnsupported,
    MissingMedia,
    PersistenceUnconfirmed,
    Unverified
}

public sealed record HistoryEntry(string ProviderPostId, DateTimeOffset? PublishedAt,
    Func<CancellationToken, Task<HistoryRecovery>> RecoverAsync);

// A true proof is reserved for a demonstrated stable retained-window enumeration.
// Reaching the end of an unverified provider's feed is not a proof.
public sealed record HistoryPage(SourceIdentity Source, IReadOnlyList<HistoryEntry> Entries,
    bool HasMore, int UnverifiedTimes = 0, bool VerifiedRetainedWindow = false,
    string? EphemeralCursor = null);

public sealed class HistoryReconciler(TimeProvider clock,
    Func<SourceIdentity, string, CancellationToken, Task<bool>> isKnown)
{
    public async Task<SourceHistoryCoverage> ReconcileAsync(SourceIdentity source, HistoryWindow window,
        IAsyncEnumerable<HistoryPage> history, CancellationToken token)
    {
        if (window.ThroughUtc > clock.GetUtcNow())
            throw new ArgumentException("History window cannot extend into the future.");
        string attempt = Guid.NewGuid().ToString("N");
        int pages = 0, inspected = 0, known = 0, captured = 0, skipped = 0, unresolved = 0, unverified = 0;
        HistoryGap gaps = HistoryGap.None;
        bool terminal = false, verified = false, stop = false;
        Dictionary<string, DateTimeOffset?> seen = new(StringComparer.Ordinal);
        HashSet<string> cursors = new(StringComparer.Ordinal);
        using CancellationTokenSource budget = new(window.MaxDuration, clock);
        using CancellationTokenSource linked = CancellationTokenSource.CreateLinkedTokenSource(token, budget.Token);
        try
        {
            await using var iterator = history.GetAsyncEnumerator(linked.Token);
            while (!terminal && !stop && pages < window.MaxPages && inspected < window.MaxItems)
            {
                linked.Token.ThrowIfCancellationRequested();
                if (!await iterator.MoveNextAsync())
                {
                    gaps |= HistoryGap.PaginationIncomplete;
                    break;
                }
                HistoryPage page = iterator.Current;
                pages++;
                if (page.Source != source)
                {
                    gaps |= HistoryGap.SourceMismatch;
                    break;
                }
                if (page.UnverifiedTimes < 0 || page.VerifiedRetainedWindow && page.HasMore
                    || page.EphemeralCursor is { } cursor && !cursors.Add(cursor))
                {
                    gaps |= HistoryGap.PaginationIncomplete;
                    break;
                }
                unverified = checked(unverified + page.UnverifiedTimes);
                if (page.UnverifiedTimes != 0)
                    gaps |= HistoryGap.UnverifiedTimestamp;
                foreach (HistoryEntry entry in page.Entries)
                {
                    linked.Token.ThrowIfCancellationRequested();
                    if (inspected == window.MaxItems)
                    {
                        gaps |= HistoryGap.ItemBudget;
                        stop = true;
                        break;
                    }
                    inspected++;
                    if (string.IsNullOrWhiteSpace(entry.ProviderPostId))
                    {
                        gaps |= HistoryGap.ConflictingEvidence;
                        unresolved++;
                        continue;
                    }
                    DateTimeOffset? published = entry.PublishedAt is { } time && time != default
                        ? time.ToUniversalTime() : null;
                    string key = SourceObservation.Identity(source, entry.ProviderPostId).Post;
                    if (seen.TryGetValue(key, out DateTimeOffset? previous))
                    {
                        if (previous != published)
                        {
                            gaps |= HistoryGap.ConflictingEvidence;
                            unresolved++;
                        }
                        continue;
                    }
                    seen.Add(key, published);
                    if (published is null)
                    {
                        gaps |= HistoryGap.UnverifiedTimestamp;
                        unverified++;
                        unresolved++;
                        continue;
                    }
                    if (!window.Contains(published.Value))
                        continue;
                    HistoryRecovery outcome;
                    try
                    {
                        if (await isKnown(source, entry.ProviderPostId, linked.Token))
                        {
                            known++;
                            continue;
                        }
                        outcome = await entry.RecoverAsync(linked.Token);
                    }
                    catch (Exception error) when (error is not OperationCanceledException)
                    {
                        // No private payload or provider failure is emitted; persistence
                        // may have committed, so a fresh point read resolves it next time.
                        outcome = HistoryRecovery.PersistenceUnconfirmed;
                    }
                    switch (outcome)
                    {
                        case HistoryRecovery.Captured: captured++; break;
                        case HistoryRecovery.SkippedUnsupported: skipped++; break;
                        case HistoryRecovery.MissingMedia:
                            gaps |= HistoryGap.MissingMedia; unresolved++; break;
                        case HistoryRecovery.Unverified:
                            gaps |= HistoryGap.ConflictingEvidence; unresolved++; break;
                        default:
                            gaps |= HistoryGap.PersistenceUnconfirmed; unresolved++; stop = true; break;
                    }
                    if (stop) break;
                }
                if (!stop && !page.HasMore)
                {
                    terminal = true;
                    verified = page.VerifiedRetainedWindow;
                }
            }
            if (!terminal && pages == window.MaxPages)
                gaps |= HistoryGap.PageBudget;
            if (!terminal && inspected == window.MaxItems)
                gaps |= HistoryGap.ItemBudget;
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested && budget.IsCancellationRequested)
        {
            gaps |= HistoryGap.TimeBudget;
        }
        catch (Exception error) when (error is not OperationCanceledException)
        {
            gaps |= HistoryGap.ProviderUnavailable;
        }
        token.ThrowIfCancellationRequested();
        if (!verified)
            gaps |= HistoryGap.ProviderCoverageUnknown;
        return new SourceHistoryCoverage
        {
            Source = SourceHistoryWatermark.Start(source, window.WatchStartUtc).Source, Attempt = attempt,
            SchemaVersion = SourceHistoryCoverage.CurrentSchema,
            WindowStartUtc = window.FromUtc, WindowEndUtc = window.ThroughUtc, CompletedAtUtc = clock.GetUtcNow(),
            Pages = pages, Inspected = inspected, AlreadyKnown = known, Captured = captured,
            SkippedUnsupported = skipped, UnresolvedItems = unresolved, UnverifiedTimes = unverified,
            GapFlags = (int)gaps, VerifiedRetainedWindow = verified
        };
    }
}

// The published provider-neutral Page reader exposes retained batches, not a
// history-retention proof or durable cursor. Each scan starts fresh.
public sealed class PageHistoryReader(ISocialFeedReader reader, ImageWriter images,
    Func<RelayPost, CancellationToken, Task> persist,
    Func<SourceIdentity, string, DateTimeOffset, CancellationToken, Task> skipUnsupported,
    TimeProvider clock)
{
    public async IAsyncEnumerable<HistoryPage> ReadAsync(PageSelection page, HistoryWindow window,
        [System.Runtime.CompilerServices.EnumeratorCancellation] CancellationToken token = default)
    {
        if (page.TrialPostId is not null || window.WatchStartUtc != page.WatchStartUtc)
            throw new ArgumentException("History reconciliation requires the configured Page watch start, not a trial.");
        if(reader.Channel!=SocialChannel.Facebook
            || (reader.Features & (SocialFeatures.PublicFeed|SocialFeatures.MediaDownload))
                != (SocialFeatures.PublicFeed|SocialFeatures.MediaDownload))
            throw new InvalidOperationException("Expected selected public feed capability for Page history.");
        await foreach (SocialPublicationBatch batch in reader.ReadKnownAsync(new(SocialChannel.Facebook,page.PageId), token))
        {
            if (batch.Source != new SocialEndpoint(SocialChannel.Facebook,page.PageId)
                || batch.Publications.Any(entry => entry.Source != batch.Source))
                throw new InvalidDataException("Unexpected Page history identity.");
            yield return new HistoryPage(page.Source, batch.Publications.Select(entry =>
                new HistoryEntry(entry.Id, entry.PublishedAt, cancellation => RecoverAsync(page, entry, cancellation))).ToArray(),
                batch.HasMore, batch.UnverifiedTimes);
            if (!batch.HasMore)
                yield break;
        }
    }

    private async Task<HistoryRecovery> RecoverAsync(PageSelection page, SocialPublication entry, CancellationToken token)
    {
        // An unsupported/partially unavailable attachment must not become a
        // successfully recovered caption-only post. Keep the interval unresolved.
        if (entry.UnsupportedMedia)
            return HistoryRecovery.MissingMedia;
        if (entry.Media.Count == 0 && string.IsNullOrWhiteSpace(entry.Text))
        {
            await skipUnsupported(page.Source, entry.Id, clock.GetUtcNow(), token);
            return HistoryRecovery.SkippedUnsupported;
        }
        List<MediaReference> media = [];
        foreach (SocialMediaReference photo in entry.Media)
        {
            SocialMediaContent image;
            try
            {
                image = await reader.DownloadAsync(photo, token);
            }
            catch (SocialException)
            {
                return HistoryRecovery.MissingMedia;
            }
            media.Add(await images.StoreAsync(image.ContentType, image.Bytes.ToArray(), token));
        }
        RelayPost post = new(page.Source, entry.Id, entry.PublishedAt, clock.GetUtcNow(), entry.Text, media, entry.Permalink);
        await persist(post, token);
        return HistoryRecovery.Captured;
    }
}
