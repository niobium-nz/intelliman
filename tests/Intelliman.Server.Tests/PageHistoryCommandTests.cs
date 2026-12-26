using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Core.Preprocessing;
using Intelliman.Contracts.Preprocessing;
using Niobium.Messaging;
using Niobium.Messaging.Dapr;
using Intelliman.Server.Direct;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Configuration;
using Intelliman.Contracts.Configuration;
using Intelliman.Core.Hosting;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Server.Tests;

public sealed partial class PagePollingTests
{
    private static string[] RecoveryArgs(string alias = "page", string from = "2025-01-01T00:00:00Z",
        string through = "2025-01-02T00:00:00Z", string pages = "2", string scope = "TEST")
        => [PageHistoryCommand.Command, scope, alias, from, through, pages, "10", "10"];

    [TestMethod]
    public void ExplicitHistoryCommandRejectsUnknownScopeAndUnboundedOrMalformedInput()
    {
        Assert.IsNotNull(PageHistoryCommand.Parse(RecoveryArgs()));
        string[] wrongStage = RecoveryArgs();
        Assert.IsNotNull(PageHistoryCommand.Parse(RecoveryArgs(scope: "PROD")));
        foreach (string scope in new[]{"LOCAL","test","default","0","unknown"})
        {
            wrongStage[1]=scope;
            Assert.IsNull(PageHistoryCommand.Parse(wrongStage));
        }
        Assert.IsNull(PageHistoryCommand.Parse(RecoveryArgs(alias: "not/a/source")));
        Assert.IsNull(PageHistoryCommand.Parse(RecoveryArgs(pages: "9")));
        Assert.IsNull(PageHistoryCommand.Parse(RecoveryArgs(from: "2025-01-03T00:00:00Z")));
        Assert.IsNull(PageHistoryCommand.Parse(RecoveryArgs(through: "2025-01-02T13:00:00+13:00")));
        Assert.IsNull(PageHistoryCommand.Parse([..RecoveryArgs(), "--unwanted"]));
    }

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public void MatchingScopeStillRequiresOwningRoleAndExplicitHistoryCapabilities(string scope)
    {
        var settings=Settings();
        settings["Intelliman:Environment"]=scope;
        settings["Intelliman:Relay:PublicationOutbox:Enabled"]="true";
        settings["Intelliman:Relay:HistoryRecovery:Enabled"]="true";
        var config=new ConfigurationBuilder().AddInMemoryCollection(settings).Build();
        var stage=Enum.Parse<DeploymentEnvironment>(scope,true);
        HostProfile Profile(HostRole role,DeploymentEnvironment env,bool page=true)
        {
            var options=new IntellimanOptions { Environment=env,Role=role };
            options.Watchers.FacebookPage.Enabled=page;
            return HostProfile.Create(options);
        }
        var command=PageHistoryCommand.Parse(RecoveryArgs(scope:scope))!;
        var edge=Profile(HostRole.Edge,stage);
        Assert.IsTrue(command.IsAdmissible(edge,config));
        Assert.IsFalse(command.IsAdmissible(Profile(HostRole.Dispatcher,stage),config));
        Assert.IsFalse(command.IsAdmissible(Profile(HostRole.Edge,DeploymentEnvironment.Local),config));
        Assert.IsFalse(command.IsAdmissible(Profile(HostRole.Edge,stage,false),config));
        foreach(string key in new[]{"Intelliman:Relay:PublicationOutbox:Enabled","Intelliman:Relay:HistoryRecovery:Enabled",Watch+"Polling:Enabled"})
        {
            config[key]="false";
            Assert.IsFalse(command.IsAdmissible(edge,config),key);
            config[key]="true";
        }
    }

