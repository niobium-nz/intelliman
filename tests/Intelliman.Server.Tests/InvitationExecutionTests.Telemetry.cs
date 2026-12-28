#if INTELLIMAN_WAHA_INVITATION
using System.Collections.Concurrent;
using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json;
using Intelliman.Contracts.Invitations;
using Intelliman.Core.Invitations;
using Intelliman.Server.Invitations;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Http.Features;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using OpenTelemetry;
using OpenTelemetry.Exporter;
using OpenTelemetry.Logs;
using OpenTelemetry.Metrics;
using OpenTelemetry.Trace;

namespace Intelliman.Server.Tests;

public sealed partial class InvitationExecutionTests
{
    // #172. Run Program's real invitation branch and Dapr callback. Only the
    // consent, audit, guard and OTLP transports are fictional.
    [TestMethod]
    [DoNotParallelize]
    [DataRow("TEST", null)]
    [DataRow("TEST", InviteState.Accepted)]
    [DataRow("TEST", InviteState.Unknown)]
    [DataRow("PROD", null)]
    [DataRow("PROD", InviteState.Accepted)]
    [DataRow("PROD", InviteState.Unknown)]
    public async Task InvitationCallbackTelemetryKeepsPrivateValuesOutOfAllSignals(string stage, InviteState? expectedAudit)
    {
        Assert.IsNull(Environment.GetEnvironmentVariable("CONTAINER_APP_NAME"));
        Environment.SetEnvironmentVariable("CONTAINER_APP_NAME", NativeApp(stage));
        try
        {
            using var telemetry = new InvitationTelemetry();
            var response = await InvokeInvitationAsync(stage, expectedAudit, telemetry);
            // Include final exports from shutting down the test host.
            telemetry.Verify(response);
        }
        finally
        {
            Environment.SetEnvironmentVariable("CONTAINER_APP_NAME", null);
        }
    }

    private static async Task<byte[]> InvokeInvitationAsync(
        string stage, InviteState? expectedAudit, InvitationTelemetry telemetry)
    {
        var settings = WorkerConfig(stage);
        settings["Intelliman:Environment"] = stage;
        settings["Intelliman:Role"] = "Dispatcher";
        settings["Intelliman:Invitation:ConsentStore"] = "AzureTable";
        settings["OTEL_EXPORTER_OTLP_ENDPOINT"] = null;
        settings["APPLICATIONINSIGHTS_CONNECTION_STRING"] = null;
        settings["Logging:LogLevel:Microsoft.AspNetCore"] = "Information";
        settings["Logging:Console:LogLevel:Default"] = "None";
        var command = new InviteWhatsAppGroupMemberCommand(
            1, Guid.NewGuid(), Number, "group", "sender", Now, Now.AddMinutes(10));
        var consent = new Consents(new InvitationAdmission(new byte[32], "fixture"), command);
        var store = new Store();
        using var guard = new PrivateGuardWire { Lose = expectedAudit == InviteState.Unknown };
        var requestEnded = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        await using var factory = new ScaffoldServerFactory("Staging", settings);
        await using var app = factory.WithWebHostBuilder(host => host.ConfigureServices(services =>
        {
            services.AddSingleton<IHttpContextFactory>(sp => new CallbackContextFactory(sp, requestEnded));
            services.RemoveAll<IInvitationConsentReader>();
            services.RemoveAll<IInvitationAuditStore>();
            services.AddSingleton<IInvitationConsentReader>(consent);
            services.AddSingleton<IInvitationAuditStore>(store);
            services.AddSingleton<TimeProvider>(new Clock());
            services.AddHttpClient(nameof(CatalogInvitationClient)).ConfigurePrimaryHttpMessageHandler(() => guard);
            services.AddOpenTelemetry()
                .WithLogging(logs => logs.AddOtlpExporter("logs", telemetry.Export("logs")))
                .WithTracing(traces => traces.SetSampler(new AlwaysOnSampler())
                    .AddOtlpExporter("traces", telemetry.Export("traces")))
                .WithMetrics(metrics => metrics.AddOtlpExporter("metrics", telemetry.Export("metrics")));
        }));

        using var client = new HttpClient(app.Server.CreateHandler(c => c.Connection.RemoteIpAddress = IPAddress.Loopback))
            { BaseAddress = app.Server.BaseAddress };
        var data = JsonSerializer.SerializeToNode(command, JsonSerializerOptions.Web)!;
        // Even an authorized producer cannot supply its own link. Rejection must
        // happen before consent lookup and leave no audit or guard traffic.
        if (expectedAudit is null)
            data["inviteUrl"] = "https://chat.whatsapp.com/" + Code;
        using var body = JsonContent.Create(new
        {
            specversion = "1.0", type = "com.dapr.event.sent", id = "fictional", source = "producer-app",
            pubsubname = "producer-invitations", topic = InviteWhatsAppGroupMemberCommand.Queue,
            datacontenttype = "application/json", data
        }, new MediaTypeHeaderValue("application/cloudevents+json"));
        using var response = await client.PostAsync("/dapr/receive", body);
        Assert.AreEqual(HttpStatusCode.OK, response.StatusCode);
        var result = await response.Content.ReadAsByteArrayAsync();
        var status = JsonSerializer.Deserialize<JsonElement>(result).GetProperty("status").GetString();
        var saved = await store.ReadAsync(stage, command.CommandId, default);
        if (expectedAudit is null)
        {
            Assert.AreEqual("RETRY", status);
            Assert.IsNull(saved);
            Assert.AreEqual(0, consent.Reads + guard.Observe + guard.Prepare + guard.Commit);
        }
        else
        {
            Assert.AreEqual("SUCCESS", status);
            Assert.AreEqual(1, guard.Observe);
            Assert.AreEqual(1, guard.Prepare);
            Assert.AreEqual(1, guard.Commit);
            Assert.AreEqual(expectedAudit, saved?.State);
        }

        // TestServer can finish streaming the response before ASP.NET Core has
        // ended the server span. Wait for that request to leave the host.
        await requestEnded.Task.WaitAsync(TimeSpan.FromSeconds(5));
        Assert.IsTrue(app.Services.GetRequiredService<LoggerProvider>().ForceFlush(5000));
        Assert.IsTrue(app.Services.GetRequiredService<TracerProvider>().ForceFlush(5000));
        Assert.IsTrue(app.Services.GetRequiredService<MeterProvider>().ForceFlush(5000));
        return result;
    }

