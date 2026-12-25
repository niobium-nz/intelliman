using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Server.Onboarding;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class RoutingDraftServiceTests
{
    private static readonly CancellationToken Token = CancellationToken.None;
    private static readonly DateTimeOffset FixedTime = new(2026, 12, 25, 0, 0, 0, TimeSpan.Zero);
    private const DeploymentEnvironment Env = DeploymentEnvironment.Test;

    private static RoutingDraftRequest Request(string sender = "North", string source = "News", string group = "Sales")
        => new(sender, new("LurkApiPublic"), [new(SourceKind.FacebookPage, source, PageId: "123",
            WatchStartUtc: "2026-12-25T00:00:00Z")],
            [new("Relay", SourceKind.FacebookPage, source, "Destination", [new(sender, group)])]);

    private static RoutingDraftRequest WhatsAppRequest()
        => new("North", null, [new(SourceKind.WhatsApp, "Inbox", AccountAlias: "Reader", GroupAlias: "Same")],
            [new("Relay", SourceKind.WhatsApp, "Inbox", "Destination", [new("North", "Sales")])]);

    private static RoutingDraftCatalog Catalog => new(Env, ["north"], ["reader"],
        [new("north", "sales", "100@g.us", "fixture sender label")],
        [new("reader", "same", "200@g.us", "fixture reader label")], false, []);

    private static RoutingDraftService Service(Store store, IRoutingDraftCatalogReader? reader = null)
        => new(Env, reader ?? new CatalogReader(), store, new FixedClock());

    [TestMethod]
    public async Task PreviewNeverPersistsAndRepeatedEquivalentSaveReopensOneImmutableRecord()
    {
        Store store = new();
        var service = Service(store);
        var plan = await service.PreviewAsync(Request(), Token);
        Assert.AreEqual("north", plan.SenderAccountAlias);
        Assert.AreEqual(0, store.Reads);
        Assert.AreEqual(0, store.Inserts);
        var first = await service.SaveAsync(Request(), Token);
        var second = await service.SaveAsync(Request("north", "news", "sales"), Token);
        Assert.AreEqual(first, second);
        Assert.AreEqual(FixedTime, first.CreatedUtc);
        Assert.AreEqual(1, store.Inserts);
        Assert.AreEqual(3, store.Reads);
        Assert.AreEqual(first.DraftId, RoutingDraftWire.Id(Env, plan));
        Assert.AreNotEqual(first.DraftId, RoutingDraftWire.Id(DeploymentEnvironment.Prod, plan));
        string json = RoutingDraftWire.Json(first.Draft);
        Assert.AreEqual(json, RoutingDraftWire.Json(RoutingDraftWire.Parse(json)));
        Assert.IsFalse(json.Contains("100@g.us", StringComparison.Ordinal));
        Assert.IsFalse(json.Contains("fixture sender", StringComparison.Ordinal));
    }

    [TestMethod]
    public async Task ConflictingAndUncertainInsertOnlyReopenSameIdentityAndNeverRepeatWrite()
    {
        foreach (OnboardingProblem failure in new[] { OnboardingProblem.Conflict, OnboardingProblem.Unavailable })
        {
            Store store = new() { Failure = failure, CommitBeforeFailure = true };
            var record = await Service(store).SaveAsync(Request(), Token);
            Assert.AreEqual(record.DraftId, store.Rows.Single().Key);
            Assert.AreEqual(1, store.Inserts);
            Assert.AreEqual(2, store.Reads);
        }
        Store missing = new() { Failure = OnboardingProblem.Unavailable };
        await Problem(OnboardingProblem.Unavailable, () => Service(missing).SaveAsync(Request(), Token));
        Assert.AreEqual(1, missing.Inserts);
        Assert.AreEqual(2, missing.Reads);
        Assert.HasCount(0, missing.Rows);

        Store vanished = new() { CommitBeforeFailure = false, SuppressInsert = true };
        await Problem(OnboardingProblem.Unavailable, () => Service(vanished).SaveAsync(Request(), Token));
        Assert.AreEqual(1, vanished.Inserts);
        Assert.AreEqual(2, vanished.Reads);
    }

    [TestMethod]
    public async Task ReadAndListEnforceExactEnvironmentAndContentAndReturnLogicalSummary()
    {
        Store store = new();
        var service = Service(store);
        var first = await service.SaveAsync(Request(), Token);
        var second = await service.SaveAsync(WhatsAppRequest(), Token);
        store.Rows[second.DraftId] = second with { CreatedUtc = FixedTime.AddMinutes(1) };
        Assert.AreEqual(first, await service.GetAsync(first.DraftId, Token));
        var list = await service.ListAsync(Token);
        Assert.HasCount(2, list);
        Assert.AreEqual(second.DraftId, list[0].DraftId);
        Assert.AreEqual("north", list[0].SenderAccountAlias);
        Assert.AreEqual(1, list[0].SourceCount);
        Assert.AreEqual(1, list[0].RouteCount);
        await Problem(OnboardingProblem.Invalid, () => service.GetAsync("invalid", Token));
        await Problem(OnboardingProblem.Missing, () => service.GetAsync("draft-" + new string('a', 64), Token));
        foreach (RoutingDraftRecord corrupt in new[]
        {
            first with { Environment = DeploymentEnvironment.Prod },
            first with { Draft = first.Draft with { SenderAccountAlias = "another" } },
            first with { CreatedUtc = FixedTime.ToOffset(TimeSpan.FromHours(1)) },
            first with { Draft = first.Draft with { Routes = [] } },
            first with { DraftId = second.DraftId }
        })
        {
            store.Rows[first.DraftId] = corrupt;
            await Problem(OnboardingProblem.Unavailable, () => service.GetAsync(first.DraftId, Token));
            await Problem(OnboardingProblem.Unavailable, () => service.ListAsync(Token));
        }
    }

    [TestMethod]
    public async Task RejectInvalidLogicalInputAndOversizedDraftBeforeWriting()
    {
        Store store = new();
        var service = Service(store);
        await Problem(OnboardingProblem.Invalid, () => service.SaveAsync(Request(group: "missing"), Token));
        var oversized = Request() with { SenderAccountAlias = new string('x', RoutingDraftWire.MaximumJsonLength) };
        await Problem(OnboardingProblem.Invalid, () => service.SaveAsync(oversized, Token));
        Assert.AreEqual(0, store.Inserts);
        Assert.AreEqual(0, store.Reads);
    }

    [TestMethod]
    public async Task CatalogReadsOnlyChosenLinkedRoleAccountsAndTheirSavedGroups()
    {
        CatalogStore sender = new("north", "100@c.us", "sales");
        CatalogStore reader = new("reader", "200@c.us", "same");
        var adapter = new RoutingDraftCatalogReader(Env, sender, reader, false, []);
        var plan = await new RoutingDraftService(Env, adapter, new Store(), new FixedClock())
            .PreviewAsync(WhatsAppRequest(), Token);
        Assert.AreEqual("reader", plan.Sources.Single().AccountAlias);
        CollectionAssert.AreEqual(new[] { "account:north", "groups:north" }, sender.Calls.ToArray());
        CollectionAssert.AreEqual(new[] { "account:reader", "groups:reader" }, reader.Calls.ToArray());
        sender.Calls.Clear();
        reader.Calls.Clear();
        var pagesOnly = new RoutingDraftCatalogReader(Env, sender, null, false, []);
        _ = await pagesOnly.ReadAsync(Request(), Token);
        CollectionAssert.AreEqual(new[] { "account:north", "groups:north" }, sender.Calls.ToArray());
        Assert.HasCount(0, reader.Calls);
        await Problem(OnboardingProblem.Unavailable, () => pagesOnly.ReadAsync(WhatsAppRequest(), Token));
        sender.Linked = false;
        await Problem(OnboardingProblem.Conflict, () => adapter.ReadAsync(Request(), Token));
        sender.Linked = true;
        reader.Linked = false;
        await Problem(OnboardingProblem.Conflict, () => adapter.ReadAsync(WhatsAppRequest(), Token));
    }

    [TestMethod]
    public async Task ChoicesAndGroupListsExposeOnlyLinkedLogicalReaderAliases()
    {
        CatalogStore sender = new("north", "100@c.us", "sales");
        CatalogStore reader = new("reader", "200@c.us", "same");
        var adapter = new RoutingDraftCatalogReader(Env, sender, reader, true, [new("brief", "v1")]);
        var choices = await adapter.ChoicesAsync(Token);
        CollectionAssert.AreEqual(new[] { "reader" }, choices.LinkedReaders.ToArray());
        Assert.HasCount(2, choices.PageBackends);
        Assert.AreEqual("brief", choices.RewriteProfiles.Single().ProfileId);
        CollectionAssert.AreEqual(new[] { "same" }, (await adapter.ReaderGroupsAsync("Reader", Token)).ToArray());
        CollectionAssert.AreEqual(new[] { "accounts", "account:reader", "groups:reader" }, reader.Calls.ToArray());
        Assert.HasCount(0, sender.Calls);
        reader.Linked = false;
        Assert.HasCount(0, (await adapter.ChoicesAsync(Token)).LinkedReaders);
        await Problem(OnboardingProblem.Conflict, () => adapter.ReaderGroupsAsync("reader", Token));
        Assert.HasCount(0, (await new RoutingDraftCatalogReader(Env, sender, null, false, [])
            .ChoicesAsync(Token)).LinkedReaders);
    }

    private static async Task Problem(OnboardingProblem expected, Func<Task> action)
    {
        var error = await Assert.ThrowsAsync<OnboardingException>(action);
        Assert.AreEqual(expected, error.Problem);
    }

    private sealed class FixedClock : TimeProvider
    {
        public override DateTimeOffset GetUtcNow() => FixedTime;
    }

    private sealed class CatalogReader : IRoutingDraftCatalogReader
    {
        public Task<RoutingDraftCatalog> ReadAsync(RoutingDraftRequest input, CancellationToken token) => Task.FromResult(Catalog);
        public Task<RoutingDraftChoices> ChoicesAsync(CancellationToken token)
            => Task.FromResult(new RoutingDraftChoices(["reader"], ["LurkApiPublic"], []));
        public Task<IReadOnlyList<string>> ReaderGroupsAsync(string alias, CancellationToken token)
            => Task.FromResult<IReadOnlyList<string>>(["same"]);
    }

    private sealed class Store : IRoutingDraftStore
    {
        internal Dictionary<string, RoutingDraftRecord> Rows { get; } = new();
        internal int Reads { get; private set; }
        internal int Inserts { get; private set; }
        internal OnboardingProblem? Failure { get; init; }
        internal bool CommitBeforeFailure { get; init; }
        internal bool SuppressInsert { get; init; }

        public Task<RoutingDraftRecord?> ReadDraftAsync(string id, CancellationToken token)
        {
            Reads++;
            return Task.FromResult<RoutingDraftRecord?>(Rows.GetValueOrDefault(id));
        }

        public Task<IReadOnlyList<RoutingDraftRecord>> ListDraftsAsync(CancellationToken token)
            => Task.FromResult<IReadOnlyList<RoutingDraftRecord>>(Rows.Values.ToArray());

        public Task InsertDraftAsync(RoutingDraftRecord record, CancellationToken token)
        {
            Inserts++;
            if (!SuppressInsert && (Failure is null || CommitBeforeFailure)) Rows.Add(record.DraftId, record);
            if (Failure is { } failure) throw new OnboardingException(failure);
            return Task.CompletedTask;
        }
    }

    private sealed class CatalogStore(string alias, string identity, string group) : IOnboardingStore
    {
        internal List<string> Calls { get; } = [];
        internal bool Linked { get; set; } = true;

        public Task<IReadOnlyList<AccountBinding>> AccountsAsync(CancellationToken token)
        {
            Calls.Add("accounts");
            return Task.FromResult<IReadOnlyList<AccountBinding>>([new(alias, "fictional-slot", Linked ? LinkState.Linked : LinkState.Pending,
                Linked ? identity : null)]);
        }
        public Task InsertAccountAsync(AccountBinding account, CancellationToken token) => throw new InvalidOperationException("Unexpected write.");
        public Task UpdateAccountAsync(AccountBinding current, AccountBinding next, CancellationToken token) => throw new InvalidOperationException("Unexpected write.");
        public Task InsertGroupAsync(GroupBinding binding, CancellationToken token) => throw new InvalidOperationException("Unexpected write.");
        public Task<AccountBinding?> AccountAsync(string selected, CancellationToken token)
        {
            Calls.Add("account:" + selected);
            return Task.FromResult<AccountBinding?>(alias == selected
                ? new AccountBinding(alias, "fictional-slot", Linked ? LinkState.Linked : LinkState.Pending, Linked ? identity : null) : null);
        }

        public Task<IReadOnlyList<GroupBinding>> GroupsAsync(string selected, CancellationToken token)
        {
            Calls.Add("groups:" + selected);
            return Task.FromResult<IReadOnlyList<GroupBinding>>([new(selected, group, identity.StartsWith("100", StringComparison.Ordinal)
                ? "100@g.us" : "200@g.us", "fixture only")]);
        }
    }
}
