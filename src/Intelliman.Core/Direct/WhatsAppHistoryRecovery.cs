#if INTELLIMAN_WAHA_HISTORY
using Intelliman.Contracts.Direct;
using Intelliman.Core.Preprocessing;

namespace Intelliman.Core.Direct;

public sealed record WhatsAppHistorySelection(SourceIdentity Source, string AccountAlias, string GroupAddress,
    string AccountFingerprint, DateTimeOffset WatchStartUtc)
{
    public override string ToString() => "WhatsAppHistorySelection";
}

public sealed class WhatsAppHistorySelections
{
    private readonly IReadOnlyDictionary<SourceIdentity,WhatsAppHistorySelection> values;
    public WhatsAppHistorySelections(IEnumerable<WhatsAppHistorySelection> selected)
    {
        values=selected.ToDictionary(s=>s.Source);
        if(values.Count==0||values.Values.Any(s=>s.Source.Provider!=SourceKind.WhatsApp
            ||s.WatchStartUtc==default||s.WatchStartUtc.Offset!=TimeSpan.Zero
            ||s.AccountFingerprint is not {Length:64}||!s.AccountFingerprint.All(char.IsAsciiHexDigitLower)))
            throw new ArgumentException("Expected explicitly configured WhatsApp history sources.");
    }
    public WhatsAppHistorySelection Require(SourceIdentity source)=>values.TryGetValue(source,out var selection)?selection:
        throw new InvalidOperationException("History source is not selected for this reader.");
}

// Retained history is an explicit optional account-bound host capability,
// not promised by ordinary SNS inbound event readers. These application
// records express what can and cannot be recovered, not native WAHA DTOs.
public enum RetainedInboundKind { Text, MediaUnavailable, Unsupported, Unverified }
public sealed record RetainedInboundEntry(string? ProviderMessageId, DateTimeOffset? Timestamp,
    string? Text, RetainedInboundKind Kind)
{
    public override string ToString() => nameof(RetainedInboundEntry);
}
public sealed record RetainedInboundPage(int Offset, int RequestedLimit, IReadOnlyList<RetainedInboundEntry> Entries);
public interface IRetainedWhatsAppHistory
{
    Task<RetainedInboundPage> ReadAsync(WhatsAppHistorySelection selection, DateTimeOffset from, DateTimeOffset through,
        int offset, int limit, CancellationToken token);
}

// The GET is retained memory only. Offset moves by the requested raw page
// size, never response count: provider conversion can drop rows. Short/empty
// pages do not prove exhaustion. Each deliberate scan begins at offset zero.
public sealed class WhatsAppHistoryReader(IRetainedWhatsAppHistory reader,
    Func<RelayPost,CancellationToken,Task> persist,TimeProvider clock)
{
    public static void Validate(WhatsAppHistorySelection selection, HistoryWindow window)
    {
        if(selection.Source.Provider!=SourceKind.WhatsApp||selection.WatchStartUtc!=window.WatchStartUtc
            ||window.MaxPages>8||window.MaxItems>200||window.MaxDuration>TimeSpan.FromMinutes(2)
            ||window.ThroughUtc-window.FromUtc>TimeSpan.FromHours(24))
            throw new ArgumentException("Expected a bounded deliberate retained-history window.");
    }
    public async IAsyncEnumerable<HistoryPage> ReadAsync(WhatsAppHistorySelection selection,HistoryWindow window,
        [System.Runtime.CompilerServices.EnumeratorCancellation] CancellationToken token=default)
    {
        Validate(selection,window);
        int offset=0,returned=0;
        for(int page=0;page<window.MaxPages&&returned<window.MaxItems&&offset<200;page++)
        {
            int limit=Math.Min(25,Math.Min(200-offset,window.MaxItems-returned));
            var retained=await reader.ReadAsync(selection,
                window.FromUtc,window.ThroughUtc,offset,limit,token);
            if(retained.Offset!=offset||retained.RequestedLimit!=limit||retained.Entries.Count>limit)
                throw new InvalidDataException("Retained history page bounds changed.");
            yield return new(selection.Source,
                retained.Entries.Select(entry=>new HistoryEntry(entry.ProviderMessageId??string.Empty,entry.Timestamp,
                    cancellation=>RecoverAsync(selection,entry,cancellation))).ToArray(),
                HasMore:true,VerifiedRetainedWindow:false,EphemeralCursor:offset.ToString(System.Globalization.CultureInfo.InvariantCulture));
            offset+=limit;returned+=retained.Entries.Count;
        }
    }
    private async Task<HistoryRecovery> RecoverAsync(WhatsAppHistorySelection selected,RetainedInboundEntry entry,CancellationToken token)
    {
        if(entry.Kind==RetainedInboundKind.MediaUnavailable)return HistoryRecovery.MissingMedia;
        if(entry.Kind==RetainedInboundKind.Unsupported)return HistoryRecovery.SkippedUnsupported;
        if(entry.Kind!=RetainedInboundKind.Text||string.IsNullOrWhiteSpace(entry.Text)||string.IsNullOrWhiteSpace(entry.ProviderMessageId)
            ||entry.Timestamp is not {} time)return HistoryRecovery.Unverified;
        // No send, no fake webhook, no media reconstruction, no legacy
        // observation ahead of durable outbox custody.
        await persist(new RelayPost(selected.Source,entry.ProviderMessageId,time,clock.GetUtcNow(),entry.Text,[]),token);
        return HistoryRecovery.Captured;
    }
}

// Explicit caller only. Same source/post identity, route and durable
// preprocessing/direct outbox as Page recovery; no background timer.
public sealed class WhatsAppHistoryRecovery(WhatsAppHistorySelections selections,IRetainedWhatsAppHistory reader,
    SourceTracking tracking,EdgeRoutes routes,PublicationOutbox outbox,HistoryCoveragePersistence coverage,
    TimeProvider clock,PreprocessRoutes? selection=null,PreprocessSourceOutbox? preprocess=null)
{
    public async Task<HistoryCoverageReceipt> RecoverAsync(SourceIdentity source,HistoryWindow window,CancellationToken token)
    {
        var configured=selections.Require(source);
        WhatsAppHistoryReader.Validate(configured,window);
        if(window.ThroughUtc>clock.GetUtcNow())throw new ArgumentException("History window is in the future.");
        _=await coverage.LoadAsync(source,configured.WatchStartUtc,token);
        var history=new WhatsAppHistoryReader(reader,async(post,cancellation)=>
        {
            var command=routes.Route(post);
            if(selection?.Select(command) is {} input)
            {
                if(preprocess==null)throw new InvalidOperationException("Preprocess input custody is unavailable.");
                _=await preprocess.CaptureAsync(input,cancellation);
            }
            else _=await outbox.CaptureAsync(command,cancellation);
        },clock);
        var reconciler=new HistoryReconciler(clock,tracking.WasObservedAsync);
        var attempt=await reconciler.ReconcileAsync(source,window,history.ReadAsync(configured,window,token),token);
        return await coverage.PersistAsync(source,configured.WatchStartUtc,attempt,token);
    }
}
#endif
