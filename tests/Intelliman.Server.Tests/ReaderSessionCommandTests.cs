using System.Net;
using System.Net.Http.Json;
using System.Net.Sockets;
using Intelliman.Server.Direct;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class ReaderSessionCommandTests
{
    private const string Watch = "Intelliman:Watchers:WhatsApp:";
    private const string Key = "synthetic-private-local-reader-key-value";
    private const string Bus = "intelliman-edge-queues";

    private sealed class Scratch : IDisposable
    {
        private readonly DirectoryInfo directory = Directory.CreateTempSubdirectory();
        public string FullName => directory.FullName;
        public void Dispose() => directory.Delete(recursive: true);
    }

    private sealed class Lab : DelegatingHandler
    {
        public readonly List<string> Calls = [];
        public readonly Queue<string> States = [];
        public string? Failure { get; set; }
        public IPEndPoint? DropAt { get; init; }
        public bool Lost { get; set; }
        public Action? OnTransition { get; set; }
        public Dictionary<string, string?> Settings { get; } = new()
        {
            ["Intelliman:Environment"] = "TEST",
            ["Intelliman:Role"] = "Edge",
            ["Intelliman:Direct:Enabled"] = "true",
            ["Intelliman:PipelineMode"] = "Direct",
            [Watch + "Enabled"] = "true",
            [Watch + "Capture:Enabled"] = "true",
            [Watch + "Waha:Port"] = "3000",
            ["ASPNETCORE_URLS"] = "http://127.0.0.1:8080",
            ["WHATSAPP_READER_WAHA_API_KEY"] = Key,
            ["DAPR_HTTP_PORT"] = "3500",
            ["Intelliman:Dapr:PubSubName"] = Bus
        };

        public int Writes => Calls.Count(c => c.StartsWith("POST ", StringComparison.Ordinal));

        public async Task<(int Code, string Message)> RunAsync(string verb, string stage = "TEST",
            CancellationToken token = default, string? lockPath = null, string[]? args = null)
        {
            using var directory = new Scratch();
            var services = new ServiceCollection();
            services.AddHttpClient(typeof(IWahaReader).FullName!).AddHttpMessageHandler(() => this);
            using var output = new StringWriter();
            // Probes use a separate, keyless HttpClient. The typed client exercises actual WAHA serialization.
            using var local = new HttpClient(new Probe(this));
            IConfiguration settings = new ConfigurationBuilder().AddInMemoryCollection(Settings).Build();
            int code = await ReaderSessionCommand.RunAsync(args ?? ["--reader-session", stage, verb],
                settings, services, local, output, lockPath ?? Path.Combine(directory.FullName, "lock"), token);
            Assert.DoesNotContain(Key, output.ToString());
            Assert.IsFalse(Calls.Any(c => c.Contains("UNEXPECTED", StringComparison.Ordinal)));
            return (code, output.ToString());
        }

        private sealed class Probe(Lab lab) : HttpMessageHandler
        {
            protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
                => lab.ReplyAsync(request, false);
        }

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            if (request.Method == HttpMethod.Post && DropAt is { } endpoint)
            {
                // Keep the real typed transport for the transition. Only the port
                // changes so each test can use an isolated loopback listener.
                request.RequestUri = new UriBuilder(request.RequestUri!) { Port = endpoint.Port }.Uri;
                return base.SendAsync(request, token);
            }
            return ReplyAsync(request, true);
        }

        private Task<HttpResponseMessage> ReplyAsync(HttpRequestMessage request, bool vendor)
        {
            Uri uri = request.RequestUri!;
            string op = $"{request.Method} {uri.Port}{uri.PathAndQuery}";
            Calls.Add(op);
            if (uri.Scheme != "http" || uri.Host != "127.0.0.1" || request.Headers.Authorization != null
                || vendor != (uri.Port == 3000) || request.Headers.Contains("X-Api-Key") != vendor
                || (vendor && request.Headers.GetValues("X-Api-Key").Single() != Key))
            {
                Calls.Add("UNEXPECTED credential or peer");
            }

            HttpResponseMessage result;
            switch (op)
            {
                case "GET 3000/api/server/version":
                    result = Json(new { version = Failure == "runtime" ? "unknown" : "2026.11.1", engine = "NOWEB" });
                    break;
                case "GET 3000/api/sessions/default":
                    string state = States.Dequeue();
                    result = state switch
                    {
                        "MISSING" => new(HttpStatusCode.NotFound),
                        "UNAVAILABLE" => new(HttpStatusCode.ServiceUnavailable),
                        "LOST" => throw new HttpRequestException(Key),
                        _ => Json(new { name = "default", status = state })
                    };
                    break;
                case "GET 8080/alive":
                    result = new(Failure == "alive" ? HttpStatusCode.NotFound : HttpStatusCode.OK);
                    break;
                case "GET 8080/events/whatsapp/reader":
                    result = new(Failure == "listener" ? HttpStatusCode.NotFound : HttpStatusCode.MethodNotAllowed);
                    result.Content.Headers.Allow.Add(Failure == "method" ? "GET" : "POST");
                    break;
                case "GET 3500/v1.0/healthz/outbound":
                    result = new(Failure == "dapr" ? HttpStatusCode.ServiceUnavailable : HttpStatusCode.NoContent);
                    break;
                case "GET 3500/v1.0/metadata":
                    result = Json(new
                    {
                        id = Failure == "stage" ? "intelliman-edge-prod" : "intelliman-edge-test",
                        components = new[] { new { name = Failure == "component" ? "other" : Bus,
                            type = Failure == "type" ? "pubsub.redis" : "pubsub.azure.servicebus.queues" } }
                    });
                    if (Failure == "metadata") result.StatusCode = HttpStatusCode.Forbidden;
                    break;
                case "POST 3000/api/sessions/default/start":
                case "POST 3000/api/sessions/default/stop":
                    OnTransition?.Invoke();
                    if (Lost) throw new HttpRequestException(Key);
                    result = new(HttpStatusCode.NoContent);
                    break;
                default:
                    Calls.Add("UNEXPECTED path");
                    throw new InvalidOperationException();
            }
            return Task.FromResult(result);
        }

        private static HttpResponseMessage Json(object value) => new(HttpStatusCode.OK) { Content = JsonContent.Create(value) };
    }

    [TestMethod]
    public async Task ResumeOneExistingReaderAfterReadinessAsync()
    {
        using var lab = new Lab();
        foreach (string state in new[] { "STOPPED", "STOPPED", "STARTING", "WORKING" }) lab.States.Enqueue(state);
        var result = await lab.RunAsync("resume");
        Assert.AreEqual(0, result.Code);
        Assert.Contains("confirmed Working", result.Message);
        CollectionAssert.AreEqual(new[]
        {
            "GET 3000/api/server/version", "GET 3000/api/sessions/default", "GET 8080/alive",
            "GET 8080/events/whatsapp/reader", "GET 3500/v1.0/healthz/outbound", "GET 3500/v1.0/metadata",
            "GET 3000/api/sessions/default", "POST 3000/api/sessions/default/start",
            "GET 3000/api/sessions/default", "GET 3000/api/sessions/default"
        }, lab.Calls);
    }

    [TestMethod]
    [DataRow("WORKING")]
    [DataRow("STARTING")]
    [DataRow("SCAN_QR_CODE")]
    public async Task PauseWithoutDaprOrListenerAsync(string state)
    {
        using var lab = new Lab();
        lab.Settings.Remove("DAPR_HTTP_PORT");
        lab.States.Enqueue(state);
        lab.States.Enqueue("STOPPED");
        var result = await lab.RunAsync("pause");
        Assert.AreEqual(0, result.Code);
        Assert.Contains("confirmed Stopped", result.Message);
        Assert.AreEqual(1, lab.Writes);
        Assert.Contains("POST 3000/api/sessions/default/stop", lab.Calls);
        Assert.IsTrue(lab.Calls.All(c => c.Contains("3000/api/", StringComparison.Ordinal)));
    }

    [TestMethod]
    [DataRow("resume", "MISSING", 2)]
    [DataRow("resume", "UNAVAILABLE", 2)]
    [DataRow("resume", "FAILED", 2)]
    [DataRow("resume", "STARTING", 2)]
    [DataRow("resume", "SCAN_QR_CODE", 2)]
    [DataRow("resume", "WORKING", 0)]
    [DataRow("pause", "STOPPED", 0)]
    [DataRow("pause", "MISSING", 2)]
    [DataRow("pause", "FAILED", 2)]
    [DataRow("status", "SCAN_QR_CODE", 0)]
    [DataRow("status", "MISSING", 0)]
    public async Task NoMutationForInapplicableStatesAsync(string verb, string state, int expected)
    {
        using var lab = new Lab();
        lab.States.Enqueue(state);
        var result = await lab.RunAsync(verb);
        Assert.AreEqual(expected, result.Code);
        Assert.AreEqual(0, lab.Writes);
        Assert.AreEqual(2, lab.Calls.Count);
    }

    [TestMethod]
    public async Task RejectWrongProfileBeforeContactAsync()
    {
        using var lab = new Lab();
        foreach (string field in lab.Settings.Keys.ToArray().Except(["Intelliman:Dapr:PubSubName", "DAPR_HTTP_PORT"]))
        {
            string? old = lab.Settings[field];
            lab.Settings[field] = "other";
            Assert.AreEqual(2, (await lab.RunAsync("resume")).Code, field);
            lab.Settings[field] = old;
        }
        Assert.AreEqual(2, (await lab.RunAsync("resume", "PROD")).Code);
        Assert.AreEqual(2, (await lab.RunAsync("pair")).Code);
        Assert.AreEqual(2, (await lab.RunAsync("resume", args: ["--reader-session", "TEST", "resume", Key])).Code);
        Assert.IsEmpty(lab.Calls);
    }

    [TestMethod]
    public async Task RefuseResumeOnDriftOrIncompletePreflightAsync()
    {
        foreach (string failure in new[] { "runtime", "alive", "listener", "method", "dapr", "metadata", "stage",
            "component", "type", "state", "Intelliman:Dapr:PubSubName", "DAPR_HTTP_PORT" })
        {
            using var lab = new Lab { Failure = failure };
            lab.Settings.Remove(failure);
            lab.States.Enqueue("STOPPED");
            lab.States.Enqueue(failure == "state" ? "STARTING" : "STOPPED");
            Assert.AreEqual(2, (await lab.RunAsync("resume")).Code, failure);
            Assert.AreEqual(0, lab.Writes, failure);
        }
    }

    [TestMethod]
    [DataRow("WORKING", true)]
    [DataRow("LOST", false)]
    [DataRow("SCAN_QR_CODE", false)]
    [DataRow("UNAVAILABLE", false)]
    [DataRow("FAILED", false)]
    public async Task UnconfirmedResumeStopsAfterOneRequestAsync(string outcome, bool lost)
    {
        using var lab = new Lab { Lost = lost };
        lab.States.Enqueue("STOPPED");
        lab.States.Enqueue("STOPPED");
        lab.States.Enqueue(outcome);
        var result = await lab.RunAsync("resume");
        Assert.AreEqual(3, result.Code);
        Assert.Contains("Do not retry", result.Message);
        Assert.AreEqual(1, lab.Writes);
    }

    [TestMethod]
    [DataRow("resume", "start")]
    [DataRow("pause", "stop")]
    public async Task LostResponseAfterWireReceiptIsUncertainAndNeverReplayedAsync(string command, string action)
    {
        using var listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        using var lab = new Lab { DropAt = (IPEndPoint)listener.LocalEndpoint };
        lab.States.Enqueue(command == "pause" ? "WORKING" : "STOPPED");
        lab.States.Enqueue("STOPPED");
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        using var done = CancellationTokenSource.CreateLinkedTokenSource(deadline.Token);
        List<string> received = [];

        async Task DropResponsesAsync()
        {
            while (!done.IsCancellationRequested)
            {
                using TcpClient peer = await listener.AcceptTcpClientAsync(done.Token);
                using var input = new StreamReader(peer.GetStream());
                string? line = await input.ReadLineAsync(done.Token);
                Assert.IsNotNull(line);
                while (await input.ReadLineAsync(done.Token) is { Length: > 0 }) { }
                received.Add(line);
            }
        }

        Task server = DropResponsesAsync();
        try
        {
            var result = await lab.RunAsync(command, token: deadline.Token);
            Assert.AreEqual(3, result.Code);
            Assert.Contains("Do not retry", result.Message);
        }
        finally
        {
            await done.CancelAsync();
            try { await server; }
            catch (OperationCanceledException) when (!deadline.IsCancellationRequested) { }
        }
        Assert.HasCount(1, received);
        Assert.AreEqual($"POST /api/sessions/default/{action} HTTP/1.1", received.Single());
    }

    [TestMethod]
    public async Task CancellationAfterPauseSubmissionIsUncertainAsync()
    {
        using var timeout = new CancellationTokenSource();
        using var lab = new Lab { OnTransition = timeout.Cancel };
        lab.States.Enqueue("WORKING");
        lab.States.Enqueue("STARTING");
        var result = await lab.RunAsync("pause", token: timeout.Token);
        Assert.AreEqual(3, result.Code);
        Assert.AreEqual(1, lab.Writes);
    }

    [TestMethod]
    public async Task BusyControlStillAllowsObservationAsync()
    {
        using var directory = new Scratch();
        string path = Path.Combine(directory.FullName, "command");
        using var lease = File.Open(path, FileMode.CreateNew, FileAccess.ReadWrite, FileShare.None);
        using var lab = new Lab();
        lab.States.Enqueue("STOPPED");
        Assert.AreEqual(2, (await lab.RunAsync("resume", lockPath: path)).Code);
        Assert.IsEmpty(lab.Calls);
        Assert.AreEqual(0, (await lab.RunAsync("status", lockPath: path)).Code);
        Assert.AreEqual(0, lab.Writes);
    }
}
