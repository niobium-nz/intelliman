using System.Collections.Concurrent;
using System.Diagnostics;
using System.Net;
using System.Text.Json;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Niobium.WhatsApp.Waha;
using OpenTelemetry;
using OpenTelemetry.Trace;

namespace Intelliman.Server.Tests;

[TestClass]
[DoNotParallelize]
public sealed class WahaPrivacyTests
{
    [TestMethod]
    public async Task PrivateFileRequestsStayOutOfExportedHttpTracesAsync()
    {
        WebApplicationBuilder builder = WebApplication.CreateSlimBuilder();
        builder.WebHost.UseUrls("http://127.0.0.1:0");
        builder.Logging.ClearProviders();
        await using WebApplication local = builder.Build();
        byte[] jpeg = [255, 216, 255, 1];
        local.MapGet("/api/server/version", () => Results.Json(new { version = "2026.11.1", engine = "NOWEB" }));
        local.MapGet("/api/files/default/private-id.jpg", (HttpContext context) =>
            context.Request.Headers["X-Api-Key"] == "synthetic-only" ? Results.Bytes(jpeg, "image/jpeg") : Results.Unauthorized());
        local.MapGet("/control", () => Results.Ok());
        await local.StartAsync();

        Uri endpoint = new(local.Urls.Single());
        Capture capture = new();
        Dictionary<string, string?> settings = new()
        {
            ["Intelliman:Role"] = "Edge",
            ["Intelliman:Environment"] = "TEST",
            ["OTEL_EXPORTER_OTLP_ENDPOINT"] = null,
            ["APPLICATIONINSIGHTS_CONNECTION_STRING"] = null,
            ["Logging:LogLevel:Default"] = "Warning"
        };
        await using ScaffoldServerFactory factory = new("Staging", settings);
        await using WebApplicationFactory<Program> server = factory.WithWebHostBuilder(host =>
            host.ConfigureServices(services =>
            {
                services.AddWahaReader("synthetic-only", endpoint.Port);
                services.AddOpenTelemetry().WithTracing(tracing =>
                    tracing.SetSampler(new AlwaysOnSampler()).AddProcessor(capture));
            }));
        TracerProvider provider = server.Services.GetRequiredService<TracerProvider>();
        IWahaReader reader = server.Services.GetRequiredService<IWahaReader>();
        Assert.IsNull(server.Services.GetService<IWahaSender>());
        await reader.VerifyRuntimeAsync();
        const string group = "111@g.us";
        byte[] json = JsonSerializer.SerializeToUtf8Bytes(new
        {
            @event = "message",
            session = "default",
            payload = new
            {
                id = "synthetic",
                from = group,
                fromMe = false,
                body = "caption",
                timestamp = 1700000000,
                hasMedia = true,
                media = new { mimetype = "image/jpeg", url = new Uri(endpoint, "/api/files/default/private-id.jpg").AbsoluteUri },
                _data = new
                {
                    key = new { remoteJid = group, id = "private-id", fromMe = false },
                    message = new { imageMessage = new { mimetype = "image/jpeg", caption = "caption" } }
                }
            }
        });
        WahaMessage? message = reader.ReadMessage(json, group);
        Assert.IsNotNull(message);
        Assert.AreEqual("caption", message.Text);
        WahaImage image = await reader.DownloadImageAsync(message);
        CollectionAssert.AreEqual(jpeg, image.Bytes.ToArray());
        using HttpClient client = new() { BaseAddress = endpoint };
        using HttpResponseMessage control = await client.GetAsync("/control");
        Assert.AreEqual(HttpStatusCode.OK, control.StatusCode);
        Assert.IsTrue(provider.ForceFlush(5000));
        string[] urls = capture.ClientUrls.ToArray();
        Assert.IsTrue(urls.Any(url => url.EndsWith("/control", StringComparison.Ordinal)));
        Assert.IsFalse(urls.Any(url => url.Contains("private-id", StringComparison.Ordinal)));
    }

    [TestMethod]
    public async Task SenderUsesOnlyTheRegisteredLoopbackFixtureAndRequiresMatchingReceiptsAsync()
    {
        const string group = "222@g.us";
        WebApplicationBuilder builder = WebApplication.CreateSlimBuilder();
        builder.WebHost.UseUrls("http://127.0.0.1:0");
        builder.Logging.ClearProviders();
        await using WebApplication local = builder.Build();
        List<string> paths = [];
        local.MapPost("/api/{operation}", (string operation, JsonElement body, HttpContext context) =>
        {
            Assert.AreEqual("local-sender-fixture", context.Request.Headers["X-Api-Key"].ToString());
            Assert.AreEqual(group, body.GetProperty("chatId").GetString());
            Assert.AreEqual("default", body.GetProperty("session").GetString());
            paths.Add(operation);
            return Results.Json(new { key = new { id = "fixture", remoteJid = group, fromMe = paths.Count < 3 } });
        });
        await local.StartAsync();

        Dictionary<string, string?> settings = new()
        {
            ["Intelliman:Role"] = "Dispatcher",
            ["Intelliman:Environment"] = "TEST",
            ["OTEL_EXPORTER_OTLP_ENDPOINT"] = null,
            ["APPLICATIONINSIGHTS_CONNECTION_STRING"] = null,
            ["Logging:LogLevel:Default"] = "Warning"
        };
        await using ScaffoldServerFactory factory = new("Staging", settings);
        await using WebApplicationFactory<Program> server = factory.WithWebHostBuilder(host =>
            host.ConfigureServices(services => services.AddWahaSender("local-sender-fixture", new Uri(local.Urls.Single()).Port)));
        Assert.IsNull(server.Services.GetService<IWahaReader>());
        IWahaSender sender = server.Services.GetRequiredService<IWahaSender>();
        await sender.SendTextAsync(group, "Loopback only");
        await sender.SendImageAsync(group, new WahaImage("image/jpeg", [255, 216, 255, 1]), "Fixture caption");
        await Assert.ThrowsExactlyAsync<WahaException>(() => sender.SendTextAsync(group, "Invalid receipt fixture"));
        CollectionAssert.AreEqual(new[] { "sendText", "sendImage", "sendText" }, paths);
    }

    private sealed class Capture : BaseProcessor<Activity>
    {
        internal ConcurrentQueue<string> ClientUrls { get; } = new();

        public override void OnEnd(Activity data)
        {
            if (data.Kind == ActivityKind.Client && data.Recorded && data.GetTagItem("url.full") is string url)
            {
                this.ClientUrls.Enqueue(url);
            }
        }
    }
}
