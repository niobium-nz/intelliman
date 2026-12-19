// IM-112 (#18). Opt-in synthetic processes under the isolated Mac and CI runners.
using System.Net;
using System.Net.Http.Json;
using System.Net.Sockets;
using System.Text.Json;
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

    private sealed class TableFault(bool loseResponse, Func<Task> onDelete) : Azure.Core.Pipeline.HttpPipelinePolicy
    {
        public int Inserts { get; private set; }
        public int Deletes { get; private set; }

        public override void Process(Azure.Core.HttpMessage message, ReadOnlyMemory<Azure.Core.Pipeline.HttpPipelinePolicy> pipeline)
            => throw new InvalidOperationException();

        public override async ValueTask ProcessAsync(Azure.Core.HttpMessage message,
            ReadOnlyMemory<Azure.Core.Pipeline.HttpPipelinePolicy> pipeline)
        {
            var method = message.Request.Method;
            if (method == Azure.Core.RequestMethod.Delete)
            {
                Deletes++;
                await onDelete();
            }
            await ProcessNextAsync(message, pipeline);
            if (method == Azure.Core.RequestMethod.Post)
            {
                Inserts++;
                if (loseResponse)
                {
                    throw new IOException();
                }
            }
        }
    }

    public static async Task CheckInterruptedAsync(bool loseResponse)
    {
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(30));
        var id = Guid.NewGuid();
        var prefix = "TEST_EDGE_" + id.ToString("N");
        var table = Tables.GetTableClient(SourceObservation.Table);
        // Inject a lost response after a committed insert, or a concurrent edit just before deletion.
        var fault = new TableFault(loseResponse, async () =>
        {
            var row = (await table.GetEntityAsync<TableEntity>(prefix, "probe")).Value;
            row["Marker"] = "changed";
            await table.UpdateEntityAsync(row, row.ETag);
        });
        var options = new TableClientOptions { Retry = { MaxRetries = 0 } };
        options.AddPolicy(fault, Azure.Core.HttpPipelinePosition.PerRetry);
        var client = new TableServiceClient(Tables.Uri, new TableSharedKeyCredential(Account, Value), options);
        var check = new EdgeStorageCheck.StorageCheck(client, Media, id);
        if (loseResponse)
        {
            await Assert.ThrowsExactlyAsync<IOException>(() => check.RunAsync(false, TextWriter.Null, deadline.Token));
            Assert.AreEqual(SourceObservation.Table + " insert", check.Stage);
        }
        else
        {
            var error = await Assert.ThrowsExactlyAsync<Azure.RequestFailedException>(() => check.RunAsync(false, TextWriter.Null, deadline.Token));
            Assert.AreEqual(412, error.Status);
            Assert.AreEqual(SourceObservation.Table + " cleanup", check.Stage);
        }
        using var output = new StringWriter();
        await check.RunAsync(true, output, deadline.Token);
        Assert.AreEqual($"{SourceObservation.Table} present\n{FacebookPollProgress.Table} absent\nmedia absent\n", output.ToString());
        Assert.AreEqual(1, fault.Inserts);
        Assert.AreEqual(loseResponse ? 0 : 1, fault.Deletes);
        var remaining = (await table.GetEntityAsync<TableEntity>(prefix, "probe")).Value;
        if (!loseResponse)
        {
            Assert.AreEqual("changed", remaining.GetString("Marker"));
        }
        await table.DeleteEntityAsync(prefix, "probe", remaining.ETag);
        await Count(0, 0, 0);
    }

    public static async Task CheckLostDeleteAsync(bool table)
    {
        // Close the connection after accepting the DELETE. Count actual HTTP requests,
        // including retries below the Azure SDK pipeline, without logging headers or paths.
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
                    var first = await input.ReadLineAsync(token);
                    if (first == null)
                    {
                        continue;
                    }
                    Assert.IsTrue(first.StartsWith("DELETE ", StringComparison.Ordinal));
                    while (await input.ReadLineAsync(token) is { Length: > 0 }) { }
                    received++;
                }
            }
            catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        }

        var listener = DropResponses();
        var url = new Uri($"http://{server.LocalEndpoint}/{Account}");
        var tag = new Azure.ETag("\"version\"");
        using var transport = EdgeStorageCheck.Program.CreateTransport();
        try
        {
            if (table)
            {
                var client = new TableServiceClient(url, new TableSharedKeyCredential(Account, Value),
                    new TableClientOptions { Retry = { MaxRetries = 0 }, Transport = transport });
                var target = client.GetTableClient(SourceObservation.Table);
                await Assert.ThrowsExactlyAsync<Azure.RequestFailedException>(() =>
                    target.DeleteEntityAsync("TEST_EDGE_probe", "probe", tag, token));
            }
            else
            {
                var client = new BlobServiceClient(url, new StorageSharedKeyCredential(Account, Value),
                    new BlobClientOptions { Retry = { MaxRetries = 0 }, Transport = transport });
                var blob = client.GetBlobContainerClient(MediaReference.Container).GetBlobClient("TEST_EDGE_probe/probe");
                await Assert.ThrowsExactlyAsync<Azure.RequestFailedException>(() =>
                    blob.DeleteAsync(conditions: new() { IfMatch = tag }, cancellationToken: token));
            }
            Assert.IsFalse(token.IsCancellationRequested);
        }
        finally
        {
            await deadline.CancelAsync();
            await listener;
        }
        Assert.AreEqual(1, received);
    }

    public static async Task CheckStorageAsync()
    {
        using var transport = EdgeStorageCheck.Program.CreateTransport();
        var tables = new TableServiceClient(Tables.Uri, new TableSharedKeyCredential(Account, Value),
            new TableClientOptions { Retry = { MaxRetries = 0 }, Transport = transport });
        var media = new BlobContainerClient(Media.Uri, new StorageSharedKeyCredential(Account, Value),
            new BlobClientOptions { Retry = { MaxRetries = 0 }, Transport = transport });
        var id = Guid.NewGuid();
        var check = new EdgeStorageCheck.StorageCheck(tables, media, id);
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(30));

        async Task Run(bool inspect, string observations, string pages, string images)
        {
            using var output = new StringWriter();
            await check.RunAsync(inspect, output, deadline.Token);
            Assert.AreEqual($"{SourceObservation.Table} {observations}\n{FacebookPollProgress.Table} {pages}\nmedia {images}\n", output.ToString());
        }

        await Run(true, "absent", "absent", "absent");
        await Run(false, "verified", "verified", "verified");
        await Run(true, "absent", "absent", "absent");
        await Count(0, 0, 0);

        // Inspect must not mutate anything. A collision must stop the run before overwriting.
        var prefix = "TEST_EDGE_" + id.ToString("N");
        var table = tables.GetTableClient(SourceObservation.Table);
        var row = await table.AddEntityAsync(new TableEntity(prefix, "probe") { ["Marker"] = "other" });
        var blob = media.GetBlobClient(prefix + "/probe");
        var other = await blob.UploadAsync(BinaryData.FromString("other"));
        await Run(true, "present", "absent", "present");
        await Assert.ThrowsExactlyAsync<InvalidDataException>(() => check.RunAsync(false, TextWriter.Null, deadline.Token));
        Assert.AreEqual(SourceObservation.Table + " lookup", check.Stage);
        await table.DeleteEntityAsync(prefix, "probe", row.Headers.ETag!.Value);
        await Assert.ThrowsExactlyAsync<InvalidDataException>(() => check.RunAsync(false, TextWriter.Null, deadline.Token));
        Assert.AreEqual("media lookup", check.Stage);
        await Run(true, "absent", "absent", "present");
        await blob.DeleteAsync(conditions: new() { IfMatch = other.Value.ETag });
        await Count(0, 0, 0);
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
    // The real Azure.Identity library reads the temporary file and builds the token request.
    // The innermost handler is a fixture with no network transport.
    private sealed class ExchangeFixture(Guid tenant, Guid client, string scope, string assertion, bool declined)
        : HttpMessageHandler
    {
        public int Calls { get; private set; }
        public bool Matched { get; private set; }

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Calls++;
            string data = await request.Content!.ReadAsStringAsync(token);
            var form = data.Split('&').Select(part => part.Split('=', 2))
                .ToDictionary(parts => WebUtility.UrlDecode(parts[0]), parts => WebUtility.UrlDecode(parts[1]));
            Matched = request.Method == HttpMethod.Post
                && request.RequestUri?.GetLeftPart(UriPartial.Path) == $"https://login.microsoftonline.com/{tenant:D}/oauth2/v2.0/token"
                && form["client_id"] == client.ToString("D") && form["client_assertion"] == assertion
                && form["scope"] == scope && form["grant_type"] == "client_credentials"
                && form["client_assertion_type"] == "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
                && !form.ContainsKey("client_secret");
            return declined
                ? new HttpResponseMessage(HttpStatusCode.BadRequest) { Content = JsonContent.Create(new { error = "invalid_client" }) }
                : new HttpResponseMessage(HttpStatusCode.OK)
                {
                    Content = JsonContent.Create(new { token_type = "Bearer", expires_in = 3600, access_token = "synthetic" }),
                };
        }
    }

    // Exercise the released storage clients with a synthetic bearer token and
    // no network transport, including the read-only path after an interruption.
    private sealed class StorageInspectionFixture(Guid id) : HttpMessageHandler
    {
        public int Calls { get; private set; }

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            var target = Calls++ switch
            {
                0 => SourceObservation.Table,
                1 => FacebookPollProgress.Table,
                2 => MediaReference.Container,
                _ => throw new InvalidDataException(),
            };
            bool blob = target == MediaReference.Container;
            string service = blob ? "blob" : "table";
            Assert.AreEqual(blob ? HttpMethod.Head : HttpMethod.Get, request.Method);
            Assert.AreEqual("Bearer synthetic", request.Headers.Authorization?.ToString());
            Assert.AreEqual($"https://intellimanstdtest.{service}.core.windows.net", request.RequestUri!.GetLeftPart(UriPartial.Authority));
            string path = Uri.UnescapeDataString(request.RequestUri.AbsolutePath);
            Assert.StartsWith("/" + target, path);
            Assert.Contains("TEST_EDGE_" + id.ToString("N"), path);
            Assert.Contains("probe", path);
            var response = new HttpResponseMessage(HttpStatusCode.NotFound);
            if (blob)
            {
                response.Headers.Add("x-ms-error-code", "BlobNotFound");
            }
            else
            {
                response.Content = new StringContent(
                    """{"odata.error":{"code":"ResourceNotFound","message":{"lang":"en-US","value":"No synthetic row."}}}""",
                    System.Text.Encoding.UTF8, "application/json");
            }
            return Task.FromResult(response);
        }
    }

    private sealed class StorageChallenge(Guid tenant, HttpMethod method) : HttpMessageHandler
    {
        public int Calls { get; private set; }

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Calls++;
            Assert.AreEqual(method, request.Method);
            Assert.AreEqual("Bearer synthetic", request.Headers.Authorization?.ToString());
            var response = new HttpResponseMessage(HttpStatusCode.Unauthorized);
            response.Headers.TryAddWithoutValidation("WWW-Authenticate",
                $"Bearer authorization_uri=\"https://login.microsoftonline.com/{tenant:D}/oauth2/authorize\", resource_id=\"https://storage.azure.com\"");
            return Task.FromResult(response);
        }
    }

    private static async Task ChallengeStorageAsync(Azure.Core.TokenCredential credential, Guid tenant, CancellationToken token)
    {
        foreach (var method in new[] { HttpMethod.Put, HttpMethod.Delete })
        {
            using var challenge = new StorageChallenge(tenant, method);
            using var transport = EdgeStorageCheck.Program.CreateTransport(challenge);
            BlobServiceClient client = new(new Uri("https://intellimanstdtest.blob.core.windows.net"), credential,
                new BlobClientOptions { Retry = { MaxRetries = 0 }, Transport = transport });
            var blob = client.GetBlobContainerClient(MediaReference.Container).GetBlobClient("TEST_EDGE_probe/probe");
            Task Attempt() => method == HttpMethod.Put
                ? blob.UploadAsync(BinaryData.FromBytes(new byte[32]), cancellationToken: token)
                : blob.DeleteAsync(cancellationToken: token);
            await Assert.ThrowsExactlyAsync<InvalidDataException>(Attempt);
            Assert.AreEqual(1, challenge.Calls, method.Method);
        }
    }

    private static async Task InspectWithStorageCredentialAsync(CancellationToken cancellation)
    {
        Guid tenant = Guid.NewGuid();
        Guid client = Guid.NewGuid();
        string assertion = $"opaque.{Guid.NewGuid():N}.fixture";
        long now = DateTimeOffset.UtcNow.ToUnixTimeSeconds();
        using var input = new MemoryStream(System.Text.Encoding.ASCII.GetBytes(
            $"{tenant:D}\n{client:D}\n{now - 1}\n{now + 120}\n{assertion}"));
        using var shortInput = new MemoryStream(System.Text.Encoding.ASCII.GetBytes(
            $"{tenant:D}\n{client:D}\n{now - 1}\n{now + 30}\n{assertion}"));
        using var shortIdentity = new ExchangeFixture(tenant, client, "https://storage.azure.com/.default", assertion, false);
        await Assert.ThrowsExactlyAsync<InvalidDataException>(() =>
            EdgeStorageCheck.EdgeSignIn.StorageAsync(shortInput, shortIdentity, cancellation));
        Assert.AreEqual(1, shortIdentity.Calls);
        using var identity = new ExchangeFixture(tenant, client, "https://storage.azure.com/.default", assertion, false);
        var credential = await EdgeStorageCheck.EdgeSignIn.StorageAsync(input, identity, cancellation);
        Guid id = Guid.NewGuid();
        using var fixture = new StorageInspectionFixture(id);
        using var transport = new Azure.Core.Pipeline.HttpClientTransport(fixture);
        var check = EdgeStorageCheck.Program.CreateCheck(credential, transport, id);
        using var output = new StringWriter();
        await check.RunAsync(true, output, cancellation);
        Assert.AreEqual("SourceObservations absent\nFacebookPollProgress absent\nmedia absent\n", output.ToString());
        Assert.AreEqual(3, fixture.Calls);
        Assert.ThrowsExactly<InvalidDataException>(() =>
            credential.GetToken(new Azure.Core.TokenRequestContext(["https://servicebus.azure.net/.default"]), cancellation));
        await ChallengeStorageAsync(credential, tenant, cancellation);
        Assert.IsTrue(identity.Matched);
        Assert.AreEqual(1, identity.Calls);
    }

    [TestMethod]
    public async Task IsolatedRelaySignIn()
    {
        RelayLab.RequireIsolation();
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(25));
        foreach (var (role, scope) in new[] { ("storage", "https://storage.azure.com/.default"),
                                              ("publisher", "https://servicebus.azure.net/.default") })
        {
            Guid tenant = Guid.NewGuid();
            Guid client = Guid.NewGuid();
            long clock = DateTimeOffset.UtcNow.ToUnixTimeSeconds();
            foreach (string invalid in new[]
            {
                $"{clock - 60}\n{clock}\na.b.c",
                $"{clock + 60}\n{clock + 120}\na.b.c",
                $"{clock}\n{clock + 60}\na.b.c\nextra",
                $"{clock}\n{clock + 60}\na.b.{new string('x', 32765)}",
            })
            {
                using var input = new MemoryStream(System.Text.Encoding.ASCII.GetBytes(
                    $"{tenant:D}\n{client:D}\n{invalid}"));
                using var fixture = new ExchangeFixture(tenant, client, scope, "a.b.c", false);
                await Assert.ThrowsExactlyAsync<InvalidDataException>(() =>
                    EdgeStorageCheck.EdgeSignIn.CheckAsync(role, input, fixture, deadline.Token));
                Assert.AreEqual(0, fixture.Calls);
            }
            foreach (bool declined in new[] { false, true })
            {
                string assertion = $"opaque.{Guid.NewGuid():N}.fixture";
                long now = DateTimeOffset.UtcNow.ToUnixTimeSeconds();
                using var input = new MemoryStream(System.Text.Encoding.ASCII.GetBytes(
                    $"{tenant:D}\n{client:D}\n{now - 1}\n{now + 60}\n{assertion}"));
                using var fixture = new ExchangeFixture(tenant, client, scope, assertion, declined);
                Task Exchange() => EdgeStorageCheck.EdgeSignIn.CheckAsync(role, input, fixture, deadline.Token);
                if (declined)
                {
                    await Assert.ThrowsAsync<Azure.Identity.AuthenticationFailedException>(Exchange);
                }
                else
                {
                    await Exchange();
                }
                Assert.AreEqual(1, fixture.Calls);
                Assert.IsTrue(fixture.Matched);
            }
        }
        await InspectWithStorageCredentialAsync(deadline.Token);
        File.WriteAllText("/tmp/exchange.done", "1");
    }

    [TestMethod]
    public async Task IsolatedRelayStorage()
    {
        RelayLab.RequireIsolation();
        await RelayLab.Initialize();
        await RelayLab.CheckStorageAsync();
        await RelayLab.CheckInterruptedAsync(loseResponse: true);
        await RelayLab.CheckInterruptedAsync(loseResponse: false);
        await RelayLab.CheckLostDeleteAsync(table: true);
        await RelayLab.CheckLostDeleteAsync(table: false);
        File.WriteAllText("/tmp/storage.done", "1");
    }

    [TestMethod]
    public async Task IsolatedRelayReader()
    {
        RelayLab.RequireIsolation();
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
        var checkpoint = await app.Services.GetRequiredService<SourceTracking>().LastCompletedAsync(Selection.Source, deadline.Token);
        Assert.IsNotNull(checkpoint);
        File.WriteAllText("/tmp/pages.done", JsonSerializer.Serialize(checkpoint));
    }

    private sealed class NextPage : DelegatingHandler
    {
        public int Photos { get; private set; }

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Uri uri = request.RequestUri!;
            if (uri.Host == "photos.fbcdn.net")
            {
                // Fetching the previous album would indicate lost source observations.
                Assert.AreEqual("/fresh", uri.AbsolutePath);
                Photos++;
                ByteArrayContent image = new([255, 216, 255, 3]);
                image.Headers.ContentType = new("image/jpeg");
                return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK) { Content = image });
            }

            Assert.AreEqual("api.scrapecreators.com", uri.Host);
            var author = new { id = "125" };
            object payload = uri.AbsolutePath.EndsWith("/profile", StringComparison.Ordinal)
                ? new { success = true, id = "125", isBusinessPageActive = true, url = Page }
                : new { success = true, posts = new[] {
                    new { author, id = "fresh", parent_publication_time = "2025-01-02T00:00:00Z", url = Page,
                        text = "after restart 🌿", images = new[] { "https://photos.fbcdn.net/fresh" } },
                    new { author, id = "album", parent_publication_time = "2025-01-01T00:00:00Z", url = Page,
                        text = "caption 🌿", images = new[] { "https://photos.fbcdn.net/a", "https://photos.fbcdn.net/b" } }
                } };
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK) { Content = JsonContent.Create(payload) });
        }
    }

    [TestMethod]
    public async Task IsolatedRelayNextPage()
    {
        RelayLab.RequireIsolation();
        DateTimeOffset previous = JsonSerializer.Deserialize<DateTimeOffset>(File.ReadAllText("/tmp/pages.done"));
        Assert.AreNotEqual(default, previous);
        await RelayLab.Count(4, 1, 3);
        var settings = Settings();
        RelayLab.Profile(settings, "FacebookPage:pages");
        using var provider = new NextPage();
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
        while (true)
        {
            await using var scope = app.Services.CreateAsyncScope();
            var tracking = scope.ServiceProvider.GetRequiredService<SourceTracking>();
            var completed = await tracking.LastCompletedAsync(Selection.Source, deadline.Token);
            Assert.IsTrue(completed >= previous);
            if (completed > previous)
            {
                Assert.IsTrue(await tracking.WasObservedAsync(Selection.Source, "album", deadline.Token));
                Assert.IsTrue(await tracking.WasObservedAsync(Selection.Source, "fresh", deadline.Token));
                break;
            }
            await Task.Delay(150, deadline.Token);
        }
        Assert.AreEqual(1, provider.Photos);
        await RelayLab.Count(5, 1, 4);
        File.WriteAllText("/tmp/nextpage.done", "1");
    }
}

