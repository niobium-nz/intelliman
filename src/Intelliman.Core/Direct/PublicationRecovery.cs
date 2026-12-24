using Intelliman.Contracts.Direct;

namespace Intelliman.Core.Direct;

public sealed record PublicationKey
{
    public PublicationKey(string source, string post)
    {
        ArgumentNullException.ThrowIfNull(source);
        ArgumentNullException.ThrowIfNull(post);
        if (source.Length < 3 || source[1]!='-' || source[0] is not ('1' or '2')
            || post.Length != 64 || !post.All(char.IsAsciiHexDigitLower))
            throw new InvalidDataException("Unexpected publication scan key.");
        SourceIdentity.RequireAlias(source[2..]);
        Source = source;
        Post = post;
    }
    public string Source { get; }
    public string Post { get; }
}

public sealed record PublicationScanPage(IReadOnlyList<PublicationKey> Keys, string? Continuation);
public interface IPublicationScanStore
{
    Task<PublicationScanCursor?> ReadCursorAsync(CancellationToken token);
    Task<PublicationScanPage> ReadPageAsync(string? continuation, int limit, CancellationToken token);
    Task<bool> TryAdvanceAsync(PublicationScanCursor? expected, string? continuation, CancellationToken token);
}

public sealed record PublicationRecoveryReceipt(int Pages, int Examined, int NewlyAcknowledged,
    int UnresolvedErrors, bool CursorConflict, bool ReachedEnd);

// Sweep a bounded number of pages from a durable cursor. The fixed query
// includes active states, not a moving timestamp. Each row is then point-read
// and checked against the actual UTC due time and atomic claim before publish.
// Empty Azure pages can still carry a continuation; they do not prove exhaustion.
public sealed class PublicationRecovery(IPublicationScanStore scan, PublicationOutbox outbox,
    Func<DispatchPostCommand, bool> permits)
{
    private readonly Func<DispatchPostCommand, bool> admits = permits ?? throw new ArgumentNullException(nameof(permits));
    public async Task<PublicationRecoveryReceipt> SweepAsync(int maxPages, int pageSize, CancellationToken token)
    {
        if (maxPages is < 1 or > 16 || pageSize is < 1 or > 100)
            throw new ArgumentOutOfRangeException(nameof(maxPages));
        int pages = 0, examined = 0, acknowledged = 0, errors = 0;
        var cursor = await scan.ReadCursorAsync(token);
        Validate(cursor);
        for (; pages < maxPages;)
        {
            token.ThrowIfCancellationRequested();
            string? previous = cursor?.Continuation;
            PublicationScanPage page = await scan.ReadPageAsync(previous, pageSize, token);
            ValidateContinuation(page.Continuation);
            if (page.Keys.Count > pageSize || page.Keys.Distinct().Count() != page.Keys.Count
                || (page.Continuation is not null && page.Continuation == previous))
                throw new InvalidDataException("Publication scan did not make bounded progress.");
            pages++;
            foreach (PublicationKey key in page.Keys)
            {
                token.ThrowIfCancellationRequested();
                examined++;
                try
                {
                    if (await outbox.TryPublishAsync(key.Source, key.Post, TimeSpan.FromMinutes(2), token, admits))
                        acknowledged++;
                }
                catch (OperationCanceledException) when (token.IsCancellationRequested) { throw; }
                catch (Exception)
                {
                    // The row remains authoritative; only aggregate counts go
                    // to logs. Continue the page so one corrupt row cannot
                    // permanently starve all later source keys.
                    errors++;
                }
            }
            if (!await scan.TryAdvanceAsync(cursor, page.Continuation, token))
                return new(pages, examined, acknowledged, errors, true, false);
            if (page.Continuation is null)
                return new(pages, examined, acknowledged, errors, false, true);

            // Another owner moving this checkpoint is not the same sweep.
            // Start the next scheduled sweep from the persisted winner.
            var next = await scan.ReadCursorAsync(token);
            Validate(next);
            if (next is null || next.Version != checked((cursor?.Version ?? 0) + 1)
                || next.Continuation != page.Continuation)
                return new(pages, examined, acknowledged, errors, true, false);
            cursor = next;
        }
        return new(pages, examined, acknowledged, errors, false, false);
    }

    public static void Validate(PublicationScanCursor? cursor)
    {
        if (cursor is null) return;
        if (cursor.PartitionKey != PublicationScanCursor.Partition || cursor.RowKey != PublicationScanCursor.Row
            || cursor.SchemaVersion != 1 || cursor.Version < 1 || string.IsNullOrWhiteSpace(cursor.ETag) || cursor.ETag=="*")
            throw new InvalidDataException("Invalid publication scan checkpoint.");
        ValidateContinuation(cursor.Continuation);
    }

    public static void ValidateContinuation(string? continuation)
    {
        if (continuation is not null && (continuation.Length is < 1 or > 8192
            || continuation.Any(char.IsControl)))
            throw new InvalidDataException("Invalid publication scan continuation.");
    }
}
