using Intelliman.Contracts.Configuration;
using Intelliman.Server.Onboarding;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class LegacyCatalogProjectionTests
{
    private static readonly DateTimeOffset Now = new(2026, 12, 23, 12, 0, 0, TimeSpan.Zero);
    private static LegacyLinkObservation Sender(string alias, params string[] groups)
        => new(DeploymentEnvironment.Test, HostRole.Dispatcher, alias, Now.AddDays(-2), groups);

    [TestMethod]
    public void HistoricalLinksKeepExactAliasesWithoutClaimingCurrentAccess()
    {
        IReadOnlyList<LegacyLinkView> view = LegacyCatalogProjection.Read(DeploymentEnvironment.Test, HostRole.Dispatcher,
            [Sender("OriginalSender", "Old-GROUP"), Sender("OtherSender", "Old-GROUP")], Now);
        LegacyLinkView original = view.First();
        Assert.AreEqual("OriginalSender", original.Alias);
        Assert.AreEqual(Now.AddDays(-2), original.LastVerifiedAtUtc);
        Assert.AreEqual(new LegacyGroupDraft("OriginalSender", "Old-GROUP"), original.Drafts.Single());
        Assert.AreEqual(new LegacyGroupDraft("OtherSender", "Old-GROUP"), view.Last().Drafts.Single());
        StringAssert.Contains(LegacyLinkView.Descriptor, "when last verified");
    }

    [TestMethod]
    public void DoesNotAdoptAnUnexpectedOwnerOrAnAmbiguousAlias()
    {
        LegacyLinkObservation old = Sender("sender", "North");
        Check(old with { Environment = DeploymentEnvironment.Prod });
        Check(old with { Role = HostRole.Edge });
        Check(old with { VerifiedAtUtc = Now.AddSeconds(1) });
        Check(old with { VerifiedAtUtc = default });
        Check(old with { VerifiedAtUtc = Now.ToOffset(TimeSpan.FromHours(1)) });
        Check(old with { ConfiguredGroupAliases = ["North", "north"] });
        Check(old with { ConfiguredGroupAliases = Enumerable.Repeat("north", 513).ToArray() });
        Assert.ThrowsExactly<OnboardingException>(() => LegacyCatalogProjection.Read(
            DeploymentEnvironment.Test, HostRole.Dispatcher, [old, Sender("Sender")], Now));
        Assert.ThrowsExactly<OnboardingException>(() => LegacyCatalogProjection.Read(
            DeploymentEnvironment.Test, HostRole.Dispatcher, [old with { Alias = "invalid@c.us" }], Now));
        Assert.ThrowsExactly<OnboardingException>(() => LegacyCatalogProjection.Read(
            DeploymentEnvironment.Local, HostRole.Dispatcher, [], Now));
        LegacyLinkObservation reader = old with { Role = HostRole.Edge, ConfiguredGroupAliases = [] };
        Assert.AreEqual(0, LegacyCatalogProjection.Read(DeploymentEnvironment.Test, HostRole.Edge, [reader], Now).Single().Drafts.Count);
        Assert.ThrowsExactly<OnboardingException>(() => LegacyCatalogProjection.Read(
            DeploymentEnvironment.Test, HostRole.Edge, [reader with { ConfiguredGroupAliases = ["North"] }], Now));
    }

    private static void Check(LegacyLinkObservation invalid)
    {
        OnboardingException error = Assert.ThrowsExactly<OnboardingException>(() => LegacyCatalogProjection.Read(
            DeploymentEnvironment.Test, HostRole.Dispatcher, [invalid], Now));
        Assert.AreEqual(OnboardingProblem.Conflict, error.Problem);
    }
}