public sealed partial class DirectDispatchTests
{
    [TestMethod]
    public Task IsolatedRelayDispatch() => CheckRelayAsync(false);

    [TestMethod]
    public Task IsolatedRelayNextDispatch() => CheckRelayAsync(true);

    private static async Task CheckRelayAsync(bool resumed)
    {
        RelayLab.RequireIsolation();
        string folder = resumed ? "/tmp/resumed/" : "/tmp/initial/";
        var settings = Settings();
        RelayLab.Profile(settings, null);
        await using var factory = new ScaffoldServerFactory("Production", settings);
        await using var app = factory.WithWebHostBuilder(b => b.ConfigureServices(s => RelayLab.Configure(s, consumer: true)));
        app.UseKestrel(o => o.Listen(IPAddress.Loopback, 5740));
        using var client = app.CreateClient();
        Assert.IsNull(app.Services.GetService<IWahaReader>());
        Assert.IsNull(app.Services.GetService<IFacebookPageReader>());
        Assert.AreEqual(HttpStatusCode.OK, (await client.GetAsync("/dapr/subscribe")).StatusCode);
        File.WriteAllText(folder + "dispatch.up", "1");
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(32));
        while (!File.Exists(folder + "queue-drained"))
        {
            await Task.Delay(150, deadline.Token);
        }

        // The controller requires this cycle's full settlement before writing the signal.
        var receipts = JsonSerializer.Deserialize<JsonElement[]>(File.ReadAllText(folder + "receipts.json"))!;
        Assert.HasCount(resumed ? 2 : 8, receipts);
        foreach (var group in new[] { "333@g.us", "444@g.us" })
        {
            var sends = receipts.Where(x => x.GetProperty("chatId").GetString() == group).ToList();
            if (resumed)
            {
                var photo = sends.Single();
                Assert.AreEqual("after restart 🌿", photo.GetProperty("caption").GetString());
                CollectionAssert.AreEqual(new byte[] { 255, 216, 255, 3 },
                    photo.GetProperty("file").GetProperty("data").GetBytesFromBase64());
                continue;
            }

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
        await RelayLab.Count(resumed ? 5 : 4, 1, resumed ? 4 : 3);
        File.WriteAllText(folder + "dispatch.done", resumed ? "2" : "8");
    }
}