using System.Net;
using System.Net.Http.Json;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Niobium.SNS.Facebook;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Niobium.Database.StorageTable;
using Niobium.File;
using Niobium.Messaging;
using Niobium.Messaging.Dapr;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed partial class ReaderCaptureTests
{
    private const string Watch = "Intelliman:Watchers:WhatsApp:";
    private const string Events = "/events/whatsapp/reader";
    private const string Control = "/operator/whatsapp/reader/";
    private static readonly string Api = new('a', 40);
    private static readonly string Hook = new('h', 40);
    private static readonly string Operator = new('o', 40);
    private static readonly byte[] Image = [255, 216, 255, 10];

    private static Dictionary<string, string?> Settings() => new()
    {
        ["Intelliman:Role"] = "Edge",
        ["Intelliman:Environment"] = "TEST",
        ["Intelliman:Direct:Enabled"] = "true",
        ["Intelliman:Storage:Media"] = "https://exampletest.blob.core.windows.net",
        ["Intelliman:Storage:ApplicationState"] = "https://exampletest.table.core.windows.net",
        ["Intelliman:Dapr:PubSubName"] = "sample",
        ["Intelliman:ConfigurationVersion"] = "v1",
        ["Intelliman:Routes:WhatsApp:groups:SourceId"] = "group",
        ["Intelliman:Routes:WhatsApp:groups:Destinations:0"] = "no-send",
        [Watch + "Enabled"] = "true",
        [Watch + "AccountAlias"] = "reader",
        [Watch + "Capture:Enabled"] = "true",
        [Watch + "Sources:group:GroupId"] = "111@g.us",
        ["WHATSAPP_READER_WAHA_API_KEY"] = Api,
        ["WHATSAPP_READER_WEBHOOK_KEY"] = Hook,
        ["WHATSAPP_READER_OPERATOR_KEY"] = Operator
    };

    private sealed class Sink : IMessagePublisher<DispatchPostCommand>
    {
        public bool Uncertain { get; init; }
        public List<DispatchPostCommand> Messages { get; } = [];

        public Task PublishAsync(DispatchPostCommand message, CancellationToken cancellationToken)
        {
            Messages.Add(message);
            if (Uncertain)
            {
                throw new IOException("synthetic");
            }

            return Task.CompletedTask;
        }
    }

    private sealed class LocalReader : DelegatingHandler
    {
        public int Calls { get; private set; }
        public bool Linked { get; set; } = true;
        public string Version { get; set; } = "2026.11.1";

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Assert.AreEqual(HttpMethod.Get, request.Method);
            Assert.AreEqual(Api, request.Headers.GetValues("X-Api-Key").Single());
            Assert.AreEqual("http://127.0.0.1:3000", request.RequestUri!.GetLeftPart(UriPartial.Authority));
            Calls++;
            HttpContent data = request.RequestUri.AbsolutePath switch
            {
                "/api/server/version" => JsonContent.Create(new { version = Version, engine = "NOWEB" }),
                "/api/sessions/default" => JsonContent.Create(new { name = "default", status = Linked ? "WORKING" : "SCAN_QR_CODE" }),
                "/api/default/auth/qr" => Binary("image/png", [137, 80, 78, 71, 13, 10, 26, 10, 1]),
                "/api/files/default/synthetic.jpg" => Binary("image/jpeg", Image),
                _ => throw new AssertFailedException("Unexpected reader operation.")
            };
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK) { Content = data });
        }

        private static ByteArrayContent Binary(string type, byte[] data)
        {
            ByteArrayContent result = new(data);
            result.Headers.ContentType = new(type);
            return result;
        }
    }

    private static WebApplicationFactory<Program> Start(ScaffoldServerFactory factory, LocalReader reader,
        DirectHostTests.TableTransport table, MemoryFiles files, Sink? sink, bool local = true,
        Action<IServiceCollection>? configure = null)
        => factory.WithWebHostBuilder(builder => builder.ConfigureServices(services =>
        {
            services.AddHttpClient(typeof(IWahaReader).FullName!).AddHttpMessageHandler(() => reader);
            services.AddSingleton<IAzureTableClientFactory>(table);
            services.AddSingleton<IFileService>(files);
            if (sink is not null)
            {
                services.AddSingleton<IMessagePublisher<DispatchPostCommand>>(sink);
            }

            services.AddSingleton<IStartupFilter>(new PeerAddress(local ? IPAddress.Loopback : IPAddress.Parse("192.0.2.7")));
            configure?.Invoke(services);
        }));

    private static HttpRequestMessage Event(bool photo = false, string group = "111@g.us",
        string? signature = null, bool self = false, int timestamp = 1760000000)
    {
        byte[] bytes = JsonSerializer.SerializeToUtf8Bytes(new
        {
            @event = "message",
            session = "default",
            payload = new
            {
                id = photo ? "opaque-photo" : "opaque-text",
                from = group,
                fromMe = self,
                body = photo ? "caption 🌿" : "text 🌿",
                timestamp,
                hasMedia = photo,
                media = photo ? new { mimetype = "image/jpeg", url = "http://127.0.0.1:3000/api/files/default/synthetic.jpg" } : null,
                _data = photo ? new
                {
                    key = new { remoteJid = group, id = "synthetic", fromMe = false },
                    message = new { imageMessage = new { mimetype = "image/jpeg", caption = "caption 🌿" } }
                } : null
            }
        });
        HttpRequestMessage request = new(HttpMethod.Post, Events) { Content = new ByteArrayContent(bytes) };
        request.Content.Headers.ContentType = new("application/json");
        request.Headers.Add("X-Webhook-Hmac-Algorithm", "sha512");
        request.Headers.Add("X-Webhook-Hmac", signature ?? Convert.ToHexStringLower(
            HMACSHA512.HashData(Encoding.ASCII.GetBytes(Hook), bytes)));
        return request;
    }

    // Leave the real queue publisher installed. Only the test sidecar listens on this port.
    internal static async Task PublishForRelayAsync(MemoryFiles files, string port, bool independent = false)
    {
        var settings = Settings();
        if (independent)
        {
            settings.Remove("Intelliman:ConfigurationVersion");
            foreach (string key in settings.Keys.Where(key => key.StartsWith("Intelliman:Routes:", StringComparison.Ordinal)).ToArray())
                settings.Remove(key);
            settings["Intelliman:Relay:QueueContract"] = "SourcePublicationV3";
        }
        settings["DAPR_HTTP_PORT"] = port;
        settings["Intelliman:Dapr:PubSubName"] = "intelliman-edge-queues";
        using DirectHostTests.TableTransport tables = new();
        await using ScaffoldServerFactory factory = new("Staging", settings);
        using LocalReader reader = new();
        await using var app = Start(factory, reader, tables, files, sink: null);
        if (independent)
        {
            Assert.IsNull(app.Services.GetService<EdgeRoutes>());
            Assert.IsNull(app.Services.GetService<SenderDestinations>());
            Assert.IsNull(app.Services.GetService<PublicationOutbox>());
            Assert.IsNull(app.Services.GetService<IMessagePublisher<DispatchPostCommand>>());
            Assert.IsNotNull(app.Services.GetRequiredService<IMessagePublisher<RelayQueueEnvelope>>());
        }
        using HttpClient client = app.CreateClient();
        Assert.IsNull(app.Services.GetService<IWahaSender>());
        foreach (bool photo in new[] { false, true, true })
        {
            using var message = Event(photo);
            using var response = await client.SendAsync(message);
            Assert.AreEqual(HttpStatusCode.NoContent, response.StatusCode);
        }

        Assert.AreEqual(2, tables.Count);
    }

    [TestMethod]
    public async Task SignedEventsFromTheApprovedGroupUseTheLocalReaderOnly()
    {
        using LocalReader reader = new();
        using DirectHostTests.TableTransport table = new();
        MemoryFiles files = new();
        Sink sink = new();
        await using ScaffoldServerFactory factory = new("Staging", Settings());
        await using var app = Start(factory, reader, table, files, sink);
        using HttpClient client = app.CreateClient();
        Assert.IsNull(app.Services.GetService<IWahaSender>());
        Assert.AreEqual(HttpStatusCode.NoContent, (await client.SendAsync(Event(group: "222@g.us"))).StatusCode);
        Assert.AreEqual(HttpStatusCode.NoContent, (await client.SendAsync(Event(self: true))).StatusCode);
        Assert.HasCount(0, sink.Messages);
        Assert.AreEqual(HttpStatusCode.NoContent, (await client.SendAsync(Event())).StatusCode);
        Assert.AreEqual(HttpStatusCode.NoContent, (await client.SendAsync(Event(photo: true))).StatusCode);
        // A previously observed event must not download the photo or publish a second time.
        Assert.AreEqual(HttpStatusCode.NoContent, (await client.SendAsync(Event(photo: true))).StatusCode);
        Assert.HasCount(2, sink.Messages);
        Assert.AreEqual("text 🌿", sink.Messages[0].Post.Text);
        Assert.HasCount(0, sink.Messages[0].Post.Media);
        Assert.AreEqual("caption 🌿", sink.Messages[1].Post.Text);
        Assert.AreEqual("no-send", sink.Messages[1].Destinations.Single().DestinationId);
        Assert.AreEqual(new SourceIdentity(SourceKind.WhatsApp, "group"), sink.Messages[1].Post.Source);
        Assert.AreEqual(3, reader.Calls);
        Assert.AreEqual(2, table.Count);
        CollectionAssert.AreEqual(Image, await new ImageReader(files).ReadAsync(sink.Messages[1].Post.Media.Single(), default));
    }

    [TestMethod]
    [DataRow(true)]
    [DataRow(false)]
    public async Task SignedBodyAndSeparateOperatorCredentialAreLocalOnly(bool local)
    {
        using LocalReader reader = new();
        using DirectHostTests.TableTransport table = new();
        Sink sink = new();
        await using ScaffoldServerFactory factory = new("Staging", Settings());
        await using var app = Start(factory, reader, table, new MemoryFiles(), sink, local);
        using HttpClient client = app.CreateClient();
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.SendAsync(Event(true, signature: "invalid"))).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.SendAsync(Event(true, signature: new string('0', 128)))).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.GetAsync(Control + "status")).StatusCode);
        client.DefaultRequestHeaders.Authorization = new("Bearer", Hook);
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.GetAsync(Control + "qr")).StatusCode);
        client.DefaultRequestHeaders.Authorization = new("Bearer", Operator);
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.GetAsync(Control + "qr?extra=x")).StatusCode);
        Assert.AreEqual(0, reader.Calls);
        HttpResponseMessage status = await client.GetAsync(Control + "status");
        Assert.IsTrue(status.Headers.CacheControl!.NoStore);
        if (local)
        {
            Assert.AreEqual(HttpStatusCode.OK, status.StatusCode);
            Assert.AreEqual(HttpStatusCode.ServiceUnavailable, (await client.GetAsync(Control + "qr")).StatusCode);
            reader.Linked = false;
            HttpResponseMessage qr = await client.GetAsync(Control + "qr");
            Assert.AreEqual("image/png", qr.Content.Headers.ContentType!.MediaType);
            Assert.IsTrue(qr.Headers.CacheControl!.NoStore);
        }
        else
        {
            Assert.AreEqual(HttpStatusCode.NotFound, status.StatusCode);
            Assert.AreEqual(HttpStatusCode.NotFound, (await client.SendAsync(Event(true))).StatusCode);
            Assert.AreEqual(0, reader.Calls);
        }

        Assert.HasCount(0, sink.Messages);
    }

    [TestMethod]
    [DataRow("AccountAlias", "..")]
    [DataRow("Sources:group:GroupId", "111@c.us")]
    [DataRow("Sources:unknown:GroupId", "222@g.us")]
    public async Task ReaderRejectsMissingOrUnroutedSources(string key, string value)
    {
        var settings = Settings();
        settings[Watch + key] = value;
        await using ScaffoldServerFactory factory = new("Staging", settings);
        Assert.Throws<InvalidOperationException>(() => factory.CreateClient());
    }

    [TestMethod]
    [DataRow("WHATSAPP_READER_WAHA_API_KEY", "short")]
    [DataRow("WHATSAPP_READER_WEBHOOK_KEY", " ")]
    [DataRow("WHATSAPP_READER_OPERATOR_KEY", "")]
    public async Task EveryCredentialMustMeetTheReaderPolicy(string key, string value)
    {
        var settings = Settings();
        settings[key] = value;
        await using ScaffoldServerFactory factory = new("Staging", settings);
        Assert.Throws<InvalidOperationException>(() => factory.CreateClient());
    }

    [TestMethod]
    public async Task WebhookCannotReuseOperatorAuthority()
    {
        var settings = Settings();
        settings["WHATSAPP_READER_WEBHOOK_KEY"] = Operator;
        await using ScaffoldServerFactory factory = new("Staging", settings);
        Assert.Throws<InvalidOperationException>(() => factory.CreateClient());
    }

    [TestMethod]
    public async Task ReaderCanStayDisabledWithoutCredentialsOrHandlers()
    {
        var settings = Settings();
        settings[Watch + "Capture:Enabled"] = "false";
        settings.Remove("WHATSAPP_READER_OPERATOR_KEY");
        settings.Remove("WHATSAPP_READER_WEBHOOK_KEY");
        settings.Remove("WHATSAPP_READER_WAHA_API_KEY");
        await using ScaffoldServerFactory factory = new("Staging", settings);
        using HttpClient client = factory.CreateClient();
        Assert.IsNull(factory.Services.GetService<IWahaReader>());
        Assert.IsNull(factory.Services.GetService<IMessagePublisher<DispatchPostCommand>>());
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.GetAsync(Control + "status")).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.SendAsync(Event())).StatusCode);
    }

    [TestMethod]
    public async Task IndependentReaderDoesNotRecordAnUnconfirmedQueuePublication()
    {
        var settings = Settings();
        settings.Remove("Intelliman:ConfigurationVersion");
        foreach (string key in settings.Keys.Where(key => key.StartsWith("Intelliman:Routes:", StringComparison.Ordinal)).ToArray())
            settings.Remove(key);
        settings["Intelliman:Relay:QueueContract"] = "SourcePublicationV3";
        using LocalReader reader = new();
        using DirectHostTests.TableTransport tables = new();
        RefusingIndependentPublisher publisher = new();
        await using ScaffoldServerFactory factory = new("Staging", settings);
        await using var app = Start(factory, reader, tables, new MemoryFiles(), sink: null,
            configure: services => services.AddSingleton<IMessagePublisher<RelayQueueEnvelope>>(publisher));
        using var client = app.CreateClient();
        using var response = await client.SendAsync(Event());
        Assert.AreEqual(HttpStatusCode.ServiceUnavailable, response.StatusCode);
        Assert.HasCount(1, publisher.Observed);
        Assert.IsNotNull(publisher.Observed[0].Neutral);
        Assert.IsNull(publisher.Observed[0].Legacy);
        Assert.AreEqual(0, tables.Count);
    }

    [TestMethod]
    public async Task InvalidEventOrRuntimeCannotPublishAndUncertainHandoffIsNeverRetried()
    {
        using LocalReader reader = new();
        using DirectHostTests.TableTransport table = new();
        Sink sink = new() { Uncertain = true };
        await using ScaffoldServerFactory factory = new("Staging", Settings());
        await using var app = Start(factory, reader, table, new MemoryFiles(), sink);
        using HttpClient client = app.CreateClient();
        Assert.AreEqual(HttpStatusCode.UnprocessableEntity, (await client.SendAsync(Event(timestamp: 0))).StatusCode);
        Assert.AreEqual(0, reader.Calls);
        reader.Version = "unsupported";
        Assert.AreEqual(HttpStatusCode.ServiceUnavailable, (await client.SendAsync(Event())).StatusCode);
        Assert.HasCount(0, sink.Messages);
        reader.Version = "2026.11.1";
        HttpResponseMessage failed = await client.SendAsync(Event());
        Assert.AreEqual(HttpStatusCode.ServiceUnavailable, failed.StatusCode);
        Assert.AreEqual("", await failed.Content.ReadAsStringAsync());
        Assert.HasCount(1, sink.Messages);
        Assert.AreEqual(0, table.Count);
    }

    [TestMethod]
    public async Task ReaderReadinessNeedsAnExistingWorkingSessionWhileLivenessIsIndependent()
    {
        using LocalReader reader = new() { Linked = false };
        using DirectHostTests.TableTransport table = new();
        await using ScaffoldServerFactory factory = new("Staging", Settings());
        await using var app = Start(factory, reader, table, new MemoryFiles(), new Sink());
        using HttpClient client = app.CreateClient();
        Assert.AreEqual(HttpStatusCode.OK, (await client.GetAsync("/alive")).StatusCode);
        Assert.AreEqual(0, reader.Calls);
        Assert.AreEqual(HttpStatusCode.ServiceUnavailable, (await client.GetAsync("/health")).StatusCode);
        reader.Linked = true;
        Assert.AreEqual(HttpStatusCode.OK, (await client.GetAsync("/health")).StatusCode);
        reader.Version = "unsupported";
        Assert.AreEqual(HttpStatusCode.ServiceUnavailable, (await client.GetAsync("/health")).StatusCode);
        Assert.AreEqual(HttpStatusCode.OK, (await client.GetAsync("/alive")).StatusCode);
    }

    [TestMethod]
    public async Task BothWatchersShareOnePublisherAndExposeTheirOwnClients()
    {
        var settings = PagePollingTests.Settings();
        foreach (var entry in Settings())
        {
            settings[entry.Key] = entry.Value;
        }

        await using ScaffoldServerFactory factory = new("Development", settings);
        await using var app = factory.WithWebHostBuilder(builder => builder.ConfigureServices(services =>
        {
            services.Remove(services.Single(d => d.ServiceType == typeof(IHostedService)
                && d.ImplementationType?.Name == "PageWatcher"));
        }));
        using HttpClient client = app.CreateClient();
        using var scope = app.Services.CreateScope();
        var services = scope.ServiceProvider;
        Assert.HasCount(1, services.GetServices<IMessagePublisher<DispatchPostCommand>>().ToList());
        Assert.IsNotNull(services.GetRequiredService<IWahaReader>());
        Assert.IsNotNull(services.GetRequiredService<IFacebookPageReader>());
        Assert.IsNull(services.GetService<IWahaSender>());
        var profile = await client.GetFromJsonAsync<JsonElement>("/scaffold");
        CollectionAssert.AreEquivalent(new[] { "FacebookPage", "WhatsApp" },
            profile.GetProperty("activeIntegrations").EnumerateArray().Select(e => e.GetString()).ToArray());
    }
}
