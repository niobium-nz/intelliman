#if INTELLIMAN_WAHA_HISTORY
using Intelliman.Core.Direct;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Direct;

internal static class WhatsAppHistoryRegistration
{
    internal static void Register(WebApplicationBuilder builder,IConfiguration watcher,ReaderSources selected,string apiKey)
    {
        string fingerprint=watcher["Runtime:AccountFingerprint"]??"";
        if(fingerprint.Length!=64||!fingerprint.All(char.IsAsciiHexDigitLower))
            throw new InvalidOperationException("Expected the existing private owning reader fingerprint.");
        var configured=new List<WhatsAppHistorySelection>();
        foreach(var (group,source) in selected.Groups)
        {
            var input=watcher.GetSection($"Sources:{source.SourceId}");
            // History is explicitly enabled per source. No implicit backfill
            // before its deliberately configured original watch boundary.
            if(!input.GetValue<bool>("HistoryRecovery:Enabled"))continue;
            var start=input.GetValue<DateTimeOffset?>("WatchStartUtc")??throw new InvalidOperationException("History watch start is required.");
            configured.Add(new(source,selected.AccountAlias,group,fingerprint,start));
        }
        builder.Services.AddSingleton(new WhatsAppHistorySelections(configured));
        builder.Services.AddWahaRetainedReaderHistory(apiKey,watcher.GetValue("Waha:Port",3000));
        builder.Services.AddTransient<WhatsAppHistoryRecovery>();
    }
}
#endif
