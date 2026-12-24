using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Server.Direct;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Server.Tests;

public sealed partial class PagePollingTests
{
    private static string[] RecoveryArgs(string alias = "page", string from = "2025-01-01T00:00:00Z",
        string through = "2025-01-02T00:00:00Z", string pages = "2")
        => [PageHistoryCommand.Command, "TEST", alias, from, through, pages, "10", "10"];

    [TestMethod]
    public void ExplicitHistoryCommandRejectsWrongStageAndUnboundedOrMalformedInput()
    {
        Assert.IsNotNull(PageHistoryCommand.Parse(RecoveryArgs()));
        string[] wrongStage = RecoveryArgs();
        wrongStage[1] = "PROD";
        Assert.IsNull(PageHistoryCommand.Parse(wrongStage));
        Assert.IsNull(PageHistoryCommand.Parse(RecoveryArgs(alias: "not/a/source")));
        Assert.IsNull(PageHistoryCommand.Parse(RecoveryArgs(pages: "9")));
        Assert.IsNull(PageHistoryCommand.Parse(RecoveryArgs(from: "2025-01-03T00:00:00Z")));
        Assert.IsNull(PageHistoryCommand.Parse(RecoveryArgs(through: "2025-01-02T13:00:00+13:00")));
        Assert.IsNull(PageHistoryCommand.Parse([..RecoveryArgs(), "--unwanted"]));
    }

    [TestMethod]
    public async Task ExplicitPageGapCommandCapturesRetainedOriginalAndRestartSkipsItWithoutClaimingCompleteCoverage()
    {
        var settings = Settings();
        settings["Intelliman:Relay:PublicationOutbox:Enabled"] = "true";
        settings["Intelliman:Relay:HistoryRecovery:Enabled"] = "true";
        settings["SCRAPECREATORS_API_KEY"] = "fixture-scrape";
        using DirectHostTests.TableTransport table = new();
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
                // Wrong alias, future window and excessive configured budget do
                // not contact the provider or initialize a durable watermark.
                foreach (string[] invalid in new[] { RecoveryArgs(alias: "wrong"),
                    RecoveryArgs(through: "2027-01-01T00:00:00Z"), RecoveryArgs(pages: "4") })
                {
                    using StringWriter failed = new();
                    Assert.AreEqual(2, await PageHistoryCommand.Parse(invalid)!.RunAsync(app.Services, failed, lease, default));
                }
                Assert.AreEqual(0, provider.FeedReads);
                Assert.IsNull(history.Mark);
                using StringWriter output = new();
                var command = PageHistoryCommand.Parse(RecoveryArgs())!;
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
                Assert.AreEqual(4, await PageHistoryCommand.Parse(RecoveryArgs())!.RunAsync(app.Services, output, lease, default));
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

    private sealed class HistoryFixture : IHistoryCoverageStore
    {
        internal SourceHistoryWatermark? Mark;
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
            => Task.FromResult(Attempts.TryAdd(evidence.Attempt, evidence with { ETag = "attempt-etag" }));
    }
}