    [TestMethod]
    [DataRow("TEST","PROD")]
    [DataRow("PROD","TEST")]
    public async Task ExplicitPageGapCommandCapturesRetainedOriginalAndRestartSkipsItWithoutClaimingCompleteCoverage(string scope,string foreignScope)
    {
        var settings = Settings();
        settings["Intelliman:Environment"] = scope;
        settings["Intelliman:Storage:Media"] = $"https://example{scope.ToLowerInvariant()}.blob.core.windows.net";
        settings["Intelliman:Storage:ApplicationState"] = $"https://example{scope.ToLowerInvariant()}.table.core.windows.net";
        settings["Intelliman:Relay:PublicationOutbox:Enabled"] = "true";
        settings["Intelliman:Relay:HistoryRecovery:Enabled"] = "true";
        settings["SCRAPECREATORS_API_KEY"] = "fixture-scrape";
        using DirectHostTests.TableTransport table = new($"example{scope.ToLowerInvariant()}");
        SourceOutboxFixture durable = new();
        HistoryFixture history = new();
        MemoryFiles files = new();
        Sink sink = new();
        string lease = Path.Combine(Path.GetTempPath(), "fixture-history-"+Guid.NewGuid().ToString("N"));
        void Configure(IServiceCollection services)
        {
            durable.Register(services);
            services.AddSingleton<IHistoryCoverageStore>(history);
        }
        try
        {
            using (var provider = new SwitchFixture(false))
            {
                await using ScaffoldServerFactory factory = new("Staging", settings);
                await using var app = Create(factory, provider, table, files, sink, configure: Configure);
                // Wrong scope, alias, future window and excessive configured budget
                // do not contact the provider or initialize a durable watermark.
                foreach (string[] invalid in new[] { RecoveryArgs(scope: foreignScope), RecoveryArgs(alias: "wrong",scope:scope),
                    RecoveryArgs(through: "2027-01-01T00:00:00Z",scope:scope), RecoveryArgs(pages: "4",scope:scope) })
                {
                    using StringWriter failed = new();
                    Assert.AreEqual(2, await PageHistoryCommand.Parse(invalid)!.RunAsync(app.Services, failed, lease, default));
                }
                Assert.AreEqual(0, provider.FeedReads);
                Assert.IsNull(history.Mark);
                using StringWriter output = new();
                var command = PageHistoryCommand.Parse(RecoveryArgs(scope:scope))!;
                Assert.AreEqual(4, await command.RunAsync(app.Services, output, lease, default));
                using JsonDocument receipt = JsonDocument.Parse(output.ToString());
                Assert.AreEqual(1, receipt.RootElement.GetProperty("Captured").GetInt32());
                Assert.IsFalse(receipt.RootElement.GetProperty("VerifiedRetainedWindow").GetBoolean());
                Assert.AreEqual(Selection.WatchStartUtc, history.Mark!.CoveredThroughUtc);
                Assert.HasCount(1, history.Attempts);
                Assert.HasCount(1, durable.Rows);
                Assert.IsEmpty(sink.Messages); // Direct history leaves normal cloud publication outbox due.
                Assert.AreEqual(1, provider.PhotoReads);
            }

            using (var provider = new SwitchFixture(false))
            {
                await using ScaffoldServerFactory factory = new("Staging", settings);
                await using var app = Create(factory, provider, table, files, sink, configure: Configure);
                using StringWriter output = new();
                Assert.AreEqual(4, await PageHistoryCommand.Parse(RecoveryArgs(scope:scope))!.RunAsync(app.Services, output, lease, default));
                using JsonDocument receipt = JsonDocument.Parse(output.ToString());
                Assert.AreEqual(1, receipt.RootElement.GetProperty("AlreadyKnown").GetInt32());
                Assert.AreEqual(0, receipt.RootElement.GetProperty("Captured").GetInt32());
                Assert.AreEqual(0, provider.PhotoReads);
                Assert.AreEqual(1, provider.FeedReads);
                Assert.HasCount(2, history.Attempts);
                Assert.HasCount(1, durable.Rows);
                Assert.IsEmpty(sink.Messages);
            }
        }
        finally { File.Delete(lease); }
    }

