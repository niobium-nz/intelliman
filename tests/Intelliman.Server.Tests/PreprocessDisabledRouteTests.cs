using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Preprocessing;
using Intelliman.Core.Direct;
using Intelliman.Core.Preprocessing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Niobium.Messaging.Dapr;

namespace Intelliman.Server.Tests;

public sealed partial class PagePollingTests
{
    [TestMethod]
    public async Task RetiredQueueRouteRemainsHistoricallyKnownAfterFreshDirectEdgeHost()
    {
        var initial = Settings();
        initial["Intelliman:Relay:PublicationOutbox:Enabled"] = "true";
        initial["Intelliman:Relay:PreprocessSource:Enabled"] = "true";
        initial["SCRAPECREATORS_API_KEY"] = "fixture-scrape";
        const string route = "Intelliman:Routes:FacebookPage:pages:";
        initial.Remove(route + "Destinations:0");
        initial[route + "NextHop:Kind"] = "Queue";
        initial[route + "NextHop:Queue"] = "preprocesspostcommand";
        initial[route + "Preprocess:ProfileId"] = "caption";
        initial[route + "Preprocess:ProfileVersion"] = "v1";
        initial[route + "Preprocess:Destinations:0"] = "no-send";
        using DirectHostTests.TableTransport table = new();
        SourceOutboxFixture direct = new();
        var inputs = new PreprocessInputFixture();
        var typedSink = new TypedSink { Fail = true };
        MemoryFiles files = new();
        Sink sink = new();
        void Configure(IServiceCollection services)
        {
            direct.Register(services);
            services.AddSingleton<IPreprocessInputStore>(inputs);
            services.AddSingleton<IDaprQueuePublisher<PreprocessPostCommand>>(typedSink);
        }
        using (var provider = new SwitchFixture(false))
        {
            await using ScaffoldServerFactory factory = new("Staging", initial);
            await using var app = Create(factory, provider, table, files, sink, configure: Configure);
            var captured = await app.Services.GetRequiredService<PagePoller>().PollAsync(Selection, 2, default);
            Assert.AreEqual(1, captured.PersistedPending);
            Assert.HasCount(1, typedSink.Messages);
            Assert.IsEmpty(direct.Rows);
            Assert.IsEmpty(sink.Messages);
        }
        var previous = inputs.Rows.Rows.Values.Single();
        var frozen = await direct.ReadAsync(previous.Intent.PayloadSha256, previous.Intent.PayloadLength, default);
        var input = PreprocessSourceOutbox.Decode(previous.Intent, frozen);
        Assert.AreEqual("v1", input.Original.ConfigurationVersion);
        Assert.AreEqual("v1", input.ProfileVersion);
        Assert.AreEqual("991", input.Original.Post.ProviderPostId);

        // Stop/recreate Edge, change the canonical selection and revision, retain
        // historical PreprocessSource lookup but do not select any new Queue work.
        var current = Settings();
        current["Intelliman:ConfigurationVersion"] = "v2";
        current["Intelliman:Relay:PublicationOutbox:Enabled"] = "true";
        current["Intelliman:Relay:PreprocessSource:Enabled"] = "true";
        current["SCRAPECREATORS_API_KEY"] = "fixture-scrape";
        current["LURKAPI_API_KEY"] = "fixture-lurk";
        current[Watch + "Backend"] = "LurkApiPublic";
        current.Remove(route + "Destinations:0");
        current[route + "NextHop:Kind"] = "Destination";
        current[route + "NextHop:Destinations:0"] = "no-send";
        direct.Clock.Now += TimeSpan.FromSeconds(1);
        using (var provider = new SwitchFixture(true))
        {
            await using ScaffoldServerFactory factory = new("Staging", current);
            await using var app = Create(factory, provider, table, files, sink, configure: Configure);
            var result = await app.Services.GetRequiredService<PagePoller>().PollAsync(Selection, 2, default);
            Assert.AreEqual(1, result.Known); // Previous 991, no refetch or original-text fallback.
            Assert.AreEqual(1, result.Published); // Entirely new 992 is ordinary Direct.
            Assert.AreEqual(1, provider.PhotoReads);
            Assert.AreEqual(1, provider.FeedReads);
        }
        Assert.HasCount(1, typedSink.Messages); // No old re-signal, no new AI queue message.
        Assert.AreEqual(previous, inputs.Rows.Rows.Values.Single());
        CollectionAssert.AreEqual(frozen, await direct.ReadAsync(previous.Intent.PayloadSha256, previous.Intent.PayloadLength, default));
        Assert.HasCount(1, sink.Messages);
        Assert.AreEqual("992", sink.Messages.Single().Post.ProviderPostId);
        Assert.AreEqual("new entry", sink.Messages.Single().Post.Text);
        Assert.AreEqual("v2", sink.Messages.Single().ConfigurationVersion);
        Assert.HasCount(1, direct.Rows);
        Assert.AreNotEqual(previous.Intent.Post, direct.Rows.Values.Single().Intent.Post);
    }
}
