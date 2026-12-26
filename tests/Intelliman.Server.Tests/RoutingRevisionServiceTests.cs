using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Server.Onboarding;
using Intelliman.Server.Direct;
using Intelliman.Server.Preprocessing;
using Microsoft.Extensions.Configuration;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class RoutingRevisionServiceTests
{
    private const DeploymentEnvironment Env = DeploymentEnvironment.Test;
    private const string SenderSlot = "im-00000000000000000000000000000001";
    private const string ReaderSlot = "im-00000000000000000000000000000002";
    private static readonly CancellationToken Token = CancellationToken.None;
    private static readonly DateTimeOffset Created = new(2026, 12, 25, 0, 0, 0, TimeSpan.Zero);

    private static RoutingDraftRequest Input => new("north", new("LurkApiPublic"),
        [new(SourceKind.FacebookPage, "news", PageId: "123", WatchStartUtc: "2026-12-25T00:00:00Z", IntervalSeconds: 720),
         new(SourceKind.WhatsApp, "inbox", AccountAlias: "north", GroupAlias: "same")],
        [new("news-relay", SourceKind.FacebookPage, "news", "Destination", [new("north", "same")]),
         new("inbox-relay", SourceKind.WhatsApp, "inbox", "Queue", [new("north", "same")], "brief", "v1")]);

    private static RoutingDraftCatalog Snapshot => new(Env, ["north"], ["north"],
        [new("north", "same", "100@g.us", "sender-label")], [new("north", "same", "200@g.us", "reader-label")],
        true, [new("brief", "v1")], new("north", SenderSlot, LinkState.Linked, "fixture-sender@c.us"),
        [new("north", ReaderSlot, LinkState.Linked, "fixture-reader@c.us")]);

    [TestMethod]
    public async Task PreparationRetainsExactPrivateProjectionAndReturnsOnlyOpaqueStableSummary()
    {
        var store = new Store();
        var catalog = new Catalog();
        RoutingDraftService drafts = new(Env, catalog, store, new Clock());
        RoutingRevisionService revisions = new(Env, drafts, catalog, store, new Clock());
        RoutingDraftRecord draft = await drafts.SaveAsync(Input, Token);
        PreparedRoutingSummary first = await revisions.PrepareAsync(draft.DraftId, Token);
        Assert.AreEqual(first, await revisions.PrepareAsync(draft.DraftId, Token));
        Assert.AreEqual(first, await revisions.GetAsync(first.Revision, Token));
        Assert.AreEqual("Prepared", first.State);
        Assert.AreEqual(1, store.RevisionInserts);
        PreparedRoutingRevision record = store.Rows.Single().Value;
        Assert.AreEqual(SenderSlot, record.Payload.Sender.Slot);
        Assert.AreEqual(ReaderSlot, record.Payload.Readers.Single().Slot);
        Assert.AreEqual(Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes("fixture-sender@c.us"))),
            record.Payload.Sender.AccountFingerprint);
        Assert.AreEqual("100@g.us", record.Payload.SenderGroups["same"]);
        Assert.AreEqual("200@g.us", record.Payload.WorkerSettings["Watchers:WhatsApp:Sources:inbox:GroupId"]);
        Assert.AreEqual("720", record.Payload.WorkerSettings["Watchers:FacebookPage:Sources:news:IntervalSeconds"]);
        Assert.AreEqual("preprocesspostcommand", record.Payload.WorkerSettings["Routes:WhatsApp:inbox-relay:NextHop:Queue"]);
        string payload = PreparedRoutingWire.Json(record.Payload);
        Assert.AreEqual(payload, PreparedRoutingWire.Json(PreparedRoutingWire.Parse(payload)));
        Assert.IsFalse(payload.Contains("@c.us", StringComparison.Ordinal));
        Assert.IsFalse(payload.Contains("-label", StringComparison.Ordinal));
        Assert.IsFalse(payload.Contains("ApiKey", StringComparison.OrdinalIgnoreCase));
        string summary = JsonSerializer.Serialize(first, RoutingDraftWire.Options);
        Assert.IsFalse(summary.Contains("@g.us", StringComparison.Ordinal));
        Assert.IsFalse(summary.Contains(SenderSlot, StringComparison.Ordinal));
        Assert.IsFalse(summary.Contains(record.Payload.Sender.AccountFingerprint, StringComparison.Ordinal));

        // Reopen the prepared projection with the actual runtime parsers.
        var root = new ConfigurationBuilder().AddInMemoryCollection(record.Payload.WorkerSettings.Select(x =>
            KeyValuePair.Create<string, string?>(x.Key, x.Value))).AddInMemoryCollection(new Dictionary<string, string?>
            { ["RoutingRevision"] = first.Revision }).Build();
        var routes = PreprocessRouteSettings.Read(root, [SourceKind.FacebookPage, SourceKind.WhatsApp], true);
        var reader = ReaderSources.Select(root.GetSection("Watchers:WhatsApp"), routes.Projection);
        Assert.AreEqual("north", reader.AccountAlias);
        Assert.IsTrue(reader.Groups.ContainsKey("200@g.us"));
        var (schedule, _, _) = PagePolling.ReadConfiguration(root.GetSection("Watchers:FacebookPage"), routes.Projection);
        Assert.AreEqual(TimeSpan.FromSeconds(720), schedule.Pages.Single().Interval);
    }

    [TestMethod]
    public async Task ChangedBindingCreatesAnotherRevisionAndNeverReplacesPreviousOrCrossesEnvironment()
    {
        var store = new Store(); var catalog = new Catalog();
        var drafts = new RoutingDraftService(Env, catalog, store, new Clock());
        var revisions = new RoutingRevisionService(Env, drafts, catalog, store, new Clock());
        var draft = await drafts.SaveAsync(Input, Token);
        var first = await revisions.PrepareAsync(draft.DraftId, Token);
        catalog.Current = Snapshot with { SenderGroups = [new("north", "same", "101@g.us", "same-label")] };
        var next = await revisions.PrepareAsync(draft.DraftId, Token);
        Assert.AreNotEqual(first.Revision, next.Revision);
        Assert.AreEqual("100@g.us", store.Rows[first.Revision].Payload.SenderGroups["same"]);
        Assert.AreEqual("101@g.us", store.Rows[next.Revision].Payload.SenderGroups["same"]);
        catalog.Current = Snapshot with { SenderAccount = Snapshot.SenderAccount! with { State = LinkState.Pending } };
        await Problem(OnboardingProblem.Conflict, () => revisions.PrepareAsync(draft.DraftId, Token));
        catalog.Current = Snapshot with { ReaderAccounts = [] };
        await Problem(OnboardingProblem.Conflict, () => revisions.PrepareAsync(draft.DraftId, Token));
        Assert.HasCount(2, store.Rows);
        var prod = new RoutingRevisionService(DeploymentEnvironment.Prod, drafts, catalog, store, new Clock());
        await Problem(OnboardingProblem.Unavailable, () => prod.GetAsync(first.Revision, Token));
    }

    [TestMethod]
    public async Task LostInsertIsReconciledWithoutRepeatAndMalformedOrMissingRevisionIsRejected()
    {
        foreach (bool committed in new[] { true, false })
        {
            var store = new Store { FailInsert = true, CommitBeforeFailure = committed };
            var catalog = new Catalog();
            var drafts = new RoutingDraftService(Env, catalog, store, new Clock());
            var revisions = new RoutingRevisionService(Env, drafts, catalog, store, new Clock());
            var draft = await drafts.SaveAsync(Input, Token);
            if (committed)
            {
                var saved = await revisions.PrepareAsync(draft.DraftId, Token);
                Assert.AreEqual(saved, await revisions.GetAsync(saved.Revision, Token));
                var row = store.Rows[saved.Revision];
                store.Rows[saved.Revision] = row with { DraftId = "draft-" + new string('a', 64) };
                await Problem(OnboardingProblem.Unavailable, () => revisions.GetAsync(saved.Revision, Token));
            }
            else await Problem(OnboardingProblem.Unavailable, () => revisions.PrepareAsync(draft.DraftId, Token));
            Assert.AreEqual(1, store.RevisionInserts);
            await Problem(OnboardingProblem.Invalid, () => revisions.GetAsync("anything", Token));
            await Problem(OnboardingProblem.Missing, () => revisions.GetAsync("r-" + new string('f', 64), Token));
        }
    }

    private static async Task Problem(OnboardingProblem problem, Func<Task> action)
    {
        var failure = await Assert.ThrowsAsync<OnboardingException>(action);
        Assert.AreEqual(problem, failure.Problem);
    }

    private sealed class Clock : TimeProvider { public override DateTimeOffset GetUtcNow() => Created; }
    private sealed class Catalog : IRoutingDraftCatalogReader
    {
        internal RoutingDraftCatalog Current { get; set; } = Snapshot;
        public Task<RoutingDraftCatalog> ReadAsync(RoutingDraftRequest input, CancellationToken token) => Task.FromResult(Current);
        public Task<RoutingDraftChoices> ChoicesAsync(CancellationToken token) => throw new InvalidOperationException();
        public Task<IReadOnlyList<string>> ReaderGroupsAsync(string alias, CancellationToken token) => throw new InvalidOperationException();
    }
    private sealed class Store : IRoutingDraftStore, IRoutingRevisionStore
    {
        private readonly Dictionary<string, RoutingDraftRecord> drafts = [];
        internal Dictionary<string, PreparedRoutingRevision> Rows { get; } = [];
        internal int RevisionInserts { get; private set; }
        internal bool FailInsert { get; init; }
        internal bool CommitBeforeFailure { get; init; }
        public Task<RoutingDraftRecord?> ReadDraftAsync(string id, CancellationToken token)
            => Task.FromResult<RoutingDraftRecord?>(drafts.GetValueOrDefault(id));
        public Task<IReadOnlyList<RoutingDraftRecord>> ListDraftsAsync(CancellationToken token)
            => Task.FromResult<IReadOnlyList<RoutingDraftRecord>>(drafts.Values.ToArray());
        public Task InsertDraftAsync(RoutingDraftRecord record, CancellationToken token)
        {
            drafts.Add(record.DraftId, record);
            return Task.CompletedTask;
        }
        public Task<PreparedRoutingRevision?> ReadRevisionAsync(string revision, CancellationToken token)
            => Task.FromResult<PreparedRoutingRevision?>(Rows.GetValueOrDefault(revision));
        public Task InsertRevisionAsync(PreparedRoutingRevision record, CancellationToken token)
        {
            RevisionInserts++;
            if (!FailInsert || CommitBeforeFailure) Rows.Add(record.Revision, record);
            if (FailInsert) throw new OnboardingException(OnboardingProblem.Unavailable);
            return Task.CompletedTask;
        }
    }
}
