#if INTELLIMAN_WAHA_HISTORY
using System.Globalization;
using System.Net;
using System.Text.Json;
using System.Text.RegularExpressions;
using Intelliman.Core.Direct;
using Microsoft.Extensions.Http.Resilience;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Direct;

// This named-worker-only Intelliman guard adapter intentionally does not call
// WahaSession.VerifyRuntime/GetStatus: the ordinary named sender readiness
// endpoints can start the supervisor. This one endpoint never starts it.
internal sealed class GuardedWahaTargetHistoryClient(HttpClient client,string guardKey) : IWahaRetainedTargetHistory
{
    private static long CeilingSeconds(DateTimeOffset value)
    {
        long seconds=value.ToUnixTimeSeconds();
        return value==DateTimeOffset.FromUnixTimeSeconds(seconds)?seconds:checked(seconds+1);
    }
    public async Task<WahaOutboundHistoryEvidence> ReadKnownOutboundAsync(string group,string accountFingerprint,
        string expectedProviderIdentitySha256,DateTimeOffset fromInclusive,DateTimeOffset throughExclusive,
        int limit,CancellationToken token=default)
    {
        _=CatalogAccountProof.RequireFingerprint(accountFingerprint);
        _=CatalogAccountProof.RequireFingerprint(expectedProviderIdentitySha256);
        if(client.BaseAddress!=new Uri("http://127.0.0.1:3000/api/")
            ||!Regex.IsMatch(group,@"\A[0-9]{1,32}(-[0-9]{1,32})?@g\.us\z")
            ||fromInclusive.Offset!=TimeSpan.Zero||throughExclusive.Offset!=TimeSpan.Zero
            ||fromInclusive==default||throughExclusive<=fromInclusive
            ||throughExclusive-fromInclusive>TimeSpan.FromHours(24)
            ||limit is <1 or >TargetDeliveryLedger.MaximumHistoryEntries)
            throw new ArgumentException("Invalid exact target history bounds.");
        long start=CeilingSeconds(fromInclusive),end=CeilingSeconds(throughExclusive);
        if(end<=start)return new(0,false); // No whole provider timestamp lies in this interval.
        string N(long value)=>value.ToString(CultureInfo.InvariantCulture);
        string path="intelliman/retained-target-history?group="+Uri.EscapeDataString(group)
            +"&fingerprint="+accountFingerprint+"&expected="+expectedProviderIdentitySha256
            +"&from="+N(start)+"&through="+N(end)+"&limit="+N(limit);
        using var request=new HttpRequestMessage(HttpMethod.Get,path);
        request.Headers.Add("X-Api-Key",guardKey);
        request.Headers.Add("Accept","application/json");
        using var response=await client.SendAsync(request,HttpCompletionOption.ResponseHeadersRead,token);
        if(response.StatusCode!=HttpStatusCode.OK
            ||!response.Headers.TryGetValues("X-Intelliman-Guard",out var proof)||!proof.SequenceEqual(["history-proof-v1"])
            ||!response.Headers.TryGetValues("X-Intelliman-Catalog-Account",out var account)||!account.SequenceEqual([accountFingerprint])
            ||response.Content.Headers.ContentType?.MediaType!="application/json")
            throw new InvalidOperationException("History proof unavailable.");
        await response.Content.LoadIntoBufferAsync(1024,token);
        using var document=JsonDocument.Parse(await response.Content.ReadAsByteArrayAsync(token));
        var json=document.RootElement;
        if(json.ValueKind!=JsonValueKind.Object||json.EnumerateObject().Count()!=2
            ||!json.TryGetProperty("inspectedEntries",out var count)||count.ValueKind!=JsonValueKind.Number||!count.TryGetInt32(out int inspected)
            ||inspected<0||inspected>limit
            ||!json.TryGetProperty("exactIdentityFound",out var match)||match.ValueKind is not (JsonValueKind.True or JsonValueKind.False)
            ||match.GetBoolean()&&inspected==0)
            throw new InvalidDataException("History proof shape differs.");
        return new(inspected,match.GetBoolean());
    }

    internal static void Register(IServiceCollection services,string guardKey,string account,string fingerprint,
        IReadOnlyDictionary<string,string> groups)
    {
        if(guardKey.Length!=64||!guardKey.All(char.IsAsciiHexDigitLower))
            throw new InvalidOperationException("Existing private sender guard key required.");
        // Validate the same immutable owner-selected configuration as SenderDestinations.
        _=new SenderDestinations(account,groups);
        services.AddHttpClient(nameof(GuardedWahaTargetHistoryClient),c=>
        {
            c.BaseAddress=new Uri("http://127.0.0.1:3000/api/");
            c.Timeout=TimeSpan.FromSeconds(9);
        }).RemoveAllLoggers()
          .ConfigurePrimaryHttpMessageHandler(()=>new SocketsHttpHandler{AllowAutoRedirect=false,UseCookies=false,UseProxy=false})
          .ConfigureAdditionalHttpMessageHandlers((handlers,_)=> {
              foreach(var retry in handlers.OfType<ResilienceHandler>().ToArray())handlers.Remove(retry);
              foreach(var discovery in handlers.Where(h=>h.GetType().FullName==
                  "Microsoft.Extensions.ServiceDiscovery.Http.ResolvingHttpDelegatingHandler").ToArray())handlers.Remove(discovery);
          });
        services.AddScoped<IWahaRetainedTargetHistory>(sp=>new GuardedWahaTargetHistoryClient(
            sp.GetRequiredService<IHttpClientFactory>().CreateClient(nameof(GuardedWahaTargetHistoryClient)),guardKey));
        services.AddScoped<ITargetHistory>(sp=>new ScopedWahaTargetHistory(
            sp.GetRequiredService<IWahaRetainedTargetHistory>(),sp.GetRequiredService<ITargetDeliveryStore>(),
            account,fingerprint,groups,sp.GetRequiredService<TimeProvider>()));
    }
}
#endif
