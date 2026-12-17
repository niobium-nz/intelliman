using System.Globalization;
using System.Net;
using System.Text.Json;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Poc;
using Intelliman.Core.Hosting;
using Intelliman.Core.Poc;
using Microsoft.AspNetCore.Mvc;

namespace Intelliman.Server.Poc;

internal static class TransportProbe
{
    private const string Callback = "/poc/receive";
    private static readonly string DispatchQueue = nameof(DispatchPostCommand).ToLowerInvariant();
    private static readonly string PreprocessQueue = nameof(PreprocessPostCommand).ToLowerInvariant();

    public static void AddProbeClient(this IServiceCollection services)
    {
        // Bypass the platform's automatic HTTP retry policy for this single-attempt probe.
        services.AddKeyedSingleton("poc-dapr", (_, _) => new HttpClient(
            new SocketsHttpHandler { AllowAutoRedirect = false, UseProxy = false })
        {
            Timeout = TimeSpan.FromSeconds(10)
        });
        services.AddKeyedSingleton("poc-direct", (_, _) => new HttpClient(
            new SocketsHttpHandler { AllowAutoRedirect = false, UseProxy = false, UseCookies = false })
        {
            Timeout = TimeSpan.FromSeconds(23),
            MaxResponseContentBufferSize = 1024
        });
    }

    public static bool MapTransportProbe(this WebApplication app, HostProfile profile, bool observer)
    {
        string? startup = app.Configuration["Intelliman:StartupProbeRunId"];
        string? transport = app.Configuration["Intelliman:TransportProbeRunId"];
        IConfigurationSection trial = app.Configuration.GetSection("Intelliman:DirectProbe");
        bool direct = trial.Exists();
        string? key = direct ? trial["Key"] : app.Configuration["Intelliman:OperatorProbe:WahaKey"];
        string? trialId = trial["RunId"];
        if (direct && (startup is not null || transport is not null || observer || profile.Role != HostRole.Dispatcher
            || !OperatorProbe.IsKey(key) || trialId is null))
        {
            throw new InvalidOperationException("The Direct trial needs an isolated TEST Dispatcher, its run UUID and a private key.");
        }

        string? value = direct ? trialId : startup ?? transport;
        if (value is null)
        {
            return false;
        }

        if (profile.Environment != DeploymentEnvironment.Test || profile.Role is not (HostRole.Preprocessor or HostRole.Dispatcher)
            || !Guid.TryParseExact(value, "D", out Guid runId) || runId == Guid.Empty)
        {
            throw new InvalidOperationException("The transport probe requires a nonempty run UUID and a TEST Preprocessor or Dispatcher.");
        }

        if (startup is not null && (!observer || profile.Role != HostRole.Dispatcher))
        {
            throw new InvalidOperationException("The startup probe requires the isolated TEST Dispatcher observer.");
        }

        bool preprocess = profile.Role == HostRole.Preprocessor;
        // The paired sender must be independently scoped from the F06 no-send Dispatcher.
        string bus = direct ? "intelliman-sender-test-bus" : $"intelliman-{profile.Role.ToString().ToLowerInvariant()}-test-bus";
        string topic = preprocess ? PreprocessQueue : DispatchQueue;
        string publisher = preprocess || startup is not null || direct ? "intelliman-probe-test" : "intelliman-preprocessor-test";
        object fixture = direct ? TransportFixtureFactory.CreateDirect(runId)
            : startup is not null ? TransportFixtureFactory.CreateStartup(runId)
            : preprocess ? TransportFixtureFactory.Create(runId) : TransportFixtureFactory.Create(runId).Dispatch;
        JsonElement expected = JsonSerializer.SerializeToElement(fixture, JsonSerializerOptions.Web);

        int port = app.Configuration.GetValue("DAPR_HTTP_PORT", 3500);
        if (port is < 1 or > 65535)
        {
            throw new InvalidOperationException("Invalid Dapr HTTP port.");
        }

        Uri publish = new($"http://127.0.0.1:{port}/v1.0/publish/{bus}/{DispatchQueue}");
        app.MapGet("/dapr/subscribe", (HttpContext context) => IsLocal(context)
            ? Results.Json(new[] { new { pubsubname = bus, topic, route = Callback } })
            : Results.StatusCode(403));

        app.MapPost(Callback, async (HttpContext context, CloudEvent message,
            [FromKeyedServices("poc-dapr")] HttpClient client, CancellationToken token) =>
        {
            if (!IsLocal(context))
            {
                return Results.StatusCode(403);
            }

            // Dapr must not acknowledge an unrelated command, or a failed pass-through.
            // Each CloudEvent carries the upstream app ID and its component name.
            // The one-shot publisher and Preprocessor have different queue permissions.
            if (message.SpecVersion != "1.0" || string.IsNullOrWhiteSpace(message.Id) || message.Source != publisher
                || message.Type != "com.dapr.event.sent" || message.PubsubName != publisher + "-bus"
                || message.Topic != topic || message.Data.ValueKind != JsonValueKind.Object
                || !JsonElement.DeepEquals(message.Data, expected))
            {
                return Results.Json(new { status = "RETRY" });
            }

            if (startup is not null || direct)
            {
                HttpClient sidecar = context.RequestServices.GetRequiredKeyedService<HttpClient>("poc-waha");
                TimeProvider clock = context.RequestServices.GetService<TimeProvider>() ?? TimeProvider.System;
                long started = 0;
                if (direct)
                {
                    started = clock.GetTimestamp();
                    ObserveDelivery(context.Request.Headers, clock.GetUtcNow(), runId, app.Logger);
                }

                bool ready = await SenderStartup.WaitAsync(sidecar, key!, clock, app.Logger, token, direct);
                if (direct && ready && !token.IsCancellationRequested)
                {
                    HttpClient target = context.RequestServices.GetRequiredKeyedService<HttpClient>("poc-direct");
                    long handoff = clock.GetTimestamp();
                    ready = await SubmitAsync(target, key!, (DispatchPostCommand)fixture, token);
                    app.Logger.LogInformation("F05 Direct handoff {RunId} confirmed {Confirmed} after {HandoffMs} ms",
                        runId, ready, (long)clock.GetElapsedTime(handoff).TotalMilliseconds);
                }

                string status = ready && !token.IsCancellationRequested ? "SUCCESS" : "RETRY";
                if (direct)
                {
                    app.Logger.LogInformation("F05 Direct decision {RunId} {Status} after {ElapsedMs} ms",
                        runId, status, (long)clock.GetElapsedTime(started).TotalMilliseconds);
                }

                return Results.Json(new { status });
            }

            if (preprocess && !await PublishAsync(client, publish, message.Data.GetProperty("dispatch"), token))
            {
                return Results.Json(new { status = "RETRY" });
            }

            app.Logger.LogInformation("F06 transport probe {RunId} accepted by {Role}", runId, profile.Role);
            return Results.Json(new { status = "SUCCESS" });
        }).WithMetadata(new RequestSizeLimitAttribute(16 * 1024));

        app.Logger.LogInformation("{Probe} transport probe enabled for {Role} in TEST", direct ? "F05 Direct"
            : startup is null ? "F06" : "F05 startup", profile.Role);
        return true;
    }

