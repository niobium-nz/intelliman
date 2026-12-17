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
        string ip = "127.0.0.1", TimeProvider? clock = null, TrialHandler? trial = null)
        => factory.WithWebHostBuilder(builder => builder.ConfigureServices(services =>
        {
            services.AddSingleton<IStartupFilter>(new PeerAddress(IPAddress.Parse(ip)));
            services.AddKeyedSingleton("poc-waha", (_, _) => new HttpClient(handler));
            if (trial is not null)
            {
                services.AddKeyedSingleton("poc-direct", (_, _) => new HttpClient(trial));
            }
            services.AddSingleton(clock ?? TimeProvider.System);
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