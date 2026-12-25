using Intelliman.Server.Onboarding;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class WhatsAppOnboardingTests
{
    private static readonly CancellationToken Token = CancellationToken.None;

    [TestMethod]
    public async Task AnotherAccountCanBeCancelledWithoutReplacingAnExistingLink()
    {
        Store store = new();
        Runtime runtime = new();
        WhatsAppOnboarding ui = new(store, runtime);
        await LinkAsync(ui, runtime, "reader");
        await ui.BeginAsync("other", Token);
        string candidate = runtime.LastStarted!;
        Assert.AreEqual("ScanQrCode", (await ui.CheckAsync("other", Token)).Status);
        CollectionAssert.AreEqual(new byte[] { 1, 2, 3 }, await ui.QrAsync("other", Token));
        await ui.CancelAsync("other", Token);

        CollectionAssert.AreEqual(new[] { "reader" }, (await ui.ListAsync(Token)).Select(a => a.Alias).ToArray());
        CollectionAssert.AreEqual(new[] { candidate }, runtime.Stopped.ToArray());
        Assert.AreEqual("Linked", (await ui.CheckAsync("reader", Token)).Status);
        await ui.BeginAsync("Other", Token);
        Assert.AreNotEqual(candidate, runtime.LastStarted);
        await RejectedAsync(OnboardingProblem.Conflict, () => ui.BeginAsync("READER", Token));
    }

    [TestMethod]
    public async Task RefreshReusesThePendingSlotAndNeverRestartsACompletedOrMissingLink()
    {
        Store store = new();
        Runtime runtime = new();
        WhatsAppOnboarding ui = new(store, runtime);
        await LinkAsync(ui, runtime, "sender");
        await ui.BeginAsync("candidate", Token);
        string slot = runtime.LastStarted!;
        await ui.RefreshPendingAsync("candidate", Token);
        Assert.AreEqual(0, runtime.ExistingStarts);

        runtime.Accounts[slot] = new(RuntimeState.Failed, null);
        runtime.ExistingStartingReads = 2;
        await ui.RefreshPendingAsync("candidate", Token);
        await ui.RefreshPendingAsync("candidate", Token);
        Assert.AreEqual(1, runtime.ExistingStarts);
        CollectionAssert.AreEqual(new[] { slot }, runtime.Stopped.ToArray());
        Assert.AreEqual(slot, runtime.LastStarted);
        Assert.AreEqual(2, runtime.NewStarts);

        runtime.Accounts[slot] = new(RuntimeState.Working, "new-test-link");
        await ui.RefreshPendingAsync("candidate", Token);
        Assert.AreEqual("Linked", (await ui.CheckAsync("candidate", Token)).Status);
        Assert.AreEqual("Linked", (await ui.CheckAsync("sender", Token)).Status);
        await RejectedAsync(OnboardingProblem.Conflict, () => ui.RefreshPendingAsync("candidate", Token));
        await RejectedAsync(OnboardingProblem.Missing, () => ui.RefreshPendingAsync("unknown", Token));
        Assert.AreEqual(1, runtime.ExistingStarts);
        Assert.AreEqual(2, runtime.NewStarts);
    }

    [TestMethod]
    public async Task RestartRetainsLinkedAccountsAndBothAccountsCanUseTheSameGroupAlias()
    {
        Store store = new();
        Runtime runtime = new();
        WhatsAppOnboarding ui = new(store, runtime);
        string a = await LinkAsync(ui, runtime, "first");
        string b = await LinkAsync(ui, runtime, "second");
        runtime.Groups[a] = [Group("101", "First group")];
        runtime.Groups[b] = [Group("202", "Second group")];
        GroupChoice first = (await ui.GroupsAsync("first", Token)).Available.Single();
        GroupChoice second = (await ui.GroupsAsync("second", Token)).Available.Single();
        await ui.AddGroupAsync("first", "news", first.Choice, Token);
        await ui.AddGroupAsync("second", "News", second.Choice, Token);

        WhatsAppOnboarding restarted = new(store, runtime);
        Assert.AreEqual("101", (await restarted.ResolveAsync("first", "News", Token)).Address);
        Assert.AreEqual("202", (await restarted.ResolveAsync("second", "news", Token)).Address);
        Assert.IsTrue((await restarted.GroupsAsync("first", Token)).Saved.Single().Selectable);
        await RejectedAsync(OnboardingProblem.Conflict,
            () => restarted.AddGroupAsync("first", "again", first.Choice, Token));
        GroupChoice fresh = (await restarted.GroupsAsync("first", Token)).Available.Single();
        await RejectedAsync(OnboardingProblem.Conflict,
            () => restarted.AddGroupAsync("first", "NEWS", fresh.Choice, Token));
        Assert.AreEqual(2, runtime.NewStarts);
    }

    [TestMethod]
    public async Task ExplicitSenderExportContainsOnlySelectedAliasesFromTheSameVerifiedAccount()
    {
        Store store = new();
        Runtime runtime = new();
        WhatsAppOnboarding ui = new(store, runtime);
        string first = await LinkAsync(ui, runtime, "first");
        string second = await LinkAsync(ui, runtime, "second");
        runtime.Groups[first] = [Group("101", "News"), Group("102", "Sports")];
        runtime.Groups[second] = [Group("201", "Other account")];
        foreach (GroupChoice choice in (await ui.GroupsAsync("first", Token)).Available)
        {
            await ui.AddGroupAsync("first", choice.Name, choice.Choice, Token);
        }
        await ui.AddGroupAsync("second", "news", (await ui.GroupsAsync("second", Token)).Available.Single().Choice, Token);

        SenderBindingExport export = await ui.ExportSenderBindingsAsync("first", "NEWS", Token);
        Assert.AreEqual("first", export.AccountAlias);
        Assert.AreEqual(first, export.Slot);
        Assert.AreEqual(64, export.AccountFingerprint.Length);
        Assert.AreEqual("101", export.DestinationGroups.Single().Value);
        CollectionAssert.AreEquivalent(new[] { "news", "sports" },
            (await ui.ExportSenderBindingsAsync("first", "news,sports", Token)).DestinationGroups.Keys.ToArray());
        Assert.AreEqual("201", (await ui.ExportSenderBindingsAsync("second", "news", Token)).DestinationGroups["news"]);
        await RejectedAsync(OnboardingProblem.Invalid, () => ui.ExportSenderBindingsAsync("first", "news,NEWS", Token));
        await RejectedAsync(OnboardingProblem.Missing, () => ui.ExportSenderBindingsAsync("second", "sports", Token));
        runtime.Groups[first] = [Group("102", "Sports")];
        await RejectedAsync(OnboardingProblem.Conflict, () => ui.ExportSenderBindingsAsync("first", "news,sports", Token));
        runtime.Accounts[first] = new(RuntimeState.Working, "changed-account");
        await RejectedAsync(OnboardingProblem.Unavailable, () => ui.ExportSenderBindingsAsync("first", "sports", Token));
        Assert.AreEqual(2, runtime.NewStarts);
    }

    [TestMethod]
    public async Task ChangedGroupAccessIsNeverSelectableOrRebound()
    {
        Store store = new();
        Runtime runtime = new();
        WhatsAppOnboarding ui = new(store, runtime);
        string slot = await LinkAsync(ui, runtime, "sender");
        runtime.Groups[slot] = [Group("777", "News"), Group("555", "Same"), Group("666", "Same")];
        GroupChoice choice = (await ui.GroupsAsync("sender", Token)).Available.Single();
        await ui.AddGroupAsync("sender", "news", choice.Choice, Token);
        runtime.Groups[slot] = [Group("888", "News")];

        GroupInventory changed = await ui.GroupsAsync("sender", Token);
        Assert.IsFalse(changed.Saved.Single().Selectable);
        await RejectedAsync(OnboardingProblem.Conflict, () => ui.ResolveAsync("sender", "news", Token));
        await RejectedAsync(OnboardingProblem.Conflict, () => ui.AddGroupAsync("sender", "new", choice.Choice, Token));
        await RejectedAsync(OnboardingProblem.Conflict,
            () => ui.AddGroupAsync("sender", "news", changed.Available.Single().Choice, Token));
        runtime.Accounts[slot] = new(RuntimeState.Working, "other-account");
        Assert.AreEqual("AccountChanged", (await ui.CheckAsync("sender", Token)).Status);
        await RejectedAsync(OnboardingProblem.Unavailable, () => ui.GroupsAsync("sender", Token));
    }

    [TestMethod]
    public async Task RefusesInvalidInputUnverifiedReadbackAndCancellationRacingACompletedScan()
    {
        Store store = new();
        Runtime runtime = new();
        WhatsAppOnboarding ui = new(store, runtime);
        await RejectedAsync(OnboardingProblem.Invalid, () => ui.BeginAsync("../account", Token));
        await RejectedAsync(OnboardingProblem.Invalid, () => ui.BeginAsync("with spaces", Token));
        await RejectedAsync(OnboardingProblem.Missing, () => ui.CheckAsync("unknown", Token));
        await ui.BeginAsync("account", Token);
        string slot = runtime.LastStarted!;
        runtime.Accounts[slot] = new(RuntimeState.Working, "identity");
        await RejectedAsync(OnboardingProblem.Conflict, () => ui.CancelAsync("account", Token));
        await RejectedAsync(OnboardingProblem.Conflict, () => ui.QrAsync("account", Token));
        Assert.AreEqual(0, runtime.Stopped.Count);
        Assert.AreEqual("Linked", (await ui.CheckAsync("account", Token)).Status);

        runtime.Groups[slot] = [Group("123", "Private")];
        GroupChoice choice = (await ui.GroupsAsync("account", Token)).Available.Single();
        store.SkipGroupWrite = true;
        await RejectedAsync(OnboardingProblem.Conflict, () => ui.AddGroupAsync("account", "news", choice.Choice, Token));
        Assert.AreEqual(0, (await ui.GroupsAsync("account", Token)).Saved.Length);
    }

    [TestMethod]
    public async Task StopsIncompleteProviderStartupWithoutAffectingOtherSlots()
    {
        Store store = new();
        Runtime runtime = new();
        WhatsAppOnboarding ui = new(store, runtime);
        runtime.RefuseStart = true;
        await RejectedAsync(OnboardingProblem.Unavailable, () => ui.BeginAsync("failed", Token));
        Assert.AreEqual("Missing", (await ui.CheckAsync("failed", Token)).Status);
        await ui.CancelAsync("failed", Token);
        Assert.AreEqual(0, (await ui.ListAsync(Token)).Length);
        Assert.AreEqual(0, runtime.Stopped.Count);
        runtime.RefuseStart = false;
        string slot = await LinkAsync(ui, runtime, "failed");
        runtime.Accounts[slot] = new(RuntimeState.Stopped, "failed");
        runtime.ExistingStartingReads = 1;
        Assert.AreEqual("Linked", (await ui.ListAsync(Token)).Single().Status);
        Assert.AreEqual(0, runtime.ExistingStarts);
        _ = await ui.GroupsAsync("failed", Token);
        Assert.AreEqual(1, runtime.ExistingStarts);
    }

    [TestMethod]
    public async Task PausingAnExistingLinkKeepsItsAccountAndAliases()
    {
        Store store = new();
        Runtime runtime = new();
        WhatsAppOnboarding ui = new(store, runtime);
        string slot = await LinkAsync(ui, runtime, "sender");
        runtime.Groups[slot] = [Group("109", "Community")];
        GroupChoice group = (await ui.GroupsAsync("sender", Token)).Available.Single();
        await ui.AddGroupAsync("sender", "community", group.Choice, Token);
        Assert.AreEqual("Stopped", (await ui.PauseAsync("sender", Token)).Status);
        Assert.AreEqual("Linked", (await ui.ListAsync(Token)).Single().Status);
        CollectionAssert.AreEqual(new[] { slot }, runtime.Stopped.ToArray());
        WhatsAppOnboarding restarted = new(store, runtime);
        Assert.IsTrue((await restarted.GroupsAsync("sender", Token)).Saved.Single().Selectable);
        Assert.AreEqual(1, runtime.NewStarts);
        Assert.AreEqual(1, runtime.ExistingStarts);
    }

    [TestMethod]
    public async Task ColdGroupPollingKeepsOneSavedLinkStartAndOneReadDespiteBrowserCancellation()
    {
        Store store=new(); Runtime runtime=new(); WhatsAppOnboarding ui=new(store,runtime);
        string slot=await LinkAsync(ui,runtime,"sender");
        RuntimeGroup group=Group("109","Community");
        runtime.Groups[slot]=[group];
        GroupChoice choice=(await ui.GroupsAsync("sender",Token)).Available.Single();
        await ui.AddGroupAsync("sender","community",choice.Choice,Token);
        await ui.PauseAsync("sender",Token);
        runtime.SlowGroupRead=new(TaskCreationOptions.RunContinuationsAsynchronously);
        using CancellationTokenSource abandoned=new();
        await RejectedAsync(OnboardingProblem.GroupsLoading,()=>ui.PollGroupsAsync("sender",abandoned.Token));
        abandoned.Cancel();
        await RejectedAsync(OnboardingProblem.GroupsLoading,()=>ui.PollGroupsAsync("sender",Token));
        Assert.AreEqual(1,runtime.ExistingStarts);
        Assert.AreEqual(1,runtime.SlowGroupReads);
        runtime.SlowGroupRead.TrySetResult([group]);
        GroupInventory result=await PollGroupResult(ui,"sender");
        Assert.IsTrue(result.Saved.Single().Selectable);
        Assert.AreEqual(1,result.Available.Length);
        Assert.AreEqual(1,runtime.ExistingStarts);
        Assert.AreEqual(1,runtime.SlowGroupReads);
    }

    [TestMethod]
    public async Task CatalogUnavailabilityIsReadOnlyAndRefusesStartUntilSavedBindingsCanBeVerified()
    {
        Store store=new(); Runtime runtime=new(); WhatsAppOnboarding ui=new(store,runtime);
        string slot=await LinkAsync(ui,runtime,"sender");
        RuntimeGroup group=Group("109","Community");
        runtime.Groups[slot]=[group];
        GroupChoice choice=(await ui.GroupsAsync("sender",Token)).Available.Single();
        await ui.AddGroupAsync("sender","community",choice.Choice,Token);
        await ui.PauseAsync("sender",Token);
        store.GroupReadFailures=2;
        await RejectedAsync(OnboardingProblem.GroupCatalogRead,()=>PollGroupResult(ui,"sender"));
        Assert.AreEqual(0,runtime.ExistingStarts);
        Assert.AreEqual(RuntimeState.Stopped,runtime.Accounts[slot].State);
        store.GroupReadFailures=1;
        GroupInventory restored=await PollGroupResult(ui,"sender");
        Assert.IsTrue(restored.Saved.Single().Selectable);
        Assert.AreEqual(1,runtime.ExistingStarts);
        Assert.AreEqual(1,runtime.NewStarts);
    }

    [TestMethod]
    public async Task LostNamedStartResponseIsReconciledWithoutRepeatingStart()
    {
        Store store=new(); Runtime runtime=new(); WhatsAppOnboarding ui=new(store,runtime);
        string slot=await LinkAsync(ui,runtime,"sender");
        string other=await LinkAsync(ui,runtime,"other");
        RuntimeGroup group=Group("109","Community");
        runtime.Groups[slot]=[group];
        GroupChoice choice=(await ui.GroupsAsync("sender",Token)).Available.Single();
        await ui.AddGroupAsync("sender","community",choice.Choice,Token);
        await ui.PauseAsync("sender",Token);
        runtime.ExistingStartReplyLost=true;
        runtime.ExistingStartingReads=1;
        GroupInventory result=await PollGroupResult(ui,"sender");
        Assert.IsTrue(result.Saved.Single().Selectable);
        Assert.AreEqual(1,runtime.ExistingStarts);
        Assert.AreEqual(2,runtime.NewStarts);
        Assert.AreEqual(RuntimeState.Working,runtime.Accounts[other].State);
        Assert.AreEqual(LinkState.Linked,(await store.AccountAsync("sender",Token))!.State);
    }

    [TestMethod]
    public async Task UncertainStartCannotBeRepeatedAfterTerminalIdentityRefusal()
    {
        Store store=new(); Runtime runtime=new(); WhatsAppOnboarding ui=new(store,runtime);
        string slot=await LinkAsync(ui,runtime,"sender");
        var identity=runtime.Accounts[slot].Identity;
        runtime.Groups[slot]=[Group("109","Community")];
        await ui.PauseAsync("sender",Token);
        runtime.ExistingStartReplyLost=true;
        runtime.GroupStatusScript.Enqueue(new(RuntimeState.Stopped,null));
        runtime.GroupStatusScript.Enqueue(new(RuntimeState.ScanQrCode,null));
        await RejectedAsync(OnboardingProblem.GroupResumeIdentity,()=>PollGroupResult(ui,"sender"));
        Assert.AreEqual(1,runtime.ExistingStarts);
        runtime.GroupStatusScript.Enqueue(new(RuntimeState.Stopped,null));
        runtime.GroupStatusScript.Enqueue(new(RuntimeState.Working,identity));
        GroupInventory restored=await PollGroupResult(ui,"sender");
        Assert.AreEqual(1,restored.Available.Length);
        Assert.AreEqual(1,runtime.ExistingStarts);
        Assert.AreEqual(1,runtime.NewStarts);
        Assert.AreEqual(identity,(await store.AccountAsync("sender",Token))!.Identity);
    }

    [TestMethod]
    public async Task ColdEmptyMembershipRetriesOnlyMetadataAndDoesNotInventSavedAvailability()
    {
        Store store=new(); Runtime runtime=new(); WhatsAppOnboarding ui=new(store,runtime);
        string slot=await LinkAsync(ui,runtime,"sender");
        RuntimeGroup group=Group("109","Community");
        runtime.Groups[slot]=[group];
        GroupChoice choice=(await ui.GroupsAsync("sender",Token)).Available.Single();
        await ui.AddGroupAsync("sender","community",choice.Choice,Token);
        await ui.PauseAsync("sender",Token);
        runtime.SlowGroupScript.Enqueue([]);
        runtime.SlowGroupScript.Enqueue([group]);
        GroupInventory recovered=await PollGroupResult(ui,"sender");
        Assert.IsTrue(recovered.Saved.Single().Selectable);
        Assert.AreEqual(1,runtime.ExistingStarts);
        Assert.AreEqual(2,runtime.SlowGroupReads);
        runtime.SlowGroupScript.Enqueue([]);
        runtime.SlowGroupScript.Enqueue([]);
        GroupInventory absent=await PollGroupResult(ui,"sender");
        Assert.IsFalse(absent.Saved.Single().Selectable);
        Assert.AreEqual(0,absent.Available.Length);
        Assert.AreEqual(1,runtime.ExistingStarts);
        Assert.AreEqual(4,runtime.SlowGroupReads);
    }

    [TestMethod]
    public async Task AnAbandonedGroupSnapshotCannotResumeAnAccountJustPausedByAnotherOperator()
    {
        Store store=new(); Runtime runtime=new(); WhatsAppOnboarding ui=new(store,runtime);
        string slot=await LinkAsync(ui,runtime,"sender");
        RuntimeGroup group=Group("109","Community");
        runtime.Groups[slot]=[group];
        runtime.SlowGroupRead=new(TaskCreationOptions.RunContinuationsAsynchronously);
        await RejectedAsync(OnboardingProblem.GroupsLoading,()=>ui.PollGroupsAsync("sender",Token));
        Task<AccountView> paused=ui.PauseAsync("sender",Token);
        var gate=runtime.SlowGroupRead;
        runtime.SlowGroupRead=null;
        gate.TrySetResult([group]);
        Assert.AreEqual("Stopped",(await paused).Status);
        await RejectedAsync(OnboardingProblem.PausePending,()=>ui.PollGroupsAsync("sender",Token));
        Assert.AreEqual(RuntimeState.Stopped,runtime.Accounts[slot].State);
        Assert.AreEqual(0,runtime.ExistingStarts);
        Assert.AreEqual(1,runtime.PauseRequests);
        // A genuinely new explicit check may resume this selected saved link.
        GroupInventory current=await PollGroupResult(ui,"sender");
        Assert.AreEqual(1,current.Available.Length);
        Assert.AreEqual(1,runtime.ExistingStarts);
    }

    private static async Task<GroupInventory> PollGroupResult(WhatsAppOnboarding ui,string alias)
    {
        using CancellationTokenSource deadline=new(TimeSpan.FromSeconds(10));
        while (true)
        {
            try { return await ui.PollGroupsAsync(alias,deadline.Token); }
            catch(OnboardingException error) when(error.Problem==OnboardingProblem.GroupsLoading)
            { await Task.Delay(25,deadline.Token); }
        }
    }

    [TestMethod]
    public async Task AmbiguousProviderPauseIsReconciledWithoutSubmittingAnotherStop()
    {
        Store store = new();
        Runtime runtime = new();
        WhatsAppOnboarding ui = new(store, runtime);
        string slot = await LinkAsync(ui, runtime, "sender");
        string other = await LinkAsync(ui, runtime, "other");
        runtime.RefusePause = true;
        Assert.AreEqual("Pausing", (await ui.PauseAsync("sender", Token)).Status);
        Assert.AreEqual("Pausing", (await ui.PauseAsync("sender", Token)).Status);
        Assert.AreEqual(1, runtime.PauseRequests);
        await RejectedAsync(OnboardingProblem.PausePending, () => ui.GroupsAsync("sender", Token));
        Assert.AreEqual(RuntimeState.Working, runtime.Accounts[other].State);

        runtime.Accounts[slot] = runtime.Accounts[slot] with { State = RuntimeState.Stopped };
        Assert.AreEqual("Stopped", (await ui.CheckAsync("sender", Token)).Status);
        Assert.AreEqual("Stopped", (await ui.PauseAsync("sender", Token)).Status);
        Assert.AreEqual(1, runtime.PauseRequests);
        Assert.AreEqual(2, (await ui.ListAsync(Token)).Length);
    }

    [TestMethod]
    public async Task SlowReadbackOutlivesUiRequestsWithoutDuplicatePauseOrFalseLinkedState()
    {
        Store store = new();
        Runtime runtime = new();
        PauseClock clock = new();
        WhatsAppOnboarding ui = new(store, runtime, clock);
        string slot = await LinkAsync(ui, runtime, "sender");
        string other = await LinkAsync(ui, runtime, "other");
        runtime.RefusePause = true;
        runtime.PauseStatusRead = new();
        Assert.AreEqual("Pausing", (await ui.PauseAsync("sender", Token)).Status);
        Assert.AreEqual("Pausing", (await ui.CheckAsync("sender", Token)).Status);
        Assert.AreEqual("Pausing", (await ui.CheckAsync("sender", Token)).Status);
        Assert.AreEqual(1, runtime.PauseReads);
        clock.Advance(TimeSpan.FromMinutes(4));
        Assert.AreEqual("PauseUnconfirmed", (await ui.CheckAsync("sender", Token)).Status);
        Assert.AreEqual("PauseUnconfirmed", (await ui.PauseAsync("sender", Token)).Status);
        Assert.AreEqual(1, runtime.PauseRequests);
        Assert.AreEqual(1, runtime.PauseReads);
        await RejectedAsync(OnboardingProblem.PausePending, () => ui.GroupsAsync("sender", Token));
        Assert.AreEqual("Linked", (await ui.CheckAsync("other", Token)).Status);
        runtime.Accounts[slot] = runtime.Accounts[slot] with { State = RuntimeState.Stopped };
        runtime.PauseStatusRead.SetResult(runtime.Accounts[slot]);
        for (int i = 0; i < 10 && (await ui.CheckAsync("sender", Token)).Status != "Stopped"; i++)
            await Task.Yield();
        Assert.AreEqual("Stopped", (await ui.CheckAsync("sender", Token)).Status);
        Assert.AreEqual(1, runtime.PauseRequests);
        Assert.AreEqual(RuntimeState.Working, runtime.Accounts[other].State);
        Assert.AreEqual(2, (await ui.ListAsync(Token)).Length);
    }

    [TestMethod]
    public async Task NamedPauseSubmissionSurvivesBrowserCancellationAndDoesNotBlockOtherAccounts()
    {
        Store store = new();
        Runtime runtime = new();
        WhatsAppOnboarding ui = new(store, runtime);
        string slot = await LinkAsync(ui, runtime, "sender");
        string other = await LinkAsync(ui, runtime, "other");
        runtime.PauseSubmissionGate = new(TaskCreationOptions.RunContinuationsAsynchronously);
        using CancellationTokenSource browser = new();
        Assert.AreEqual("Pausing", (await ui.PauseAsync("sender", browser.Token)).Status);
        browser.Cancel();
        Assert.IsFalse(runtime.PauseSubmissionToken.IsCancellationRequested);
        Assert.AreEqual("Pausing", (await ui.CheckAsync("sender", Token)).Status);
        Assert.AreEqual("Pausing", (await ui.PauseAsync("sender", Token)).Status);
        Assert.AreEqual(1, runtime.PauseRequests);
        Assert.AreEqual(0, runtime.PauseReads);
        Assert.AreEqual("Linked", (await ui.CheckAsync("other", Token)).Status);
        await RejectedAsync(OnboardingProblem.PausePending, () => ui.GroupsAsync("sender", Token));
        runtime.PauseSubmissionGate.SetResult();
        for (int i = 0; i < 100 && (await ui.CheckAsync("sender", Token)).Status != "Stopped"; i++)
            await Task.Delay(10);
        Assert.AreEqual("Stopped", (await ui.CheckAsync("sender", Token)).Status);
        Assert.AreEqual(1, runtime.PauseRequests);
        Assert.AreEqual(RuntimeState.Working, runtime.Accounts[other].State);
        Assert.AreEqual(LinkState.Linked, (await store.AccountAsync("sender", Token))!.State);
        Assert.AreEqual(RuntimeState.Stopped, runtime.Accounts[slot].State);
    }

    private sealed class PauseClock : TimeProvider
    {
        private long tick;
        public override long TimestampFrequency => TimeSpan.TicksPerSecond;
        public override long GetTimestamp() => tick;
        internal void Advance(TimeSpan elapsed) => tick += elapsed.Ticks;
    }

    private static RuntimeGroup Group(string address, string name) => new(address, name, 3, 1);

    private static async Task<string> LinkAsync(WhatsAppOnboarding ui, Runtime runtime, string alias)
    {
        await ui.BeginAsync(alias, Token);
        string slot = runtime.LastStarted!;
        runtime.Accounts[slot] = new(RuntimeState.Working, alias);
        Assert.AreEqual("Linked", (await ui.CheckAsync(alias, Token)).Status);
        return slot;
    }

    private static async Task RejectedAsync(OnboardingProblem expected, Func<Task> action)
    {
        OnboardingException error = await Assert.ThrowsExactlyAsync<OnboardingException>(action);
        Assert.AreEqual(expected, error.Problem);
    }

    internal sealed class Store : IOnboardingStore
    {
        private readonly Dictionary<string, AccountBinding> accounts = new();
        private readonly Dictionary<(string, string), GroupBinding> groups = new();
        internal bool SkipGroupWrite { get; set; }

        public Task<IReadOnlyList<AccountBinding>> AccountsAsync(CancellationToken token)
            => Task.FromResult<IReadOnlyList<AccountBinding>>(accounts.Values.ToArray());
        public Task<AccountBinding?> AccountAsync(string alias, CancellationToken token)
            => Task.FromResult(accounts.GetValueOrDefault(alias));
        public Task InsertAccountAsync(AccountBinding account, CancellationToken token)
        {
            if (!accounts.TryAdd(account.Alias, account))
            {
                throw new OnboardingException(OnboardingProblem.Conflict);
            }

            return Task.CompletedTask;
        }

        public Task UpdateAccountAsync(AccountBinding current, AccountBinding next, CancellationToken token)
        {
            if (accounts.GetValueOrDefault(current.Alias) != current)
            {
                throw new OnboardingException(OnboardingProblem.Conflict);
            }

            accounts[current.Alias] = next;
            return Task.CompletedTask;
        }

        internal int GroupReadFailures { get; set; }
        public Task<IReadOnlyList<GroupBinding>> GroupsAsync(string accountAlias, CancellationToken token)
        {
            if (GroupReadFailures > 0)
            {
                GroupReadFailures--;
                throw new OnboardingException(OnboardingProblem.Unavailable);
            }
            return Task.FromResult<IReadOnlyList<GroupBinding>>(groups.Values.Where(g => g.AccountAlias == accountAlias).ToArray());
        }

        public Task InsertGroupAsync(GroupBinding group, CancellationToken token)
        {
            if (!SkipGroupWrite && !groups.TryAdd((group.AccountAlias, group.Alias), group))
            {
                throw new OnboardingException(OnboardingProblem.Conflict);
            }

            return Task.CompletedTask;
        }
    }

    internal sealed class Runtime : IOnboardingRuntime
    {
        internal Dictionary<string, RuntimeAccount> Accounts { get; } = new();
        internal Dictionary<string, RuntimeGroup[]> Groups { get; } = new();
        internal List<string> Stopped { get; } = [];
        internal string? LastStarted { get; private set; }
        internal int NewStarts { get; private set; }
        internal int ExistingStarts { get; private set; }
        internal bool RefuseStart { get; set; }
        internal bool RefusePause { get; set; }
        internal int PauseRequests { get; private set; }
        internal int PauseReads { get; private set; }
        internal TaskCompletionSource<RuntimeAccount>? PauseStatusRead { get; set; }
        internal TaskCompletionSource? PauseSubmissionGate { get; set; }
        internal CancellationToken PauseSubmissionToken { get; private set; }
        internal int ExistingStartingReads { get; set; }
        internal bool ExistingStartReplyLost { get; set; }
        internal Queue<RuntimeAccount> GroupStatusScript { get; } = new();
        internal int SlowGroupReads { get; private set; }
        internal TaskCompletionSource<IReadOnlyList<RuntimeGroup>>? SlowGroupRead { get; set; }
        internal Queue<IReadOnlyList<RuntimeGroup>> SlowGroupScript { get; } = new();
        internal byte[] QrBytes { get; set; } = [1, 2, 3];

        public Task<RuntimeAccount> ReadAsync(string slot, CancellationToken token)
        {
            RuntimeAccount current = Accounts.GetValueOrDefault(slot) ?? new RuntimeAccount(RuntimeState.Missing, null);
            if (current.State == RuntimeState.Starting && ExistingStartingReads-- <= 0)
            {
                current = current with { State = RuntimeState.Working };
                Accounts[slot] = current;
            }

            return Task.FromResult(current);
        }

        public Task<RuntimeAccount> ReadGroupStatusAsync(string slot, CancellationToken token)
            => GroupStatusScript.TryDequeue(out RuntimeAccount? scripted)
                ? Task.FromResult(scripted!) : ReadAsync(slot, token);

        public Task<RuntimeAccount> ReadPauseStatusAsync(string slot, CancellationToken token)
        {
            PauseReads++;
            return PauseStatusRead?.Task ?? ReadAsync(slot, token);
        }

        public Task StartNewAsync(string slot, CancellationToken token)
        {
            if (RefuseStart)
            {
                throw new OnboardingException(OnboardingProblem.Unavailable);
            }

            LastStarted = slot;
            NewStarts++;
            Accounts.Add(slot, new(RuntimeState.ScanQrCode, null));
            return Task.CompletedTask;
        }

        public Task StartExistingAsync(string slot, CancellationToken token)
        {
            ExistingStarts++;
            Accounts[slot] = Accounts[slot] with { State = ExistingStartingReads > 0 ? RuntimeState.Starting : RuntimeState.Working };
            if (ExistingStartReplyLost) throw new OnboardingException(OnboardingProblem.Unavailable);
            return Task.CompletedTask;
        }

        public Task StopAsync(string slot, CancellationToken token)
        {
            Stopped.Add(slot);
            Accounts[slot] = new(RuntimeState.Stopped, null);
            return Task.CompletedTask;
        }

        public async Task PauseLinkedAsync(string slot, string expectedIdentity, CancellationToken token)
        {
            if (Accounts[slot].Identity != expectedIdentity)
            {
                throw new OnboardingException(OnboardingProblem.Conflict);
            }

            PauseRequests++;
            PauseSubmissionToken = token;
            if (PauseSubmissionGate is not null) await PauseSubmissionGate.Task.WaitAsync(token);
            if (RefusePause)
            {
                throw new OnboardingException(OnboardingProblem.Unavailable);
            }

            Stopped.Add(slot);
            Accounts[slot] = Accounts[slot] with { State = RuntimeState.Stopped };
        }

        public Task<byte[]> QrAsync(string slot, CancellationToken token) => Task.FromResult(QrBytes);
        public Task<IReadOnlyList<RuntimeGroup>> EligibleGroupsAsync(string slot, CancellationToken token)
            => Task.FromResult<IReadOnlyList<RuntimeGroup>>(Groups.GetValueOrDefault(slot) ?? []);
        public Task<IReadOnlyList<RuntimeGroup>> ReadSlowGroupsAsync(string slot,CancellationToken token)
        {
            SlowGroupReads++;
            if(SlowGroupRead is not null) return SlowGroupRead.Task.WaitAsync(token);
            if(SlowGroupScript.TryDequeue(out var response))return Task.FromResult(response);
            return EligibleGroupsAsync(slot,token);
        }
    }
}
