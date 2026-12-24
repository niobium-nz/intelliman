using Intelliman.Core.Administration;

namespace Intelliman.Core.Tests;

[TestClass]
public sealed class GroupAdministrationTests
{
    private static readonly DateTimeOffset Now = new(2026, 12, 25, 0, 0, 0, TimeSpan.Zero);
    private static readonly AdminActor Actor = new(Guid.Parse("11111111-1111-1111-1111-111111111111"),
        Guid.Parse("22222222-2222-2222-2222-222222222222"));
    private static readonly AdminScope Scope = new("TEST", "revision", "sender", "group", "100@g.us", "100@lid", [Actor],
        ["100@lid", "101@lid"]);
    private static readonly AdminInventory Inventory = new("TEST", "sender", "100@g.us", "100@lid", Now, true,
        [new("100@lid", "700@c.us", AdminRole.Admin), new("101@lid", "701@c.us", AdminRole.SuperAdmin),
            new("102@lid", "702@c.us", AdminRole.Member), new("103@lid", null, AdminRole.Member)],
        ["104@lid", "105@lid"]);

    private static AdminCommand Command(AdminOperation operation, params string[] targets)
        => new(Guid.NewGuid(), "TEST", "revision", "sender", "group", Actor, operation, "controlled fixture", [.. targets]);

    [TestMethod]
    public void OnlyAuthenticatedScopedOperatorWithFreshCurrentAdminCanRead()
    {
        var readiness = GroupAdministration.RequireQuery(Scope, Actor, AdminOperation.ReadMembers, Inventory, Now);
        Assert.AreEqual(2, readiness.MinimumOwnerAdmins);
        Assert.AreEqual(2, readiness.ConfiguredOwnerAdmins);
        Assert.AreEqual(2, readiness.VerifiedOwnerAdmins);
        Assert.IsTrue(readiness.SenderAdminVerified);
        GroupAdministration.RequireQuery(Scope, Actor, AdminOperation.ReadPending, Inventory, Now);
        Assert.ThrowsExactly<InvalidOperationException>(() => GroupAdministration.RequireQuery(Scope, Actor with { SubjectId = Guid.NewGuid() },
            AdminOperation.ReadMembers, Inventory, Now));
        Assert.ThrowsExactly<InvalidOperationException>(() => GroupAdministration.RequireQuery(Scope, Actor,
            AdminOperation.ReadMembers, Inventory with { GroupAddress = "999@g.us" }, Now));
        Assert.ThrowsExactly<InvalidOperationException>(() => GroupAdministration.RequireQuery(Scope, Actor,
            AdminOperation.ReadMembers, Inventory, Now.AddMinutes(1)));
        Assert.ThrowsExactly<InvalidOperationException>(() => GroupAdministration.RequireQuery(Scope, Actor,
            AdminOperation.ReadMembers, Inventory with { Complete = false }, Now));
    }

    [TestMethod]
    public void OwnerAliasesSenderAndAlreadyCompletedRemovalAreProtectedOrSkipped()
    {
        var command = Command(AdminOperation.Remove, "100@lid", "701@s.whatsapp.net", "102@lid", "999@lid", "702@c.us");
        var plan = GroupAdministration.Plan(Scope, Actor, command, Inventory, Now);
        CollectionAssert.AreEqual(new[] { AdminDecision.Protected, AdminDecision.Protected, AdminDecision.Eligible,
            AdminDecision.AlreadyCompleted, AdminDecision.Unknown }, plan.Targets.Select(t => t.Decision).ToArray());
        var claimed = GroupAdministration.Reserve(plan, 0, Scope, Actor, Inventory, Now);
        CollectionAssert.AreEqual(new[] { "102@lid" }, GroupAdministration.SubmissionIds(claimed, Now).ToArray());
        Assert.ThrowsExactly<InvalidOperationException>(() => GroupAdministration.SubmissionIds(claimed, Now.AddSeconds(30)));
        Assert.AreEqual("controlled fixture", claimed.Command.Reason);
        Assert.AreEqual(Actor, claimed.Command.Actor);
        Assert.IsFalse(claimed.ToString().Contains("controlled fixture", StringComparison.Ordinal));
        Assert.IsFalse(claimed.Command.ToString().Contains("102@lid", StringComparison.Ordinal));
        Assert.IsFalse(Scope.ToString().Contains("100@g.us", StringComparison.Ordinal));
    }

