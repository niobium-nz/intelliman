using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Microsoft.Extensions.Diagnostics.HealthChecks;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Direct;

internal sealed class ReaderCapture
{
    private const int MaxEnvelope = 2 * 1024 * 1024;
    private readonly Dictionary<string, SourceIdentity> sources = new(StringComparer.Ordinal);
    private readonly byte[] webhookKey;

    private ReaderCapture(IConfiguration watcher, IReadOnlyList<DirectRoute> routes, string apiKey,
        string hookKey, string operatorKey)
    {
        if (!SessionOperator.IsSecret(apiKey) || !SessionOperator.IsSecret(hookKey)
            || hookKey == operatorKey || hookKey == apiKey || operatorKey == apiKey)
        {
            throw new InvalidOperationException("Expected separate reader credentials.");
        }

        webhookKey = Encoding.ASCII.GetBytes(hookKey);
        Dictionary<string, SourceIdentity> bindings = routes
            .Where(r => r.Source.Provider == SourceKind.WhatsApp)
            .ToDictionary(r => r.Source.SourceId, r => r.Source, StringComparer.Ordinal);
        foreach (IConfigurationSection group in watcher.GetSection("Sources").GetChildren())
        {
            string id = group["GroupId"] ?? "";
            bool matched = bindings.Remove(group.Key, out SourceIdentity? source);
            if (!matched || !Regex.IsMatch(id, @"\A[0-9]{1,32}(-[0-9]{1,32})?@g\.us\z"))
            {
                throw new InvalidOperationException("Expected a routed reader group.");
            }

            bool added = sources.TryAdd(id, source!);
            if (!added)
            {
                throw new InvalidOperationException("Duplicate reader group.");
            }
        }

        if (bindings.Count > 0 || sources.Count == 0)
        {
            throw new InvalidOperationException("Configure one approved group per reader source.");
        }
    }

    public static void Register(WebApplicationBuilder builder, IReadOnlyList<DirectRoute> routes)
    {
        IConfigurationSection watcher = builder.Configuration.GetSection("Intelliman:Watchers:WhatsApp");
        string apiKey = builder.Configuration["WHATSAPP_READER_WAHA_API_KEY"] ?? "";
        string operatorKey = builder.Configuration["WHATSAPP_READER_OPERATOR_KEY"] ?? "";
        builder.Services.AddSingleton(new SessionOperator(watcher["AccountAlias"] ?? "", operatorKey));
        builder.Services.AddTransient<IWahaSession>(sp => sp.GetRequiredService<IWahaReader>());
        ReaderCapture settings = new(watcher, routes, apiKey,
            builder.Configuration["WHATSAPP_READER_WEBHOOK_KEY"] ?? "",
            operatorKey);
        builder.Services.AddSingleton(settings);
        builder.Services.AddTransient<ReaderFlow>();
        builder.Services.AddHealthChecks().AddCheck<ReaderReadiness>("reader");
        builder.Services.AddWahaReader(apiKey, watcher.GetValue("Waha:Port", 3000));
    }

    public void Map(WebApplication app)
    {
        app.MapPost("/events/whatsapp/reader", AcceptAsync);
    }

    private async Task<IResult> AcceptAsync(HttpContext context, ReaderFlow flow,
        ILogger<ReaderCapture> logger, CancellationToken token)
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
            await flow.CaptureAsync(envelope, sources, token);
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
