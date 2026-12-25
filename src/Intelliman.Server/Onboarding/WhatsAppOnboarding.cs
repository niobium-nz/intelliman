using System.Security.Cryptography;
using System.Text.RegularExpressions;

namespace Intelliman.Server.Onboarding;

internal enum LinkState { Pending, Linked, Cancelled }
internal enum RuntimeState { Missing, Stopped, Starting, ScanQrCode, Working, Failed }
internal enum OnboardingProblem { Invalid, Missing, Conflict, Unavailable, Connecting, PausePending, GroupsLoading, GroupIdentityUnavailable, GroupInventoryRead, GroupCountRead, GroupInventoryContract,
    GroupResumeStateRead, GroupResumePreflight, GroupResumeSubmission, GroupResumeConnection, GroupResumeIdentity, GroupWindowTimeout, GroupCatalogRead }

internal sealed class OnboardingException(OnboardingProblem problem) : Exception("WhatsApp onboarding could not complete.")
{
    internal OnboardingProblem Problem { get; } = problem;
}

internal sealed record AccountBinding(string Alias, string Slot, LinkState State, string? Identity);
internal sealed record GroupBinding(string AccountAlias, string Alias, string Address, string Label);
internal sealed record RuntimeAccount(RuntimeState State, string? Identity);
internal enum GroupResumeResult { Submitted, Unconfirmed, AlreadyConnecting }
internal sealed record RuntimeGroup(string Address, string Label, int MemberCount, long? CreatedAt);
internal sealed record AccountView(string Alias, string Status);
internal sealed record GroupView(string Alias, string Name, bool Selectable);
internal sealed record GroupChoice(string Choice, string Name, int MemberCount, long? CreatedAt);
internal sealed record GroupInventory(GroupView[] Saved, GroupChoice[] Available);
// Explicit owner export only: private deployment binding, never an active route.
internal sealed record SenderBindingExport(string AccountAlias, string Slot, string AccountFingerprint,
    Dictionary<string, string> DestinationGroups);

// A store instance is bound to exactly one environment and runtime role.
internal interface IOnboardingStore
{
    Task<IReadOnlyList<AccountBinding>> AccountsAsync(CancellationToken token);
    Task<AccountBinding?> AccountAsync(string alias, CancellationToken token);
    Task InsertAccountAsync(AccountBinding account, CancellationToken token);
    Task UpdateAccountAsync(AccountBinding current, AccountBinding next, CancellationToken token);
    Task<IReadOnlyList<GroupBinding>> GroupsAsync(string accountAlias, CancellationToken token);
    Task InsertGroupAsync(GroupBinding group, CancellationToken token);
}

// No dispatch, message history, arbitrary request, logout or session delete is exposed.
internal interface IOnboardingRuntime
{
    Task<RuntimeAccount> ReadAsync(string slot, CancellationToken token);
    Task<RuntimeAccount> ReadPauseStatusAsync(string slot, CancellationToken token) => ReadAsync(slot, token);
    Task<RuntimeAccount> ReadGroupStatusAsync(string slot, CancellationToken token) => ReadAsync(slot, token);
    async Task<GroupResumeResult> StartExistingForGroupsAsync(string slot, CancellationToken token)
    {
        try
        {
            await StartExistingAsync(slot, token);
            return GroupResumeResult.Submitted;
        }
        catch (Exception error) when (error is OnboardingException or HttpRequestException or IOException
            || error is OperationCanceledException && !token.IsCancellationRequested)
        {
            // A provider may submit the start and lose its response.
            return GroupResumeResult.Unconfirmed;
        }
    }
    Task StartNewAsync(string slot, CancellationToken token);
    Task StartExistingAsync(string slot, CancellationToken token);
    Task StopAsync(string slot, CancellationToken token);
    Task PauseLinkedAsync(string slot, string expectedIdentity, CancellationToken token);
    Task<byte[]> QrAsync(string slot, CancellationToken token);
    Task<IReadOnlyList<RuntimeGroup>> EligibleGroupsAsync(string slot, CancellationToken token);
    Task<IReadOnlyList<RuntimeGroup>> ReadSlowGroupsAsync(string slot, CancellationToken token) => EligibleGroupsAsync(slot, token);
}