    [TestMethod]
    public void ApprovalPartialResultsAndDuplicateCommandAreStable()
    {
        var command = Command(AdminOperation.Approve, "102@lid", "104@lid", "105@lid", "999@lid");
        var plan = GroupAdministration.Plan(Scope, Actor, command, Inventory, Now);
        CollectionAssert.AreEqual(new[] { AdminDecision.AlreadyCompleted, AdminDecision.Eligible, AdminDecision.Eligible,
            AdminDecision.NotPending }, plan.Targets.Select(t => t.Decision).ToArray());
        var claimed = GroupAdministration.Reserve(plan, plan.Version, Scope, Actor, Inventory, Now);
        var recorded = GroupAdministration.Record(claimed, claimed.Version,
            [new("104@lid", "104@lid", AdminDecision.Accepted, 200), new("105@lid", "105@lid", AdminDecision.Denied, 403)], Now);
        CollectionAssert.AreEqual(new[] { AdminDecision.AlreadyCompleted, AdminDecision.Accepted, AdminDecision.Denied,
            AdminDecision.NotPending }, recorded.Targets.Select(t => t.Decision).ToArray());
        GroupAdministration.RequireSameCommand(recorded, command, Actor);
        Assert.ThrowsExactly<InvalidOperationException>(() => GroupAdministration.RequireSameCommand(recorded,
            command with { Reason = "different" }, Actor));
        Assert.ThrowsExactly<InvalidOperationException>(() => GroupAdministration.Reserve(recorded, recorded.Version, Scope, Actor, Inventory, Now));
    }

    [TestMethod]
    public void RevokedAdminAndMissingOwnerRedundancyCannotReserve()
    {
        var command = Command(AdminOperation.Remove, "102@lid");
        var plan = GroupAdministration.Plan(Scope, Actor, command, Inventory, Now);
        var revoked = Inventory with { Members = [.. Inventory.Members.Select(m => m.Id == Scope.SenderId ? m with { Role = AdminRole.Member } : m)] };
        var denied = GroupAdministration.Reserve(plan, plan.Version, Scope, Actor, revoked, Now);
        Assert.AreEqual(AdminAuditPhase.Recorded, denied.Phase);
        Assert.AreEqual(AdminDecision.PermissionDenied, denied.Targets.Single().Decision);
        var missing = Inventory with { Members = [.. Inventory.Members.Where(m => m.Id != "101@lid")] };
        var noRedundancy = GroupAdministration.Plan(Scope, Actor, command, missing, Now);
        Assert.AreEqual(AdminAuditPhase.Recorded, noRedundancy.Phase);
        Assert.AreEqual(AdminDecision.PermissionDenied, noRedundancy.Targets.Single().Decision);
        Assert.ThrowsExactly<InvalidOperationException>(() => GroupAdministration.Reserve(plan, plan.Version,
            Scope with { Revision = "changed" }, Actor, Inventory, Now));
    }

    [TestMethod]
    public void LostResponseIsTerminalUnknownAndStaleVersionCannotRecord()
    {
        var plan = GroupAdministration.Plan(Scope, Actor, Command(AdminOperation.Remove, "102@lid", "103@lid"), Inventory, Now);
        var claimed = GroupAdministration.Reserve(plan, 0, Scope, Actor, Inventory, Now);
        Assert.ThrowsExactly<InvalidOperationException>(() => GroupAdministration.Record(claimed, 0, [], Now));
        var recorded = GroupAdministration.MarkUnknown(claimed, claimed.Version, Now);
        Assert.IsTrue(recorded.Targets.All(t => t.Decision == AdminDecision.Unknown));
        Assert.ThrowsExactly<InvalidOperationException>(() => GroupAdministration.SubmissionIds(recorded, Now));
        GroupAdministration.RequireSameCommand(recorded, plan.Command, Actor);
        Assert.ThrowsExactly<InvalidOperationException>(() => GroupAdministration.Reserve(recorded, recorded.Version, Scope, Actor, Inventory, Now));
    }

    [TestMethod]
    public void MismatchedProviderIdentityAndOverlappingAliasCannotBecomeSuccess()
    {
        var plan = GroupAdministration.Plan(Scope, Actor, Command(AdminOperation.Remove, "102@lid", "103@lid"), Inventory, Now);
        var claimed = GroupAdministration.Reserve(plan, 0, Scope, Actor, Inventory, Now);
        var result = GroupAdministration.Record(claimed, claimed.Version,
            [new("102@lid", "103@lid", AdminDecision.Accepted, 200), new("103@lid", "103@lid", AdminDecision.Accepted, 200),
             new("103@lid", "103@lid", AdminDecision.Accepted, 200)], Now);
        Assert.IsTrue(result.Targets.All(t => t.Decision == AdminDecision.Unknown));
        var ambiguous = Inventory with { Members = [.. Inventory.Members, new("999@lid", "701@c.us", AdminRole.Member)] };
        Assert.ThrowsExactly<InvalidOperationException>(() => GroupAdministration.RequireQuery(Scope, Actor, AdminOperation.ReadMembers, ambiguous, Now));
    }

    [TestMethod]
    public void UnconfiguredEnvironmentGroupAccountAndSpoofedActorCannotPlan()
    {
        var command = Command(AdminOperation.Remove, "102@lid");
        foreach (var bad in new[] { command with { Environment = "PROD" }, command with { GroupAlias = "other" },
            command with { AccountAlias = "reader" }, command with { Actor = Actor with { SubjectId = Guid.NewGuid() } },
            command with { Reason = "" } })
        {
            Assert.ThrowsExactly<InvalidOperationException>(() => GroupAdministration.Plan(Scope, Actor, bad, Inventory, Now));
        }
    }
}
