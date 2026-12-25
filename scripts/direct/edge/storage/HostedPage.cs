// IM-109 (#15). Real Page poller and storage, synthetic provider, no broker or session.
using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Azure.Data.Tables;
using Azure.Storage.Blobs;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using Niobium;
using Niobium.Database.StorageTable;
using Niobium.SNS.Facebook;
using Niobium.SNS;
using Niobium.Platform;
using static Intelliman.EdgeStorageCheck.StorageCheck;

namespace Intelliman.EdgeStorageCheck;

internal sealed class HostedPage(TableServiceClient tables, BlobContainerClient container, Guid id)
{
    internal const string PostId = "album";
    private const string Address = "https://www.facebook.com/Example/";
    private const string Caption = "TEST album 🌿\nTwo photos";
    private readonly PageSelection page = new("TEST_EDGE_" + id.ToString("N"), "125", Address,
        new DateTimeOffset(2025, 1, 1, 0, 0, 0, TimeSpan.Zero));
    private readonly HostedAlbum album = new(container, id);

    internal string Stage { get; private set; } = "page preflight";

    internal async Task<bool> RunAsync(bool inspect, CancellationToken token)
    {
        HostedTables rows = new(tables, page.Source);
        bool clear = await rows.AbsentAsync(token) & await album.AbsentAsync(token);
        if (inspect || !clear)
        {
            return clear;
        }

        ServiceCollection services = new();
        services.AddLogging();
        services.AddTransient(typeof(Lazy<>), typeof(LazyWrapper<>));
        services.AddDatabase();
        services.AddSingleton<IAzureTableClientFactory>(rows);
        services.AddRepository<SourceObservation>(SourceObservation.Table);
        services.AddDomain<ObservationDomain, SourceObservation>();
        services.AddRepository<FacebookPollProgress>(FacebookPollProgress.Table);
        services.AddDomain<PollDomain, FacebookPollProgress>();
        services.AddTransient<SourceTracking>();
        services.AddFacebookSocialFeed(FacebookPageProvider.ScrapeCreators, "synthetic");
        services.AddHttpClient(typeof(IFacebookPageReader).FullName!)
            .AddHttpMessageHandler(sp => sp.GetRequiredService<Fixture>());

        EdgeRoutes routes = new("test", [new DirectRoute(page.Source, "pages", ["no-send"])]);
        List<byte[]> captured = [];
        for (int pass = 1; pass <= 2; pass++)
        {
            // Each provider has fresh repositories, domains and Page reader.
            var fixture = new Fixture(album.Photos, pass == 2);
            Stage = pass == 1 ? "page capture" : "page repeat";
            services.Replace(ServiceDescriptor.Singleton(fixture));
            await using var host = services.BuildServiceProvider();
            var poller = new PagePoller(host.GetRequiredService<ISocialFeedReader>(), routes,
                new ImageWriter(album), host.GetRequiredService<SourceTracking>(), (command, _) =>
                {
                    captured.Add(JsonSerializer.SerializeToUtf8Bytes(command));
                    return Task.CompletedTask;
                }, new Clock(page.WatchStartUtc.AddMinutes(pass)));
            var result = await poller.PollAsync(page, 2, token);
            Require(result == (pass == 1 ? new PagePollResult(2, 1, 0, 0, 0) : new PagePollResult(1, 0, 1, 0, 0)));
            Require(fixture.Downloads == (pass == 1 ? 2 : 0) && captured.Count == 1);
        }

        Stage = "page readback";
        await using (var verify = services.BuildServiceProvider())
        {
            var tracking = verify.GetRequiredService<SourceTracking>();
            Require(await tracking.LastCompletedAsync(page.Source, token) == page.WatchStartUtc.AddMinutes(2));
            Require(await tracking.WasObservedAsync(page.Source, PostId, token));
        }
        var command = JsonSerializer.Deserialize<DispatchPostCommand>(captured.Single())!;
        RelayPost post = command.Post;
        Require(command.RouteId == "pages" && command.ConfigurationVersion == "test");
        Require(post.Source == page.Source && post.ProviderPostId == PostId && post.CreatedAt == page.WatchStartUtc
            && post.Text == Caption && post.Media.Count == 2 && command.Destinations.Single().DestinationId == "no-send");
        ImageReader images = new(album);
        for (int i = 0; i < album.Photos.Length; i++)
        {
            byte[] read = await images.ReadAsync(post.Media[i], token);
            Require(post.Media[i].ContentType == "image/png" && album.Photos[i].AsSpan().SequenceEqual(read));
        }

        Stage = "page cleanup";
        await rows.RemoveAsync(token);
        await album.RemoveAsync(token);
        return await rows.AbsentAsync(token) & await album.AbsentAsync(token);
    }

    private sealed class Clock(DateTimeOffset now) : TimeProvider
    {
        public override DateTimeOffset GetUtcNow() => now;
    }

    private sealed class Fixture(byte[][] photos, bool repeat) : DelegatingHandler
    {
        internal int Downloads { get; private set; }

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Uri uri = request.RequestUri!;
            if (uri.Host == "photos.fbcdn.net")
            {
                Require(!repeat && uri.AbsolutePath == (Downloads == 0 ? "/red" : "/blue"));
                var data = new ByteArrayContent(photos[Downloads++]);
                data.Headers.ContentType = new("image/png");
                return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK) { Content = data });
            }

            Require(uri.Host == "api.scrapecreators.com" && uri.AbsolutePath == "/v1/facebook/profile/posts"
                && uri.Query.StartsWith("?pageId=125", StringComparison.Ordinal));
            var author = new { id = "125" };
            var post = new
            {
                author, id = PostId, parent_publication_time = "2025-01-01T00:00:00Z", url = Address,
                text = Caption, images = new[] { "https://photos.fbcdn.net/red", "https://photos.fbcdn.net/blue" }
            };
            bool next = uri.Query.Contains("cursor=", StringComparison.Ordinal);
            object payload = (uri.AbsolutePath, repeat, next) switch
            {
                ("/v1/facebook/profile/posts", true, false) => new { success = true, posts = new[] { post }, cursor = "stop" },
                ("/v1/facebook/profile/posts", false, true) => new { success = true, posts = new object[]
                {
                    post,
                    new { author, id = "early", parent_publication_time = "2024-12-31T23:59:59Z",
                        url = Address, text = "outside start" }
                } },
                ("/v1/facebook/profile/posts", false, false) => new { success = true, cursor = "next",
                    posts = new[] { new { author = new { id = "other" } } } },
                _ => throw new InvalidDataException()
            };
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK) { Content = JsonContent.Create(payload) });
        }
    }
}
