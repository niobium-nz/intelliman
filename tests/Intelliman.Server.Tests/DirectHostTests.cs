using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Azure.Core.Pipeline;
using Azure.Data.Tables;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Microsoft.AspNetCore.Hosting;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Options;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Niobium;
using Niobium.Database.StorageTable;
using Niobium.File;
using Niobium.File.Blob;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class DirectHostTests
{
    private const string Media = "https://exampletest.blob.core.windows.net";
    private const string Table = "https://exampletest.table.core.windows.net";

    private static Dictionary<string, string?> Settings(string role = "Edge") => new()
    {
        ["Intelliman:Role"] = role,
        ["Intelliman:Environment"] = "TEST",
        ["Intelliman:Direct:Enabled"] = "true",
        ["Intelliman:Storage:Media"] = Media,
        ["Intelliman:Storage:ApplicationState"] = Table,
        ["Intelliman:ConfigurationVersion"] = "v1",
        ["Intelliman:Watchers:FacebookPage:Enabled"] = "true",
        ["Intelliman:Routes:FacebookPage:pages:SourceId"] = "page",
        ["Intelliman:Routes:FacebookPage:pages:Destinations:0"] = "north"
    };

    [TestMethod]
    [DataRow(true, false)]
    [DataRow(false, true)]
    [DataRow(true, true)]
    public async Task EdgeLoadsOnlyEnabledRoutes(bool facebook, bool whatsApp)
    {
        Dictionary<string, string?> settings = Settings();
        if (!facebook)
        {
            settings["Intelliman:Watchers:FacebookPage:Enabled"] = "false";
            settings["Intelliman:Routes:FacebookPage:pages:Destinations:0"] = "";
            settings["Intelliman:Watchers:FacebookPage:AccessMode"] = "ignored";
        }

        if (whatsApp)
        {
            settings["Intelliman:Watchers:WhatsApp:Enabled"] = "true";
            settings["Intelliman:Routes:WhatsApp:groups:SourceId"] = "reader";
            settings["Intelliman:Routes:WhatsApp:groups:Destinations:0"] = "south";
        }

        await using ScaffoldServerFactory host = new("Development", settings);
        using HttpClient client = host.CreateClient();
        JsonElement diagnostic = await client.GetFromJsonAsync<JsonElement>("/scaffold");
        Assert.AreEqual("Direct", diagnostic.GetProperty("stage").GetString());
        Assert.AreEqual(HttpStatusCode.NotFound, (await client.GetAsync("/operator/whatsapp/sender")).StatusCode);
        IServiceProvider services = host.Services;
        Assert.IsNull(services.GetService<SenderDestinations>());
        Assert.IsNull(services.GetService<ImageReader>());
        Assert.IsNotNull(services.GetRequiredService<ImageWriter>());
        Assert.AreEqual("Niobium.File.Blob", services.GetRequiredService<IFileService>().GetType().Assembly.GetName().Name);
        Assert.AreEqual(Media, services.GetRequiredService<IOptions<StorageBlobOptions>>().Value.FullyQualifiedDomainName);
        Assert.IsNull(services.GetRequiredService<IOptions<StorageBlobOptions>>().Value.MaximumDownloadBytes);
        Assert.AreEqual(Table, services.GetRequiredService<IOptions<StorageTableOptions>>().Value.FullyQualifiedDomainName);
        Assert.IsNotNull(services.GetRequiredService<SourceTracking>());
        CloudTableRepository<SourceObservation> repo = (CloudTableRepository<SourceObservation>)services.GetRequiredService<IRepository<SourceObservation>>();
        Assert.AreEqual("SourceObservations", repo.TableName);
        EdgeRoutes routes = services.GetRequiredService<EdgeRoutes>();
        if (facebook)
        {
            Assert.AreEqual("north", routes.Route(Post()).Destinations.Single().DestinationId);
        }

        if (whatsApp)
        {
            Assert.AreEqual("south", routes.Route(Post(new(SourceKind.WhatsApp, "reader"))).Destinations.Single().DestinationId);
        }
    }

    [TestMethod]
    public async Task DispatcherHasNoEdgeDependencies()
    {
        Dictionary<string, string?> settings = new()
        {
            ["Intelliman:Role"] = "Dispatcher",
            ["Intelliman:Direct:Enabled"] = "true",
            ["Intelliman:Watchers:WhatsApp:Enabled"] = "invalid",
            ["Intelliman:Storage:ApplicationState"] = "invalid",
            ["Intelliman:Storage:Media"] = Media,
            ["Intelliman:WhatsApp:AccountAlias"] = "sender",
            ["Intelliman:Destinations:north:GroupId"] = "100@g.us"
        };
        await using ScaffoldServerFactory host = new("Staging", settings);
        using HttpClient client = host.CreateClient();
        Assert.AreEqual(HttpStatusCode.OK, (await client.GetAsync("/health")).StatusCode);
        IServiceProvider services = host.Services;
        Assert.IsNull(services.GetService<SourceTracking>());
        Assert.IsNull(services.GetService<EdgeRoutes>());
        Assert.IsNull(services.GetService<IRepository<SourceObservation>>());
        Assert.IsNull(services.GetService<ImageWriter>());
        Assert.IsNotNull(services.GetRequiredService<ImageReader>());
        Assert.AreEqual("sender", services.GetRequiredService<SenderDestinations>().AccountAlias);
        Assert.AreEqual(MediaReference.MaximumBytes, services.GetRequiredService<IOptions<StorageBlobOptions>>().Value.MaximumDownloadBytes);
    }

    [TestMethod]
    [DataRow("Role", "Preprocessor")]
    [DataRow("SenderSignIn:Enabled", "true")]
    [DataRow("OperatorProbe:Enabled", "true")]
    [DataRow("DirectProbe:Enabled", "true")]
    [DataRow("StartupProbeRunId", "other")]
    [DataRow("TransportProbeRunId", "other")]
    [DataRow("Watchers:FacebookPage:Enabled", "false")]
    [DataRow("Watchers:WhatsApp:Enabled", "true")]
    [DataRow("Storage:ApplicationState", "http://localhost")]
    [DataRow("Storage:Media", Media + "/?sig=forbidden")]
    public async Task MixedOrIncompleteProfilesFailClosed(string key, string value)
    {
        Dictionary<string, string?> settings = Settings();
        settings["Intelliman:" + key] = value;
        await using ScaffoldServerFactory host = new("Development", settings);
        Assert.Throws<InvalidOperationException>(() => host.CreateClient());
    }

    private static RelayPost Post(SourceIdentity? source = null)
        => new(source ?? new(SourceKind.FacebookPage, "page"), "opaque/#", DateTimeOffset.UnixEpoch,
            DateTimeOffset.UnixEpoch.AddDays(1), "caption", []);

    [TestMethod]
    public async Task NiobiumAndAzureTableSerializationRoundTripAcrossScopes()
    {
        using TableTransport table = new();
        await using ScaffoldServerFactory factory = new("Staging", Settings());
        await using var host = factory.WithWebHostBuilder(b => b.ConfigureServices(s =>
            s.AddSingleton<IAzureTableClientFactory>(table)));
        RelayPost post = Post();
        CancellationToken token = CancellationToken.None;
        SourceTracking writer = host.Services.GetRequiredService<SourceTracking>();
        Assert.IsFalse(await writer.WasObservedAsync(post, token));
        Assert.IsNull(await writer.LastCompletedAsync(post.Source, token));
        await writer.RecordAsync(post, token);
        await writer.CompleteAsync(post.Source, post.ObservedAt, token);
        SourceTracking reader = host.Services.GetRequiredService<SourceTracking>();
        Assert.IsTrue(await reader.WasObservedAsync(post, token));
        Assert.AreEqual(post.ObservedAt, await reader.LastCompletedAsync(post.Source, token));
        await Assert.ThrowsAsync<ArgumentOutOfRangeException>(() => reader.CompleteAsync(post.Source, post.CreatedAt, token));
        Assert.AreEqual(2, table.Count);
    }

    // Exercise the actual domain, repository and SDK mapping. No credential chain or network.
    internal sealed class TableTransport(string account = "exampletest") : HttpMessageHandler, IAzureTableClientFactory
    {
        private readonly System.Collections.Concurrent.ConcurrentDictionary<string, string> rows = new();
        private int clientRequests;
        public int Count => rows.Count;
        public int ClientRequests => Volatile.Read(ref clientRequests);

        public Task<TableServiceClient> CreateClientAsync(IEnumerable<DatabasePermissions> permissions,
            string table, string? partition = null, CancellationToken cancellationToken = default)
        {
            Interlocked.Increment(ref clientRequests);
            Assert.IsTrue(table is "SourceObservations" or "FacebookPollProgress");
            return Task.FromResult(new TableServiceClient(new Uri($"https://{account}.table.core.windows.net"), new TableSharedKeyCredential(account, Convert.ToBase64String(new byte[32])),
                new TableClientOptions { Transport = new HttpClientTransport(new HttpClient(this, false)) }));
        }

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Assert.AreEqual($"{account}.table.core.windows.net",request.RequestUri!.Host);
            string path = request.RequestUri.AbsolutePath;
            if (request.Method == HttpMethod.Get)
            {
                return rows.TryGetValue(path, out string? json)
                    ? new HttpResponseMessage(HttpStatusCode.OK) { Content = new StringContent(json, null, "application/json") }
                    : new HttpResponseMessage(HttpStatusCode.NotFound);
            }

            string body = await request.Content!.ReadAsStringAsync(token);
            Assert.Contains("PartitionKey", body);
            Assert.Contains("RowKey", body);
            Assert.DoesNotContain("caption", body);
            Assert.DoesNotContain("opaque", body);
            rows[path] = body;
            return new HttpResponseMessage(HttpStatusCode.NoContent);
        }
    }

    // A forward-only stream with short reads; Length/Position cannot be consulted.
    private sealed class FragmentedImage(byte[] bytes) : Stream
    {
        public int Consumed { get; private set; }
        public bool Closed { get; private set; }
        public override bool CanRead => true;
        public override bool CanSeek => false;
        public override bool CanWrite => false;
        public override long Length => throw new NotSupportedException();
        public override long Position { get => throw new NotSupportedException(); set => throw new NotSupportedException(); }
        public override ValueTask<int> ReadAsync(Memory<byte> destination, CancellationToken token = default)
        {
            token.ThrowIfCancellationRequested();
            int count = Math.Min(Math.Min(destination.Length, 12345), bytes.Length - Consumed);
            bytes.AsMemory(Consumed, count).CopyTo(destination);
            Consumed += count;
            return ValueTask.FromResult(count);
        }

        protected override void Dispose(bool disposing) { Closed = true; base.Dispose(disposing); }
        public override int Read(byte[] buffer, int offset, int count) => throw new NotSupportedException();
        public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
        public override void SetLength(long value) => throw new NotSupportedException();
        public override void Write(byte[] buffer, int offset, int count) => throw new NotSupportedException();
        public override void Flush() => throw new NotSupportedException();
    }

    private sealed class ChangedLength(byte[] data, int reportedLength) : MemoryStream(data)
    {
        public override long Length => reportedLength;
    }

    [TestMethod]
    public async Task SeekableImageMustMatchItsRemainingLength()
    {
        byte[] data = [255, 216, 255, 4];
        MediaReference reference = MediaReference.Create("image/jpeg", data);
        MemoryStream offset = new([0, .. data]) { Position = 1 };
        CollectionAssert.AreEqual(data, await new ImageReader(new MemoryFiles(read: () => offset)).ReadAsync(reference, default));

        await Assert.ThrowsAsync<EndOfStreamException>(() =>
            new ImageReader(new MemoryFiles(read: () => new ChangedLength(data, 5))).ReadAsync(reference, default));
        await Assert.ThrowsAsync<InvalidDataException>(() =>
            new ImageReader(new MemoryFiles(read: () => new ChangedLength(data, 3))).ReadAsync(reference, default));
    }

    [TestMethod]
    public async Task DispatchImageLimitAppliesDuringReadAndAcceptsExactLimit()
    {
        byte[] data = new byte[MediaReference.MaximumBytes + 15];
        data[0] = 255;
        data[1] = 216;
        data[2] = 255;
        byte[] valid = data[..MediaReference.MaximumBytes];
        MediaReference reference = MediaReference.Create("image/jpeg", valid);

        FragmentedImage good = new(valid);
        CollectionAssert.AreEqual(valid, await new ImageReader(new MemoryFiles(read: () => good)).ReadAsync(reference, default));
        Assert.IsTrue(good.Closed);

        FragmentedImage oversized = new(data);
        await Assert.ThrowsAsync<InvalidDataException>(() =>
            new ImageReader(new MemoryFiles(read: () => oversized)).ReadAsync(reference, default));
        Assert.AreEqual(MediaReference.MaximumBytes + 1, oversized.Consumed);
        Assert.IsTrue(oversized.Closed);

        MemoryStream known = new(data, writable: false);
        await Assert.ThrowsAsync<InvalidDataException>(() =>
            new ImageReader(new MemoryFiles(read: () => known)).ReadAsync(reference, default));
        Assert.IsFalse(known.CanRead);
    }

    [TestMethod]
    public async Task MediaUsesPrivateNamesAndChecksReadback()
    {
        MemoryFiles files = new();
        ImageWriter writer = new(files);
        ImageReader reader = new(files);
        byte[] data = [137, 80, 78, 71, 13, 10, 26, 10, 3];
        MediaReference reference = await writer.StoreAsync("image/png", data, default);
        await writer.StoreAsync("image/png", data, default);
        Assert.AreEqual(1, files.Count);
        CollectionAssert.AreEqual(data, await reader.ReadAsync(reference, default));
        foreach (string failure in new[] { "missing", "modified" })
        {
            MemoryFiles faulty = new(failure);
            ImageWriter other = new(faulty);
            await other.StoreAsync("image/png", data, default);
            await other.StoreAsync("image/jpeg", [255, 216, 255, 4], default);
            await Assert.ThrowsAsync<InvalidDataException>(() => new ImageReader(faulty).ReadAsync(reference, default));
        }
    }
}
