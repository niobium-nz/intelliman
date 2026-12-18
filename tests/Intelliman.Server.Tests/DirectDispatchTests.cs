using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Niobium.File;
using Niobium.Messaging.Dapr;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class DirectDispatchTests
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
        public List<JsonElement> Sends { get; } = [];
        public Queue<string> States { get; } = new();
        public int Reads { get; private set; }
        public bool Owned { get; init; } = true;
        public int FailAt { get; init; }

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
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
                Sends.Add(body);
                if (Sends.Count == FailAt)
                {
                    throw new HttpRequestException("Synthetic lost reply.");
                }

                result.Content = JsonContent.Create(new
                {
                    key = new { id = "synthetic", fromMe = true, remoteJid = body.GetProperty("chatId").GetString() }
                });
            }
            else if (path == "/api/sessions/default")
            {
                Reads++;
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
        MemoryFiles? files = null, TimeProvider? clock = null)
        => factory.WithWebHostBuilder(builder => builder.ConfigureServices(services =>
        {
            services.AddSingleton<IStartupFilter>(new PeerAddress(IPAddress.Loopback));
            services.AddHttpClient(typeof(IWahaSender).FullName!).AddHttpMessageHandler(() => guard);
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

    private static async Task<string?> Deliver(HttpClient client, DispatchPostCommand command, string producer = "edge")
    {
        using HttpResponseMessage reply = await client.PostAsJsonAsync("/dapr/receive", new
        {
            specversion = "1.0", type = "com.dapr.event.sent", id = "synthetic", source = producer,
            pubsubname = "publisher", topic = "dispatchpostcommand", data = command
        });
        Assert.AreEqual(HttpStatusCode.OK, reply.StatusCode);
        return (await reply.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("status").GetString();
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
    [DataRow(null)]
    [DataRow("modified")]
    [DataRow("missing")]
    public async Task AlbumsVerifyBytesAndCaptionOnlyTheFirstPhotoPerGroup(string? fault)
    {
        using Supervisor guard = new();
        MemoryFiles files = new(fault);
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
        var handler = scope.ServiceProvider.GetRequiredService<IDaprQueueHandler<DispatchPostCommand>>();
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
