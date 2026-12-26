using System.Security.Cryptography;
using System.Text.Json;
using Intelliman.Contracts.Direct;

namespace Intelliman.Server.Onboarding;

// Runs only inside the original account's owning operator. The private
// catalog is shared by the role, not its WAHA session or authentication.
internal sealed class LegacyGroupManager
{
    private readonly IOnboardingStore store;
    private readonly Func<CancellationToken, Task<LegacyLiveGroupSnapshot>> inspect;
    private readonly string account;
    private readonly IReadOnlyDictionary<string, string> installed;
    private readonly byte[] choices = RandomNumberGenerator.GetBytes(32);
    private readonly SemaphoreSlim serial = new(1, 1);

    internal LegacyGroupManager(IOnboardingStore store, Func<CancellationToken, Task<LegacyLiveGroupSnapshot>> inspect,
        string account, IEnumerable<KeyValuePair<string, string>> installed)
    {
        this.store = store;
        this.inspect = inspect;
        this.account = SourceIdentity.RequireAlias(account);
        Dictionary<string, string> exact = new(StringComparer.OrdinalIgnoreCase);
        foreach ((string alias, string address) in installed)
        {
            if (string.IsNullOrWhiteSpace(address) || !exact.TryAdd(SourceIdentity.RequireAlias(alias), address))
            {
                throw new OnboardingException(OnboardingProblem.Conflict);
            }
        }

        this.installed = exact;
    }

    internal Task<GroupInventory> InventoryAsync(CancellationToken token) => SerializedAsync(async () =>
    {
        LegacyLiveGroupSnapshot current = await inspect(token);
        await RequireUnclaimedLegacyAliasAsync(token);
        Dictionary<string, RuntimeGroup> eligible = current.ReceivingGroups.ToDictionary(x => x.Address, StringComparer.Ordinal);
        IReadOnlyList<GroupBinding> saved = await store.GroupsAsync(account, token);
        await RequireUnclaimedLegacyAliasAsync(token);
        Dictionary<string, string> draft = installed.ToDictionary(x => x.Key, x => x.Value, StringComparer.OrdinalIgnoreCase);
        foreach (GroupBinding mapping in saved)
        {
            if (!draft.TryAdd(mapping.Alias, mapping.Address))
            {
                throw new OnboardingException(OnboardingProblem.Conflict);
            }
        }

        return new GroupInventory(draft.OrderBy(x => x.Key, StringComparer.Ordinal)
            .Select(x => new GroupView(x.Key, eligible.TryGetValue(x.Value, out RuntimeGroup? group)
                ? group.Label : "Access not verified", group is not null)).ToArray(), current.ReceivingGroups
            .Select(x => new GroupChoice(Choice(current.VerifiedIdentity, x), x.Label, x.MemberCount, x.CreatedAt)).ToArray());
    }, token);

    internal Task<GroupView> AddAsync(string? name, string? choice, CancellationToken token) => SerializedAsync(async () =>
    {
        string alias = WhatsAppOnboarding.RequireAlias(name);
        // No catalog observation or collision result until the fresh owning runtime proof.
        LegacyLiveGroupSnapshot fresh = await inspect(token);
        await RequireUnclaimedLegacyAliasAsync(token);
        if (installed.ContainsKey(alias) || (await store.GroupsAsync(account, token))
            .Any(x => x.Alias.Equals(alias, StringComparison.OrdinalIgnoreCase)))
        {
            throw new OnboardingException(OnboardingProblem.Conflict);
        }

        RuntimeGroup? selected = fresh.ReceivingGroups.SingleOrDefault(x => Choice(fresh.VerifiedIdentity, x) == choice);
        if (selected is null)
        {
            throw new OnboardingException(OnboardingProblem.Conflict);
        }

        GroupBinding desired = new(account, alias, selected.Address, selected.Label);
        await RequireUnclaimedLegacyAliasAsync(token);
        await store.InsertGroupAsync(desired, token);
        if ((await store.GroupsAsync(account, token)).SingleOrDefault(x => x.Alias == alias) != desired)
        {
            throw new OnboardingException(OnboardingProblem.Conflict);
        }

        await RequireUnclaimedLegacyAliasAsync(token);
        // Saving the verified alias is not a deployment or a send.
        return new GroupView(desired.Alias, desired.Label, true);
    }, token);

    // A legacy default-slot link has no ordinary onboarding AccountBinding.
    // Even a matching identity in a separate ordinary named slot is not proof
    // of ownership of the original historical runtime. Never adopt that row.
    // Check only the exact historical alias and its ordinary normalized key;
    // do not enumerate other accounts or write an account binding. The separate
    // deployment must reserve the configured historical alias in ordinary onboarding.
    private async Task RequireUnclaimedLegacyAliasAsync(CancellationToken token)
    {
        if (await store.AccountAsync(account, token) is not null)
            throw new OnboardingException(OnboardingProblem.Conflict);
        string normalized = account.ToLowerInvariant();
        if (normalized != account && await store.AccountAsync(normalized, token) is not null)
            throw new OnboardingException(OnboardingProblem.Conflict);
    }

    private string Choice(string identity, RuntimeGroup group) => Convert.ToHexStringLower(
        HMACSHA256.HashData(choices, JsonSerializer.SerializeToUtf8Bytes(new { account, identity, group })));

    private async Task<T> SerializedAsync<T>(Func<Task<T>> action, CancellationToken token)
    {
        await serial.WaitAsync(token);
        try
        {
            return await action();
        }
        finally
        {
            serial.Release();
        }
    }
}
