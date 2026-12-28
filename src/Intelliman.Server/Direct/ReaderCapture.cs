using System.Security.Cryptography;
using System.Text;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Microsoft.Extensions.Diagnostics.HealthChecks;
using Niobium.SNS;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Direct;

internal sealed class ReaderCapture
{
    private const int MaxEnvelope = 2 * 1024 * 1024;
    private readonly IReadOnlyDictionary<string, SourceIdentity> sources;
    private readonly byte[] webhookKey;

    private ReaderCapture(ReaderSources selection, string apiKey,
        string hookKey, string operatorKey)
    {
        if (!SessionOperator.IsSecret(apiKey) || !SessionOperator.IsSecret(hookKey)
            || hookKey == operatorKey || hookKey == apiKey || operatorKey == apiKey)
        {
            throw new InvalidOperationException("Expected separate reader credentials.");
        }

        webhookKey = Encoding.ASCII.GetBytes(hookKey);
        sources = selection.Groups;
    }

    public static void Register(WebApplicationBuilder builder, IReadOnlyList<DirectRoute> routes)
        => RegisterSources(builder, routes.Select(route => route.Source).ToArray(), independent: false);

    internal static void RegisterMonitor(WebApplicationBuilder builder, IReadOnlyList<SourceIdentity> sources)
        => RegisterSources(builder, sources, independent: true);

    private static void RegisterSources(WebApplicationBuilder builder, IReadOnlyList<SourceIdentity> sources, bool independent)
    {
        IConfigurationSection watcher = builder.Configuration.GetSection("Intelliman:Watchers:WhatsApp");
        string apiKey = builder.Configuration["WHATSAPP_READER_WAHA_API_KEY"] ?? "";
        string operatorKey = builder.Configuration["WHATSAPP_READER_OPERATOR_KEY"] ?? "";
        ReaderSources selection = ReaderSources.SelectOwnSources(watcher, sources);
        builder.Services.AddSingleton(new SessionOperator(selection.AccountAlias, operatorKey));
        builder.Services.AddTransient<IWahaSession>(sp => sp.GetRequiredService<IWahaReader>());
        ReaderCapture settings = new(selection, apiKey,
            builder.Configuration["WHATSAPP_READER_WEBHOOK_KEY"] ?? "",
            operatorKey);
        builder.Services.AddSingleton(settings);
        if (independent)
            builder.Services.AddTransient(sp => new ReaderFlow(sp.GetRequiredService<MonitorPublication>(),
                sp.GetRequiredService<ImageWriter>(), sp.GetRequiredService<SourceTracking>(), sp.GetRequiredService<TimeProvider>()));
        else
            builder.Services.AddTransient<ReaderFlow>();
        builder.Services.AddHealthChecks().AddCheck<ReaderReadiness>("reader");
        builder.Services.AddWahaSocialReader(apiKey, watcher.GetValue("Waha:Port", 3000));
#if INTELLIMAN_WAHA_HISTORY
        if (builder.Configuration.GetValue<bool>("Intelliman:Relay:HistoryRecovery:WhatsAppEnabled"))
            WhatsAppHistoryRegistration.Register(builder,watcher,selection,apiKey);
#endif
        Intelliman.Server.Recovery.SessionNoticeRegistration.Register(builder,
            builder.Configuration.GetSection("Intelliman"), Intelliman.Core.Recovery.RecoveryRole.Reader,
            selection.AccountAlias, selection.Groups.Values.Select(s=>$"{(int)s.Provider}-{s.SourceId}").Distinct().ToArray());
    }

    public void Map(WebApplication app)
    {
        app.MapPost("/events/whatsapp/reader", AcceptAsync);
    }

    private async Task<IResult> AcceptAsync(HttpContext context, ReaderFlow flow, ISocialInboundReader reader,
        IWahaReader owningRuntime, ILogger<ReaderCapture> logger, CancellationToken token)
    {
        HttpRequest request = context.Request;
        bool local = SessionOperator.PrivatePeer(context);
        if (!local || !request.HasJsonContentType()
            || request.ContentLength is not (>= 1 and <= MaxEnvelope)
            || request.Headers["X-Webhook-Hmac-Algorithm"].ToString() != "sha512")
        {
            return Results.NotFound();
        }

        string mac = request.Headers["X-Webhook-Hmac"].ToString();
        if (mac.Length != 128 || !mac.All(char.IsAsciiHexDigit))
        {
            return Results.NotFound();
        }

        byte[] envelope = new byte[request.ContentLength.Value];
        await request.Body.ReadExactlyAsync(envelope, token);
        byte[] expected = HMACSHA512.HashData(webhookKey, envelope);
        if (!CryptographicOperations.FixedTimeEquals(expected, Convert.FromHexString(mac)))
        {
            return Results.NotFound();
        }

        try
        {
            if (reader.Channel != SocialChannel.WhatsApp
                || (reader.Features & (SocialFeatures.InboundEvent | SocialFeatures.MediaDownload))
                    != (SocialFeatures.InboundEvent | SocialFeatures.MediaDownload))
                throw new InvalidOperationException("Expected the selected inbound reader capability.");
            // Only this native ingress sees webhook bytes. The same instance
            // that maps the publication owns every transient media reference.
            foreach ((string group,SourceIdentity source) in sources)
            {
                SocialEndpoint expectedSource=new(SocialChannel.WhatsApp,group);
                SocialPublication? publication=reader.ReadEvent(envelope,expectedSource);
                if(publication is null)continue;
                await flow.CaptureAsync(publication,expectedSource,source,reader,owningRuntime.VerifyRuntimeAsync,token);
                break;
            }
            if (flow.PublicationPending)
                logger.LogWarning("Reader durably captured a post with unresolved publication.");
            return Results.NoContent();
        }
        catch (Exception)
        {
            // A failed acknowledgement is ambiguous. WAHA webhook retries must be disabled.
            logger.LogError("Reader failed at {Stage}. Inspect manually. Do not replay.", flow.Stage);
            return Results.StatusCode(flow.Stage == CaptureStage.Payload ? StatusCodes.Status422UnprocessableEntity
                : StatusCodes.Status503ServiceUnavailable);
        }
    }
}

internal sealed class ReaderReadiness(IWahaReader reader) : IHealthCheck
{
    public async Task<HealthCheckResult> CheckHealthAsync(HealthCheckContext context,
        CancellationToken cancellationToken = default)
    {
        try
        {
            await reader.VerifyRuntimeAsync(cancellationToken);
            WahaSessionState state = await reader.GetStatusAsync(cancellationToken);
            return state == WahaSessionState.Working
                ? HealthCheckResult.Healthy() : HealthCheckResult.Unhealthy();
        }
        catch (WahaException)
        {
            return HealthCheckResult.Unhealthy();
        }
    }
}
