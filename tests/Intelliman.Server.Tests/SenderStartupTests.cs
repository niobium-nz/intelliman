using System.Collections.Concurrent;
using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;
using Intelliman.Core.Poc;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class SenderStartupTests
{
    private const string Run = "Intelliman:StartupProbeRunId";
    private const string Callback = "/poc/receive";
    private readonly Guid runId = Guid.NewGuid();
    private readonly string access = Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(32));
    private readonly string key = Convert.ToHexStringLower(RandomNumberGenerator.GetBytes(32));

    [TestMethod]
    [DataRow(Run, "invalid")]
    [DataRow(Run, "00000000-0000-0000-0000-000000000000")]
    [DataRow("Intelliman:Role", "Preprocessor")]
    [DataRow("Intelliman:Environment", "PROD")]
    [DataRow("Intelliman:OperatorProbe:Enabled", "false")]
    [DataRow("Intelliman:TransportProbeRunId", "ed88a3a3-9768-4edd-9bce-866cc614bebb")]
    public async Task StartupRequiresAnIsolatedTestObserverAsync(string setting, string change)
    {
        Dictionary<string, string?> settings = this.Settings();
        settings[setting] = change;
        await using ScaffoldServerFactory factory = new("Production", settings);
        Assert.ThrowsExactly<InvalidOperationException>(() => factory.CreateClient());
    }

    [TestMethod]
    public async Task WaitThroughHandoffInOneCallbackWithoutBlockingHealthOrProtectedStatusAsync()
    {
        await using ScaffoldServerFactory factory = new("Production", this.Settings());
        Handler sidecar = new(this.key, "connecting", "missing", "unavailable", "timeout", "STOPPED", "STARTING", "WORKING");
        await using WebApplicationFactory<Program> host = WithSidecar(factory, sidecar);
        using HttpClient client = host.CreateClient();
        Task<string?> delivery = DeliverAsync(client, this.Event());
        await sidecar.FirstRead.Task.WaitAsync(TimeSpan.FromSeconds(5));
        Assert.AreEqual(HttpStatusCode.OK, (await client.GetAsync("/health")).StatusCode);
        Assert.AreEqual(HttpStatusCode.Forbidden, (await client.GetAsync("/operator/whatsapp/sender/qr")).StatusCode);
        Assert.IsFalse(delivery.IsCompleted);
        Assert.AreEqual("SUCCESS", await delivery.WaitAsync(TimeSpan.FromSeconds(10)));
        Assert.AreEqual(7, sidecar.Calls);
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", this.access);
        using HttpResponseMessage status = await client.GetAsync("/operator/whatsapp/sender/status");
        Assert.AreEqual(HttpStatusCode.OK, status.StatusCode);
        Assert.IsTrue(status.Headers.CacheControl!.NoStore);
    }

    [TestMethod]
    [DataRow("SCAN_QR_CODE")]
    [DataRow("FAILED")]
    [DataRow("unknown")]
    [DataRow("wrong-session")]
    [DataRow("denied")]
    public async Task TerminalOrInvalidStateCannotBeAcknowledgedAsync(string status)
    {
        await using ScaffoldServerFactory factory = new("Production", this.Settings());
        Handler sidecar = new(this.key, status, "WORKING");
        await using WebApplicationFactory<Program> host = WithSidecar(factory, sidecar);
        using HttpClient client = host.CreateClient();
        Assert.AreEqual("RETRY", await DeliverAsync(client, this.Event()));
        Assert.AreEqual(1, sidecar.Calls);
    }

    [TestMethod]
    public async Task RejectAnUnrelatedPublisherRunDestinationOrRemotePeerBeforePollingAsync()
    {
        await using ScaffoldServerFactory factory = new("Production", this.Settings());
        Handler sidecar = new(this.key, "WORKING");
        await using WebApplicationFactory<Program> host = WithSidecar(factory, sidecar);
        using HttpClient client = host.CreateClient();
        JsonObject message = this.Event();
        message["source"] = "intelliman-preprocessor-test";
        message["pubsubname"] = "intelliman-preprocessor-test-bus";
        Assert.AreEqual("RETRY", await DeliverAsync(client, message));
        message = this.Event();
        message["data"]!["jobId"] = Guid.NewGuid();
        Assert.AreEqual("RETRY", await DeliverAsync(client, message));
        message = this.Event();
        message["data"]!["destinations"]![0]!["destinationId"] = "other";
        Assert.AreEqual("RETRY", await DeliverAsync(client, message));
        await using WebApplicationFactory<Program> remote = WithSidecar(factory, sidecar, "192.0.2.8");
        using HttpClient external = remote.CreateClient();
        Assert.AreEqual(HttpStatusCode.Forbidden, (await external.PostAsJsonAsync(Callback, this.Event())).StatusCode);
        Assert.AreEqual(0, sidecar.Calls);
    }

    [TestMethod]
    public async Task WorkingAfterTheBudgetCannotAcknowledgeEvenBeforeTheTimerFiresAsync()
    {
        await using ScaffoldServerFactory factory = new("Production", this.Settings());
        Handler sidecar = new(this.key, "WORKING");
        await using WebApplicationFactory<Program> host = WithSidecar(factory, sidecar, clock: new LateClock());
        using HttpClient client = host.CreateClient();
        Assert.AreEqual("RETRY", await DeliverAsync(client, this.Event()));
        Assert.AreEqual(1, sidecar.Calls);
    }

    [TestMethod]
    public async Task AbortingTheRequestCancelsTheInFlightReadAsync()
    {
        await using ScaffoldServerFactory factory = new("Production", this.Settings());
        Handler sidecar = new(this.key, "blocked");
        await using WebApplicationFactory<Program> host = WithSidecar(factory, sidecar);
        using HttpClient client = host.CreateClient();
        using CancellationTokenSource cancellation = new();
        Task<HttpResponseMessage> delivery = client.PostAsJsonAsync(Callback, this.Event(), cancellation.Token);
        await sidecar.FirstRead.Task.WaitAsync(TimeSpan.FromSeconds(5));
        cancellation.Cancel();
        await Assert.ThrowsAsync<OperationCanceledException>(() => delivery);
        await sidecar.Cancelled.Task.WaitAsync(TimeSpan.FromSeconds(5));
        Assert.AreEqual(1, sidecar.Calls);
    }

    private Dictionary<string, string?> DirectSettings() => new()
    {
        ["Intelliman:Environment"] = "TEST",
        ["Intelliman:Role"] = "Dispatcher",
        ["Intelliman:DirectProbe:RunId"] = this.runId.ToString("D"),
        ["Intelliman:DirectProbe:Key"] = this.key,
        ["Logging:LogLevel:Default"] = "Warning"
    };

    [TestMethod]
    [DataRow("Intelliman:Environment", "PROD")]
    [DataRow("Intelliman:Role", "Preprocessor")]
    [DataRow("Intelliman:Role", "Edge")]
    [DataRow("Intelliman:DirectProbe:Key", "invalid")]
    [DataRow("Intelliman:DirectProbe:RunId", null)]
    [DataRow(Run, "ed88a3a3-9768-4edd-9bce-866cc614bebb")]
    [DataRow("Intelliman:TransportProbeRunId", "ed88a3a3-9768-4edd-9bce-866cc614bebb")]
    public async Task RejectUnsafeDirectSettingsAsync(string name, string? value)
    {
        Dictionary<string, string?> settings = this.DirectSettings();
        settings[name] = value;
        await using ScaffoldServerFactory factory = new("Production", settings);
        Assert.ThrowsExactly<InvalidOperationException>(() => factory.CreateClient());
    }

    [TestMethod]
    public async Task DirectTrialRefusesAnEnabledOperatorProbeAsync()
    {
        Dictionary<string, string?> settings = this.Settings();
        settings.Remove(Run);
        settings["Intelliman:DirectProbe:RunId"] = this.runId.ToString("D");
        settings["Intelliman:DirectProbe:Key"] = this.key;
        await using ScaffoldServerFactory factory = new("Production", settings);
        Assert.ThrowsExactly<InvalidOperationException>(() => factory.CreateClient());
    }

    [TestMethod]
    public async Task DirectTrialHasNoOperatorApiAndValidatesEveryFieldBeforeStartupAsync()
    {
        await using ScaffoldServerFactory factory = new("Production", this.DirectSettings());
        Handler sidecar = new(this.key, "WORKING");
        await using WebApplicationFactory<Program> host = WithSidecar(factory, sidecar);
        using HttpClient client = host.CreateClient();
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.GetAsync("/operator/whatsapp/sender/status")).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.PostAsync("/operator/whatsapp/sender/authorize", null)).StatusCode);
        JsonElement subscription = (await client.GetFromJsonAsync<JsonElement[]>("/dapr/subscribe"))!.Single();
        Assert.AreEqual("intelliman-sender-test-bus", subscription.GetProperty("pubsubname").GetString());
        Assert.AreEqual("dispatchpostcommand", subscription.GetProperty("topic").GetString());
        Assert.AreEqual("RETRY", await DeliverAsync(client, this.Event()));
        JsonObject message = this.DirectEvent();
        message["data"]!["post"]!["text"] = "unapproved";
        Assert.AreEqual("RETRY", await DeliverAsync(client, message));
        message = this.DirectEvent();
        message["data"]!["destinations"]![0]!["destinationId"] = "different";
        Assert.AreEqual("RETRY", await DeliverAsync(client, message));
        message = this.DirectEvent();
        message["data"]!["jobId"] = Guid.NewGuid();
        Assert.AreEqual("RETRY", await DeliverAsync(client, message));
        message = this.DirectEvent();
        message["source"] = "other";
        Assert.AreEqual("RETRY", await DeliverAsync(client, message));
        await using WebApplicationFactory<Program> remote = WithSidecar(factory, sidecar, "192.0.2.8");
        using HttpClient external = remote.CreateClient();
        Assert.AreEqual(HttpStatusCode.Forbidden, (await external.PostAsJsonAsync(Callback, this.DirectEvent())).StatusCode);
        Assert.AreEqual(0, sidecar.Calls);
    }

    [TestMethod]
    [DataRow("SCAN_QR_CODE", "valid", "RETRY")]
    [DataRow("FAILED", "valid", "RETRY")]
    [DataRow("WORKING", "valid", "SUCCESS")]
    [DataRow("WORKING", "mismatch", "RETRY")]
    [DataRow("WORKING", "missing", "RETRY")]
    [DataRow("WORKING", "multiple", "RETRY")]
    [DataRow("WORKING", "conflict", "RETRY")]
    [DataRow("WORKING", "timeout", "RETRY")]
    [DataRow("WORKING", "disconnect", "RETRY")]
    public async Task DirectRequiresReadinessAndOneMatchingReceiptAsync(string state, string receipt, string expected)
    {
        await using ScaffoldServerFactory factory = new("Production", this.DirectSettings());
        Handler sidecar = new(this.key, state);
        TrialHandler trial = new(this.runId, this.key, receipt);
        await using WebApplicationFactory<Program> host = WithSidecar(factory, sidecar, trial: trial);
        using HttpClient client = host.CreateClient();
        Assert.AreEqual(expected, await DeliverAsync(client, this.DirectEvent()));
        Assert.AreEqual(1, sidecar.Calls);
        Assert.AreEqual(state == "WORKING" ? 1 : 0, trial.Calls);
    }

    [TestMethod]
    [DataRow("1", "Sun, 06 Nov 1994 08:50:37 GMT", "1", "60000")]
    [DataRow("10", "Sun, 06 Nov 1994 08:49:36 GMT", "10", "-1000")]
    [DataRow("2", "Sun, 06 Nov 1994 08:49:37 GMT", "2", "0")]
    [DataRow("0", "Sun, 06 Nov 1994 08:48:37 GMT", "unknown", "-60000")]
    [DataRow("01", "Sun, 06 Nov 1994 08:50:38 GMT", "unknown", "unknown")]
    [DataRow("11", "Sun, 06 Nov 1994 08:48:36 GMT", "unknown", "unknown")]
    [DataRow("1, 2", "Sun, 06 Nov 1994 08:49:37 PST", "unknown", "unknown")]
    [DataRow("private-count", "private-time", "unknown", "unknown")]
    [DataRow(null, null, "unknown", "unknown")]
    [DataRow("4", null, "4", "unknown")]
    [DataRow(null, "Sun, 06 Nov 1994 08:49:42 GMT", "unknown", "5000")]
    public async Task DirectReportsOnlyBoundedMetadataAsync(string? delivery, string? expiry, string count, string remaining)
    {
        Dictionary<string, string?> settings = this.DirectSettings();
        settings["Logging:LogLevel:Default"] = "Information";
        await using ScaffoldServerFactory factory = new("Production", settings);
        DiagnosticLog log = new();
        Handler sidecar = new(this.key, "WORKING", "FAILED");
        TrialHandler trial = new(this.runId, this.key, "valid");
        await using WebApplicationFactory<Program> host = WithSidecar(factory, sidecar, clock: new ReportClock(), trial: trial, log: log);
        using HttpClient client = host.CreateClient();
        if (delivery is not null)
        {
            client.DefaultRequestHeaders.Add("metadata.deliverycount", delivery);
        }
        if (expiry is not null)
        {
            client.DefaultRequestHeaders.Add("metadata.lockeduntilutc", expiry);
        }
        client.DefaultRequestHeaders.Add("metadata.LockToken", "private-token");
        client.DefaultRequestHeaders.Add("metadata.MessageId", "private-id");
        Assert.AreEqual("RETRY", await DeliverAsync(client, this.Event()));
        Assert.IsFalse(log.Lines.Any(line => line.Contains("F05 Direct callback")));
        Assert.AreEqual("SUCCESS", await DeliverAsync(client, this.DirectEvent()));
        Assert.Contains($"F05 Direct callback {this.runId} reported delivery {count} initial lock remaining {remaining} ms", log.Lines);
        Assert.IsTrue(log.Lines.Any(line => line.StartsWith($"F05 Direct decision {this.runId} SUCCESS after ")));

        client.DefaultRequestHeaders.Clear();
        client.DefaultRequestHeaders.Add("metadata.DeliveryCount", ["1", "2"]);
        client.DefaultRequestHeaders.Add("metadata.LockedUntilUtc", ["Sun, 06 Nov 1994 08:50:37 GMT", "Sun, 06 Nov 1994 08:50:36 GMT"]);
        Assert.AreEqual("RETRY", await DeliverAsync(client, this.DirectEvent()));
        Assert.AreEqual(1, trial.Calls);
        Assert.AreEqual($"F05 Direct callback {this.runId} reported delivery unknown initial lock remaining unknown ms",
            log.Lines.Last(line => line.Contains("F05 Direct callback")));
        Assert.IsTrue(log.Lines.Any(line => line.StartsWith($"F05 Direct decision {this.runId} RETRY after ")));
        Assert.IsFalse(log.Lines.Any(line => line.Contains("private-") || line.Contains(this.key) || line.Contains("GMT")));
    }

    private sealed class ReportClock : TimeProvider
    {
        public override DateTimeOffset GetUtcNow() => new(1994, 11, 6, 8, 49, 37, TimeSpan.Zero);
    }

    private sealed class DiagnosticLog : ILoggerProvider, ILogger
    {
        internal ConcurrentQueue<string> Lines { get; } = new();
        public ILogger CreateLogger(string categoryName) => this;
        public void Dispose() { }
        public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;
        public bool IsEnabled(LogLevel logLevel) => true;
        public void Log<TState>(LogLevel logLevel, EventId eventId, TState state, Exception? exception,
            Func<TState, Exception?, string> formatter) => this.Lines.Enqueue(formatter(state, exception));
    }

    private JsonObject DirectEvent()
    {
        JsonObject message = this.Event();
        message["data"] = JsonSerializer.SerializeToNode(TransportFixtureFactory.CreateDirect(this.runId), JsonSerializerOptions.Web);
        return message;
    }

    private sealed class TrialHandler(Guid run, string key, string receipt) : HttpMessageHandler
    {
        public int Calls { get; private set; }

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            this.Calls++;
            Assert.AreEqual(HttpMethod.Post, request.Method);
            Assert.AreEqual("http://127.0.0.1:3000/api/intelliman/direct", request.RequestUri!.AbsoluteUri);
            Assert.IsTrue(request.Headers.GetValues("X-Api-Key").Single() == key);
            JsonElement input = await request.Content!.ReadFromJsonAsync<JsonElement>(cancellationToken);
            Assert.AreEqual(2, input.EnumerateObject().Count());
            Assert.AreEqual(run, input.GetProperty("jobId").GetGuid());
            Assert.AreEqual($"Intelliman TEST · {run:D}\nKia ora 🌿", input.GetProperty("text").GetString());
            if (receipt == "timeout")
            {
                throw new TaskCanceledException();
            }

            if (receipt == "disconnect")
            {
                throw new HttpRequestException();
            }

            HttpResponseMessage response = new(receipt == "conflict" ? HttpStatusCode.Conflict : HttpStatusCode.NoContent);
            if (receipt != "missing")
            {
                response.Headers.Add("X-Intelliman-Trial", (receipt == "mismatch" ? Guid.NewGuid() : run).ToString("D"));
            }

            if (receipt == "multiple")
            {
                response.Headers.Add("X-Intelliman-Trial", run.ToString("D"));
            }

            return response;
        }
    }

    private static WebApplicationFactory<Program> WithSidecar(ScaffoldServerFactory factory, Handler handler,
        string ip = "127.0.0.1", TimeProvider? clock = null, TrialHandler? trial = null, DiagnosticLog? log = null)
        => factory.WithWebHostBuilder(builder => builder.ConfigureServices(services =>
        {
            services.AddSingleton<IStartupFilter>(new PeerAddress(IPAddress.Parse(ip)));
            services.AddKeyedSingleton("poc-waha", (_, _) => new HttpClient(handler));
            if (trial is not null)
            {
                services.AddKeyedSingleton("poc-direct", (_, _) => new HttpClient(trial));
            }
            services.AddSingleton(clock ?? TimeProvider.System);
            if (log is not null)
            {
                services.AddSingleton<ILoggerProvider>(log);
            }
        }));

    private sealed class LateClock : TimeProvider
    {
        private long stamp;

        public override long GetTimestamp() => Interlocked.Add(ref this.stamp, 31 * this.TimestampFrequency);
    }

    private Dictionary<string, string?> Settings() => new()
    {
        ["Intelliman:Role"] = "Dispatcher",
        ["Intelliman:Environment"] = "TEST",
        ["Intelliman:OperatorProbe:Enabled"] = "true",
        ["Intelliman:OperatorProbe:AccessToken"] = this.access,
        ["Intelliman:OperatorProbe:WahaKey"] = this.key,
        [Run] = this.runId.ToString("D"),
        ["Logging:LogLevel:Default"] = "Warning"
    };

    private JsonObject Event() => new()
    {
        ["specversion"] = "1.0",
        ["id"] = Guid.NewGuid(),
        ["source"] = "intelliman-probe-test",
        ["type"] = "com.dapr.event.sent",
        ["pubsubname"] = "intelliman-probe-test-bus",
        ["topic"] = "dispatchpostcommand",
        ["data"] = JsonSerializer.SerializeToNode(TransportFixtureFactory.CreateStartup(this.runId), JsonSerializerOptions.Web)
    };

    private static async Task<string?> DeliverAsync(HttpClient client, JsonObject message)
    {
        using HttpResponseMessage response = await client.PostAsJsonAsync(Callback, message);
        response.EnsureSuccessStatusCode();
        return (await response.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("status").GetString();
    }

    private sealed class Handler(string key, params string[] states) : HttpMessageHandler
    {
        public int Calls { get; private set; }
        public TaskCompletionSource FirstRead { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public TaskCompletionSource Cancelled { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            Assert.AreEqual(HttpMethod.Get, request.Method);
            Assert.AreEqual("http://127.0.0.1:3000/api/sessions/default", request.RequestUri!.AbsoluteUri);
            Assert.IsTrue(request.Headers.GetValues("X-Api-Key").Single() == key);
            string status = states[Math.Min(this.Calls++, states.Length - 1)];
            this.FirstRead.TrySetResult();
            if (status == "blocked")
            {
                try
                {
                    await Task.Delay(Timeout.InfiniteTimeSpan, cancellationToken);
                }
                catch (OperationCanceledException)
                {
                    this.Cancelled.TrySetResult();
                    throw;
                }
            }

            return status switch
            {
                "connecting" => throw new HttpRequestException(HttpRequestError.ConnectionError),
                "timeout" => throw new TaskCanceledException(),
                "missing" => new HttpResponseMessage(HttpStatusCode.NotFound),
                "unavailable" => new HttpResponseMessage(HttpStatusCode.ServiceUnavailable),
                "denied" => new HttpResponseMessage(HttpStatusCode.Forbidden),
                _ => new HttpResponseMessage(HttpStatusCode.OK)
                {
                    Content = JsonContent.Create(new { name = status == "wrong-session" ? "other" : "default",
                        status = status == "wrong-session" ? "WORKING" : status })
                }
            };
        }
    }
}