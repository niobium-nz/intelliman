using Intelliman.Server.Onboarding;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Store = Intelliman.Server.Tests.WhatsAppOnboardingTests.Store;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class LegacyGroupManagerTests
{
    private static readonly CancellationToken Token = CancellationToken.None;

    [TestMethod]
    public async Task SavesANewAliasWithoutRenamingOrOverwritingLegacySettings()
    {
        Store store = new();
        LegacyLiveGroupSnapshot seen = new("fixture-account",
            [new("100@g.us", "Existing", 8, null), new("200@g.us", "Another", 3, null)]);
        LegacyGroupManager groups = new(store, _ => Task.FromResult(seen), "sender",
            [new("Original-News", "100@g.us")]);
        GroupInventory first = await groups.InventoryAsync(Token);
        Assert.AreEqual("Original-News", first.Saved.Single().Alias);
        string second = first.Available.Single(x => x.Name == "Another").Choice;
        GroupView added = await groups.AddAsync("new-alias", second, Token);
        Assert.IsTrue(added.Selectable);
        CollectionAssert.AreEquivalent(new[] { "Original-News", "new-alias" },
            (await groups.InventoryAsync(Token)).Saved.Select(x => x.Alias).ToArray());
        await ConflictAsync(() => groups.AddAsync("original-news", second, Token));
        await ConflictAsync(() => groups.AddAsync("NEW-ALIAS", second, Token));
        Assert.AreEqual("200@g.us", (await store.GroupsAsync("sender", Token)).Single().Address);
    }

    [TestMethod]
    public async Task SelectionIsBoundToTheCurrentlyVerifiedExistingAccountAndGroupAccess()
    {
        Store store = new();
        LegacyLiveGroupSnapshot seen = new("fixture-account", [new("100@g.us", "Existing", 8, null)]);
        LegacyGroupManager groups = new(store, _ => Task.FromResult(seen), "sender", []);
        string choice = (await groups.InventoryAsync(Token)).Available.Single().Choice;
        seen = seen with { VerifiedIdentity = "different-account" };
        await ConflictAsync(() => groups.AddAsync("news", choice, Token));
        seen = seen with { VerifiedIdentity = "fixture-account", ReceivingGroups = [] };
        await ConflictAsync(() => groups.AddAsync("news", choice, Token));
        Assert.AreEqual(0, (await store.GroupsAsync("sender", Token)).Count);
    }

    private static async Task ConflictAsync(Func<Task> action)
    {
        OnboardingException caught = await Assert.ThrowsExactlyAsync<OnboardingException>(action);
        Assert.AreEqual(OnboardingProblem.Conflict, caught.Problem);
    }
}
