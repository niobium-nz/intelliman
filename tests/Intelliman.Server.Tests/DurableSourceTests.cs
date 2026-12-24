using System.Net;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Microsoft.AspNetCore.Hosting;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Server.Tests;

// Source integration through real application composition with fictional
// provider responses, durable ports represented by a shared external fixture.
internal sealed class SourceOutboxFixture : IPublicationIntentStore, IPublicationPayloadStore
{
    internal readonly Dictionary<(string, string), StoredPublicationIntent> Rows = [];
    private readonly Dictionary<string, byte[]> blobs = [];
    private int etag;
    internal bool FailCreate { get; set; }
    internal FixtureClock Clock { get; } = new();
    internal void Register(IServiceCollection services)
    {
        services.AddSingleton<IPublicationIntentStore>(this);
        services.AddSingleton<IPublicationPayloadStore>(this);
        services.AddSingleton<TimeProvider>(Clock);
    }

    public Task<StoredPublicationIntent?> ReadAsync(string source, string post, CancellationToken token)
        => Task.FromResult(Rows.GetValueOrDefault((source, post)));

    public Task<bool> TryCreateAsync(PublicationIntent value, CancellationToken token)
    {
        if (FailCreate) throw new IOException("synthetic Table failure");
        return Task.FromResult(Rows.TryAdd((value.Source, value.Post), new(value, (++etag).ToString())));
    }

    public Task<bool> TryReplaceAsync(string expectedETag, PublicationIntent value, CancellationToken token)
    {
        var key = (value.Source, value.Post);
        if (Rows.GetValueOrDefault(key)?.ETag != expectedETag)
            return Task.FromResult(false);
        Rows[key] = new(value, (++etag).ToString());
        return Task.FromResult(true);
    }

    public Task PutAsync(string sha256, ReadOnlyMemory<byte> bytes, CancellationToken token)
    {
        Assert.IsTrue(blobs.TryAdd(sha256, bytes.ToArray()) || blobs[sha256].AsSpan().SequenceEqual(bytes.Span));
        return Task.CompletedTask;
    }

    public Task<byte[]> ReadAsync(string sha256, int maximumBytes, CancellationToken token)
    {
        Assert.AreEqual(maximumBytes, blobs[sha256].Length);
        return Task.FromResult(blobs[sha256].ToArray());
    }

    internal sealed class FixtureClock : TimeProvider
    {
        internal DateTimeOffset Now { get; set; } = new(2026, 12, 24, 1, 0, 0, TimeSpan.Zero);
        public override DateTimeOffset GetUtcNow() => Now;
    }
}

public sealed partial class PagePollingTests
{
    [TestMethod]
    public async Task DurablePageCaptureSurvivesAmbiguousPublishAndRestart()
    {
        var settings = Settings();
        settings["Intelliman:Relay:PublicationOutbox:Enabled"] = "true";
        settings["SCRAPECREATORS_API_KEY"] = "fixture-scrape";
        using DirectHostTests.TableTransport table = new();
        SourceOutboxFixture durable = new();
        MemoryFiles files = new();
        Sink uncertain = new(fail: true);
        using (var provider = new SwitchFixture(false))
        {
            await using ScaffoldServerFactory factory = new("Staging", settings);
            await using var app = Create(factory, provider, table, files, uncertain, configure: durable.Register);
            var result = await app.Services.GetRequiredService<PagePoller>().PollAsync(Selection, 2, default);
            Assert.AreEqual(new PagePollResult(1, 0, 0, 0, 0, 1), result);
            Assert.HasCount(1, durable.Rows);
            Assert.HasCount(1, uncertain.Messages);
            Assert.AreEqual(PublicationIntent.Publishing, durable.Rows.Values.Single().Intent.State);
            Assert.AreEqual(1, provider.PhotoReads);
        }

        var row = durable.Rows.Values.Single().Intent;
        durable.Clock.Now += TimeSpan.FromMinutes(3);
        using var second = new SwitchFixture(false);
        Sink recovered = new();
        await using ScaffoldServerFactory restarted = new("Staging", settings);
        await using var next = Create(restarted, second, table, files, recovered, configure: durable.Register);
        var nextResult = await next.Services.GetRequiredService<PagePoller>().PollAsync(Selection, 2, default);
        Assert.AreEqual(1, nextResult.Known);
        Assert.AreEqual(0, nextResult.Published);
        Assert.AreEqual(0, second.PhotoReads);
        Assert.IsEmpty(recovered.Messages);
        var scope = next.Services;
        var outbox = scope.GetRequiredService<PublicationOutbox>();
        Assert.IsTrue(await outbox.TryPublishAsync(row.Source, row.Post, TimeSpan.FromMinutes(2), default,
            scope.GetRequiredService<EdgeRoutes>().Admits));
        Assert.AreEqual(row.JobId, recovered.Messages.Single().JobId);
        Assert.AreEqual(PublicationIntent.Acknowledged, durable.Rows.Values.Single().Intent.State);
    }
}

public sealed partial class ReaderCaptureTests
{
    [TestMethod]
    public async Task ReaderNeverAcknowledgesFailedCaptureButRetainsUncertainQueueHandoff()
    {
        var settings = Settings();
        settings["Intelliman:Relay:PublicationOutbox:Enabled"] = "true";
        SourceOutboxFixture durable = new() { FailCreate = true };
        using DirectHostTests.TableTransport table = new();
        using LocalReader reader = new();
        MemoryFiles files = new();
        Sink sink = new() { Uncertain = true };
        await using ScaffoldServerFactory factory = new("Staging", settings);
        await using var host = Start(factory, reader, table, files, sink);
        await using var app = host.WithWebHostBuilder(builder => builder.ConfigureServices(durable.Register));
        using HttpClient client = app.CreateClient();
        Assert.AreEqual(HttpStatusCode.ServiceUnavailable, (await client.SendAsync(Event(true))).StatusCode);
        Assert.IsEmpty(durable.Rows);
        Assert.IsEmpty(sink.Messages);
        durable.FailCreate = false;
        Assert.AreEqual(HttpStatusCode.NoContent, (await client.SendAsync(Event(true))).StatusCode);
        Assert.HasCount(1, durable.Rows);
        Assert.HasCount(1, sink.Messages);
        int calls = reader.Calls;
        Assert.AreEqual(HttpStatusCode.NoContent, (await client.SendAsync(Event(true))).StatusCode);
        Assert.AreEqual(calls, reader.Calls);
        Assert.HasCount(1, sink.Messages);
    }
}