    // Dapr forwards broker metadata as HTTP headers. Only record bounded diagnostics for this TEST queue.
    // These hints cannot authorize the handoff, prove lock renewal or establish final settlement.
    private static void ObserveDelivery(IHeaderDictionary headers, DateTimeOffset now, Guid runId, ILogger logger)
    {
        const string Unknown = "unknown";
        string delivery = Unknown;
        if (headers["metadata.DeliveryCount"] is [string count]
            && (count == "10" || count is [>= '1' and <= '9']))
        {
            delivery = count;
        }

        string remaining = Unknown;
        if (headers["metadata.LockedUntilUtc"] is [string until] && until.Length == 29
            && DateTimeOffset.TryParseExact(until, "R", CultureInfo.InvariantCulture, DateTimeStyles.None, out DateTimeOffset expiry)
            && (expiry - now).TotalMilliseconds is >= -60000 and <= 60000)
        {
            remaining = ((long)(expiry - now).TotalMilliseconds).ToString(CultureInfo.InvariantCulture);
        }

        logger.LogInformation("F05 Direct callback {RunId} reported delivery {Delivery} initial lock remaining {RemainingMs} ms",
            runId, delivery, remaining);
    }

    private static async Task<bool> SubmitAsync(HttpClient client, string key, DispatchPostCommand command, CancellationToken token)
    {
        // Use only the exact checked fixture and private loopback path. Never forward a publisher URL or an address.
        using HttpRequestMessage request = new(HttpMethod.Post, "http://127.0.0.1:3000/api/intelliman/direct")
        {
            Content = JsonContent.Create(new { command.JobId, command.Post.Text })
        };
        request.Headers.Add("X-Api-Key", key);
        try
        {
            using HttpResponseMessage response = await client.SendAsync(request, token);
            return response.StatusCode == HttpStatusCode.NoContent
                && response.Headers.TryGetValues("X-Intelliman-Trial", out IEnumerable<string>? receipts)
                && receipts.SequenceEqual([command.JobId.ToString("D")]);
        }
        catch (Exception problem) when (problem is HttpRequestException or OperationCanceledException)
        {
            return false;
        }
    }

    private static async Task<bool> PublishAsync(HttpClient client, Uri publish, JsonElement dispatch, CancellationToken token)
    {
        try
        {
            using HttpResponseMessage response = await client.PostAsJsonAsync(publish, dispatch, token);
            return response.StatusCode == HttpStatusCode.NoContent;
        }
        catch (HttpRequestException)
        {
            return false;
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested)
        {
            return false;
        }
    }

    private static bool IsLocal(HttpContext context)
        => context.Connection.RemoteIpAddress is IPAddress ip && IPAddress.IsLoopback(ip);

    private sealed record CloudEvent(string SpecVersion, string Id, string Source, string Type, string PubsubName, string Topic, JsonElement Data);
}