using System.Collections.Concurrent;
using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Niobium.File;
using Niobium.Messaging;
using Niobium.Messaging.Dapr;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed partial class DirectDispatchTests
{
    private static readonly string Key = new('a', 64);
    private static readonly string Operator = new('b', 64);
    private const string Url = "/operator/whatsapp/sender/";
    private const string Text = "Original 🌿\nsecond line";

    private static Dictionary<string, string?> Settings(bool worker = true) => new()
    {
        ["Intelliman:Role"] = "Dispatcher",
        ["Intelliman:Environment"] = "TEST",
        ["Intelliman:Direct:Enabled"] = "true",
        ["Intelliman:ConfigurationVersion"] = "synthetic",
        ["Intelliman:WhatsApp:Runtime:Enabled"] = "true",
        ["Intelliman:WhatsApp:AccountAlias"] = "sender",
        ["Intelliman:Destinations:north:GroupId"] = "111@g.us",
        ["Intelliman:Destinations:south:GroupId"] = "222@g.us",
        ["Intelliman:Storage:Media"] = "https://exampletest.blob.core.windows.net",
        ["Intelliman:Dispatch:Enabled"] = worker.ToString(),
        ["Intelliman:Dapr:PubSubName"] = "receiver",
        ["Intelliman:Dapr:PublisherAppId"] = "edge",
        ["Intelliman:Dapr:PublisherComponent"] = "publisher",
        ["WHATSAPP_SENDER_GUARD_KEY"] = Key,
        ["WHATSAPP_SENDER_OPERATOR_KEY"] = Operator
    };

    private sealed class Supervisor : DelegatingHandler
    {
        // Local Dapr can deliver several jobs concurrently. Snapshot the simulated receipts.
        private readonly Lock gate = new();
        private readonly List<JsonElement> sends = [];
        private int requests;
        private int reads;
        public IReadOnlyList<JsonElement> Sends
        {
            get
            {
                lock (gate)
                {
                    return sends.ToArray();
                }
            }
        }

        public ConcurrentQueue<string> States { get; } = new();
        public int Requests => Volatile.Read(ref requests);
        public int Reads => Volatile.Read(ref reads);
        public bool Owned { get; init; } = true;
        public int FailAt { get; init; }

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Interlocked.Increment(ref requests);
            Assert.AreEqual(Key, request.Headers.GetValues("X-Api-Key").Single());
            Assert.AreEqual("http://127.0.0.1:3000", request.RequestUri!.GetLeftPart(UriPartial.Authority));
            string path = request.RequestUri.AbsolutePath;
            HttpResponseMessage result = new(HttpStatusCode.OK);
            if (Owned)
            {
                result.Headers.Add("X-Intelliman-Guard", "owned-v1");
            }

            if (request.Method == HttpMethod.Post)
            {
                Assert.IsTrue(path is "/api/sendText" or "/api/sendImage");
                var body = await request.Content!.ReadFromJsonAsync<JsonElement>(token);
                Assert.AreEqual(path == "/api/sendImage", body.TryGetProperty("file", out _));
                lock (gate)
                {
                    sends.Add(body);
                    if (sends.Count == FailAt)
                    {
                        throw new HttpRequestException("Synthetic lost reply.");
                    }
                }

                result.Content = JsonContent.Create(new
                {
                    key = new { id = "synthetic", fromMe = true, remoteJid = body.GetProperty("chatId").GetString() }
                });
            }
            else if (path == "/api/sessions/default")
            {
                Interlocked.Increment(ref reads);
                string state = States.TryDequeue(out var next) ? next : "WORKING";
                if (state == "offline")
                {
                    throw new HttpRequestException(HttpRequestError.ConnectionError);
                }

                result.Content = JsonContent.Create(new { name = "default", status = state });
            }
            else if (path == "/api/server/version")
            {
                result.Content = JsonContent.Create(new { version = "2026.11.1", engine = "NOWEB" });
            }
            else
            {
                Assert.AreEqual("/api/default/auth/qr", path);
                result.Content = new ByteArrayContent([137, 80, 78, 71, 13, 10, 26, 10, 1]);
                result.Content.Headers.ContentType = new("image/png");
            }

            return result;
        }
    }

    private sealed class LateClock : TimeProvider
    {
        private long stamp;
        public override long GetTimestamp() => Interlocked.Add(ref stamp, 31 * TimestampFrequency);
    }

    private static WebApplicationFactory<Program> Start(ScaffoldServerFactory factory, Supervisor guard,
        IFileService? files = null, TimeProvider? clock = null)
        => factory.WithWebHostBuilder(builder => builder.ConfigureServices(services =>
        {
            services.AddSingleton<IStartupFilter>(new PeerAddress(IPAddress.Loopback));
            services.AddHttpClient(typeof(IWahaSender).FullName!)
                .AddHttpMessageHandler(() => guard)
                .ConfigurePrimaryHttpMessageHandler((transport, _) =>
                {
                    // A broken mock must fail before making a real loopback connection.
                    var sockets = (SocketsHttpHandler)transport;
                    sockets.ConnectCallback = (_, _) => throw new AssertFailedException("Unexpected sender connection.");
                });
            services.AddSingleton<IFileService>(files ?? new MemoryFiles());
            services.AddSingleton(clock ?? TimeProvider.System);
        }));

    private static DispatchPostCommand Command(IReadOnlyList<MediaReference>? media = null,
        string destination = "south", string version = "synthetic")
    {
        RelayPost post = new(new SourceIdentity(media == null ? SourceKind.WhatsApp : SourceKind.FacebookPage, "source"),
            "opaque", DateTimeOffset.UnixEpoch, DateTimeOffset.UnixEpoch, Text, media ?? []);
        return DispatchPostCommand.Create("route", version, post, [new("north"), new(destination)]);
    }

    private static Task<string?> Deliver(HttpClient client, DispatchPostCommand command, string producer = "edge")
        => DeliverEnvelope(client, producer, command.JobId, "publisher", "dispatchpostcommand", command);

    private static async Task<string?> DeliverEnvelope(HttpClient client, string producer, string id,
        string pubsubname, string topic, object data)
    {
        using HttpResponseMessage reply = await client.PostAsJsonAsync("/dapr/receive", new
        {
            specversion = "1.0", type = "com.dapr.event.sent", id, source = producer,
            pubsubname, topic, datacontenttype = "application/json", data
        });
        Assert.AreEqual(HttpStatusCode.OK, reply.StatusCode);
        return (await reply.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("status").GetString();
    }

    private static Dictionary<string, string?> PageSettings()
    {
        var settings = Settings();
        settings["Intelliman:Dapr:PublisherComponent"] = "local-only";
        settings.Remove("Intelliman:Destinations:north:GroupId");
        settings.Remove("Intelliman:Destinations:south:GroupId");
        settings["Intelliman:Destinations:no-send:GroupId"] = "222@g.us";
        settings["Intelliman:ConfigurationVersion"] = "v1";
        return settings;
    }

    [TestMethod]
    [DataRow("other", "dispatchpostcommand")]
    [DataRow("local-only", "other")]
    public async Task PageEnvelopeRejectsAnUnexpectedPublisherOrTopic(string component, string topic)
    {
        using Supervisor guard = new();
        await using ScaffoldServerFactory factory = new("Staging", PageSettings());
        await using var app = Start(factory, guard);
        using var client = app.CreateClient();
        var post = new RelayPost(new(SourceKind.FacebookPage, "page"), "test", DateTimeOffset.UnixEpoch,
            DateTimeOffset.UnixEpoch, Text, []);
        var command = DispatchPostCommand.Create("pages", "v1", post, [new("no-send")]);
        Assert.AreEqual("RETRY", await DeliverEnvelope(client, "edge", command.JobId, component, topic, command));
        Assert.AreEqual(0, guard.Requests);
        Assert.IsEmpty(guard.Sends);
    }

    // IM-109, IM-110. TestServer handles the callback. The sender transport ends at Supervisor.
    internal static async Task<int> CheckPageRequestsAsync(
        IEnumerable<PagePollingTests.Publication> messages, IFileService files)
    {
        using Supervisor guard = new();
        await using ScaffoldServerFactory factory = new("Staging", PageSettings());
        await using var app = Start(factory, guard, files);
        using HttpClient client = app.CreateClient();
        Assert.IsNull(app.Services.GetService<IWahaReader>());

        int total = 0;
        foreach (var publication in messages)
        {
            var command = publication.Command;
            Assert.AreEqual("no-send", command.Destinations.Single().DestinationId);
            Assert.AreEqual("SUCCESS", await DeliverEnvelope(client, "edge", command.JobId,
                publication.Component, publication.Topic, publication.Data));
            RelayPost post = command.Post;
            var sends = guard.Sends.Skip(total).ToArray();
            Assert.HasCount(Math.Max(1, post.Media.Count), sends);
            Assert.IsTrue(sends.All(body => body.GetProperty("chatId").GetString() == "222@g.us"));
            if (post.Media.Count == 0)
            {
                Assert.IsFalse(sends[0].TryGetProperty("file", out _));
                Assert.AreEqual(post.Text, sends[0].GetProperty("text").GetString());
                Assert.IsFalse(sends[0].GetProperty("linkPreview").GetBoolean());
            }

            for (int i = 0; i < post.Media.Count; i++)
            {
                Assert.AreEqual(i == 0 ? post.Text : "", sends[i].GetProperty("caption").GetString());
                var image = sends[i].GetProperty("file");
                Assert.AreEqual(post.Media[i].ContentType, image.GetProperty("mimetype").GetString());
                post.Media[i].Verify(image.GetProperty("data").GetBytesFromBase64());
            }
            total += sends.Length;
        }

        return total;
    }

    [TestMethod]
    public async Task ConcurrentSimulatedReceiptsRetainEveryPost()
    {
        using Supervisor guard = new();
        using HttpClient client = new(guard) { BaseAddress = new Uri("http://127.0.0.1:3000") };
        client.DefaultRequestHeaders.Add("X-Api-Key", Key);
        await Task.WhenAll(Enumerable.Range(0, 32).Select(async i =>
        {
            await Task.Yield();
            using var response = await client.PostAsJsonAsync("/api/sendText", new { chatId = "222@g.us", text = i.ToString() });
            response.EnsureSuccessStatusCode();
        }));
        Assert.AreEqual(32, guard.Requests);
        Assert.HasCount(32, guard.Sends);
        Assert.AreEqual(32, guard.Sends.Select(s => s.GetProperty("text").GetString()).Distinct().Count());
    }

    [TestMethod]
    [DataRow(false, false)]
    [DataRow(true, false)]
    [DataRow(true, true)]
    public async Task PublishedEdgePayloadReachesASeparateColdDispatcher(bool pages, bool staleConfiguration)
    {
        // IM-112 (#18). Only the queue and external service boundaries are simulated.
        MemoryFiles files = new();
        var published = new System.Collections.Concurrent.ConcurrentQueue<JsonElement>();
        WebApplicationBuilder builder = WebApplication.CreateSlimBuilder();
        builder.WebHost.UseUrls("http://127.0.0.1:0");
        builder.Logging.ClearProviders();
        await using (WebApplication sidecar = builder.Build())
        {
            sidecar.MapPost("/v1.0/publish/intelliman-edge-queues/dispatchpostcommand", (JsonElement body) =>
            {
                published.Enqueue(body.Clone());
                return Results.NoContent();
            });
            await sidecar.StartAsync();
            string port = new Uri(sidecar.Urls.Single()).Port.ToString(System.Globalization.CultureInfo.InvariantCulture);
            if (pages)
            {
                await PagePollingTests.PublishForRelayAsync(files, port);
            }
            else
            {
                await ReaderCaptureTests.PublishForRelayAsync(files, port);
            }
        }

        // No Edge host survives the handoff. Keep only the captured wire payloads and simulated Blob storage.
        Assert.AreEqual(pages ? 1 : 2, published.Count);
        Assert.AreEqual(pages ? 2 : 1, files.Count);
        var settings = Settings();
        settings.Remove("Intelliman:Destinations:north:GroupId");
        settings.Remove("Intelliman:Destinations:south:GroupId");
        settings["Intelliman:Destinations:no-send:GroupId"] = "222@g.us";
        settings["Intelliman:ConfigurationVersion"] = staleConfiguration ? "v2" : "v1";
        settings["Intelliman:Dapr:PubSubName"] = "intelliman-sender-test-bus";
        settings["Intelliman:Dapr:PublisherAppId"] = "intelliman-edge-test";
        settings["Intelliman:Dapr:PublisherComponent"] = "intelliman-edge-queues";
        using Supervisor guard = new();
        guard.States.Enqueue("offline");
        await using ScaffoldServerFactory factory = new("Staging", settings);
        await using var app = Start(factory, guard, files);
        using HttpClient client = app.CreateClient();
        Assert.IsNull(app.Services.GetService<IWahaReader>());
        var subscriptions = await client.GetFromJsonAsync<JsonElement>("/dapr/subscribe");
        Assert.AreEqual(1, subscriptions.GetArrayLength());
        var subscription = subscriptions[0];
        Assert.AreEqual("intelliman-sender-test-bus", subscription.GetProperty("pubsubname").GetString());
        Assert.AreEqual("dispatchpostcommand", subscription.GetProperty("topic").GetString());
        foreach (JsonElement data in published)
        {
            Assert.DoesNotContain("@g.us", data.GetRawText());
            using var result = await client.PostAsJsonAsync(subscription.GetProperty("route").GetString(), new
            {
                specversion = "1.0", type = "com.dapr.event.sent", id = Guid.NewGuid().ToString("D"),
                source = "intelliman-edge-test", pubsubname = "intelliman-edge-queues",
                topic = "dispatchpostcommand", datacontenttype = "application/json", data
            });
            Assert.AreEqual(HttpStatusCode.OK, result.StatusCode);
            string? status = (await result.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("status").GetString();
            Assert.AreEqual(staleConfiguration ? "RETRY" : "SUCCESS", status);
        }

        if (staleConfiguration)
        {
            Assert.AreEqual(0, guard.Requests);
            Assert.HasCount(0, guard.Sends);
            return;
        }

        Assert.HasCount(2, guard.Sends);
        Assert.IsTrue(guard.Sends.All(s => s.GetProperty("chatId").GetString() == "222@g.us"));
        if (!pages)
        {
            Assert.AreEqual("text 🌿", guard.Sends[0].GetProperty("text").GetString());
        }

        byte[] suffixes = pages ? [1, 2] : [10];
        for (int i = 0; i < suffixes.Length; i++)
        {
            var image = guard.Sends[pages ? i : 1];
            Assert.AreEqual(i == 0 ? "caption 🌿" : "", image.GetProperty("caption").GetString());
            CollectionAssert.AreEqual(new byte[] { 255, 216, 255, suffixes[i] },
                image.GetProperty("file").GetProperty("data").GetBytesFromBase64());
        }
    }

    [TestMethod]
    [DataRow("Forwarded", "for=192.0.2.20")]
    [DataRow("X-Forwarded-For", "192.0.2.20")]
    public async Task LoopbackProxyCannotDiscoverOrInvokeThePrivateWorker(string header, string value)
    {
        using Supervisor guard = new();
        await using ScaffoldServerFactory factory = new("Staging", Settings());
        await using var app = Start(factory, guard);
        using HttpClient client = app.CreateClient();
        client.DefaultRequestHeaders.Add(header, value);
        using HttpResponseMessage result = await client.PostAsJsonAsync("/dapr/receive", new
        {
            specversion = "1.0", type = "com.dapr.event.sent", id = "synthetic", source = "edge",
            pubsubname = "publisher", topic = "dispatchpostcommand", data = Command()
        });
        Assert.HasCount(0, guard.Sends);
        Assert.AreEqual(0, guard.Reads);
        Assert.AreEqual(HttpStatusCode.Forbidden, result.StatusCode);
        Assert.AreEqual(HttpStatusCode.Forbidden, (await client.GetAsync("/dapr/subscribe")).StatusCode);
    }

    [TestMethod]
    public async Task ColdWorkerSendsExactTextToEachConfiguredGroupWithoutAReader()
    {
        using Supervisor guard = new();
        guard.States.Enqueue("offline");
        guard.States.Enqueue("STARTING");
        await using ScaffoldServerFactory factory = new("Staging", Settings());
        await using var app = Start(factory, guard);
        using HttpClient client = app.CreateClient();
        Assert.IsNull(app.Services.GetService<IWahaReader>());
        Assert.AreEqual(HttpStatusCode.OK, (await client.GetAsync("/health")).StatusCode);
        Assert.AreEqual(0, guard.Reads);
        var subs = await client.GetFromJsonAsync<JsonElement>("/dapr/subscribe");
        Assert.AreEqual("dispatchpostcommand", subs[0].GetProperty("topic").GetString());
        Assert.AreEqual("SUCCESS", await Deliver(client, Command()));
        Assert.AreEqual(5, guard.Reads);
        CollectionAssert.AreEqual(new[] { "111@g.us", "222@g.us" },
            guard.Sends.Select(s => s.GetProperty("chatId").GetString()).ToArray());
        Assert.IsTrue(guard.Sends.All(s => s.GetProperty("text").GetString() == Text));
    }

    [TestMethod]
    [DataRow(true)]
    [DataRow(false)]
    public async Task ColdSenderRoutesMixedNeutralBacklogWithoutEitherMonitor(bool includePageRoute)
    {
        MemoryFiles files = new();
        var queued = new ConcurrentQueue<JsonElement>();
        WebApplicationBuilder builder = WebApplication.CreateSlimBuilder();
        builder.WebHost.UseUrls("http://127.0.0.1:0");
        builder.Logging.ClearProviders();
        await using (WebApplication sidecar = builder.Build())
        {
            sidecar.MapPost("/v1.0/publish/intelliman-edge-queues/dispatchpostcommand", (JsonElement body) =>
            {
                queued.Enqueue(body.Clone());
                return Results.NoContent();
            });
            await sidecar.StartAsync();
            string port = new Uri(sidecar.Urls.Single()).Port.ToString(System.Globalization.CultureInfo.InvariantCulture);
            await PagePollingTests.PublishForRelayAsync(files, port, independent: true);
            await ReaderCaptureTests.PublishForRelayAsync(files, port, independent: true);
        }
        // Both monitor hosts and their configurations are now gone. The simulated broker
        // retains only publications and the separate media store retains media.
        Assert.AreEqual(3, queued.Count);
        Assert.AreEqual(3, files.Count);
        var settings = Settings();
        settings.Remove("Intelliman:ConfigurationVersion");
        settings["Intelliman:Relay:QueueContract"] = "SourcePublicationV3";
        settings["Intelliman:SenderRoutingRevision"] = "selected-by-sender";
        settings["Intelliman:SenderRoutes:WhatsApp:group:Destinations:0"] = "south";
        if (includePageRoute)
            settings["Intelliman:SenderRoutes:FacebookPage:page:Destinations:0"] = "north";
        settings["Intelliman:Dapr:PublisherComponent"] = "intelliman-edge-queues";
        settings["Intelliman:Dapr:PublisherAppId"] = "intelliman-edge-test";
        using Supervisor guard = new();
        await using ScaffoldServerFactory factory = new("Staging", settings);
        await using var app = Start(factory, guard, files);
        using HttpClient client = app.CreateClient();
        Assert.IsNull(app.Services.GetService<SourceTracking>());
        Assert.IsNull(app.Services.GetService<PublicationOutbox>());
        // Deliver in a different order from capture. The MVP promises no ordering across posts.
        foreach (JsonElement body in queued.Reverse())
        {
            CollectionAssert.AreEquivalent(new[] { "schemaVersion", "publicationId", "post" },
                body.EnumerateObject().Select(field => field.Name).ToArray());
            Assert.AreEqual(3, body.GetProperty("schemaVersion").GetInt32());
            Assert.DoesNotContain("@g.us", body.GetRawText());
            bool page = body.GetProperty("post").GetProperty("source").GetProperty("provider").GetString() == "FacebookPage";
            string expected = page && !includePageRoute ? "RETRY" : "SUCCESS";
            Assert.AreEqual(expected, await DeliverEnvelope(client, "intelliman-edge-test",
                body.GetProperty("publicationId").GetString()!, "intelliman-edge-queues", "dispatchpostcommand", body));
        }

        // Assert the complete recipient/content result, not just a callback success or send count.
        var sends = guard.Sends;
        Assert.HasCount(includePageRoute ? 4 : 2, sends);
        var reader = sends.Where(send => send.GetProperty("chatId").GetString() == "222@g.us").ToArray();
        Assert.HasCount(2, reader);
        Assert.AreEqual("text 🌿", reader.Single(send => send.TryGetProperty("text", out _)).GetProperty("text").GetString());
        AssertPhoto(reader.Single(send => send.TryGetProperty("file", out _)), "caption 🌿", 10);
        var album = sends.Where(send => send.GetProperty("chatId").GetString() == "111@g.us").ToArray();
        Assert.HasCount(includePageRoute ? 2 : 0, album);
        if (includePageRoute)
        {
            AssertPhoto(album[0], "caption 🌿", 1);
            AssertPhoto(album[1], "", 2);
        }

        static void AssertPhoto(JsonElement send, string caption, byte suffix)
        {
            Assert.AreEqual(caption, send.GetProperty("caption").GetString());
            CollectionAssert.AreEqual(new byte[] { 255, 216, 255, suffix },
                send.GetProperty("file").GetProperty("data").GetBytesFromBase64());
        }
    }

    [TestMethod]
    public async Task IndependentReceiverUsesExistingQueueAndPinnedLegacyGrammarWithoutMonitor()
    {
        var settings = Settings();
        settings.Remove("Intelliman:ConfigurationVersion");
        settings["Intelliman:Relay:QueueContract"] = "SourcePublicationV3";
        settings["Intelliman:SenderRoutingRevision"] = "own";
        settings["Intelliman:SenderRoutes:WhatsApp:source:Destinations:0"] = "south";
        settings["Intelliman:LegacyDispatch:RoutingRevision"] = "synthetic";
        settings["Intelliman:LegacyDispatch:AccountAlias"] = "sender";
        settings["Intelliman:LegacyDispatch:Destinations:north:GroupId"] = "333@g.us";
        settings["Intelliman:LegacyDispatch:Destinations:south:GroupId"] = "444@g.us";
        using Supervisor guard = new();
        await using ScaffoldServerFactory factory = new("Staging", settings);
        await using var app = Start(factory, guard);
        using var client = app.CreateClient();
        Assert.IsNull(app.Services.GetService<IWahaReader>());
        Assert.IsNull(app.Services.GetService<SourceTracking>());
        Assert.IsNull(app.Services.GetService<PublicationOutbox>());
        var subs = await client.GetFromJsonAsync<JsonElement>("/dapr/subscribe");
        Assert.AreEqual(1, subs.GetArrayLength());
        Assert.AreEqual("receiver", subs[0].GetProperty("pubsubname").GetString());
        Assert.AreEqual("dispatchpostcommand", subs[0].GetProperty("topic").GetString());
        var old = Command();
        var publication = SourcePostPublication.Create(old.Post);
        Assert.AreEqual("RETRY", await DeliverEnvelope(client, "foreign", publication.PublicationId,
            "publisher", "dispatchpostcommand", publication));
        Assert.AreEqual("RETRY", await DeliverEnvelope(client, "edge", publication.PublicationId,
            "foreign", "dispatchpostcommand", publication));
        Assert.AreEqual("RETRY", await DeliverEnvelope(client, "edge", publication.PublicationId,
            "publisher", "foreign", publication));
        Assert.AreEqual(0, guard.Requests);
        Assert.AreEqual("SUCCESS", await DeliverEnvelope(client, "edge", publication.PublicationId,
            "publisher", "dispatchpostcommand", publication));
        Assert.AreEqual("222@g.us", guard.Sends.Single().GetProperty("chatId").GetString());
        // Test the *actual pinned Dapr receiver* old decoder, not only Web BCL.
        // Extra legacy fields and its accepted string-number representation
        // must remain old input, not be interpreted as a neutral publication.
        Assert.AreEqual("SUCCESS", await Deliver(client, old));
        var scoped = DispatchPostCommand.Create(old.RouteId, old.ConfigurationVersion, old.Post,
            [new("north", "sender"), new("south", "sender")]);
        Assert.AreEqual("SUCCESS", await Deliver(client, scoped));
        using Supervisor historicalGuard = new();
        await using ScaffoldServerFactory historicalFactory = new("Staging", Settings());
        await using var historical = Start(historicalFactory, historicalGuard);
        using var historicalClient = historical.CreateClient();
        var legacy = System.Text.Json.Nodes.JsonNode.Parse(JsonSerializer.Serialize(old, new JsonSerializerOptions(JsonSerializerDefaults.Web)))!.AsObject();
        legacy["schemaVersion"] = "1";
        legacy["publicationId"] = "ignored-by-legacy";
        string? prior = await DeliverEnvelope(historicalClient, "edge", old.JobId, "publisher", "dispatchpostcommand", legacy);
        Assert.AreEqual(prior, await DeliverEnvelope(client, "edge", old.JobId, "publisher", "dispatchpostcommand", legacy));
        var expected = new List<string> { "222@g.us", "333@g.us", "444@g.us", "333@g.us", "444@g.us" };
        if (prior == "SUCCESS") expected.AddRange(["333@g.us", "444@g.us"]);
        CollectionAssert.AreEqual(expected.ToArray(), guard.Sends.Select(s => s.GetProperty("chatId").GetString()).ToArray());
        var wrong = Command(version: "unknown");
        Assert.AreEqual("RETRY", await Deliver(client, wrong));
        var mixed = System.Text.Json.Nodes.JsonNode.Parse(JsonSerializer.Serialize(publication, new JsonSerializerOptions(JsonSerializerDefaults.Web)))!.AsObject();
        mixed["destinations"] = new System.Text.Json.Nodes.JsonArray("north");
        Assert.AreEqual("RETRY", await DeliverEnvelope(client, "edge", publication.PublicationId, "publisher", "dispatchpostcommand", mixed));
        Assert.HasCount(expected.Count, guard.Sends);
    }

    [TestMethod]
    [DataRow(null)]
    [DataRow("modified")]
    [DataRow("missing")]
    [DataRow("oversized")]
    public async Task AlbumsVerifyBytesAndCaptionOnlyTheFirstPhotoPerGroup(string? fault)
    {
        using Supervisor guard = new();
        MemoryFiles files = new(fault, read: fault == "oversized"
            ? () => new MemoryStream(new byte[MediaReference.MaximumBytes + 1], writable: false) : null);
        ImageWriter writer = new(files);
        byte[][] data = [[255, 216, 255, 1], [255, 216, 255, 2]];
        List<MediaReference> media = [];
        foreach (var bytes in data)
        {
            media.Add(await writer.StoreAsync("image/jpeg", bytes, default));
        }

        await using ScaffoldServerFactory factory = new("Staging", Settings());
        await using var app = Start(factory, guard, files);
        using HttpClient client = app.CreateClient();
        Assert.AreEqual(fault == null ? "SUCCESS" : "RETRY", await Deliver(client, Command(media)));
        Assert.HasCount(fault == null ? 4 : 0, guard.Sends);
        for (int i = 0; i < guard.Sends.Count; i++)
        {
            JsonElement body = guard.Sends[i];
            Assert.AreEqual(i < 2 ? "111@g.us" : "222@g.us", body.GetProperty("chatId").GetString());
            Assert.AreEqual(i % 2 == 0 ? Text : "", body.GetProperty("caption").GetString());
            CollectionAssert.AreEqual(data[i % 2], body.GetProperty("file").GetProperty("data").GetBytesFromBase64());
        }
    }

    [TestMethod]
    [DataRow("SCAN_QR_CODE")]
    [DataRow("FAILED")]
    [DataRow("unguarded")]
    [DataRow("late")]
    [DataRow("unlinked")]
    public async Task UnavailableOrUnownedSessionCannotSend(string problem)
    {
        using Supervisor guard = new() { Owned = problem != "unguarded" };
        guard.States.Enqueue(problem is "SCAN_QR_CODE" or "FAILED" ? problem : "WORKING");
        if (problem == "unlinked")
        {
            guard.States.Enqueue("SCAN_QR_CODE");
        }

        await using ScaffoldServerFactory factory = new("Staging", Settings());
        await using var app = Start(factory, guard, clock: problem == "late" ? new LateClock() : null);
        using HttpClient client = app.CreateClient();
        Assert.AreEqual("RETRY", await Deliver(client, Command()));
        Assert.HasCount(0, guard.Sends);
        Assert.AreEqual(HttpStatusCode.OK, (await client.GetAsync("/health")).StatusCode);
    }

    [TestMethod]
    public async Task RejectsInvalidJobsAndDoesNotRetryAnUncertainSend()
    {
        using Supervisor guard = new() { FailAt = 2 };
        await using ScaffoldServerFactory factory = new("Staging", Settings());
        await using var app = Start(factory, guard);
        using HttpClient client = app.CreateClient();
        Assert.AreEqual("RETRY", await Deliver(client, Command(), "unknown"));
        Assert.AreEqual("RETRY", await Deliver(client, Command(destination: "unknown")));
        Assert.AreEqual("RETRY", await Deliver(client, Command(version: "old")));
        Assert.AreEqual(0, guard.Reads);
        Assert.AreEqual("RETRY", await Deliver(client, Command()));
        Assert.HasCount(2, guard.Sends);
        using var scope = app.Services.CreateScope();
        var handler = scope.ServiceProvider.GetRequiredService<IMessageHandler<DispatchPostCommand>>();
        await Assert.ThrowsAsync<OperationCanceledException>(() => handler.HandleAsync(Command(), new CancellationToken(true)));
        Assert.HasCount(2, guard.Sends);
    }

    [TestMethod]
    public async Task PrivateOperatorProfileExposesNoSubscription()
    {
        using Supervisor guard = new();
        guard.States.Enqueue("SCAN_QR_CODE");
        guard.States.Enqueue("SCAN_QR_CODE");
        await using ScaffoldServerFactory factory = new("Staging", Settings(false));
        await using var app = Start(factory, guard);
        using HttpClient client = app.CreateClient();
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.GetAsync("/dapr/subscribe")).StatusCode);
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.GetAsync(Url + "qr")).StatusCode);
        Assert.AreEqual(0, guard.Reads);
        client.DefaultRequestHeaders.Authorization = new("Bearer", Operator);
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.GetAsync("/operator/whatsapp/reader/status")).StatusCode);
        var status = await client.GetFromJsonAsync<JsonElement>(Url + "status");
        Assert.AreEqual("ScanQrCode", status.GetProperty("status").GetString());
        HttpResponseMessage qr = await client.GetAsync(Url + "qr");
        Assert.AreEqual("image/png", qr.Content.Headers.ContentType!.MediaType);
        Assert.IsTrue(qr.Headers.CacheControl!.NoStore);
        Assert.HasCount(0, guard.Sends);
    }

    [TestMethod]
    public async Task PrivateUnboundProductionPairingHasNoDestinationsOrConsumer()
    {
        var settings = Settings(false);
        settings["Intelliman:Environment"] = "PROD";
        settings.Remove("Intelliman:Destinations:north:GroupId");
        settings.Remove("Intelliman:Destinations:south:GroupId");
        using Supervisor guard = new();
        guard.States.Enqueue("SCAN_QR_CODE");
        guard.States.Enqueue("SCAN_QR_CODE"); // QR retrieval rechecks the provider state.
        await using ScaffoldServerFactory factory = new("Staging", settings);
        await using var app = Start(factory, guard);
        using HttpClient client = app.CreateClient();
        Assert.IsNull(app.Services.GetService<SenderDestinations>());
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.GetAsync("/dapr/subscribe")).StatusCode);
        Assert.AreEqual(0, guard.Requests);
        client.DefaultRequestHeaders.Authorization = new("Bearer", Operator);
        Assert.AreEqual("ScanQrCode", (await client.GetFromJsonAsync<JsonElement>(Url + "status"))
            .GetProperty("status").GetString());
        Assert.AreEqual(HttpStatusCode.OK, (await client.GetAsync(Url + "qr")).StatusCode);
        Assert.HasCount(0, guard.Sends);

        // Linking cannot silently turn this into a consumer without targets.
        settings["Intelliman:Dispatch:Enabled"] = "true";
        await using ScaffoldServerFactory worker = new("Staging", settings);
        Assert.Throws<InvalidOperationException>(() => worker.CreateClient());
    }

    [TestMethod]
    [DataRow("WHATSAPP_SENDER_GUARD_KEY", "weak")]
    [DataRow("WHATSAPP_SENDER_OPERATOR_KEY", "weak")]
    [DataRow("Intelliman:WhatsApp:Runtime:Enabled", "false")]
    [DataRow("Intelliman:WhatsApp:AccountAlias", "..")]
    public async Task InvalidSenderConfigurationFailsClosed(string option, string value)
    {
        var settings = Settings();
        settings[option] = value;
        await using ScaffoldServerFactory factory = new("Staging", settings);
        Assert.Throws<InvalidOperationException>(() => factory.CreateClient());
    }
}
