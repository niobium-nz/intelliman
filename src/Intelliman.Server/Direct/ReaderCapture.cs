using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Microsoft.Extensions.Diagnostics.HealthChecks;
using Niobium.Messaging.Dapr;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Direct;

internal sealed class ReaderCapture
{
    private const int MaxEnvelope = 2 * 1024 * 1024;
    private readonly Dictionary<string, SourceIdentity> sources = new(StringComparer.Ordinal);
    private readonly byte[] webhookKey;
    private readonly byte[] authorization;
    private readonly string alias;

    private ReaderCapture(IConfiguration watcher, IReadOnlyList<DirectRoute> routes, string apiKey,
        string hookKey, string operatorKey)
    {
        alias = SourceIdentity.RequireAlias(watcher["AccountAlias"] ?? "");
        if (alias is "." or ".." || !IsSecret(apiKey) || !IsSecret(hookKey) || !IsSecret(operatorKey)
            || hookKey == operatorKey || hookKey == apiKey || operatorKey == apiKey)
        {
            throw new InvalidOperationException("Expected separate reader credentials.");
        }

        webhookKey = Encoding.ASCII.GetBytes(hookKey);
        authorization = Encoding.ASCII.GetBytes("Bearer " + operatorKey);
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

    private static bool IsSecret(string value)
        => value.Length is >= 32 and <= 128 && value.All(c => c is >= '!' and <= '~');

    public static void Register(WebApplicationBuilder builder, IReadOnlyList<DirectRoute> routes)
    {
        IConfigurationSection watcher = builder.Configuration.GetSection("Intelliman:Watchers:WhatsApp");
        string apiKey = builder.Configuration["WHATSAPP_READER_WAHA_API_KEY"] ?? "";
        ReaderCapture settings = new(watcher, routes, apiKey,
            builder.Configuration["WHATSAPP_READER_WEBHOOK_KEY"] ?? "",
            builder.Configuration["WHATSAPP_READER_OPERATOR_KEY"] ?? "");
        builder.Services.AddSingleton(settings);
        builder.Services.AddHealthChecks().AddCheck<ReaderReadiness>("reader");
        builder.Services.AddWahaReader(apiKey, watcher.GetValue("Waha:Port", 3000));
    }

    public void Map(WebApplication app)
    {
        app.MapPost("/events/whatsapp/reader", AcceptAsync);
        foreach (string operation in new[] { "status", "qr" })
        {
            app.MapGet($"/operator/whatsapp/{alias}/{operation}", (HttpContext context, IWahaReader reader,
                CancellationToken token) => ObserveAsync(context, reader, operation, token));
        }
    }

    private static bool PrivatePeer(HttpContext context)
    {
        context.Response.Headers.CacheControl = "private, no-store";
        context.Response.Headers.Pragma = "no-cache";
        context.Response.Headers.XContentTypeOptions = "nosniff";
        return context.Connection.RemoteIpAddress is IPAddress peer && IPAddress.IsLoopback(peer)
            && !context.Request.QueryString.HasValue
            && !context.Request.Headers.ContainsKey("Forwarded")
            && !context.Request.Headers.ContainsKey("X-Forwarded-For");
    }

    private async Task<IResult> ObserveAsync(HttpContext context, IWahaReader reader, string operation, CancellationToken token)
    {
        if (!PrivatePeer(context) || !CryptographicOperations.FixedTimeEquals(authorization,
            Encoding.UTF8.GetBytes(context.Request.Headers.Authorization.ToString())))
        {
            return Results.NotFound();
        }

        try
        {
            await reader.VerifyRuntimeAsync(token);
            if (operation == "qr")
            {
                byte[] png = await reader.GetQrPngAsync(token);
                return Results.Bytes(png, "image/png");
            }

            WahaSessionState state = await reader.GetStatusAsync(token);
            return Results.Ok(new { Status = state.ToString() });
        }
        catch (WahaException)
        {
            return Results.StatusCode(StatusCodes.Status503ServiceUnavailable);
        }
    }

    private async Task<IResult> AcceptAsync(HttpContext context, IWahaReader reader, EdgeRoutes routes,
        ImageWriter images, SourceTracking tracking, IDaprQueuePublisher<DispatchPostCommand> publisher,
        TimeProvider clock, ILogger<ReaderCapture> logger, CancellationToken token)
    {
        HttpRequest request = context.Request;
        if (!PrivatePeer(context) || !request.HasJsonContentType()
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

        string stage = "payload";
        try
        {
            foreach ((string group, SourceIdentity source) in sources)
            {
                WahaMessage? message = reader.ReadMessage(envelope, group);
                if (message == null)
                {
                    continue;
                }

                stage = "lookup";
                if (await tracking.WasObservedAsync(source, message.MessageId, token))
                {
                    return Results.NoContent();
                }

                stage = "runtime";
                await reader.VerifyRuntimeAsync(token);
                List<MediaReference> media = [];
                if (message.ImageContentType != null)
                {
                    stage = "image";
                    WahaImage image = await reader.DownloadImageAsync(message, token);
                    media.Add(await images.StoreAsync(image.ContentType, image.Bytes.ToArray(), token));
                }

                stage = "route";
                RelayPost post = new(source, message.MessageId, message.Timestamp, clock.GetUtcNow(), message.Text, media);
                DispatchPostCommand command = routes.Route(post);
                stage = "publication";
                await publisher.PublishAsync(command, token);
                stage = "observation";
                await tracking.RecordAsync(post, token);
                break;
            }

            return Results.NoContent();
        }
        catch (Exception)
        {
            // A failed acknowledgement is ambiguous. WAHA webhook retries must be disabled.
            logger.LogError("Reader failed at {Stage}. Inspect manually. Do not replay.", stage);
            return Results.StatusCode(stage == "payload" ? StatusCodes.Status422UnprocessableEntity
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
            return await reader.GetStatusAsync(cancellationToken) == WahaSessionState.Working
                ? HealthCheckResult.Healthy() : HealthCheckResult.Unhealthy();
        }
        catch (WahaException)
        {
            return HealthCheckResult.Unhealthy();
        }
    }
}