internal sealed partial class WhatsAppOnboarding(IOnboardingStore store, IOnboardingRuntime runtime,
    TimeProvider? time = null)
{
    private readonly byte[] choiceKey = RandomNumberGenerator.GetBytes(32);
    private readonly SemaphoreSlim operations = new(1, 1);
    private readonly TimeProvider clock = time ?? TimeProvider.System;
    private readonly Dictionary<string, PauseObservation> pauses = [];
    // Process-owned exact saved-slot resume intent. It is retained after an
    // uncertain start/timeout: a later explicit group check only reads back
    // that same slot, never submits a second start while it is unconfirmed.
    private readonly Dictionary<string, GroupResumeResult> groupResumes = new(StringComparer.Ordinal);
    private readonly object groupGate = new();
    private readonly Dictionary<string, GroupObservation> groupReads = [];
    private readonly HashSet<string> groupPauseFences = new(StringComparer.Ordinal);
    private sealed class GroupObservation
    {
        internal Task<GroupInventory> Work { get; set; } = null!;
        internal long? Finished { get; set; }
        internal bool Invalidated { get; set; }
    }
    private sealed class PauseObservation(long started)
    {
        internal long Started { get; } = started;
        internal Task<PauseSubmission>? Submission { get; set; }
        internal long? LastRead { get; set; }
        internal Task<RuntimeAccount?>? Readback { get; set; }
    }
    private sealed record PauseSubmission(RuntimeAccount? Observed, bool InvocationStarted);
    private static readonly TimeSpan PauseWindow = TimeSpan.FromMinutes(4);
    internal static readonly TimeSpan GroupWindow = TimeSpan.FromMinutes(4);
    private static readonly TimeSpan GroupConnectionWindow = TimeSpan.FromMinutes(2);
    private static readonly TimeSpan ReadSpacing = TimeSpan.FromSeconds(5);

    internal static string RequireAlias(string? value)
    {
        if (value is null || !AliasPattern().IsMatch(value))
        {
            throw new OnboardingException(OnboardingProblem.Invalid);
        }

        return value.ToLowerInvariant();
    }

    [GeneratedRegex(@"\A[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}\z")]
    private static partial Regex AliasPattern();

    internal async Task<AccountView[]> ListAsync(CancellationToken token)
        => (await store.AccountsAsync(token)).Where(a => a.State != LinkState.Cancelled)
            .OrderBy(a => a.Alias, StringComparer.Ordinal)
            .Select(a => new AccountView(a.Alias, a.State.ToString())).ToArray();

    internal Task BeginAsync(string? alias, CancellationToken token) => SerializedAsync(async () =>
    {
        string key = RequireAlias(alias);
        AccountBinding? previous = await store.AccountAsync(key, token);
        if (previous is { State: not LinkState.Cancelled })
        {
            throw new OnboardingException(OnboardingProblem.Conflict);
        }

        // A generated slot is never chosen by the operator and cannot overlap a legacy/default slot.
        AccountBinding pending = new(key, "im-" + Guid.NewGuid().ToString("N"), LinkState.Pending, null);
        if (previous is null)
        {
            await store.InsertAccountAsync(pending, token);
        }
        else
        {
            await store.UpdateAccountAsync(previous, pending, token);
        }

        // Persist before changing the runtime. If startup fails, the same row can be inspected or cancelled.
        await runtime.StartNewAsync(pending.Slot, token);
        return true;
    }, token);

    // Poll only the selected attempt; never wake up every account in the list.
    internal Task<AccountView> CheckAsync(string alias, CancellationToken token) => SerializedAsync(async () =>
    {
        AccountBinding account = await RequireAccountAsync(alias, token);
        if (pauses.TryGetValue(account.Slot, out PauseObservation? pending))
            return ReadPendingPause(account, pending);
        RuntimeAccount observed = await runtime.ReadAsync(account.Slot, token);

        if (observed is { State: RuntimeState.Working, Identity: not null })
        {
            if (account.State == LinkState.Pending)
            {
                AccountBinding confirmed = account with { State = LinkState.Linked, Identity = observed.Identity };
                await store.UpdateAccountAsync(account, confirmed, token);
                AccountBinding? readback = await store.AccountAsync(account.Alias, token);
                if (readback != confirmed)
                {
                    throw new OnboardingException(OnboardingProblem.Conflict);
                }

                return new AccountView(account.Alias, "Linked");
            }

            if (account.Identity == observed.Identity)
            {
                groupResumes.Remove(account.Slot);
                return new AccountView(account.Alias, "Linked");
            }
            return new AccountView(account.Alias, "AccountChanged");
        }

        return new AccountView(account.Alias, observed.State.ToString());
    }, token);

    private void ClearPause(AccountBinding account)
    {
        pauses.Remove(account.Slot);
        // A separately confirmed explicit stop is the only stopped state
        // that establishes a new, safe resume intent for this process.
        groupResumes.Remove(account.Slot);
        lock (groupGate) groupPauseFences.Remove(account.Alias);
    }

    private AccountView PendingView(AccountBinding account, PauseObservation pending)
        => new(account.Alias, clock.GetElapsedTime(pending.Started) < PauseWindow ? "Pausing" : "PauseUnconfirmed");

    private AccountView ReadPendingPause(AccountBinding account, PauseObservation pending, bool startRead = true)
    {
        if (pending.Submission is { } submission)
        {
            if (!submission.IsCompleted) return PendingView(account, pending);
            PauseSubmission result = submission.GetAwaiter().GetResult();
            pending.Submission = null;
            if (result.Observed is { State: RuntimeState.Stopped })
            {
                ClearPause(account);
                return new AccountView(account.Alias, "Stopped");
            }
            if (!result.InvocationStarted)
            {
                // Preflight did not invoke a lifecycle operation. Do not
                // claim a stop occurred or fence a different saved account.
                ClearPause(account);
                return new AccountView(account.Alias,
                    result.Observed is { State: RuntimeState.Working } && result.Observed.Identity != account.Identity
                        ? "AccountChanged" : "PauseUnconfirmed");
            }
            if (result.Observed is { State: RuntimeState.Working } && result.Observed.Identity != account.Identity)
                return new AccountView(account.Alias, "AccountChanged");
            if (result.Observed is { State: RuntimeState.ScanQrCode or RuntimeState.Failed or RuntimeState.Missing } terminalState)
                return new AccountView(account.Alias, terminalState.State.ToString());
        }
        // A duplicate pause click only observes the existing submission; it
        // never starts another lifecycle call or background read. An explicit
        // status check drives the exact bounded read-only reconciliation.
        if (!startRead) return PendingView(account, pending);
        // One long, read-only provider request per paused slot. Status calls
        // do not cancel, duplicate or extend that read. The runtime's offline
        // metadata can be much slower than its ordinary live lookup.
        if (pending.Readback is null && (pending.LastRead is null
            || clock.GetElapsedTime(pending.LastRead.Value) >= ReadSpacing))
        {
            pending.LastRead = clock.GetTimestamp();
            pending.Readback = ObservePauseAsync(account.Slot);
        }
        if (pending.Readback is not { IsCompleted: true } complete)
            return PendingView(account, pending);

        RuntimeAccount? observed = complete.GetAwaiter().GetResult();
        pending.Readback = null;
        pending.LastRead = clock.GetTimestamp();
        if (observed is { State: RuntimeState.Stopped })
        {
            ClearPause(account);
            return new AccountView(account.Alias, "Stopped");
        }
        if (observed is { State: RuntimeState.Working } && observed.Identity != account.Identity)
            return new AccountView(account.Alias, "AccountChanged");
        if (observed is { State: RuntimeState.ScanQrCode or RuntimeState.Failed or RuntimeState.Missing })
            return new AccountView(account.Alias, observed.State.ToString());
        return PendingView(account, pending);
    }

    private async Task<RuntimeAccount?> ObservePauseAsync(string slot)
    {
        // The observation is owned by this process, not the short HTTP status
        // request. It is strictly bounded and contains no mutation or QR call.
        using CancellationTokenSource deadline = new(TimeSpan.FromSeconds(115));
        try { return await runtime.ReadPauseStatusAsync(slot, deadline.Token); }
        catch (Exception error) when (error is OnboardingException or OperationCanceledException or HttpRequestException or IOException)
        {
            return null;
        }
    }

    // Refresh is an explicit request for the same pending slot. Never add a binding, log out,
    // start a different account, or replace an account that completed pairing in the meantime.
    internal Task RefreshPendingAsync(string alias, CancellationToken token) => SerializedAsync(async () =>
    {
        AccountBinding account = await RequireAccountAsync(alias, token);
        if (account.State != LinkState.Pending)
        {
            throw new OnboardingException(OnboardingProblem.Conflict);
        }

        RuntimeState state = (await runtime.ReadAsync(account.Slot, token)).State;
        if (state == RuntimeState.Failed)
        {
            await runtime.StopAsync(account.Slot, token);
            state = (await runtime.ReadAsync(account.Slot, token)).State;
        }

        if (state == RuntimeState.Stopped)
        {
            await runtime.StartExistingAsync(account.Slot, token);
        }
        else if (state is not (RuntimeState.Working or RuntimeState.Starting or RuntimeState.ScanQrCode))
        {
            throw new OnboardingException(OnboardingProblem.Unavailable);
        }

        return true;
    }, token);

    internal Task<byte[]> QrAsync(string alias, CancellationToken token) => SerializedAsync(async () =>
    {
        AccountBinding account = await RequireAccountAsync(alias, token);
        RuntimeAccount observed = await runtime.ReadAsync(account.Slot, token);
        if (account.State != LinkState.Pending || observed.State != RuntimeState.ScanQrCode)
        {
            throw new OnboardingException(OnboardingProblem.Conflict);
        }

        return await runtime.QrAsync(account.Slot, token);
    }, token);

    internal Task CancelAsync(string alias, CancellationToken token) => SerializedAsync(async () =>
    {
        AccountBinding account = await RequireAccountAsync(alias, token);
        RuntimeAccount observed = await runtime.ReadAsync(account.Slot, token);
        if (account.State != LinkState.Pending || observed.State == RuntimeState.Working)
        {
            // A scan may have just happened. Check and reconcile it rather than stopping a linked account.
            throw new OnboardingException(OnboardingProblem.Conflict);
        }

        if (observed.State is not (RuntimeState.Stopped or RuntimeState.Missing))
        {
            await runtime.StopAsync(account.Slot, token);
            RuntimeState state = (await runtime.ReadAsync(account.Slot, token)).State;
            if (state is not (RuntimeState.Stopped or RuntimeState.Missing))
            {
                throw new OnboardingException(OnboardingProblem.Unavailable);
            }
        }

        await store.UpdateAccountAsync(account, account with { State = LinkState.Cancelled }, token);
        return true;
    }, token);

    internal Task<AccountView> PauseAsync(string alias, CancellationToken token) => SerializedAsync(async () =>
    {
        AccountBinding account = await RequireAccountAsync(alias, token);
        if (account.State != LinkState.Linked || account.Identity is null)
        {
            throw new OnboardingException(OnboardingProblem.Conflict);
        }

        if (pauses.TryGetValue(account.Slot, out PauseObservation? pending))
            return ReadPendingPause(account, pending, startRead: false);

        // Admit one exact named intent before starting the lifecycle call.
        // It belongs to this process, not the browser's 25s request timer.
        // All other actions for this slot are fenced until verified Stopped.
        // Any previously completed, unread snapshot is not current after a pause.
        lock (groupGate)
        {
            groupPauseFences.Add(account.Alias);
            if (groupReads.TryGetValue(account.Alias,out GroupObservation? read))
                read.Invalidated=true;
        }
        pending = new PauseObservation(clock.GetTimestamp());
        pauses.Add(account.Slot, pending);
        pending.Submission = SubmitPauseAsync(account);
        return ReadPendingPause(account, pending, startRead: false);
    }, token);

    private async Task<PauseSubmission> SubmitPauseAsync(AccountBinding account)
    {
        bool invoked = false;
        using CancellationTokenSource deadline = new(TimeSpan.FromSeconds(90));
        try
        {
            RuntimeAccount current = await runtime.ReadAsync(account.Slot, deadline.Token);
            if (current.State != RuntimeState.Working || current.Identity != account.Identity)
                return new PauseSubmission(current, false);

            // The adapter verifies the same exact named identity again before
            // one stop. All errors after entering that adapter, including an
            // HTTP conflict or a lost response, remain uncertain.
            invoked = true;
            await runtime.PauseLinkedAsync(account.Slot, account.Identity!, deadline.Token);
            return new PauseSubmission(await runtime.ReadAsync(account.Slot, deadline.Token), true);
        }
        catch (Exception error) when (error is OnboardingException or OperationCanceledException or HttpRequestException or IOException)
        {
            return new PauseSubmission(null, invoked);
        }
    }

    internal async Task<GroupView[]> SavedGroupsAsync(string alias, CancellationToken token)
    {
        AccountBinding account = await RequireAccountAsync(alias, token);
        if (account.State != LinkState.Linked)
        {
            throw new OnboardingException(OnboardingProblem.Conflict);
        }

        return (await store.GroupsAsync(account.Alias, token)).OrderBy(g => g.Alias, StringComparer.Ordinal)
            .Select(g => new GroupView(g.Alias, g.Label, false)).ToArray();
    }

    internal Task<GroupInventory> GroupsAsync(string alias, CancellationToken token)
        => LoadGroupInventoryAsync(alias, token, background: false);

    // A UI group check may include cold saved-session connection and provider
    // membership discovery. It owns one bounded operation independent of the
    // browser's short HTTP request. Polls observe the same task, not another
    // start/read. Ordinary alias save/resolve/export still revalidate freshly.
    internal Task<GroupInventory> PollGroupsAsync(string alias, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        string key = RequireAlias(alias);
        lock (groupGate)
        {
            if (groupPauseFences.Contains(key))
                return Task.FromException<GroupInventory>(new OnboardingException(OnboardingProblem.PausePending));
            foreach (string stale in groupReads.Where(x => x.Value.Work.IsCompleted
                         && x.Value.Finished is long done && clock.GetElapsedTime(done) > TimeSpan.FromSeconds(15))
                     .Select(x => x.Key).ToArray())
            {
                // Observe faults from an abandoned operation without treating
                // a stale result as fresh membership.
                _ = groupReads[stale].Work.Exception;
                groupReads.Remove(stale);
            }
            if (!groupReads.TryGetValue(key, out GroupObservation? observation))
            {
                observation = new GroupObservation();
                groupReads.Add(key, observation);
                observation.Work = ObserveGroupsAsync(key, observation);
            }
            if (observation.Invalidated)
            {
                groupReads.Remove(key);
                return Task.FromException<GroupInventory>(new OnboardingException(OnboardingProblem.PausePending));
            }
            if (!observation.Work.IsCompleted)
                return Task.FromException<GroupInventory>(new OnboardingException(OnboardingProblem.GroupsLoading));
            groupReads.Remove(key);
            return observation.Work;
        }
    }

    private async Task<GroupInventory> ObserveGroupsAsync(string alias, GroupObservation observation)
    {
        using CancellationTokenSource deadline = new(GroupWindow);
        try { return await LoadGroupInventoryAsync(alias, deadline.Token, background: true, observation: observation); }
        catch (OperationCanceledException) when (deadline.IsCancellationRequested)
        { throw new OnboardingException(OnboardingProblem.GroupWindowTimeout); }
        finally { observation.Finished = clock.GetTimestamp(); }
    }

    private Task<GroupInventory> LoadGroupInventoryAsync(string alias, CancellationToken token, bool background,
        GroupObservation? observation = null) => SerializedAsync(async () =>
    {
        if (observation is not null)
        {
            lock (groupGate)
            {
                if (observation.Invalidated || groupPauseFences.Contains(alias)
                    || !groupReads.TryGetValue(alias,out GroupObservation? currentRead) || !ReferenceEquals(currentRead,observation))
                    throw new OnboardingException(OnboardingProblem.PausePending);
            }
        }
        (AccountBinding account, IReadOnlyList<GroupBinding> saved) = await ReadGroupCatalogAsync(alias, background, token);
        IReadOnlyList<RuntimeGroup> current = await ReadGroupsAsync(account, token, background,
            background ? saved : null);
        Dictionary<string, RuntimeGroup> known = current.ToDictionary(x => x.Address, StringComparer.Ordinal);
        return new GroupInventory(saved.OrderBy(s => s.Alias, StringComparer.Ordinal)
                .Select(s => new GroupView(s.Alias, known.TryGetValue(s.Address, out RuntimeGroup? group)
                    ? group.Label : s.Label, group is not null)).ToArray(),
            current.Select(g => new GroupChoice(Choice(account, g), g.Label, g.MemberCount, g.CreatedAt)).ToArray());
    }, token);

    internal Task<GroupView> AddGroupAsync(string alias, string? groupAlias, string? choice, CancellationToken token)
        => SerializedAsync(async () =>
        {
            AccountBinding account = await RequireAccountAsync(alias, token);
            string logicalAlias = RequireAlias(groupAlias);
            IReadOnlyList<RuntimeGroup> current = await ReadGroupsAsync(account, token);
            RuntimeGroup? group = current.SingleOrDefault(g => Choice(account, g) == choice);
            if (group is null)
            {
                throw new OnboardingException(OnboardingProblem.Conflict);
            }

            GroupBinding desired = new(account.Alias, logicalAlias, group.Address, group.Label);
            await store.InsertGroupAsync(desired, token);
            IReadOnlyList<GroupBinding> saved = await store.GroupsAsync(account.Alias, token);
            if (saved.SingleOrDefault(s => s.Alias == logicalAlias) != desired)
            {
                throw new OnboardingException(OnboardingProblem.Conflict);
            }

            return new GroupView(desired.Alias, desired.Label, true);
        }, token);

    // Route planning resolves the composite key, never a display label or a bare group alias.
    internal Task<GroupBinding> ResolveAsync(string alias, string groupAlias, CancellationToken token)
        => SerializedAsync(async () =>
        {
            AccountBinding account = await RequireAccountAsync(alias, token);
            string logicalAlias = RequireAlias(groupAlias);
            GroupBinding? saved = (await store.GroupsAsync(account.Alias, token))
                .SingleOrDefault(s => s.Alias == logicalAlias);
            if (saved is null)
            {
                throw new OnboardingException(OnboardingProblem.Missing);
            }

            if (!(await ReadGroupsAsync(account, token)).Any(g => g.Address == saved.Address))
            {
                throw new OnboardingException(OnboardingProblem.Conflict);
            }

            return saved;
        }, token);

    internal Task<SenderBindingExport> ExportSenderBindingsAsync(string alias, string aliases, CancellationToken token)
        => SerializedAsync(async () =>
        {
            string[] requested = aliases.Split(',').Select(RequireAlias).ToArray();
            if (requested.Length == 0 || requested.Distinct(StringComparer.Ordinal).Count() != requested.Length)
            {
                throw new OnboardingException(OnboardingProblem.Invalid);
            }

            AccountBinding account = await RequireAccountAsync(alias, token);
            IReadOnlyList<GroupBinding> saved = await store.GroupsAsync(account.Alias, token);
            Dictionary<string, string> selected = new(StringComparer.Ordinal);
            foreach (string name in requested)
            {
                GroupBinding? binding = saved.SingleOrDefault(s => s.Alias == name && s.AccountAlias == account.Alias);
                if (binding is null)
                {
                    throw new OnboardingException(OnboardingProblem.Missing);
                }

                if (selected.ContainsValue(binding.Address))
                {
                    throw new OnboardingException(OnboardingProblem.Conflict);
                }
                selected.Add(name, binding.Address);
            }

            IReadOnlyList<RuntimeGroup> current = await ReadGroupsAsync(account, token);
            if (selected.Values.Any(address => !current.Any(g => g.Address == address)))
            {
                throw new OnboardingException(OnboardingProblem.Conflict);
            }

            string fingerprint = Convert.ToHexStringLower(SHA256.HashData(System.Text.Encoding.UTF8.GetBytes(account.Identity!)));
            return new SenderBindingExport(account.Alias, account.Slot, fingerprint, selected);
        }, token);

    private async Task<AccountBinding> RequireAccountAsync(string alias, CancellationToken token)
    {
        AccountBinding? account = await store.AccountAsync(RequireAlias(alias), token);
        return account is { State: not LinkState.Cancelled } ? account
            : throw new OnboardingException(OnboardingProblem.Missing);
    }

    private async Task<IReadOnlyList<RuntimeGroup>> ReadGroupsAsync(AccountBinding account, CancellationToken token,
        bool background = false, IReadOnlyList<GroupBinding>? saved = null)
    {
        if (account.State != LinkState.Linked || account.Identity is null)
        {
            throw new OnboardingException(OnboardingProblem.Conflict);
        }


        if (pauses.ContainsKey(account.Slot))
            throw new OnboardingException(OnboardingProblem.PausePending);
        RuntimeAccount current = background
            ? await ReadInitialGroupStateAsync(account.Slot, token)
            : await runtime.ReadAsync(account.Slot, token);
        bool resume = current.State == RuntimeState.Stopped;
        if (resume && !groupResumes.ContainsKey(account.Slot))
        {
            // One named saved-slot submission. A lost response stays owned
            // by this process until exact Working readback or confirmed pause.
            groupResumes.Add(account.Slot, GroupResumeResult.Unconfirmed);
            try
            {
                if (background)
                    groupResumes[account.Slot] = await runtime.StartExistingForGroupsAsync(account.Slot, token);
                else
                {
                    await runtime.StartExistingAsync(account.Slot, token);
                    groupResumes[account.Slot] = GroupResumeResult.Submitted;
                }
            }
            catch (OnboardingException error) when (background && error.Problem is
                OnboardingProblem.GroupResumePreflight or OnboardingProblem.GroupResumeIdentity)
            {
                // Adapter proves no lifecycle POST was attempted.
                groupResumes.Remove(account.Slot);
                throw;
            }
            catch (Exception error) when (background && (error is OnboardingException or HttpRequestException or IOException
                || error is OperationCanceledException && !token.IsCancellationRequested))
            {
                // The start may already be accepted; continue by observation.
                groupResumes[account.Slot] = GroupResumeResult.Unconfirmed;
            }
        }
        if (resume || current.State == RuntimeState.Starting)
        {
            groupResumes.TryAdd(account.Slot, GroupResumeResult.AlreadyConnecting);
            current = background ? await AwaitGroupConnectionAsync(account, token)
                : await AwaitConnectionAsync(account.Slot, resume, token);
        }
        if (current is not { State: RuntimeState.Working } || current.Identity != account.Identity)
        {
            throw new OnboardingException(background ? OnboardingProblem.GroupResumeIdentity : OnboardingProblem.Unavailable);
        }
        groupResumes.Remove(account.Slot);

        IReadOnlyList<RuntimeGroup> groups = [];
        for (int attempt = 0; ; attempt++)
        {
            try
            {
                groups = background ? await runtime.ReadSlowGroupsAsync(account.Slot, token)
                    : await runtime.EligibleGroupsAsync(account.Slot, token);
            }
            catch (OnboardingException error) when (background && attempt == 0
                && error.Problem is OnboardingProblem.Unavailable or OnboardingProblem.GroupIdentityUnavailable
                    or OnboardingProblem.GroupInventoryRead or OnboardingProblem.GroupCountRead or OnboardingProblem.GroupInventoryContract)
            {
                // The selected saved session is already verified Working.
                // Recheck its exact identity, never repeat a lifecycle action.
                if (await ReadGroupIdentityAsync(account.Slot, token, background) != current)
                    throw new OnboardingException(OnboardingProblem.Conflict);
                await Task.Delay(TimeSpan.FromSeconds(2), token);
                continue;
            }
            if (await ReadGroupIdentityAsync(account.Slot, token, background) != current)
                throw new OnboardingException(OnboardingProblem.Conflict);
            // A cold provider may expose an empty or partially warmed list
            // while the saved link is Working. One bounded read-only retry
            // gives membership metadata time to settle. A still missing
            // alias is genuinely unverified, not silently made selectable.
            if (background && attempt == 0 && saved is { Count: > 0 }
                && !groups.Any(g => saved.Any(s => s.Address == g.Address)))
            {
                await Task.Delay(TimeSpan.FromSeconds(2), token);
                if (await ReadGroupIdentityAsync(account.Slot, token, background) != current)
                    throw new OnboardingException(OnboardingProblem.Conflict);
                continue;
            }
            break;
        }

        // Identical presentation metadata cannot disambiguate two provider addresses.
        return groups.GroupBy(g => (g.Label, g.MemberCount, g.CreatedAt))
            .Where(g => g.Count() == 1).Select(g => g.Single())
            .OrderBy(g => g.Label, StringComparer.Ordinal).ThenBy(g => g.Address, StringComparer.Ordinal).ToArray();
    }

    private async Task<(AccountBinding, IReadOnlyList<GroupBinding>)> ReadGroupCatalogAsync(
        string alias, bool background, CancellationToken token)
    {
        for (int attempt = 0; ; attempt++)
        {
            try
            {
                AccountBinding account = await RequireAccountAsync(alias, token);
                return (account, await store.GroupsAsync(account.Alias, token));
            }
            catch (OnboardingException error) when (background && error.Problem == OnboardingProblem.Unavailable)
            {
                // Read-only catalog refresh before any provider lifecycle
                // operation. If the store is still unavailable, stop here.
                if (attempt != 0) throw new OnboardingException(OnboardingProblem.GroupCatalogRead);
                await Task.Delay(TimeSpan.FromSeconds(2), token);
            }
        }
    }

    private async Task<RuntimeAccount> ReadInitialGroupStateAsync(string slot, CancellationToken token)
    {
        for (int attempt = 0; ; attempt++)
        {
            try { return await runtime.ReadGroupStatusAsync(slot, token); }
            catch (OnboardingException error) when (error.Problem == OnboardingProblem.Unavailable)
            {
                if (attempt != 0) throw new OnboardingException(OnboardingProblem.GroupResumeStateRead);
                await Task.Delay(TimeSpan.FromSeconds(2), token);
            }
        }
    }

    private async Task<RuntimeAccount> ReadGroupIdentityAsync(string slot, CancellationToken token, bool background)
    {
        try { return background ? await runtime.ReadGroupStatusAsync(slot, token) : await runtime.ReadAsync(slot, token); }
        catch (OnboardingException error) when (background && error.Problem == OnboardingProblem.Unavailable)
        { throw new OnboardingException(OnboardingProblem.GroupIdentityUnavailable); }
    }

    private async Task<RuntimeAccount> AwaitGroupConnectionAsync(AccountBinding account, CancellationToken token)
    {
        using CancellationTokenSource limit = new(GroupConnectionWindow);
        using CancellationTokenSource wait = CancellationTokenSource.CreateLinkedTokenSource(limit.Token, token);
        try
        {
            while (true)
            {
                try
                {
                    RuntimeAccount observed = await runtime.ReadGroupStatusAsync(account.Slot, wait.Token);
                    if (observed.State == RuntimeState.Working)
                    {
                        if (observed.Identity != account.Identity)
                            throw new OnboardingException(OnboardingProblem.GroupResumeIdentity);
                        return observed;
                    }
                    if (observed.State is not (RuntimeState.Stopped or RuntimeState.Starting))
                        throw new OnboardingException(OnboardingProblem.GroupResumeIdentity);
                }
                catch (OnboardingException error) when (error.Problem == OnboardingProblem.Unavailable)
                {
                    // Read-only reconciliation of the same named saved slot.
                    // No second lifecycle request is permitted.
                }
                await Task.Delay(TimeSpan.FromSeconds(2), wait.Token);
            }
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested && limit.IsCancellationRequested)
        {
            throw new OnboardingException(groupResumes[account.Slot] == GroupResumeResult.Unconfirmed
                ? OnboardingProblem.GroupResumeSubmission : OnboardingProblem.GroupResumeConnection);
        }
    }

    private async Task<RuntimeAccount> AwaitConnectionAsync(string slot, bool startingStopped, CancellationToken token, TimeSpan? budget = null)
    {
        using CancellationTokenSource limit = new(budget ?? TimeSpan.FromSeconds(14));
        using CancellationTokenSource wait = CancellationTokenSource.CreateLinkedTokenSource(limit.Token, token);
        RuntimeState? lastObserved = null;
        try
        {
            while (true)
            {
                RuntimeAccount state = await runtime.ReadAsync(slot, wait.Token);
                lastObserved = state.State;
                if (state.State != RuntimeState.Starting && (!startingStopped || state.State != RuntimeState.Stopped))
                {
                    return state;
                }

                await Task.Delay(TimeSpan.FromMilliseconds(400), wait.Token);
            }
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested && limit.IsCancellationRequested)
        {
            // The selected provider is genuinely connecting, rather than unavailable.
            // A caller may repeat a metadata check; do not repeat a write or another start.
            throw new OnboardingException(lastObserved == RuntimeState.Starting
                ? OnboardingProblem.Connecting : OnboardingProblem.Unavailable);
        }
    }

    private string Choice(AccountBinding account, RuntimeGroup group)
    {
        byte[] payload = System.Text.Json.JsonSerializer.SerializeToUtf8Bytes(
            new { account.Alias, account.Identity, group.Address, group.Label, group.MemberCount, group.CreatedAt });
        return Convert.ToHexStringLower(HMACSHA256.HashData(choiceKey, payload));
    }

    private async Task<T> SerializedAsync<T>(Func<Task<T>> action, CancellationToken token)
    {
        await operations.WaitAsync(token);
        try
        {
            return await action();
        }
        finally
        {
            operations.Release();
        }
    }
}
