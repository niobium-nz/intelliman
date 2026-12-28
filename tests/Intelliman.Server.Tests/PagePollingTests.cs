using System.Net;
using System.Net.Http.Json;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Threading.Channels;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Server.Direct;
using Intelliman.Server.Preprocessing;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Hosting;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Niobium.Database.StorageTable;
using Niobium.SNS;
using Niobium.SNS.Facebook;
using Niobium.File;
using Niobium.Messaging;
using Niobium.Messaging.Dapr;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed partial class PagePollingTests
{
    private const string Page = "https://www.facebook.com/Example/";
    private const string Watch = "Intelliman:Watchers:FacebookPage:";
    private static readonly PageSelection Selection = new("page", "125", Page, DateTimeOffset.Parse("2025-01-01T00:00:00Z"));

    internal static Dictionary<string, string?> Settings() => new()
    {
        ["Intelliman:Role"] = "Edge",
        ["Intelliman:Environment"] = "TEST",
        ["Intelliman:Direct:Enabled"] = "true",
        ["Intelliman:Storage:Media"] = "https://exampletest.blob.core.windows.net",
        ["Intelliman:Storage:ApplicationState"] = "https://exampletest.table.core.windows.net",
        ["Intelliman:Dapr:PubSubName"] = "local-only",
        ["Intelliman:ConfigurationVersion"] = "v1",
        ["Intelliman:Routes:FacebookPage:pages:SourceId"] = "page",
        ["Intelliman:Routes:FacebookPage:pages:Destinations:0"] = "no-send",
        [Watch + "Enabled"] = "true",
        [Watch + "Backend"] = "ScrapeCreatorsPublic",
        [Watch + "Polling:Enabled"] = "true",
        [Watch + "Polling:IntervalSeconds"] = "300",
        [Watch + "Polling:TimeoutSeconds"] = "15",
        [Watch + "Polling:BatchLimit"] = "3",
        [Watch + "Sources:page:PageId"] = "125",
        [Watch + "Sources:page:Url"] = Page,
        [Watch + "Sources:page:StartUtc"] = "2025-01-01T00:00:00Z",
        ["SCRAPECREATORS_API_KEY"] = "synthetic"
    };

    private sealed class Sink(bool fail = false) : IMessagePublisher<DispatchPostCommand>
    {
        public List<DispatchPostCommand> Messages { get; } = [];
        public TaskCompletionSource Submitted { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);

        public Task PublishAsync(DispatchPostCommand message, CancellationToken cancellationToken)
        {
            Messages.Add(message);
            Submitted.TrySetResult();
            return fail ? Task.FromException(new IOException("synthetic")) : Task.CompletedTask;
        }
    }

    private sealed class Provider(bool badPhoto = false, bool rolling = false, bool repeatBytes = false) : DelegatingHandler
    {
        private int reads;
        public int Photos { get; private set; }
        public int ProfileReads { get; private set; }
        public List<string> FeedQueries { get; } = [];

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Uri uri = request.RequestUri!;
            if (uri.Host == "photos.fbcdn.net")
            {
                Photos++;
                byte last = uri.AbsolutePath switch
                {
                    "/a" or "/same-as-a" => 1,
                    "/b" => 2,
                    "/c" => 3,
                    _ => throw new AssertFailedException("Unexpected photo request.")
                };
                ByteArrayContent image = new([255, 216, 255, last]);
                image.Headers.ContentType = new(badPhoto && last == 2 ? "text/html" : "image/jpeg");
                return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK) { Content = image });
            }

            Assert.AreEqual("api.scrapecreators.com", uri.Host);
            if (uri.AbsolutePath == "/v1/facebook/profile")
            {
                ProfileReads++;
            }
            else
            {
                Assert.AreEqual("/v1/facebook/profile/posts", uri.AbsolutePath);
                FeedQueries.Add(uri.Query);
            }
            var author = new { id = "125" };
            const string time = "2025-01-01T00:00:00Z";
            if (rolling && uri.AbsolutePath.EndsWith("/posts", StringComparison.Ordinal)
                && !uri.Query.Contains("cursor=", StringComparison.Ordinal))
            {
                var text = new { author, id = "text", parent_publication_time = time, url = Page, text = "One 🌿\nTwo" };
                object[] posts = reads++ == 0 ? [text] :
                [
                    new { author, id = "fresh", parent_publication_time = time, url = Page, image = "https://photos.fbcdn.net/c" },
                    text,
                    new { author, id = "album", parent_publication_time = time, url = Page, text = "caption 🌿",
                        images = new[] { "https://photos.fbcdn.net/a", "https://photos.fbcdn.net/b" } }
                ];
                return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK)
                {
                    Content = JsonContent.Create(new { success = true, cursor = "next", posts })
                });
            }

            object payload = uri.AbsolutePath.EndsWith("/profile", StringComparison.Ordinal)
                ? new { success = true, id = "125", isBusinessPageActive = true, url = Page }
                : uri.Query.Contains("cursor=", StringComparison.Ordinal)
                    ? new { success = true, posts = new object[] {
                        new { author, id = "before", parent_publication_time = "2024-12-31T23:59:59Z", url = Page, text = "before" },
                        new { author, id = "album", parent_publication_time = time, url = Page, text = "caption 🌿",
                            images = repeatBytes
                                ? new[] { "https://photos.fbcdn.net/a", "https://photos.fbcdn.net/same-as-a", "https://photos.fbcdn.net/b" }
                                : new[] { "https://photos.fbcdn.net/a", "https://photos.fbcdn.net/b" },
                            videoDetails = new { sdUrl = "excluded" } },
                        new { author, id = "unknown", url = Page, text = "unverified" },
                        new { author, id = "preview", parent_publication_time = time, url = Page, link_attachment = new { url = Page } }
                    } }
                    : new { success = true, cursor = "next", posts = new object[] { new { author = new { id = "other" } } } };
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK) { Content = JsonContent.Create(payload) });
        }
    }

    private static WebApplicationFactory<Program> Create(ScaffoldServerFactory factory, DelegatingHandler? provider,
        DirectHostTests.TableTransport tables, IFileService files, Sink? sink, bool background = false,
        Action<IServiceCollection>? configure = null)
        => factory.WithWebHostBuilder(builder => builder.ConfigureServices(services =>
        {
            if (provider != null)
            {
                services.AddHttpClient(typeof(IFacebookPageReader).FullName!).AddHttpMessageHandler(() => provider);
            }
            services.AddSingleton<IAzureTableClientFactory>(tables);
            services.AddSingleton<IFileService>(files);
            if (sink is not null)
            {
                services.AddSingleton<IMessagePublisher<DispatchPostCommand>>(sink);
            }

            if (!background)
            {
                ServiceDescriptor worker = services.Single(d => d.ServiceType == typeof(IHostedService)
                    && d.ImplementationType?.Name == "PageWatcher");
                services.Remove(worker);
            }
            configure?.Invoke(services);
        }));

    [TestMethod]
    public async Task BackendSwitchKeepsOneDeliveryAndReadsAnUnseenPhoto()
    {
        using DirectHostTests.TableTransport tables = new();
        MemoryFiles files = new();
        Sink sink = new();

        // Recreate the Edge host while preserving the simulated external repositories.
        foreach (bool lurk in new[] { false, true })
        {
            var settings = Settings();
            settings["SCRAPECREATORS_API_KEY"] = lurk ? "never-forward-this-key" : "fixture-scrape";
            settings["LURKAPI_API_KEY"] = lurk ? "fixture-lurk" : "never-forward-this-key";
            settings[Watch + "Backend"] = lurk ? "LurkApiPublic" : "ScrapeCreatorsPublic";
            using SwitchFixture provider = new(lurk);
            await using ScaffoldServerFactory factory = new("Staging", settings);
            await using var app = Create(factory, provider, tables, files, sink);
            var poller = app.Services.GetRequiredService<PagePoller>();
            PagePollResult result = await poller.PollAsync(Selection, 2, default);
            Assert.AreEqual(1, result.Published);
            Assert.AreEqual(lurk ? 1 : 0, result.Known);
            Assert.AreEqual(1, provider.FeedReads);
            Assert.AreEqual(1, provider.PhotoReads);
        }

        CollectionAssert.AreEqual(new[] { "991", "992" }, sink.Messages.Select(post => post.Post.ProviderPostId).ToArray());
        Assert.IsTrue(sink.Messages.All(message => message.Post.Source == Selection.Source && message.Post.Media.Count == 1));
        Assert.AreEqual(2, files.Count);
    }

    private sealed class SwitchFixture(bool lurk) : DelegatingHandler
    {
        public int FeedReads { get; private set; }
        public int PhotoReads { get; private set; }

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            token.ThrowIfCancellationRequested();
            Uri address = request.RequestUri!;
            if (address.Host == "photos.fbcdn.net")
            {
                PhotoReads++;
                Assert.IsFalse(request.Headers.Contains("x-api-key"));
                Assert.AreEqual(lurk ? "/new" : "/old", address.AbsolutePath);
                ByteArrayContent image = new([255, 216, 255, lurk ? (byte)9 : (byte)8]);
                image.Headers.ContentType = new("image/jpeg");
                return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK) { Content = image });
            }

            FeedReads++;
            Assert.AreEqual(lurk ? "api.lurkapi.com" : "api.scrapecreators.com", address.Host);
            Assert.AreEqual(lurk ? "fixture-lurk" : "fixture-scrape", request.Headers.GetValues("x-api-key").Single());
            Assert.AreEqual("/v1/facebook/profile/posts?pageId=125", address.PathAndQuery);
            var author = new { id = "125" };
            long time = Selection.WatchStartUtc.ToUnixTimeSeconds();
            const string oldLink = "https://www.facebook.com/125/posts/991";
            const string oldPhoto = "https://photos.fbcdn.net/old";
            object[] posts = lurk
                ? [
                    new { author, post_id = "992", created_at = time + 1, url = "https://www.facebook.com/125/posts/992",
                        text = "new entry", media = new[] { new { type = "image", image_url = "https://photos.fbcdn.net/new" } } },
                    new { author, post_id = "991", created_at = time, url = "https://www.facebook.com/a/posts/pfbidSameStory",
                        text = "existing entry", media = new[] { new { type = "image", image_url = oldPhoto } } }
                ]
                : [new { author, id = "991", parent_publication_time = Selection.WatchStartUtc, url = oldLink, text = "existing entry", image = oldPhoto }];
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = JsonContent.Create(new { success = true, posts })
            });
        }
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
        using Provider provider = new();
        await using var app = Create(factory, provider, tables, files, sink: null);
        if (independent)
        {
            Assert.IsNull(app.Services.GetService<EdgeRoutes>());
            Assert.IsNull(app.Services.GetService<SenderDestinations>());
            Assert.IsNull(app.Services.GetService<PublicationOutbox>());
            Assert.IsNull(app.Services.GetService<IMessagePublisher<DispatchPostCommand>>());
            Assert.IsNotNull(app.Services.GetRequiredService<IMessagePublisher<RelayQueueEnvelope>>());
        }
        Assert.IsNull(app.Services.GetService<Niobium.WhatsApp.Waha.IWahaReader>());
        for (int i = 0; i < 2; i++)
        {
            var poller = app.Services.GetRequiredService<PagePoller>();
            await poller.PollAsync(Selection, 2, default);
        }

        Assert.AreEqual(2, provider.Photos);
        Assert.AreEqual(3, tables.Count);
    }

    [TestMethod]
    public async Task IndependentPageDoesNotAdvanceCheckpointAfterUnconfirmedQueuePublication()
    {
        var settings = Settings();
        settings.Remove("Intelliman:ConfigurationVersion");
        foreach (string key in settings.Keys.Where(key => key.StartsWith("Intelliman:Routes:", StringComparison.Ordinal)).ToArray())
            settings.Remove(key);
        settings["Intelliman:Relay:QueueContract"] = "SourcePublicationV3";
        using Provider provider = new();
        using DirectHostTests.TableTransport tables = new();
        RefusingIndependentPublisher publisher = new();
        await using ScaffoldServerFactory factory = new("Staging", settings);
        await using var app = Create(factory, provider, tables, new MemoryFiles(), sink: null,
            configure: services => services.AddSingleton<IMessagePublisher<RelayQueueEnvelope>>(publisher));
        var poller = app.Services.GetRequiredService<PagePoller>();
        await Assert.ThrowsAsync<IOException>(() => poller.PollAsync(Selection, 2, default));
        Assert.HasCount(1, publisher.Observed);
        Assert.IsNotNull(publisher.Observed[0].Neutral);
        Assert.IsNull(publisher.Observed[0].Legacy);
        Assert.AreEqual(0, tables.Count);
    }

    [TestMethod]
    public async Task WatchStartUtcConfigKeepsTheTaggedRouteAndPublicationIdentity()
    {
        var settings = Settings();
        string value = settings[Watch + "Sources:page:StartUtc"]!;
        settings.Remove(Watch + "Sources:page:StartUtc");
        settings[Watch + "Sources:page:WatchStartUtc"] = value;
        settings["Intelliman:RoutingRevision"] = settings["Intelliman:ConfigurationVersion"];
        settings.Remove("Intelliman:ConfigurationVersion");
        settings.Remove("Intelliman:Routes:FacebookPage:pages:Destinations:0");
        settings["Intelliman:Routes:FacebookPage:pages:NextHop:Kind"] = "Destination";
        settings["Intelliman:Routes:FacebookPage:pages:NextHop:Destinations:0"] = "no-send";
        using Provider source = new();
        using DirectHostTests.TableTransport tables = new();
        MemoryFiles files = new();
        Sink sink = new();
        await using ScaffoldServerFactory factory = new("Staging", settings);
        await using var app = Create(factory, source, tables, files, sink, background: true);
        using HttpClient client = app.CreateClient();
        await sink.Submitted.Task.WaitAsync(TimeSpan.FromSeconds(8));
        var command = sink.Messages.Single();
        Assert.AreEqual("pages", command.RouteId);
        Assert.AreEqual("v1", command.ConfigurationVersion);
        Assert.AreEqual(Selection.WatchStartUtc, command.Post.CreatedAt);
    }

    [TestMethod]
    public async Task FreshPollFollowsEmptyFilteredBatchAndSuppressesRepeatedPhotos()
    {
        using Provider source = new();
        using DirectHostTests.TableTransport tables = new();
        MemoryFiles files = new();
        Sink sink = new();
        await using ScaffoldServerFactory factory = new("Staging", Settings());
        await using var app = Create(factory, source, tables, files, sink);
        PagePoller poller = app.Services.GetRequiredService<PagePoller>();
        PagePollResult first = await poller.PollAsync(Selection, 2, default);
        Assert.AreEqual(new PagePollResult(2, 1, 0, 2, 1), first);
        PagePoller next = app.Services.GetRequiredService<PagePoller>();
        PagePollResult second = await next.PollAsync(Selection, 2, default);
        Assert.AreEqual(new PagePollResult(2, 0, 2, 0, 1), second);
        Assert.AreEqual(2, source.Photos);
        Assert.AreEqual(2, files.Count);
        Assert.AreEqual(3, tables.Count);
        DispatchPostCommand command = sink.Messages.Single();
        Assert.AreEqual("no-send", command.Destinations.Single().DestinationId);
        Assert.AreEqual("caption 🌿", command.Post.Text);
        Assert.AreEqual(Selection.Source, command.Post.Source);
        Assert.AreEqual(Selection.WatchStartUtc, command.Post.CreatedAt);
        Assert.HasCount(2, command.Post.Media);
        Assert.DoesNotContain("fbcdn.net", JsonSerializer.Serialize(command));
        Assert.DoesNotContain("synthetic", JsonSerializer.Serialize(command));
    }

    [TestMethod]
    [DataRow("TEST", false)]
    [DataRow("TEST", true)]
    [DataRow("PROD", false)]
    [DataRow("PROD", true)]
    public async Task HostedPageWatcherHasNoWhatsAppDependency(string environment, bool fail)
    {
        using Provider source = new();
        string account = $"example{environment.ToLowerInvariant()}";
        using DirectHostTests.TableTransport tables = new(account);
        MemoryFiles files = new();
        Sink sink = new(fail);
        var settings = Settings();
        settings["Intelliman:Environment"] = environment;
        settings["Intelliman:Storage:ApplicationState"] = $"https://{account}.table.core.windows.net";
        settings["Intelliman:Storage:Media"] = $"https://{account}.blob.core.windows.net";
        settings[Watch + "TrialEnabled"] = "false"; // backward-compatible ordinary projection
        await using ScaffoldServerFactory factory = new("Staging", settings);
        await using var app = Create(factory, source, tables, files, sink, background: true);
        using HttpClient client = app.CreateClient();
        Assert.AreEqual(HttpStatusCode.OK, (await client.GetAsync("/health")).StatusCode);
        IConfiguration registered = app.Services.GetRequiredService<IConfiguration>();
        Assert.AreEqual($"https://{account}.table.core.windows.net", registered["Intelliman:Storage:ApplicationState"]);
        Assert.AreEqual($"https://{account}.blob.core.windows.net", registered["Intelliman:Storage:Media"]);
        // The intercepted SDK independently asserts that every actual Table
        // request uses this scope-specific account hostname.
        await sink.Submitted.Task.WaitAsync(TimeSpan.FromSeconds(8));
        BackgroundService worker = app.Services.GetServices<IHostedService>().OfType<BackgroundService>()
            .Single(service => service.GetType().Name == "PageWatcher");
        if (fail)
        {
            await worker.ExecuteTask!.WaitAsync(TimeSpan.FromSeconds(8));
            Assert.AreEqual(0, tables.Count);
        }
        else
        {
            using CancellationTokenSource deadline = new(TimeSpan.FromSeconds(8));
            while (tables.Count < 3)
            {
                await Task.Delay(20, deadline.Token);
            }
        }
        Assert.HasCount(1, sink.Messages);
    }

    [TestMethod]
    public async Task IsolatedOneShotFixtureOnlyForwardsTheExactPost()
    {
        using Provider source = new(rolling: true);
        using DirectHostTests.TableTransport tables = new();
        MemoryFiles files = new();
        Sink sink = new();
        await using ScaffoldServerFactory factory = new("Staging", Settings());
        // No background watcher, only an explicitly invoked fictional one-shot
        // fixture. The ordinary runtime has no configuration path to this.
        await using var app = Create(factory, source, tables, files, sink);
        await using var scope = app.Services.CreateAsyncScope();
        PageSelection selection = new("page", "125", Page, Selection.WatchStartUtc, "album");
        PagePoller poller = scope.ServiceProvider.GetRequiredService<PagePoller>();
        _ = await poller.PollAsync(selection, 3, default);
        var command = sink.Messages.Single();
        Assert.AreEqual(0, source.ProfileReads);
        CollectionAssert.AreEqual(new[] { "?pageId=125", "?pageId=125&cursor=next" }, source.FeedQueries.ToArray());
        Assert.AreEqual("album", command.Post.ProviderPostId);
        Assert.AreEqual("caption 🌿", command.Post.Text);
        Assert.AreEqual("no-send", command.Destinations.Single().DestinationId);
        Assert.HasCount(2, command.Post.Media);
        Assert.AreEqual(2, source.Photos);
        Assert.AreEqual(2, files.Count);
        Assert.AreEqual(1, tables.Count, "The trial must not advance the timeline checkpoint.");

        var repeat = await poller.PollAsync(selection, 3, default);
        Assert.AreEqual(1, repeat.Known);
        Assert.AreEqual(0, repeat.Published);
        Assert.HasCount(1, sink.Messages);
        Assert.AreEqual(2, source.Photos);
    }

    [TestMethod]
    [DataRow("missing")]
    [DataRow("changed-time")]
    [DataRow("wrong-page")]
    [DataRow("out-of-budget")]
    [DataRow("duplicate")]
    [DataRow("no-photo")]
    public async Task UnmatchedTrialStopsWithoutReadingImagesOrPublishing(string failure)
    {
        using Provider source = new();
        using DirectHostTests.TableTransport tables = new();
        MemoryFiles files = new();
        Sink sink = new();
        await using ScaffoldServerFactory factory = new("Staging", Settings());
        await using var app = Create(factory, source, tables, files, sink);
        await using var scope = app.Services.CreateAsyncScope();
        PagePoller poller = scope.ServiceProvider.GetRequiredService<PagePoller>();
        if (failure is "duplicate" or "wrong-page")
        {
            var liveReader = scope.ServiceProvider.GetRequiredService<IFacebookPageReader>();
            FacebookPostBatch[] batches = await liveReader.ReadAsync(Page).ToArrayAsync();
            var candidate = batches.SelectMany(batch => batch.Posts).Single(post => post.Id == "album");
            var sample = new Sample(liveReader, [candidate]);
            var incoming = failure == "wrong-page" ? new FacebookPostBatch("125", [candidate], false)
                : new FacebookPostBatch("125", [candidate, candidate], false);
            var window = new Window(sample, incoming);
            poller = new PagePoller(new FixtureFeed(window), scope.ServiceProvider.GetRequiredService<EdgeRoutes>(), new ImageWriter(files),
                scope.ServiceProvider.GetRequiredService<SourceTracking>(), sink.PublishAsync, TimeProvider.System);
        }

        PageSelection selection = new("page", failure == "wrong-page" ? "999" : "125", Page,
            failure == "changed-time" ? Selection.WatchStartUtc.AddSeconds(1) : Selection.WatchStartUtc,
            failure == "missing" ? "unlisted" : failure == "no-photo" ? "preview" : "album");
        await Assert.ThrowsAsync<InvalidDataException>(() => poller.PollAsync(selection,
            failure == "out-of-budget" ? 1 : 2, default));
        Assert.AreEqual(0, source.Photos);
        Assert.AreEqual(0, files.Count);
        Assert.AreEqual(0, tables.Count);
        Assert.IsEmpty(sink.Messages);
    }

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public async Task ContinuousProductRefusesHistoricalPageTrialSettings(string environment)
    {
        foreach (var legacy in new Dictionary<string, string?>[]
        {
            new() { ["TrialEnabled"] = "true", ["TrialPostId"] = "album" },
            new() { ["TrialPostId"] = "album" },
            new() { ["TrialEnabled"] = "true" },
            new() { ["TrialEnabled"] = "false", ["TrialPostId"] = "album" },
            new() { ["TrialPostId:nested"] = "album" },
            new() { ["trialpostid"] = null },
            new() { ["TrialPostId"] = "" },
            new() { ["TrialEnabled"] = null },
            new() { ["TrialEnabled"] = "" },
            new() { ["TrialEnabled"] = "invalid" },
            new() { ["TrialEnabled"] = "false", ["TrialEnabled:nested"] = "true" },
        })
        {
            var settings = Settings();
            settings["Intelliman:Environment"] = environment;
            settings["Intelliman:Storage:ApplicationState"] = $"https://example{environment.ToLowerInvariant()}.table.core.windows.net";
            settings["Intelliman:Storage:Media"] = $"https://example{environment.ToLowerInvariant()}.blob.core.windows.net";
            foreach (var item in legacy) settings[Watch + item.Key] = item.Value;
            using Provider source = new();
            using DirectHostTests.TableTransport tables = new("example" + environment.ToLowerInvariant());
            MemoryFiles files = new();
            Sink sink = new();
            await using ScaffoldServerFactory factory = new("Staging", settings);
            await using var app = Create(factory, source, tables, files, sink);
            var refusal = Assert.Throws<InvalidOperationException>(() => app.CreateClient());
            StringAssert.Contains(refusal.Message, "Historical Page trial settings");
            Assert.IsEmpty(source.FeedQueries);
            Assert.AreEqual(0, source.ProfileReads);
            Assert.AreEqual(0, source.Photos);
            Assert.AreEqual(0, tables.ClientRequests);
            Assert.AreEqual(0, tables.Count);
            Assert.AreEqual(0, files.Count);
            Assert.IsEmpty(sink.Messages);
        }
    }

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public async Task ContinuousProductRefusesPresentNullAndEmptyJsonTrialSections(string environment)
    {
        foreach (string legacy in new[] { "{\"TrialPostId\":null}", "{\"TrialPostId\":{}}", "{\"TrialPostId\":[]}",
            "{\"TrialEnabled\":null}", "{\"TrialEnabled\":{}}", "{\"TrialEnabled\":[]}",
            "{\"TrialEnabled\":{\"child\":{}}}", "{\"TrialPostId\":{\"child\":[]}}" })
        {
            var settings = Settings();
            settings["Intelliman:Environment"] = environment;
            settings["Intelliman:Storage:ApplicationState"] = $"https://example{environment.ToLowerInvariant()}.table.core.windows.net";
            settings["Intelliman:Storage:Media"] = $"https://example{environment.ToLowerInvariant()}.blob.core.windows.net";
            string json = "{\"Intelliman\":{\"Watchers\":{\"FacebookPage\":" + legacy + "}}}";
            using var stream = new MemoryStream(Encoding.UTF8.GetBytes(json));
            var jsonConfig = new ConfigurationBuilder().AddJsonStream(stream).Build();
            foreach (var item in jsonConfig.AsEnumerable()) settings[item.Key] = item.Value;
            var configuration = new ConfigurationBuilder().AddInMemoryCollection(settings).Build();
            var root = configuration.GetSection("Intelliman");
            var routes = PreprocessRouteSettings.Read(root, [SourceKind.FacebookPage], false);
            var refusal = Assert.Throws<InvalidOperationException>(() => PagePolling.ReadConfiguration(
                root.GetSection("Watchers:FacebookPage"), routes.Projection), legacy);
            StringAssert.Contains(refusal.Message, "Historical Page trial settings");
            // Use the actual parsed configuration keys in the hosted product;
            // isolate all provider/storage/message dependencies even if the
            // assertion unexpectedly fails in a future regression.
            using Provider source = new();
            using DirectHostTests.TableTransport tables = new("example" + environment.ToLowerInvariant());
            MemoryFiles files = new();
            Sink sink = new();
            await using ScaffoldServerFactory factory = new("Staging", settings);
            await using var app = Create(factory, source, tables, files, sink);
            var hosted = Assert.Throws<InvalidOperationException>(() => app.CreateClient(), legacy);
            StringAssert.Contains(hosted.Message, "Historical Page trial settings");
            Assert.IsEmpty(source.FeedQueries);
            Assert.AreEqual(0, source.ProfileReads);
            Assert.AreEqual(0, source.Photos);
            Assert.AreEqual(0, tables.ClientRequests);
            Assert.AreEqual(0, tables.Count);
            Assert.AreEqual(0, files.Count);
            Assert.IsEmpty(sink.Messages);
        }
    }

    [TestMethod]
    [DataRow("source")]
    [DataRow("limit")]
    [DataRow("album")]
    [DataRow("publish")]
    public async Task NoProgressAfterIncompleteOrUncertainHandoff(string failure)
    {
        using Provider source = new(failure == "album");
        using DirectHostTests.TableTransport tables = new();
        MemoryFiles files = new();
        Sink sink = new(failure == "publish");
        await using ScaffoldServerFactory factory = new("Staging", Settings());
        await using var app = Create(factory, source, tables, files, sink);
        PagePoller poller = app.Services.GetRequiredService<PagePoller>();
        PageSelection page = failure == "source" ? new("page", "999", Page, Selection.WatchStartUtc) : Selection;
        if (failure == "source")
        {
            var liveReader = app.Services.GetRequiredService<IFacebookPageReader>();
            var mismatch = new Window(new Sample(liveReader, []), new FacebookPostBatch("125", [], false));
            poller = new PagePoller(new FixtureFeed(mismatch), app.Services.GetRequiredService<EdgeRoutes>(), new ImageWriter(files),
                app.Services.GetRequiredService<SourceTracking>(), sink.PublishAsync, TimeProvider.System);
        }
        Task<PagePollResult> Poll() => poller.PollAsync(page, failure == "limit" ? 1 : 2, default);
        if (failure == "album")
        {
            await Assert.ThrowsAsync<SocialException>(Poll);
        }
        else if (failure == "publish")
        {
            await Assert.ThrowsAsync<IOException>(Poll);
        }
        else
        {
            await Assert.ThrowsAsync<InvalidDataException>(Poll);
        }

        Assert.AreEqual(0, tables.Count);
        Assert.HasCount(failure == "publish" ? 1 : 0, sink.Messages);
    }

    private sealed class ScheduledTimer : TimeProvider
    {
        public Channel<TimeSpan> Delays { get; } = Channel.CreateUnbounded<TimeSpan>();

        public override ITimer CreateTimer(TimerCallback callback, object? state, TimeSpan dueTime, TimeSpan period)
        {
            Delays.Writer.TryWrite(dueTime);
            return base.CreateTimer(callback, state, dueTime, period);
        }
    }

    private sealed class EmptySchedulerProvider : DelegatingHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Uri uri = request.RequestUri!;
            Assert.AreEqual("api.scrapecreators.com", uri.Host);
            string? id = uri.Query.Contains("126", StringComparison.Ordinal) ? "126"
                : uri.Query.Contains("125", StringComparison.Ordinal) ? "125" : null;
            Assert.IsNotNull(id);
            Assert.AreEqual("/v1/facebook/profile/posts", uri.AbsolutePath);
            Assert.AreEqual($"?pageId={id}", uri.Query);
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = JsonContent.Create(new { success = true, posts = Array.Empty<object>() })
            });
        }
    }

    [TestMethod]
    [DataRow(false, 1800)]
    [DataRow(true, 419)]
    public async Task HostedSourcesWaitForTheirOwnIntervalAfterPolling(bool configuredDefault, int inheritedSeconds)
    {
        var settings = Settings();
        if (!configuredDefault)
        {
            settings.Remove(Watch + "Polling:IntervalSeconds");
        }
        else
        {
            settings[Watch + "Polling:IntervalSeconds"] = "419";
        }
        settings.Remove(Watch + "Sources:page:Url");
        settings["Intelliman:Routes:FacebookPage:news:SourceId"] = "second";
        settings["Intelliman:Routes:FacebookPage:news:Destinations:0"] = "no-send";
        settings[Watch + "Sources:second:PageId"] = "126";
        settings[Watch + "Sources:second:StartUtc"] = "2025-01-01T00:00:00Z";
        settings[Watch + "Sources:second:IntervalSeconds"] = "137";
        using EmptySchedulerProvider provider = new();
        using DirectHostTests.TableTransport tables = new();
        ScheduledTimer clock = new();
        await using ScaffoldServerFactory factory = new("Staging", settings);
        await using var app = Create(factory, null, tables, new MemoryFiles(), new Sink(), background: true,
            configure: services =>
            {
                services.AddSingleton<TimeProvider>(clock);
                services.AddHttpClient(typeof(IFacebookPageReader).FullName!).AddHttpMessageHandler(() => provider);
            });
        using HttpClient client = app.CreateClient();
        using CancellationTokenSource deadline = new(TimeSpan.FromSeconds(8));
        // Other framework services may use the same injected clock. Observe both
        // source-specific waits, not just the first two timers the host registers.
        HashSet<TimeSpan> pending = [TimeSpan.FromSeconds(137), TimeSpan.FromSeconds(inheritedSeconds)];
        while (pending.Count > 0)
        {
            pending.Remove(await clock.Delays.Reader.ReadAsync(deadline.Token));
        }
    }

    [TestMethod]
    [DataRow("Polling:IntervalSeconds", "0")]
    [DataRow("Polling:IntervalSeconds", "86401")]
    [DataRow("Sources:page:IntervalSeconds", "1.5")]
    [DataRow("Sources:page:IntervalSeconds", "-1")]
    [DataRow("Sources:page:IntervalSeconds:extra", "10")]
    [DataRow("Sources:page:StartUtc", "2025-01-01")]
    [DataRow("Sources:page:Url", "https://elsewhere.example/")]
    [DataRow("Sources:missing:PageId", "125")]
    [DataRow("Backend", "Other")]
    [DataRow("Polling:BatchLimit", "0")]
    [DataRow("Polling:TimeoutSeconds", "0")]
    public async Task InvalidPageSelectionStopsBeforeStarting(string field, string value)
    {
        var settings = Settings();
        settings[Watch + field] = value;
        await using ScaffoldServerFactory factory = new("Staging", settings);
        Assert.Throws<InvalidOperationException>(() => factory.CreateClient());
    }

    [TestMethod]
    [DataRow(true)]
    [DataRow(false)]
    public async Task EverySourceNeedsAUniqueVerifiedPage(bool duplicate)
    {
        var settings = Settings();
        settings["Intelliman:Routes:FacebookPage:news:SourceId"] = "second";
        settings["Intelliman:Routes:FacebookPage:news:Destinations:0"] = "no-send";
        if (duplicate)
        {
            settings[Watch + "Sources:second:PageId"] = "125";
            settings[Watch + "Sources:second:StartUtc"] = "2025-01-01T00:00:00Z";
        }

        await using ScaffoldServerFactory factory = new("Staging", settings);
        Assert.Throws<InvalidOperationException>(() => factory.CreateClient());
    }

    [TestMethod]
    public void RejectUnpinnedSourceOrMissingBoundary()
    {
        Assert.Throws<ArgumentException>(() => new PageSelection("page", "unknown", Page, Selection.WatchStartUtc));
        Assert.Throws<ArgumentException>(() => new PageSelection("page", "125", Page, default));
        Assert.AreEqual("125", new PageSelection("page", "125", null, Selection.WatchStartUtc).Address);
    }

    // The real reader is selected only by the protected manual TEST job. Synthetic CI
    // exercises the same bounded input and local handoff without an API credential.
    [TestMethod]
    public async Task CheckPublicReaderAsync()
    {
        string? resultPath = Environment.GetEnvironmentVariable("INTELLIMAN_TEST_PAGE_RESULT");
        bool live = resultPath != null;
        RequireManualPageCheck(live);

        void Stage(string name)
        {
            if (resultPath != null)
            {
                File.WriteAllText(resultPath, "Stage " + name);
            }
        }

        Stage("identity");
        using CancellationTokenSource timeout = new(TimeSpan.FromMinutes(2));
        CancellationToken token = timeout.Token;
        using Provider synthetic = new(rolling: true);
        ServiceCollection services = new();
        string key = live ? Environment.GetEnvironmentVariable("SCRAPECREATORS_API_KEY") ?? "" : "synthetic";
        services.AddFacebookPageReader(FacebookPageProvider.ScrapeCreators, key);
        if (!live)
        {
            services.AddHttpClient(typeof(IFacebookPageReader).FullName!).AddHttpMessageHandler(() => synthetic);
        }

        await using ServiceProvider host = services.BuildServiceProvider();
        IFacebookPageReader reader = host.GetRequiredService<IFacebookPageReader>();
        string address = live ? "https://www.facebook.com/CheckpointNZ/" : Page;
        await using var stream = reader.ReadAsync(address, token).GetAsyncEnumerator(token);
        Assert.IsTrue(await stream.MoveNextAsync());
        FacebookPostBatch first = stream.Current;
        Stage("pagination");
        Assert.IsTrue(first.HasMore && await stream.MoveNextAsync());
        FacebookPostBatch next = stream.Current;
        Assert.AreEqual(first.PageId, next.PageId);
        Assert.IsTrue(next.Posts.Any(p => first.Posts.All(previous => previous.Id != p.Id)));
        Stage("repeat");
        FacebookPostBatch repeat = await reader.ReadAsync(address, token).FirstAsync(token);
        Assert.AreEqual(first.PageId, repeat.PageId);
        Assert.IsTrue(first.Posts.Any(p => Supported(p) && repeat.Posts.Any(candidate => candidate.Id == p.Id)));

        Stage("media");
        var initial = first.Posts.Concat(next.Posts).ToArray();
        DateTimeOffset start = initial.Where(Supported).Min(p => p.PublishedAt);
        PageSelection selection = new("page", first.PageId, address, start);
        var prior = initial.Where(p => p.PublishedAt >= start).DistinctBy(p => p.Id).ToDictionary(p => p.Id);
        var current = repeat.Posts.Where(p => p.PublishedAt >= start).ToArray();
        var freshPosts = current.DistinctBy(p => p.Id).Where(p => !prior.ContainsKey(p.Id)).ToArray();
        var eligible = CheckSample(initial.Concat(repeat.Posts), start);
        Sample sample = new(reader, eligible);
        using DirectHostTests.TableTransport table = new();
        MemoryFiles files = new();
        using Sidecar sidecar = new();

        Stage("handoff");
        var original = await PollOnceAsync(new Window(sample, first, next), selection, table, files, sidecar, token);
        Assert.IsNull(original.Before);
        Assert.AreEqual(2, original.Result.Batches);
        Assert.AreEqual(prior.Values.Count(Supported), original.Result.Published);
        Assert.AreEqual(original.Result.Published, sidecar.Messages.Count);
        Assert.AreEqual(prior.Count + 1, table.Count);

        Stage("restart");
        var resumed = await PollOnceAsync(new Window(sample, repeat), selection, table, files, sidecar, token);
        Assert.AreEqual(original.After, resumed.Before);
        Assert.IsTrue(resumed.After > original.After);
        Assert.AreEqual(current.Length - freshPosts.Length, resumed.Result.Known);
        Assert.AreEqual(freshPosts.Count(Supported), resumed.Result.Published);
        Assert.AreEqual(prior.Count + freshPosts.Length + 1, table.Count);
        if (!live)
        {
            Assert.AreEqual(2, resumed.Result.Known);
            Assert.AreEqual(1, resumed.Result.Published);
            Assert.AreEqual(3, synthetic.Photos);
            Assert.AreEqual(3, files.Count);
        }

        Stage("verification");
        var originals = eligible.ToDictionary(post => post.Id);
        foreach (var publication in sidecar.Messages)
        {
            var command = publication.Command;
            Assert.IsTrue(originals.Remove(command.Post.ProviderPostId, out var entry));
            Assert.AreEqual(selection.Source, command.Post.Source);
            Assert.AreEqual(entry.Text, command.Post.Text);
            Assert.AreEqual(entry.PublishedAt, command.Post.CreatedAt);
            Assert.AreEqual(entry.Permalink, command.Post.Permalink);
            sample.CheckPhotos(entry, command.Post.Media);
        }
        Assert.IsEmpty(originals);

        Stage("dispatch");
        int requests = await DirectDispatchTests.CheckPageRequestsAsync(sidecar.Messages, files);
        Assert.AreEqual(eligible.Sum(p => Math.Max(1, p.Photos.Count)), requests);
        if (resultPath != null)
        {
            int count = eligible.Sum(p => p.Photos.Count);
            int unverified = original.Result.UnverifiedTimes + resumed.Result.UnverifiedTimes;
            File.WriteAllText(resultPath, $"PASS batches=2 posts={eligible.Length} photos={count} largestAlbum={eligible.Max(p => p.Photos.Count)} "
                + $"unverified={unverified} simulatedRequests={requests} repeatKnown={resumed.Result.Known} repeatPublished={resumed.Result.Published}");
        }
    }

    private static void RequireManualPageCheck(bool live)
    {
        if (live && (Environment.GetEnvironmentVariable("GITHUB_REPOSITORY") != "niobium-nz/intelliman"
            || Environment.GetEnvironmentVariable("GITHUB_REF") != "refs/heads/main"
            || Environment.GetEnvironmentVariable("GITHUB_REF_PROTECTED") != "true"
            || Environment.GetEnvironmentVariable("GITHUB_EVENT_NAME") != "workflow_dispatch"
            || Environment.GetEnvironmentVariable("GITHUB_RUN_ATTEMPT") != "1"
            || Environment.GetEnvironmentVariable("GITHUB_WORKFLOW_REF")
                != "niobium-nz/intelliman/.github/workflows/page-reader-test.yml@refs/heads/main"))
        {
            throw new InvalidOperationException("Manual TEST workflow required.");
        }
    }

    // IM-109 (#15). Only the explicit protected sample may open the provider transport.
    [TestMethod]
    public async Task CheckPublicAlbumAsync()
    {
        string? mode = Environment.GetEnvironmentVariable("INTELLIMAN_ALBUM_MODE");
        Assert.IsTrue(mode is null or "fixture" or "live");
        bool live = mode == "live";
        RequireManualPageCheck(live);
        void Stage(string name)
        {
            if (mode != null)
            {
                File.WriteAllText("/tmp/album-stage", name);
            }
        }
        Stage("storage");
        using CancellationTokenSource deadline = new(TimeSpan.FromMinutes(4));
        CancellationToken token = deadline.Token;
        // In a dedicated test process the emulator registers the Blob module first.
        await using var lab = mode == null ? null : await AzuriteLab.StartAsync(token);
        IFileService files = lab?.GetRequiredService<IFileService>() ?? new MemoryFiles();
        using Provider synthetic = new(repeatBytes: true);
        ServiceCollection services = new();
        string key = "synthetic";
        if (mode != null)
        {
            using StreamReader input = new(Console.OpenStandardInput());
            key = await input.ReadToEndAsync(token);
            Assert.IsFalse(string.IsNullOrWhiteSpace(key));
            if (!live)
            {
                Assert.AreEqual("synthetic", key);
            }
        }
        services.AddFacebookPageReader(FacebookPageProvider.ScrapeCreators, key);
        var http = services.AddHttpClient(typeof(IFacebookPageReader).FullName!)
            .AddHttpMessageHandler(() => new AlbumTransport());
        if (!live)
        {
            http.AddHttpMessageHandler(() => synthetic)
                .ConfigurePrimaryHttpMessageHandler((transport, _) =>
                {
                    var sockets = (SocketsHttpHandler)transport;
                    sockets.ConnectCallback = (_, _) => throw new AssertFailedException("Unexpected provider connection.");
                });
        }

        await using ServiceProvider host = services.BuildServiceProvider();
        IFacebookPageReader reader = host.GetRequiredService<IFacebookPageReader>();
        string address = live ? "https://www.facebook.com/CheckpointNZ/" : Page;
        Stage("scan");
        var (pageId, album, batches) = await FirstAlbumAsync(reader.ReadAsync(address, token), token);
        var selection = new PageSelection("page", pageId, address, album.PublishedAt);
        var sample = new Sample(reader, [album]);
        // Only the complete selected publication enters the relay. No other media is downloaded.
        var window = new Window(sample, new FacebookPostBatch(pageId, [album], false));
        using DirectHostTests.TableTransport table = new();
        using Sidecar sidecar = new();
        Stage("transfer");
        var poll = await PollOnceAsync(window, selection, table, files, sidecar, token);
        Assert.AreEqual(1, poll.Result.Published);
        RelayPost post = sidecar.Messages.Single().Command.Post;
        Assert.AreEqual(selection.Source, post.Source);
        Assert.AreEqual(album.Id, post.ProviderPostId);
        Assert.AreEqual(album.Text, post.Text);
        Assert.AreEqual(album.PublishedAt, post.CreatedAt);
        Assert.AreEqual(album.Permalink, post.Permalink);
        Stage("readback");
        sample.CheckPhotos(album, post.Media);
        // Different photo URLs can yield identical bytes. Check all positions but count one Blob per address.
        int blobs = post.Media.Select(m => m.BlobName).Distinct(StringComparer.Ordinal).Count();
        Assert.IsTrue(blobs >= 2);
        if (lab != null)
        {
            var readOnly = lab.GetRequiredService<Azure.Storage.Blobs.BlobContainerClient>();
            foreach (var photo in post.Media)
            {
                var result = await readOnly.GetBlobClient(photo.BlobName).DownloadContentAsync(token);
                photo.Verify(result.Value.Content.ToMemory().Span);
            }
        }

        Stage("dispatch");
        int sends = await DirectDispatchTests.CheckPageRequestsAsync(sidecar.Messages, files);
        Assert.AreEqual(album.Photos.Count, sends);
        if (!live)
        {
            Assert.AreEqual(2, batches);
            Assert.AreEqual(3, synthetic.Photos);
            Assert.AreEqual(2, blobs);
        }
        if (mode != null)
        {
            int caption = string.IsNullOrEmpty(post.Text) ? 0 : 1;
            await File.WriteAllTextAsync("/tmp/album-result",
                $"PASS {mode} batches={batches} photos={album.Photos.Count} blobs={blobs} simulatedRequests={sends} caption={caption}\n", token);
        }
    }

    // Keep the bounded sample single-attempt below the provider adapter. A bodyless
    // GET can otherwise be replayed on EOF after the remote service received it.
    private sealed class AlbumTransport : DelegatingHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Assert.AreEqual(HttpMethod.Get, request.Method);
            Assert.IsNull(request.Content);
            request.Version = HttpVersion.Version11;
            request.VersionPolicy = HttpVersionPolicy.RequestVersionExact;
            request.Headers.ExpectContinue = false;
            request.Content = new ByteArrayContent([]);
            return base.SendAsync(request, token);
        }
    }

    [TestMethod]
    public async Task AlbumRequestIsNotRepeatedWhenTheServiceDropsItsResponse()
    {
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        using var server = new TcpListener(IPAddress.Loopback, 0);
        server.Start();
        int received = 0;
        var token = deadline.Token;
        async Task DropResponses()
        {
            try
            {
                while (true)
                {
                    using var peer = await server.AcceptTcpClientAsync(token);
                    using var input = new StreamReader(peer.GetStream());
                    Assert.AreEqual("GET /profile HTTP/1.1", await input.ReadLineAsync(token));
                    while (await input.ReadLineAsync(token) is { Length: > 0 }) { }
                    received++;
                }
            }
            catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        }

        Task listener = DropResponses();
        try
        {
            using HttpClient client = new(new AlbumTransport
            {
                InnerHandler = new SocketsHttpHandler { UseProxy = false, AllowAutoRedirect = false }
            });
            await Assert.ThrowsAsync<HttpRequestException>(() => client.GetAsync($"http://{server.LocalEndpoint}/profile", token));
            Assert.IsFalse(token.IsCancellationRequested);
        }
        finally
        {
            await deadline.CancelAsync();
            await listener;
        }
        Assert.AreEqual(1, received);
    }

    private static async Task<(string PageId, FacebookPublication Album, int Batches)> FirstAlbumAsync(
        IAsyncEnumerable<FacebookPostBatch> timeline, CancellationToken token)
    {
        int batches = 0;
        string? pageId = null;
        await foreach (var batch in timeline.WithCancellation(token))
        {
            batches++;
            pageId ??= batch.PageId;
            Assert.AreEqual(pageId, batch.PageId);
            var album = batch.Posts.FirstOrDefault(p => p.Photos.Count >= 2);
            if (album != null)
            {
                Assert.IsTrue(album.Photos.Count <= 12, "Album exceeds the complete download budget.");
                return (pageId, album, batches);
            }
            if (!batch.HasMore || batches == 8)
            {
                break;
            }
        }
        throw new InvalidDataException("No eligible album in the bounded sample.");
    }

    [TestMethod]
    public async Task AlbumScanStopsAtBudgetOrEndWithoutTruncatingPhotos()
    {
        using Provider provider = new();
        await using var host = SyntheticReader(provider);
        var reader = host.GetRequiredService<IFacebookPageReader>();
        var album = (await reader.ReadAsync(Page).LastAsync()).Posts.Single(p => p.Photos.Count == 2);
        var found = new FacebookPostBatch("125", [album], true);
        var empty = new FacebookPostBatch("125", [], true);
        var last = new FacebookPostBatch("125", [], false);
        var allowed = Enumerable.Repeat(empty, 7).Append(found);
        Assert.AreEqual(8, (await FirstAlbumAsync(allowed.ToAsyncEnumerable(), default)).Batches);
        await Assert.ThrowsExactlyAsync<InvalidDataException>(() =>
            FirstAlbumAsync(Enumerable.Repeat(empty, 8).Append(found).ToAsyncEnumerable(), default));
        await Assert.ThrowsExactlyAsync<InvalidDataException>(() =>
            FirstAlbumAsync(new[] { last, found }.ToAsyncEnumerable(), default));
        var tooLarge = new FacebookPublication("big", album.PublishedAt, Page, "full",
            Enumerable.Repeat(album.Photos[0], 13).ToArray(), false);
        await Assert.ThrowsExactlyAsync<AssertFailedException>(() =>
            FirstAlbumAsync(new[] { new FacebookPostBatch("125", [tooLarge], false) }.ToAsyncEnumerable(), default));
        await Assert.ThrowsExactlyAsync<AssertFailedException>(() =>
            FirstAlbumAsync(new[] { new FacebookPostBatch("126", [], true), found }.ToAsyncEnumerable(), default));
        Assert.AreEqual(0, provider.Photos);
    }

    private static bool Supported(FacebookPublication post)
        => post.Photos.Count > 0 || !string.IsNullOrWhiteSpace(post.Text);

    private static FacebookPublication[] CheckSample(IEnumerable<FacebookPublication> posts, DateTimeOffset start)
    {
        // An overlapping ID with fewer photos must not make an incomplete album look verified.
        var groups = posts.GroupBy(p => p.Id).ToArray();
        foreach (var group in groups)
        {
            var original = group.First();
            Assert.IsTrue(group.All(p => p.PublishedAt == original.PublishedAt
                && p.Photos.Count == original.Photos.Count && Supported(p) == Supported(original)));
        }
        var eligible = groups.Select(g => g.First()).Where(p => p.PublishedAt >= start && Supported(p)).ToArray();
        Assert.IsTrue(eligible.Sum(p => p.Photos.Count) is >= 1 and <= 12);
        return eligible;
    }

    // Rebuild the Edge host and all repositories. Only the simulated external services survive.
    private static async Task<(PagePollResult Result, DateTimeOffset? Before, DateTimeOffset After)> PollOnceAsync(
        Window window, PageSelection selection, DirectHostTests.TableTransport table, IFileService files,
        Sidecar sidecar, CancellationToken token)
    {
        await using ScaffoldServerFactory factory = new("Staging", Settings());
        await using var app = Create(factory, null, table, files, null, configure: services =>
        {
            services.AddSingleton<ISocialFeedReader>(new FixtureFeed(window));
            services.AddSingleton<IHttpClientFactory>(sidecar);
        });
        await using var scope = app.Services.CreateAsyncScope();
        var tracking = scope.ServiceProvider.GetRequiredService<SourceTracking>();
        var before = await tracking.LastCompletedAsync(selection.Source, token);
        var poller = scope.ServiceProvider.GetRequiredService<PagePoller>();
        var result = await poller.PollAsync(selection, 2, token);
        // The pre-poll domain may still hold the old checkpoint. Read back through a new scope.
        await using var readback = app.Services.CreateAsyncScope();
        var stored = readback.ServiceProvider.GetRequiredService<SourceTracking>();
        var after = await stored.LastCompletedAsync(selection.Source, token);
        Assert.IsNotNull(after);
        return (result, before, after.Value);
    }

    internal sealed record Publication(string Component, string Topic, JsonElement Data)
    {
        public DispatchPostCommand Command { get; } = Data.Deserialize<DispatchPostCommand>(JsonSerializerOptions.Web)!;
    }

    // Exercise the published Niobium serializer without allowing any Edge HTTP connections.
    private sealed class Sidecar : HttpMessageHandler, IHttpClientFactory
    {
        public List<Publication> Messages { get; } = [];

        public HttpClient CreateClient(string name) => new(this, disposeHandler: false);

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Assert.AreEqual(HttpMethod.Post, request.Method);
            Assert.AreEqual("http://127.0.0.1:3500/v1.0/publish/local-only/dispatchpostcommand", request.RequestUri!.AbsoluteUri);
            Assert.AreEqual("application/json", request.Content!.Headers.ContentType!.MediaType);
            var data = await request.Content.ReadFromJsonAsync<JsonElement>(token);
            var segments = request.RequestUri.Segments;
            Messages.Add(new Publication(segments[^2].TrimEnd('/'), segments[^1], data));
            return new HttpResponseMessage(HttpStatusCode.NoContent);
        }
    }

    private sealed class FixtureFeed(IFacebookPageReader fixture) : ISocialFeedReader
    {
        private sealed class Photo(FixtureFeed owner,FacebookPhoto native) : SocialMediaReference
        {
            internal FixtureFeed Owner=>owner;
            internal FacebookPhoto Native=>native;
        }
        public SocialChannel Channel=>SocialChannel.Facebook;
        public SocialFeatures Features=>SocialFeatures.PublicFeed|SocialFeatures.MediaDownload;
        public IAsyncEnumerable<SocialPublicationBatch> DiscoverAndReadAsync(string reference,CancellationToken token=default)
            => throw new AssertFailedException("Application must use a pinned Page ID.");
        public async IAsyncEnumerable<SocialPublicationBatch> ReadKnownAsync(SocialEndpoint source,
            [System.Runtime.CompilerServices.EnumeratorCancellation] CancellationToken token=default)
        {
            await foreach(var batch in fixture.ReadByIdAsync(source.Id,token))
            {
                SocialEndpoint endpoint=new(SocialChannel.Facebook,batch.PageId);
                yield return new(endpoint,batch.Posts.Select(p=>new SocialPublication(endpoint,p.Id,p.PublishedAt,
                    p.Text,p.Permalink,p.Photos.Select(photo=>(SocialMediaReference)new Photo(this,photo)).ToArray(),
                    p.UnsupportedMedia)).ToArray(),batch.HasMore,batch.UnverifiedTimes);
            }
        }
        public async Task<SocialMediaContent> DownloadAsync(SocialMediaReference reference,CancellationToken token=default)
        {
            if(reference is not Photo photo || photo.Owner!=this)throw new AssertFailedException("Wrong fixture origin.");
            FacebookImage result=await fixture.DownloadAsync(photo.Native,token);
            return new(result.ContentType,result.Bytes);
        }
    }

    // Clip the last cursor in each sampled window. No additional live reads.
    private sealed class Window(Sample sample, params FacebookPostBatch[] batches) : IFacebookPageReader
    {
        public IAsyncEnumerable<FacebookPostBatch> ReadAsync(string page, CancellationToken cancellationToken = default)
            => throw new InvalidOperationException("Fixture expects the runtime to use the pinned read.");

        public IAsyncEnumerable<FacebookPostBatch> ReadByIdAsync(string pageId, CancellationToken cancellationToken = default)
            => batches.Select((b, i) => i < batches.Length - 1 ? b
                : new FacebookPostBatch(b.PageId, b.Posts, false, b.UnverifiedTimes)).ToAsyncEnumerable();

        public Task<FacebookImage> DownloadAsync(FacebookPhoto photo, CancellationToken cancellationToken = default)
            => sample.DownloadAsync(photo, cancellationToken);
    }

    private sealed class Sample(IFacebookPageReader reader, IEnumerable<FacebookPublication> eligible)
    {
        // Use the provider's opaque photo objects, independently of Edge order and Blob names.
        private readonly HashSet<FacebookPhoto> pending = eligible.SelectMany(p => p.Photos).ToHashSet();
        private readonly Dictionary<FacebookPhoto, (string Type, string Digest)> receipts = [];

        public async Task<FacebookImage> DownloadAsync(FacebookPhoto photo, CancellationToken cancellationToken = default)
        {
            Assert.IsTrue(pending.Remove(photo));
            FacebookImage image = await reader.DownloadAsync(photo, cancellationToken);
            receipts.Add(photo, (image.ContentType, Convert.ToHexStringLower(SHA256.HashData(image.Bytes.Span))));
            return image;
        }

        public void CheckPhotos(FacebookPublication original, IReadOnlyList<MediaReference> media)
        {
            Assert.HasCount(original.Photos.Count, media);
            for (int i = 0; i < media.Count; i++)
            {
                var expected = receipts[original.Photos[i]];
                Assert.AreEqual(expected.Type, media[i].ContentType);
                Assert.AreEqual(expected.Digest, media[i].Sha256);
            }
        }
    }

    [TestMethod]
    public async Task RepeatedAlbumDoesNotConsumeTheRemainingPhotoBudget()
    {
        using Provider provider = new();
        await using var host = SyntheticReader(provider);
        var reader = host.GetRequiredService<IFacebookPageReader>();
        var batch = await reader.ReadAsync(Page).LastAsync();
        var album = batch.Posts.Single(p => p.Photos.Count == 2);
        FacebookPublication Copy(string id, int count) => new(id, album.PublishedAt, Page, "caption 🌿",
            album.Photos.Take(count).ToArray(), false);
        var six = Enumerable.Range(1, 6).Select(i => Copy($"album{i}", 2)).ToArray();
        Assert.HasCount(6, CheckSample([.. six, Copy("album1", 2)], Selection.WatchStartUtc));
        Assert.ThrowsExactly<AssertFailedException>(() => CheckSample([.. six, Copy("extra", 1)], Selection.WatchStartUtc));
        Assert.ThrowsExactly<AssertFailedException>(() => CheckSample([.. six, Copy("album1", 1)], Selection.WatchStartUtc));
        Assert.ThrowsExactly<AssertFailedException>(() => CheckSample([Copy("album1", 1), .. six], Selection.WatchStartUtc));
        Assert.AreEqual(0, provider.Photos);
    }

    [TestMethod]
    public async Task UnchangedAlbumAfterRestartUsesOnlyStoredProgress()
    {
        using Provider provider = new();
        await using var host = SyntheticReader(provider);
        var reader = host.GetRequiredService<IFacebookPageReader>();
        var first = await reader.ReadAsync(Page).LastAsync();
        var repeat = await reader.ReadAsync(Page).LastAsync();
        var sample = new Sample(reader, CheckSample(first.Posts.Concat(repeat.Posts), Selection.WatchStartUtc));
        using DirectHostTests.TableTransport table = new();
        MemoryFiles files = new();
        using Sidecar sidecar = new();
        var original = await PollOnceAsync(new Window(sample, first), Selection, table, files, sidecar, default);
        var resumed = await PollOnceAsync(new Window(sample, repeat), Selection, table, files, sidecar, default);
        Assert.AreEqual(original.After, resumed.Before);
        Assert.IsTrue(resumed.After > original.After);
        Assert.AreEqual(new PagePollResult(1, 0, 2, 0, 1), resumed.Result);
        Assert.HasCount(1, sidecar.Messages);
        Assert.AreEqual(2, provider.Photos);
        Assert.AreEqual(3, table.Count);
    }

    private static ServiceProvider SyntheticReader(Provider provider)
    {
        ServiceCollection services = new();
        services.AddFacebookPageReader(FacebookPageProvider.ScrapeCreators, "synthetic");
        services.AddHttpClient(typeof(IFacebookPageReader).FullName!).AddHttpMessageHandler(() => provider);
        return services.BuildServiceProvider();
    }

    [TestMethod]
    public async Task TwoValidImagesInTheWrongOrderFailThePublicPageCheck()
    {
        using Provider provider = new();
        await using var host = SyntheticReader(provider);
        var reader = host.GetRequiredService<IFacebookPageReader>();
        var batches = await reader.ReadAsync(Page).ToArrayAsync();
        var album = batches[1].Posts.Single(p => p.Photos.Count == 2);
        Sample sample = new(reader, [album]);
        List<MediaReference> media = [];
        foreach (FacebookPhoto photo in album.Photos)
        {
            FacebookImage image = await sample.DownloadAsync(photo);
            media.Add(MediaReference.Create(image.ContentType, image.Bytes.Span));
        }

        sample.CheckPhotos(album, media);
        media.Reverse();
        Assert.ThrowsExactly<AssertFailedException>(() => sample.CheckPhotos(album, media));
        await Assert.ThrowsExactlyAsync<AssertFailedException>(() => sample.DownloadAsync(album.Photos[0]));
        Assert.AreEqual(2, provider.Photos);
    }

    [TestMethod]
    public async Task VideoOnlyObservationBecomesAKnownBoundaryOnTheNextPoll()
    {
        using Provider source = new();
        using DirectHostTests.TableTransport tables = new();
        MemoryFiles files = new();
        Sink sink = new();
        await using ScaffoldServerFactory factory = new("Staging", Settings());
        await using var app = Create(factory, source, tables, files, sink);
        FacebookPublication video = new("video", Selection.WatchStartUtc, Page, "", [], true);
        FacebookPublication old = new("old", Selection.WatchStartUtc.AddSeconds(-1), Page, "past", [], false);
        FacebookPublication current = new("new", Selection.WatchStartUtc.AddHours(1), Page, "current", [], false);
        PagePoller Poller(params FacebookPublication[] posts)
            => new(new FixtureFeed(new Timeline(posts)), app.Services.GetRequiredService<EdgeRoutes>(), new ImageWriter(files),
                app.Services.GetRequiredService<SourceTracking>(), sink.PublishAsync, TimeProvider.System);
        PagePollResult first = await Poller(video, old).PollAsync(Selection, 2, default);
        Assert.AreEqual(new PagePollResult(2, 0, 0, 1, 0), first);
        PagePollResult next = await Poller(current, video, old).PollAsync(Selection, 2, default);
        Assert.AreEqual(new PagePollResult(2, 1, 1, 0, 0), next);
        Assert.AreEqual("new", sink.Messages.Single().Post.ProviderPostId);
        Assert.AreEqual(3, tables.Count);
    }

    private sealed class Timeline(FacebookPublication[] posts) : IFacebookPageReader
    {
        public IAsyncEnumerable<FacebookPostBatch> ReadAsync(string page, CancellationToken cancellationToken = default)
            => throw new InvalidOperationException("Fixture expects the runtime to use the pinned read.");

        public IAsyncEnumerable<FacebookPostBatch> ReadByIdAsync(string pageId, CancellationToken cancellationToken = default)
            => posts.Select(p => new FacebookPostBatch(Selection.PageId, [p], true)).ToAsyncEnumerable();

        public Task<FacebookImage> DownloadAsync(FacebookPhoto photo, CancellationToken cancellationToken = default)
            => throw new AssertFailedException("Unexpected media read.");
    }
}