    [TestMethod]
    public async Task PageGapWithQueueNextHopFreezesTypedOriginalAndDoesNotBypassOrResignalIt()
    {
        var settings = Settings();
        settings["Intelliman:Relay:PublicationOutbox:Enabled"] = "true";
        settings["Intelliman:Relay:HistoryRecovery:Enabled"] = "true";
        settings["Intelliman:Relay:PreprocessSource:Enabled"] = "true";
        settings["SCRAPECREATORS_API_KEY"] = "fixture-scrape";
        string route = "Intelliman:Routes:FacebookPage:pages:";
        settings.Remove(route + "Destinations:0");
        settings[route + "NextHop:Kind"] = "Queue";
        settings[route + "NextHop:Queue"] = "preprocesspostcommand";
        settings[route + "Preprocess:ProfileId"] = "caption";
        settings[route + "Preprocess:ProfileVersion"] = "v1";
        settings[route + "Preprocess:Destinations:0"] = "no-send";
        using DirectHostTests.TableTransport table = new();
        SourceOutboxFixture direct = new();
        PreprocessInputFixture typed = new();
        TypedSink typedSink = new();
        HistoryFixture history = new();
        MemoryFiles files = new();
        Sink sink = new();
        string lease = Path.Combine(Path.GetTempPath(), "fixture-history-"+Guid.NewGuid().ToString("N"));
        void Configure(IServiceCollection services)
        {
            direct.Register(services);
            services.AddSingleton<IHistoryCoverageStore>(history);
            services.AddSingleton<IPreprocessInputStore>(typed);
            services.AddSingleton<IMessagePublisher<PreprocessPostCommand>>(typedSink);
        }
        try
        {
            string? savedDigest = null;
            for (int run = 0; run < 2; run++)
            {
                using var provider = new SwitchFixture(false);
                await using ScaffoldServerFactory factory = new("Staging", settings);
                await using var app = Create(factory, provider, table, files, sink, configure: Configure);
                using StringWriter output = new();
                Assert.AreEqual(4, await PageHistoryCommand.Parse(RecoveryArgs())!.RunAsync(app.Services, output, lease, default));
                using JsonDocument receipt = JsonDocument.Parse(output.ToString());
                Assert.AreEqual(run == 0 ? 1 : 0, receipt.RootElement.GetProperty("Captured").GetInt32());
                Assert.AreEqual(run == 0 ? 0 : 1, receipt.RootElement.GetProperty("AlreadyKnown").GetInt32());
                Assert.HasCount(1, typed.Rows.Rows);
                var frozen = typed.Rows.Rows.Values.Single().Intent;
                byte[] payload = await direct.ReadAsync(frozen.PayloadSha256, frozen.PayloadLength, default);
                var command = PreprocessSourceOutbox.Decode(frozen, payload);
                Assert.AreEqual("caption", command.ProfileId);
                Assert.AreEqual("v1", command.ProfileVersion);
                Assert.AreEqual("991", command.Original.Post.ProviderPostId);
                Assert.HasCount(1, command.Original.Post.Media);
                Assert.AreEqual(PublicationIntent.Ready, frozen.State);
                if (savedDigest is null) savedDigest = frozen.PayloadSha256;
                Assert.AreEqual(savedDigest, frozen.PayloadSha256);
                Assert.IsEmpty(direct.Rows);
                Assert.IsEmpty(sink.Messages);
                Assert.IsEmpty(typedSink.Messages); // owning cloud sweep, no raw dispatch or repeated broker signal.
                Assert.AreEqual(run == 0 ? 1 : 0, provider.PhotoReads);
            }
            Assert.HasCount(2, history.Attempts);
        }
        finally { File.Delete(lease); }
    }

