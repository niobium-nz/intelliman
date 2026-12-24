using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Core.Hosting;
using Intelliman.Server.Direct;
using Microsoft.AspNetCore.Builder;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Niobium.File;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class PublicationRecoveryCompositionTests
{
    private static WebApplicationBuilder Builder(bool recovery, string revision = "rev1", bool dispatch = true)
    {
        WebApplicationBuilder builder = WebApplication.CreateSlimBuilder();
        builder.Configuration.AddInMemoryCollection(new Dictionary<string, string?>
        {
            ["Intelliman:Relay:Enabled"] = "true",
            ["Intelliman:Relay:PublicationRecovery:Enabled"] = recovery.ToString(),
            ["Intelliman:Environment"] = "Test",
            ["Intelliman:Dispatch:Enabled"] = dispatch.ToString(),
            ["Intelliman:WhatsApp:Runtime:Enabled"] = dispatch.ToString(),
            ["Intelliman:WhatsApp:AccountAlias"] = "sender",
            ["Intelliman:RoutingRevision"] = revision,
            ["Intelliman:Storage:Media"] = "https://fixturemedia.blob.core.windows.net",
            ["Intelliman:Storage:ApplicationState"] = "https://fixturestate.table.core.windows.net",
            ["Intelliman:Destinations:group:GroupId"] = "12345@g.us",
            ["Intelliman:Routes:WhatsApp:route:SourceId"] = "source",
            ["Intelliman:Routes:WhatsApp:route:Destinations:0"] = "group",
            ["Intelliman:Dapr:PubSubName"] = "intelliman-sender-test-bus",
            ["Intelliman:Dapr:PublisherAppId"] = "intelliman-edge-test",
            ["Intelliman:Dapr:PublisherComponent"] = "intelliman-edge-queues",
            ["Intelliman:Dapr:RecoveryPublisherAppId"] = "intelliman-sender-test",
            ["WHATSAPP_SENDER_GUARD_KEY"] = new string('a', 64),
            ["WHATSAPP_SENDER_OPERATOR_KEY"] = new string('b', 48)
        });
        return builder;
    }

    private static HostProfile Profile(HostRole role = HostRole.Dispatcher)
        => HostProfile.Create(new IntellimanOptions { Environment = DeploymentEnvironment.Test, Role = role });

    [TestMethod]
    public async Task DispatcherSweepsPersistedWorkWithoutEdgeAndRefusesChangedRevision()
    {
        foreach (var (changed, corrupted) in new[] { (false, false), (true, false), (false, true) })
        {
            SourceOutboxFixture state = new();
            MemoryFiles media = new();
            MediaReference reference = await new ImageWriter(media).StoreAsync("image/jpeg", [255, 216, 255, 1], default);
            RelayPost post = new(new(SourceKind.WhatsApp, "source"), "synthetic", state.Clock.Now,
                state.Clock.Now, "synthetic", [reference]);
            DispatchPostCommand original = DispatchPostCommand.Create("route", "rev1", post, [new("group")]);
            // Previous Edge process captures and then disconnects without publishing.
            PublicationOutbox prior = new(state, state, (_, _) => Task.CompletedTask,
                (_, _) => throw new InvalidOperationException(), state.Clock);
            var row = await prior.CaptureAsync(original, default);

            WebApplicationBuilder builder = Builder(true, changed ? "rev2" : "rev1");
            Assert.IsTrue(builder.AddDirect(Profile()));
            state.Register(builder.Services);
            builder.Services.AddSingleton<IFileService>(corrupted ? new MemoryFiles(read: () => new MemoryStream([42])) : media);
            builder.Services.AddSingleton<IPublicationScanStore>(new Scan(row));
            List<DispatchPostCommand> sent = [];
            builder.Services.AddSingleton<Func<DispatchPostCommand, CancellationToken, Task>>((command, _) =>
            { sent.Add(command); return Task.CompletedTask; });
            await using var services = builder.Services.BuildServiceProvider();
            Assert.IsTrue(services.GetServices<IHostedService>().Any(service => service is PublicationRecoveryHostedService));
            await using var scope = services.CreateAsyncScope();
            var receipt = await scope.ServiceProvider.GetRequiredService<PublicationRecovery>().SweepAsync(2, 25, default);
            bool blocked = changed || corrupted;
            Assert.AreEqual(blocked ? 0 : 1, receipt.NewlyAcknowledged);
            Assert.AreEqual(blocked ? 0 : 1, sent.Count);
            var saved = state.Rows.Values.Single().Intent;
            Assert.AreEqual(blocked ? PublicationIntent.ActionRequired : PublicationIntent.Acknowledged, saved.State);
            if (changed) Assert.AreEqual(PublicationIntent.RouteChanged, saved.Problem);
            else if (corrupted) Assert.AreEqual(PublicationIntent.InvalidPayload, saved.Problem);
            else
            {
                Assert.AreEqual(original.JobId, sent.Single().JobId);
                Assert.AreEqual(reference.Sha256, sent.Single().Post.Media.Single().Sha256);
            }
        }
    }

    [TestMethod]
    public void DisabledOrNonConsumingDoesNotScheduleRecovery()
    {
        var standby = Builder(false, dispatch: false);
        Assert.IsTrue(standby.AddDirect(Profile()));
        Assert.IsFalse(standby.Services.Any(d => d.ImplementationType == typeof(PublicationRecoveryHostedService)));
        Assert.IsFalse(standby.Services.Any(d => d.ServiceType == typeof(IPublicationScanStore)));
        Assert.Throws<InvalidOperationException>(() => Builder(true, dispatch: false).AddDirect(Profile()));
        Assert.Throws<InvalidOperationException>(() => Builder(true).AddDirect(Profile(HostRole.Edge)));
        var wrongPair = Builder(true);
        wrongPair.Configuration["Intelliman:Dapr:RecoveryPublisherAppId"] = "wrong";
        Assert.Throws<InvalidOperationException>(() => wrongPair.AddDirect(Profile()));
    }

    private sealed class Scan(PublicationIntent intent) : IPublicationScanStore
    {
        public Task<PublicationScanCursor?> ReadCursorAsync(CancellationToken token) => Task.FromResult<PublicationScanCursor?>(null);
        public Task<PublicationScanPage> ReadPageAsync(string? continuation, int limit, CancellationToken token)
            => Task.FromResult(new PublicationScanPage([new(intent.Source, intent.Post)], null));
        public Task<bool> TryAdvanceAsync(PublicationScanCursor? expected, string? continuation, CancellationToken token)
            => Task.FromResult(true);
    }
}