    private sealed class CallbackContextFactory(IServiceProvider services, TaskCompletionSource ended) : IHttpContextFactory
    {
        private readonly DefaultHttpContextFactory inner = new(services);

        public HttpContext Create(IFeatureCollection features) => inner.Create(features);

        public void Dispose(HttpContext context)
        {
            bool callback = context.Request.Path == "/dapr/receive";
            inner.Dispose(context);
            if (callback) ended.TrySetResult();
        }
    }

    // Inspect uncompressed OTLP protobuf bytes in memory, including structured
    // log properties, span events and metric tags. Never print the payload.
    private sealed class InvitationTelemetry : HttpMessageHandler
    {
        private readonly ConcurrentQueue<(string Signal, bool IsProtobuf, byte[] Body)> batches = new();

        internal Action<OtlpExporterOptions> Export(string signal) => options =>
        {
            options.Protocol = OtlpExportProtocol.HttpProtobuf;
            options.Endpoint = new Uri("http://127.0.0.1/v1/" + signal);
            options.HttpClientFactory = () => new HttpClient(this, disposeHandler: false);
        };

        protected override HttpResponseMessage Send(HttpRequestMessage request, CancellationToken token)
            => SendAsync(request, token).GetAwaiter().GetResult();

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            var headers = request.Content!.Headers;
            bool plain = headers.ContentType?.MediaType == "application/x-protobuf" && headers.ContentEncoding.Count == 0;
            batches.Enqueue((request.RequestUri!.AbsolutePath, plain, await request.Content.ReadAsByteArrayAsync(token)));
            return new HttpResponseMessage(HttpStatusCode.OK);
        }

        internal void Verify(byte[] result)
        {
            var captured = batches.ToArray();
            Assert.IsTrue(captured.All(b => b.IsProtobuf), "Expected uncompressed OTLP protobuf.");
            foreach (string signal in new[] { "/v1/logs", "/v1/traces", "/v1/metrics" })
                Assert.IsTrue(captured.Any(b => b.Signal == signal && b.Body.AsSpan().IndexOf("/dapr/receive"u8) >= 0),
                    $"No invitation callback evidence in {signal}.");
            // Match the digits even when the '+' in E.164 has been escaped.
            string[] markers = [Number[1..], Code, Link, PrivateGuardWire.Key, PrivateGuardWire.Ticket,
                ProviderWire.Group, Uri.EscapeDataString(ProviderWire.Group), Convert.ToBase64String(new byte[32])];
            foreach (string value in markers)
            {
                var marker = Encoding.UTF8.GetBytes(value);
                Assert.IsFalse(result.AsSpan().IndexOf(marker) >= 0 || captured.Any(b => b.Body.AsSpan().IndexOf(marker) >= 0),
                    "Private invitation value reached the callback response or telemetry.");
            }
        }
    }
}
#endif