    [TestMethod]
    public async Task FailedHistoryEvidenceWriteAfterCaptureDoesNotReplayKnownOriginalOnRestart()
    {
        var settings = Settings();
        settings["Intelliman:Relay:PublicationOutbox:Enabled"] = "true";
        settings["Intelliman:Relay:HistoryRecovery:Enabled"] = "true";
        settings["SCRAPECREATORS_API_KEY"] = "fixture-scrape";
        using DirectHostTests.TableTransport table = new();
        SourceOutboxFixture durable = new();
        HistoryFixture history = new() { FailAttemptWrite = true };
        MemoryFiles files = new();
        Sink sink = new();
        string lease = Path.Combine(Path.GetTempPath(), "fixture-history-"+Guid.NewGuid().ToString("N"));
        void Configure(IServiceCollection services)
        {
            durable.Register(services);
            services.AddSingleton<IHistoryCoverageStore>(history);
        }
        try
        {
            using (var provider = new SwitchFixture(false))
            {
                await using ScaffoldServerFactory factory = new("Staging", settings);
                await using var app = Create(factory, provider, table, files, sink, configure: Configure);
                var command = PageHistoryCommand.Parse(RecoveryArgs())!;
                // A second concurrent invocation must not fetch a paid Page or
                // start a fresh history attempt while the first holds the lease.
                using (FileStream held = File.Open(lease, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None))
                {
                    using StringWriter reject = new();
                    Assert.AreEqual(2, await command.RunAsync(app.Services, reject, lease, default));
                    Assert.AreEqual(0, provider.FeedReads);
                    Assert.IsNull(history.Mark);
                }
                using StringWriter output = new();
                Assert.AreEqual(3, await command.RunAsync(app.Services, output, lease, default));
                StringAssert.Contains(output.ToString(), "incomplete or unconfirmed");
                Assert.HasCount(1, durable.Rows);
                Assert.IsEmpty(history.Attempts);
                Assert.IsEmpty(sink.Messages);
                Assert.AreEqual(1, provider.PhotoReads);
            }
            history.FailAttemptWrite = false;
            using (var provider = new SwitchFixture(false))
            {
                await using ScaffoldServerFactory factory = new("Staging", settings);
                await using var app = Create(factory, provider, table, files, sink, configure: Configure);
                using StringWriter output = new();
                Assert.AreEqual(4, await PageHistoryCommand.Parse(RecoveryArgs())!.RunAsync(app.Services, output, lease, default));
                using JsonDocument receipt = JsonDocument.Parse(output.ToString());
                Assert.AreEqual(1, receipt.RootElement.GetProperty("AlreadyKnown").GetInt32());
                Assert.AreEqual(0, provider.PhotoReads);
                Assert.HasCount(1, durable.Rows);
                Assert.HasCount(1, history.Attempts);
                Assert.IsEmpty(sink.Messages);
            }
        }
        finally { File.Delete(lease); }
    }

    private sealed class HistoryFixture : IHistoryCoverageStore
    {
        internal SourceHistoryWatermark? Mark;
        internal bool FailAttemptWrite;
        internal readonly Dictionary<string, SourceHistoryCoverage> Attempts = [];
        public Task<SourceHistoryWatermark?> ReadWatermarkAsync(string source, CancellationToken token)
            => Task.FromResult(Mark?.Source == source ? Mark : null);
        public Task<bool> TryCreateWatermarkAsync(SourceHistoryWatermark value, CancellationToken token)
        {
            if (Mark is not null) return Task.FromResult(false);
            Mark = value with { ETag = "mark-etag" };
            return Task.FromResult(true);
        }
        public Task<bool> TryAdvanceWatermarkAsync(SourceHistoryWatermark expected, SourceHistoryWatermark next, CancellationToken token)
            => throw new AssertFailedException("Unverified Page provider must never advance history coverage.");
        public Task<SourceHistoryCoverage?> ReadCoverageAsync(string source, string attempt, CancellationToken token)
            => Task.FromResult(Attempts.GetValueOrDefault(attempt));
        public Task<bool> TryCreateCoverageAsync(SourceHistoryCoverage evidence, CancellationToken token)
            => FailAttemptWrite ? Task.FromException<bool>(new IOException("synthetic evidence write failure"))
                : Task.FromResult(Attempts.TryAdd(evidence.Attempt, evidence with { ETag = "attempt-etag" }));
    }
}
