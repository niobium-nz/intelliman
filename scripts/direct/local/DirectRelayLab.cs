// IM-112 (#18). Opt-in synthetic processes under the isolated Mac runner only.
using System.Net;
using Azure.Data.Tables;
using Azure.Storage;
using Azure.Storage.Blobs;
using Azure.Storage.Sas;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Niobium;
using Niobium.Database.StorageTable;
using Niobium.Facebook;
using Niobium.Facebook.ScrapeCreators;
using Niobium.File.Blob;
using Niobium.Identity;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Tests;

internal static class RelayLab
{
    public static void RequireIsolation()
    {
        Assert.AreEqual("synthetic", Environment.GetEnvironmentVariable("DIRECT_ISOLATED"));
        Assert.IsTrue(OperatingSystem.IsLinux());
        Assert.IsTrue(File.Exists("/run/azurite-key"));
    }

    private const string Edge = "intelliman-edge-test";
    private const string Bus = "intelliman-edge-queues";
    private const string Receiver = "intelliman-sender-test-bus";
    private const string Account = "devstoreaccount1";
    private static string Value => File.ReadAllText("/run/azurite-key").Trim();
    private static TableServiceClient Tables => new(new Uri("https://devstoreaccount1.table.localhost:10445"),
        new TableSharedKeyCredential(Account, Value), new TableClientOptions { Retry = { MaxRetries = 0 } });
    private static BlobContainerClient Media => new BlobServiceClient(new Uri("https://devstoreaccount1.blob.localhost:10443"),
        new StorageSharedKeyCredential(Account, Value), new BlobClientOptions { Retry = { MaxRetries = 0 } }).GetBlobContainerClient(MediaReference.Container);

    public static async Task Initialize()
    {
        await Tables.CreateTableAsync(SourceObservation.Table);
        await Tables.CreateTableAsync(FacebookPollProgress.Table);
        await Media.CreateAsync();
    }

    public static void Configure(IServiceCollection services, bool consumer = false)
    {
        var permissions = consumer
            ? BlobContainerSasPermissions.Read
            : BlobContainerSasPermissions.Read | BlobContainerSasPermissions.Write;
        var sas = Media.GenerateSasUri(permissions, DateTimeOffset.UtcNow.AddMinutes(5));
        services.PostConfigure<StorageBlobOptions>(o =>
        {
            o.FullyQualifiedDomainName = null;
            o.MaxRetries = 0;
        });
        services.AddSingleton(new Lazy<IAuthenticator>(() => new AzuriteLab(sas.Query.TrimStart('?'))));
        if (!consumer)
        {
            services.AddSingleton<IAzureTableClientFactory>(new LocalTables(Tables));
        }
        services.AddLogging(c => c.ClearProviders());
    }

    private sealed class LocalTables(TableServiceClient client) : IAzureTableClientFactory
    {
        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions, string table, string? partition = null, CancellationToken cancellationToken = default)
            => Task.FromResult(client);
    }

    public static void Profile(Dictionary<string, string?> settings, string? route)
    {
        settings["Intelliman:ConfigurationVersion"] = "lab-v1";
        settings["DAPR_HTTP_PORT"] = "3570";
        settings["Intelliman:Dapr:PubSubName"] = route == null ? Receiver : Bus;
        if (route != null)
        {
            settings["Intelliman:Routes:" + route + ":Destinations:0"] = "north";
            settings["Intelliman:Routes:" + route + ":Destinations:1"] = "south";
        }
        else
        {
            settings["Intelliman:Dapr:PublisherAppId"] = Edge;
            settings["Intelliman:Dapr:PublisherComponent"] = Bus;
            settings["Intelliman:Destinations:north:GroupId"] = "333@g.us";
            settings["Intelliman:Destinations:south:GroupId"] = "444@g.us";
        }
    }

    public static async Task Count(int observations, int pages, int images)
    {
        async Task<int> Rows(string table)
        {
            int rows = 0;
            await foreach (var _ in Tables.GetTableClient(table).QueryAsync<TableEntity>())
            {
                rows++;
            }
            return rows;
        }
        int blobs = 0;
        await foreach (var _ in Media.GetBlobsAsync())
        {
            blobs++;
        }
        Assert.AreEqual(observations, await Rows(SourceObservation.Table));
        Assert.AreEqual(pages, await Rows(FacebookPollProgress.Table));
        Assert.AreEqual(images, blobs);
    }
}

