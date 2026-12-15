using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using System.Text.Json.Nodes;
using Intelliman.Core.Poc;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class TransportProbeTests
{
    private const string Callback = "/poc/receive";
    private readonly Guid run = Guid.NewGuid();

    [TestMethod]
    public async Task ProbeEndpointsAreOffByDefaultAsync()
    {
        Dictionary<string, string?> settings = this.Settings("Dispatcher");
        settings.Remove("Intelliman:TransportProbeRunId");
        await using ScaffoldServerFactory factory = new("Production", settings);
        using HttpClient client = factory.CreateClient();
        using HttpResponseMessage subscription = await client.GetAsync("/dapr/subscribe");
        using HttpResponseMessage callback = await client.PostAsJsonAsync(Callback, this.Event(false));

        Assert.AreEqual(HttpStatusCode.NotFound, subscription.StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound, callback.StatusCode);
    }

    [TestMethod]
    [DataRow("Intelliman:Role", "Edge")]
    [DataRow("Intelliman:Environment", "LOCAL")]
    [DataRow("Intelliman:Environment", "PROD")]
    [DataRow("Intelliman:TransportProbeRunId", "invalid")]
    [DataRow("Intelliman:TransportProbeRunId", "00000000-0000-0000-0000-000000000000")]
    [DataRow("DAPR_HTTP_PORT", "65536")]
    public async Task UnsafeInputsStopStartupAsync(string key, string value)
    {
        Dictionary<string, string?> settings = this.Settings("Preprocessor");
        settings[key] = value;
        await using ScaffoldServerFactory factory = new("Production", settings);
        Assert.ThrowsExactly<InvalidOperationException>(() => factory.CreateClient());
    }

    [TestMethod]
    [DataRow("Preprocessor", "intelliman-preprocessor-test-bus", "preprocesspostcommand")]
    [DataRow("Dispatcher", "intelliman-dispatcher-test-bus", "dispatchpostcommand")]
    public async Task EachRoleSubscribesToOnlyItsOwnQueueAsync(string role, string bus, string topic)
    {
        await using ScaffoldServerFactory factory = new("Development", this.Settings(role));
        await using WebApplicationFactory<Program> host = WithSidecar(factory, new());
        using HttpClient client = host.CreateClient();
        JsonElement[]? subscriptions = await client.GetFromJsonAsync<JsonElement[]>("/dapr/subscribe");
        JsonElement item = subscriptions!.Single();

        Assert.AreEqual(bus, item.GetProperty("pubsubname").GetString());
        Assert.AreEqual(topic, item.GetProperty("topic").GetString());
        Assert.AreEqual(Callback, item.GetProperty("route").GetString());
        using HttpResponseMessage diagnostic = await client.GetAsync("/scaffold");
        Assert.AreEqual(HttpStatusCode.NotFound, diagnostic.StatusCode);
    }

    [TestMethod]
    public async Task RemoteClientsCannotSubscribeOrPublishAsync()
    {
        RecordingHandler handler = new();
        await using ScaffoldServerFactory factory = new("Production", this.Settings("Preprocessor"));
        await using WebApplicationFactory<Program> host = WithSidecar(factory, handler, "192.0.2.1");
        using HttpClient client = host.CreateClient();
        using HttpResponseMessage response = await client.GetAsync("/dapr/subscribe");
        using HttpResponseMessage callback = await client.PostAsJsonAsync(Callback, this.Event(true));

        Assert.AreEqual(HttpStatusCode.Forbidden, response.StatusCode);
        Assert.AreEqual(HttpStatusCode.Forbidden, callback.StatusCode);
        Assert.AreEqual(0, handler.Calls);
    }

    [TestMethod]
    [DataRow(HttpStatusCode.NoContent, "SUCCESS")]
    [DataRow(HttpStatusCode.Redirect, "RETRY")]
    [DataRow(HttpStatusCode.ServiceUnavailable, "RETRY")]
    public async Task PreprocessorOnlyAcknowledgesConfirmedPassThroughAsync(HttpStatusCode status, string outcome)
    {
        RecordingHandler handler = new(status);
        await using ScaffoldServerFactory factory = new("Production", this.Settings("Preprocessor"));
        await using WebApplicationFactory<Program> host = WithSidecar(factory, handler);
        using HttpClient client = host.CreateClient();
        JsonObject envelope = this.Event(true);

        Assert.AreEqual(outcome, await DeliverAsync(client, envelope));
        Assert.AreEqual(1, handler.Calls);
        Assert.AreEqual("http://127.0.0.1:3501/v1.0/publish/intelliman-preprocessor-test-bus/dispatchpostcommand", handler.Address);
        Assert.IsTrue(JsonNode.DeepEquals(envelope["data"]!["dispatch"], handler.Data));
    }

    [TestMethod]
    [DataRow(true)]
    [DataRow(false)]
    public async Task PublicationExceptionsCannotAcknowledgeTheCommandAsync(bool timeout)
    {
        RecordingHandler handler = new() { Error = timeout ? new TaskCanceledException() : new HttpRequestException() };
        await using ScaffoldServerFactory factory = new("Production", this.Settings("Preprocessor"));
        await using WebApplicationFactory<Program> host = WithSidecar(factory, handler);
        using HttpClient client = host.CreateClient();

        Assert.AreEqual("RETRY", await DeliverAsync(client, this.Event(true)));
        Assert.AreEqual(1, handler.Calls);
    }

    [TestMethod]
    public async Task DispatcherAcceptsThePublishersComponentAndNeverRepublishesAsync()
    {
        RecordingHandler handler = new();
        await using ScaffoldServerFactory factory = new("Production", this.Settings("Dispatcher"));
        await using WebApplicationFactory<Program> host = WithSidecar(factory, handler);
        using HttpClient client = host.CreateClient();
        JsonObject envelope = this.Event(false);

        Assert.AreEqual("SUCCESS", await DeliverAsync(client, envelope));
        envelope["pubsubname"] = "intelliman-dispatcher-test-bus";
        Assert.AreEqual("RETRY", await DeliverAsync(client, envelope));
        Assert.AreEqual(0, handler.Calls);
    }

    [TestMethod]
    [DataRow("Preprocessor", "intelliman-preprocessor-test", "intelliman-preprocessor-test-bus")]
    [DataRow("Preprocessor", "intelliman-probe-test", "intelliman-preprocessor-test-bus")]
    [DataRow("Preprocessor", "intelliman-preprocessor-test", "intelliman-probe-test-bus")]
    [DataRow("Dispatcher", "intelliman-probe-test", "intelliman-probe-test-bus")]
    [DataRow("Dispatcher", "intelliman-probe-test", "intelliman-preprocessor-test-bus")]
    public async Task OnlyTheExpectedUpstreamPairMaySupplyEachStageAsync(string role, string source, string component)
    {
        RecordingHandler handler = new();
        await using ScaffoldServerFactory factory = new("Production", this.Settings(role));
        await using WebApplicationFactory<Program> host = WithSidecar(factory, handler);
        using HttpClient client = host.CreateClient();
        JsonObject envelope = this.Event(role == "Preprocessor");
        envelope["source"] = source;
        envelope["pubsubname"] = component;

        Assert.AreEqual("RETRY", await DeliverAsync(client, envelope));
        Assert.AreEqual(0, handler.Calls);
    }

    [TestMethod]
    public async Task WrongEnvelopeOrPayloadCannotTriggerPublicationAsync()
    {
        RecordingHandler handler = new();
        await using ScaffoldServerFactory factory = new("Production", this.Settings("Preprocessor"));
        await using WebApplicationFactory<Program> host = WithSidecar(factory, handler);
        using HttpClient client = host.CreateClient();

        foreach (string key in new[] { "topic", "pubsubname", "data", "id", "source", "type", "specversion" })
        {
            JsonObject invalid = this.Event(true);
            invalid.Remove(key);
            Assert.AreEqual("RETRY", await DeliverAsync(client, invalid), key);
        }

        JsonObject differentRun = this.Event(true);
        differentRun["data"]!["dispatch"]!["jobId"] = Guid.NewGuid();
        Assert.AreEqual("RETRY", await DeliverAsync(client, differentRun));
        JsonObject altered = this.Event(true);
        altered["data"]!["dispatch"]!["destinations"]![0]!["destinationId"] = "other";
        Assert.AreEqual("RETRY", await DeliverAsync(client, altered));
        Assert.AreEqual(0, handler.Calls);
    }

    private static WebApplicationFactory<Program> WithSidecar(ScaffoldServerFactory factory, RecordingHandler handler, string ip = "127.0.0.1")
        => factory.WithWebHostBuilder(builder => builder.ConfigureServices(services =>
        {
            services.AddSingleton<IStartupFilter>(new PeerAddress(IPAddress.Parse(ip)));
            services.AddKeyedSingleton("poc-dapr", (_, _) => new HttpClient(handler));
        }));

    private static async Task<string?> DeliverAsync(HttpClient client, JsonObject envelope)
    {
        using HttpResponseMessage result = await client.PostAsJsonAsync(Callback, envelope);
        result.EnsureSuccessStatusCode();
        return (await result.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("status").GetString();
    }

    private Dictionary<string, string?> Settings(string role) => new()
    {
        ["Intelliman:Role"] = role,
        ["Intelliman:Environment"] = "TEST",
        ["Intelliman:TransportProbeRunId"] = this.run.ToString("D"),
        ["DAPR_HTTP_PORT"] = "3501",
        ["Logging:LogLevel:Default"] = "Warning"
    };

    private JsonObject Event(bool preprocess)
    {
        var fixture = TransportFixtureFactory.Create(this.run);
        string publisher = preprocess ? "intelliman-probe-test" : "intelliman-preprocessor-test";
        return new JsonObject
        {
            ["id"] = Guid.NewGuid(),
            ["specversion"] = "1.0",
            ["source"] = publisher,
            ["type"] = "com.dapr.event.sent",
            ["pubsubname"] = publisher + "-bus",
            ["topic"] = preprocess ? "preprocesspostcommand" : "dispatchpostcommand",
            ["data"] = preprocess ? JsonSerializer.SerializeToNode(fixture, JsonSerializerOptions.Web)
                : JsonSerializer.SerializeToNode(fixture.Dispatch, JsonSerializerOptions.Web)
        };
    }

    private sealed class PeerAddress(IPAddress peer) : IStartupFilter
    {
        public Action<IApplicationBuilder> Configure(Action<IApplicationBuilder> next) => app =>
        {
            app.Use((context, continuation) =>
            {
                context.Connection.RemoteIpAddress = peer;
                return continuation(context);
            });
            next(app);
        };
    }

    private sealed class RecordingHandler(HttpStatusCode status = HttpStatusCode.NoContent) : HttpMessageHandler
    {
        public Exception? Error { get; init; }

        public int Calls { get; private set; }

        public string? Address { get; private set; }

        public JsonNode? Data { get; private set; }

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            this.Calls++;
            if (this.Error is not null)
            {
                throw this.Error;
            }

            Assert.AreEqual(HttpMethod.Post, request.Method);
            this.Address = request.RequestUri!.AbsoluteUri;
            this.Data = await request.Content!.ReadFromJsonAsync<JsonNode>(cancellationToken);
            return new HttpResponseMessage(status);
        }
    }
}