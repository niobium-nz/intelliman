#if INTELLIMAN_WAHA_INVITATION
using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Microsoft.Extensions.Http.Resilience;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Invitations;

// The existing role-local guard key authorizes typed invitation operations
// only; the provider credential and raw code never enter the Server process.
internal sealed class CatalogInvitationClient(HttpClient client,string key,string fingerprint):IWahaExistingLinkInvitation
{
    private static WahaInvitationObservation Unavailable()=>new(WahaInvitationEligibility.Unavailable,false,false);
    private static WahaInvitationResult Refused()=>new(WahaInvitationOutcome.RefusedBeforeSubmit,null);
    private static WahaInvitationResult Unknown()=>new(WahaInvitationOutcome.Unknown,null);
    private async Task<JsonElement> CallAsync(string action,object body,CancellationToken token)
    {
        if(client.BaseAddress!=new Uri("http://127.0.0.1:3000/api/"))
            throw new InvalidOperationException("Unexpected invitation guard transport.");
        using var request=new HttpRequestMessage(HttpMethod.Post,"intelliman/invitation/"+action){Content=JsonContent.Create(body)};
        request.Headers.Add("X-Api-Key",key);request.Headers.ExpectContinue=false;
        using var response=await client.SendAsync(request,HttpCompletionOption.ResponseHeadersRead,token);
        if(response.StatusCode!=HttpStatusCode.OK||response.Content.Headers.ContentType?.MediaType!="application/json"
            ||!response.Headers.TryGetValues("X-Intelliman-Guard",out var proof)||!proof.SequenceEqual(["invitation-v1"])
            ||!response.Headers.TryGetValues("X-Intelliman-Catalog-Account",out var owner)||!owner.SequenceEqual([fingerprint]))
            throw new InvalidOperationException("Invitation guard proof unavailable.");
        await response.Content.LoadIntoBufferAsync(2048,token);
        using var document=JsonDocument.Parse(await response.Content.ReadAsByteArrayAsync(token));
        return document.RootElement.Clone();
    }
    private static JsonElement RequireShape(JsonElement value,params string[] names)
    {
        if(value.ValueKind!=JsonValueKind.Object||!value.EnumerateObject().Select(x=>x.Name).Order(StringComparer.Ordinal)
            .SequenceEqual(names.Order(StringComparer.Ordinal)))
            throw new InvalidDataException("Invitation proof shape differs.");
        return value;
    }
    private static bool Flag(JsonElement value)
        =>value.ValueKind is JsonValueKind.True or JsonValueKind.False?value.GetBoolean():throw new InvalidDataException("Invalid invitation proof flag.");
    private static WahaInvitationObservation ReadObservation(JsonElement value)
    {
        RequireShape(value,"eligibility","owningIdentityVerified","linkVerified");
        string? raw=value.GetProperty("eligibility").GetString();
        if(!Enum.TryParse<WahaInvitationEligibility>(raw,false,out var eligibility)||raw!=eligibility.ToString())
            throw new InvalidDataException("Invalid invitation proof.");
        return new(eligibility,Flag(value.GetProperty("owningIdentityVerified")),Flag(value.GetProperty("linkVerified")));
    }

    public async Task<WahaInvitationObservation> ObserveAsync(WahaExistingLinkRequest request,CancellationToken token=default)
    {
        if(request.AccountFingerprint!=fingerprint)return Unavailable();
        try{return ReadObservation(await CallAsync("observe",request,token));}
        catch(Exception)when(!token.IsCancellationRequested){return Unavailable();}
    }
    public async Task<WahaInvitationResult> SubmitOnceAsync(WahaExistingLinkRequest request,
        Func<CancellationToken,Task<bool>> stillAuthorized,CancellationToken token=default)
    {
        if(request.AccountFingerprint!=fingerprint)return Refused();
        bool submitted=false;
        try
        {
            var prepared=RequireShape(await CallAsync("prepare",request,token),"observation","ticket");
            var proof=ReadObservation(prepared.GetProperty("observation"));
            var ticket=prepared.GetProperty("ticket").GetString();
            if(proof.Eligibility!=WahaInvitationEligibility.Eligible||!proof.OwningIdentityVerified||!proof.LinkVerified
                ||ticket is not {Length:64}||!ticket.All(char.IsAsciiHexDigitLower))return Refused();
            // The guard has just freshly prepared exact live group/contact/link.
            // Recheck consent and authoritative persisted claim immediately now.
            if(!await stillAuthorized(token))return Refused();
            token.ThrowIfCancellationRequested();
            submitted=true;
            var response=RequireShape(await CallAsync("commit",new{ticket},token),"outcome","receiptDigest");
            string? raw=response.GetProperty("outcome").GetString(),receipt=response.GetProperty("receiptDigest").GetString();
            if(raw==nameof(WahaInvitationOutcome.Accepted)&&receipt is {Length:64}&&receipt.All(char.IsAsciiHexDigitLower))
                return new(WahaInvitationOutcome.Accepted,receipt);
            return raw==nameof(WahaInvitationOutcome.RefusedBeforeSubmit)&&receipt==null?Refused():Unknown();
        }
        catch(Exception){return submitted?Unknown():Refused();}
    }

    internal static void Register(IServiceCollection services,string key,string fingerprint)
    {
        if(key.Length!=64||!key.All(char.IsAsciiHexDigitLower))throw new InvalidOperationException("Existing invitation guard credential required.");
        _=Intelliman.Server.Direct.CatalogAccountProof.RequireFingerprint(fingerprint);
        services.AddHttpClient(nameof(CatalogInvitationClient),client=>
        {
            client.BaseAddress=new Uri("http://127.0.0.1:3000/api/");
            client.Timeout=TimeSpan.FromSeconds(9);
        }).RemoveAllLoggers()
          .ConfigurePrimaryHttpMessageHandler(()=>new SocketsHttpHandler{AllowAutoRedirect=false,UseProxy=false,UseCookies=false})
          .ConfigureAdditionalHttpMessageHandlers((handlers,_)=>{
              foreach(var retry in handlers.OfType<ResilienceHandler>().ToArray())handlers.Remove(retry);
              foreach(var discovery in handlers.Where(h=>h.GetType().FullName=="Microsoft.Extensions.ServiceDiscovery.Http.ResolvingHttpDelegatingHandler").ToArray())handlers.Remove(discovery);
          });
        services.AddScoped<IWahaExistingLinkInvitation>(sp=>new CatalogInvitationClient(
            sp.GetRequiredService<IHttpClientFactory>().CreateClient(nameof(CatalogInvitationClient)),key,fingerprint));
    }
}
#endif