public sealed partial class ReaderCaptureTests
{
    [TestMethod]
    public async Task IsolatedRelayReader()
    {
        RelayLab.RequireIsolation();
        await RelayLab.Initialize();
        var settings = Settings();
        RelayLab.Profile(settings, "WhatsApp:groups");
        using var reader = new LocalReader();
        await using var factory = new ScaffoldServerFactory("Production", settings);
        await using var app = factory.WithWebHostBuilder(b => b.ConfigureServices(s =>
        {
            RelayLab.Configure(s);
            s.AddHttpClient(typeof(IWahaReader).FullName!).AddHttpMessageHandler(() => reader);
        }));
        app.UseKestrel(o => o.Listen(IPAddress.Loopback, 5740));
        using var client = app.CreateClient();
        Assert.IsNull(app.Services.GetService<IWahaSender>());
        Assert.AreEqual(HttpStatusCode.NoContent, (await client.SendAsync(Event(group: "222@g.us"))).StatusCode);
        Assert.AreEqual(HttpStatusCode.NoContent, (await client.SendAsync(Event(self: true))).StatusCode);
        await RelayLab.Count(0, 0, 0);
        Assert.AreEqual(HttpStatusCode.NoContent, (await client.SendAsync(Event())).StatusCode);
        Assert.AreEqual(HttpStatusCode.NoContent, (await client.SendAsync(Event(photo: true))).StatusCode);
        Assert.AreEqual(HttpStatusCode.NoContent, (await client.SendAsync(Event(photo: true))).StatusCode);
        await RelayLab.Count(2, 0, 1);
        File.WriteAllText("/tmp/reader.done", "2");
    }
}

public sealed partial class PagePollingTests
{
    [TestMethod]
    public async Task IsolatedRelayPages()
    {
        RelayLab.RequireIsolation();
        var settings = Settings();
        RelayLab.Profile(settings, "FacebookPage:pages");
        using var provider = new Provider();
        await using var factory = new ScaffoldServerFactory("Production", settings);
        await using var app = factory.WithWebHostBuilder(b => b.ConfigureServices(s =>
        {
            RelayLab.Configure(s);
            s.AddHttpClient(typeof(IFacebookPageReader).FullName!).AddHttpMessageHandler(() => provider);
        }));
        app.UseKestrel(o => o.Listen(IPAddress.Loopback, 5740));
        using var client = app.CreateClient();
        Assert.IsNull(app.Services.GetService<IWahaReader>());
        Assert.IsNull(app.Services.GetService<IWahaSender>());
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(23));
        while (await app.Services.GetRequiredService<SourceTracking>().LastCompletedAsync(Selection.Source, deadline.Token) == null)
        {
            await Task.Delay(150, deadline.Token);
        }
        await RelayLab.Count(4, 1, 3);
        var replay = await app.Services.GetRequiredService<PagePoller>().PollAsync(Selection, 3, deadline.Token);
        Assert.AreEqual(0, replay.Published);
        Assert.AreEqual(2, provider.Photos);
        await RelayLab.Count(4, 1, 3);
        File.WriteAllText("/tmp/pages.done", "1");
    }
}

public sealed partial class DirectDispatchTests
{
    [TestMethod]
    public async Task IsolatedRelayDispatch()
    {
        RelayLab.RequireIsolation();
        var settings = Settings();
        RelayLab.Profile(settings, null);
        using var guard = new Supervisor();
        await using var factory = new ScaffoldServerFactory("Production", settings);
        await using var app = factory.WithWebHostBuilder(b => b.ConfigureServices(s =>
        {
            RelayLab.Configure(s, true);
            s.AddHttpClient(typeof(IWahaSender).FullName!).AddHttpMessageHandler(() => guard);
        }));
        app.UseKestrel(o => o.Listen(IPAddress.Loopback, 5740));
        using var client = app.CreateClient();
        Assert.IsNull(app.Services.GetService<IWahaReader>());
        Assert.IsNull(app.Services.GetService<IFacebookPageReader>());
        Assert.AreEqual(HttpStatusCode.OK, (await client.GetAsync("/dapr/subscribe")).StatusCode);
        File.WriteAllText("/tmp/dispatch.up", "1");
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(32));
        while (!File.Exists("/tmp/queue-drained"))
        {
            await Task.Delay(150, deadline.Token);
        }

        // The broker has acknowledged the three callbacks before the signal is written.
        var receipts = guard.Sends;
        Assert.HasCount(8, receipts);
        foreach (var group in new[] { "333@g.us", "444@g.us" })
        {
            var sends = receipts.Where(x => x.GetProperty("chatId").GetString() == group).ToList();
            Assert.HasCount(4, sends);
            Assert.AreEqual("text 🌿", sends.Single(x => x.TryGetProperty("text", out _)).GetProperty("text").GetString());
            var photos = sends.Where(x => x.TryGetProperty("file", out _)).ToList();
            Assert.HasCount(3, photos);
            var order = new List<byte>();
            foreach (var send in photos)
            {
                byte[] bytes = send.GetProperty("file").GetProperty("data").GetBytesFromBase64();
                Assert.HasCount(4, bytes);
                CollectionAssert.AreEqual(new byte[] { 255, 216, 255 }, bytes[..3]);
                Assert.AreEqual(bytes[3] == 2 ? "" : "caption 🌿", send.GetProperty("caption").GetString());
                order.Add(bytes[3]);
            }
            CollectionAssert.AreEquivalent(new byte[] { 1, 2, 10 }, order);
            Assert.IsTrue(order.IndexOf(1) < order.IndexOf(2));
        }
        await RelayLab.Count(4, 1, 3);
        File.WriteAllText("/tmp/dispatch.done", "8");
    }
}