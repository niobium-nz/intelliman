using System.Text.Json;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Server.Onboarding;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class RoutingDraftValidatorTests
{
    private static readonly RoutingDraftPageSettings Pages = new("LurkApiPublic");
    private static readonly RoutingDraftRewriteProfile Rewrite = new("brief", "v1");

    private static RoutingDraftCatalog Catalog(bool preprocessing = false, DeploymentEnvironment environment = DeploymentEnvironment.Test)
        => new(environment, ["sender-a", "reader-a"], ["reader-a", "reader-b"],
            [new("sender-a", "news", "100@g.us", "fixture private sender group"),
             new("sender-a", "south", "101@g.us", "second fixture sender group"),
             new("reader-a", "news", "102@g.us", "same human account, separate sender")],
            [new("reader-a", "inbox", "200@g.us", "fixture reader A"),
             new("reader-b", "inbox", "300@g.us", "fixture reader B"),
             new("reader-a", "same-group", "200@g.us", "duplicate address alias")],
            preprocessing, [Rewrite]);

    private static RoutingDraftSource Page(string alias = "PAGE-A", string id = "123") =>
        new(SourceKind.FacebookPage, alias, PageId: id, PageUrl: "https://www.facebook.com/abc",
            WatchStartUtc: "2026-12-25T00:00:00Z", IntervalSeconds: 1200);

    private static RoutingDraftSource Reader(string alias = "INBOX", string account = "READER-A", string group = "INBOX")
        => new(SourceKind.WhatsApp, alias, AccountAlias: account, GroupAlias: group);

    private static RoutingDraftRoute Direct(string name, RoutingDraftSource source, string account = "SENDER-A", string group = "NEWS")
        => new(name, source.Kind, source.Alias, "Destination", [new(account, group)]);

    private static RoutingDraftRoute Queue(string name, RoutingDraftSource source) =>
        new(name, source.Kind, source.Alias, "Queue", [new("SENDER-A", "NEWS")], Rewrite.ProfileId, Rewrite.Version);

    private static RoutingDraftRequest Request(RoutingDraftSource source, RoutingDraftRoute? route = null)
        => new("SENDER-A", source.Kind == SourceKind.FacebookPage ? Pages : null, [source], [route ?? Direct("ROUTE-A", source)]);

    [TestMethod]
    public void MixedLogicalDraftReusesRuntimeValidationAndPreservesScopedAliasesWithoutRawAddresses()
    {
        var page = Page();
        var a = Reader("A", "READER-A");
        var b = Reader("B", "READER-B");
        var request = new RoutingDraftRequest("SENDER-A", Pages, [page, a, b],
            [Direct("PAGES", page), Direct("READ-A", a), Queue("READ-B", b)]);
        var plan = RoutingDraftValidator.Validate(request, DeploymentEnvironment.Test, Catalog(true));

        Assert.AreEqual("sender-a", plan.SenderAccountAlias);
        CollectionAssert.AreEqual(new[] { "page-a", "a", "b" }, plan.Sources.Select(x => x.Alias).ToArray());
        Assert.AreEqual("reader-a", plan.Sources[1].AccountAlias);
        Assert.AreEqual("reader-b", plan.Sources[2].AccountAlias);
        Assert.AreEqual("inbox", plan.Sources[1].GroupAlias);
        Assert.AreEqual("inbox", plan.Sources[2].GroupAlias);
        Assert.AreEqual("Queue", plan.Routes[2].NextHop);
        Assert.AreEqual("brief", plan.Routes[2].RewriteProfileId);
        Assert.AreEqual("news", plan.Routes[2].Destinations[0].GroupAlias);
        string json = JsonSerializer.Serialize(plan);
        foreach (string raw in new[] { "100@g.us", "200@g.us", "300@g.us", "fixture private", "fixture reader" })
            Assert.IsFalse(json.Contains(raw, StringComparison.Ordinal));
    }

    [TestMethod]
    public void DirectPageAndSeparateReaderRoleAreIndependentOfOptionalPreprocessing()
    {
        var page = Page();
        var pagePlan = RoutingDraftValidator.Validate(Request(page), DeploymentEnvironment.Test, Catalog());
        Assert.AreEqual("LurkApiPublic", pagePlan.PageSettings!.Backend);
        Assert.AreEqual(1200, pagePlan.Sources[0].IntervalSeconds!.Value);

        var reader = Reader();
        var sameAccount = new RoutingDraftRequest("READER-A", null, [reader],
            [Direct("relay", reader, "READER-A")]);
        var plan = RoutingDraftValidator.Validate(sameAccount, DeploymentEnvironment.Prod,
            Catalog(environment: DeploymentEnvironment.Prod));
        Assert.AreEqual("reader-a", plan.SenderAccountAlias);
        Assert.AreEqual("reader-a", plan.Sources[0].AccountAlias);
    }

    [TestMethod]
    public void RejectCrossEnvironmentUnlinkedSenderReaderAndMissingGroup()
    {
        var page = Page();
        var reader = Reader();
        Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(
            Request(page), DeploymentEnvironment.Prod, Catalog()));
        Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(
            Request(page) with { SenderAccountAlias = "unknown" }, DeploymentEnvironment.Test, Catalog()));
        Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(
            Request(reader with { AccountAlias = "unknown" }), DeploymentEnvironment.Test, Catalog()));
        Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(
            Request(reader with { GroupAlias = "missing" }), DeploymentEnvironment.Test, Catalog()));
        Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(
            Request(page, Direct("route", page, group: "missing")), DeploymentEnvironment.Test, Catalog()));
        Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(
            Request(page, Direct("route", page, account: "reader-a")), DeploymentEnvironment.Test, Catalog()));
        Assert.Throws<OnboardingException>(() => RoutingDraftValidator.Validate(
            Request(reader with { GroupAlias = "200@g.us" }), DeploymentEnvironment.Test, Catalog()));
    }

    [TestMethod]
    public void RejectDisabledOrUnselectedQueueProfileAndIncompatibleHops()
    {
        var page = Page();
        var queue = Queue("route", page);
        Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(
            Request(page, queue), DeploymentEnvironment.Test, Catalog()));
        Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(
            Request(page, queue with { RewriteProfileVersion = "unknown" }), DeploymentEnvironment.Test, Catalog(true)));
        Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(
            Request(page, queue with { NextHop = "Destination" }), DeploymentEnvironment.Test, Catalog(true)));
        Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(
            Request(page, queue with { NextHop = "Other" }), DeploymentEnvironment.Test, Catalog(true)));
    }

    [TestMethod]
    public void EverySourceNeedsExactlyOneRouteAndLogicalIdentifiersAreCanonical()
    {
        var page = Page();
        var other = Page("page-b", "456");
        RoutingDraftRequest[] invalid =
        [
            new("sender-a", Pages, [page, other], [Direct("a", page)]),
            new("sender-a", Pages, [page, other], [Direct("a", page), Direct("A", other)]),
            new("sender-a", Pages, [page, other], [Direct("a", page), Direct("b", page)]),
            new("sender-a", Pages, [page, page with { Alias = "page-a" }], [Direct("a", page), Direct("b", page)]),
            new("sender-a", Pages, [], []),
            new("sender-a", Pages, [page], [Direct("route", page) with { Destinations = [] }]),
        ];
        foreach (var request in invalid)
            Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(request, DeploymentEnvironment.Test, Catalog()));
    }

    [TestMethod]
    public void RejectWrongPerKindFieldsAndUseRuntimePageValidation()
    {
        var page = Page();
        var reader = Reader();
        Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(
            Request(page with { AccountAlias = "reader-a" }), DeploymentEnvironment.Test, Catalog()));
        Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(
            Request(reader with { PageId = "123" }), DeploymentEnvironment.Test, Catalog()));
        Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(
            Request(reader) with { PageSettings = Pages }, DeploymentEnvironment.Test, Catalog()));
        Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(
            Request(page) with { PageSettings = null }, DeploymentEnvironment.Test, Catalog()));
        Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(
            Request(page with { WatchStartUtc = "2026-12-25T00:00:00+01:00" }), DeploymentEnvironment.Test, Catalog()));
        Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(
            Request(page with { PageUrl = "https://unknown.invalid/page" }), DeploymentEnvironment.Test, Catalog()));
        Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(
            Request(page with { IntervalSeconds = 0 }), DeploymentEnvironment.Test, Catalog()));
        Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(
            Request(page) with { PageSettings = new RoutingDraftPageSettings("unknown") }, DeploymentEnvironment.Test, Catalog()));
        Assert.Throws<ArgumentException>(() => RoutingDraftValidator.Validate(
            Request(page with { PageId = "non-numeric" }), DeploymentEnvironment.Test, Catalog()));
    }

    [TestMethod]
    public void RejectDuplicatePhysicalPageOrReaderSourceWithinAnAccount()
    {
        var page = Page();
        var duplicatePage = Page("another");
        Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(
            new RoutingDraftRequest("sender-a", Pages, [page, duplicatePage],
                [Direct("a", page), Direct("b", duplicatePage)]), DeploymentEnvironment.Test, Catalog()));
        var reader = Reader();
        var duplicateReader = Reader("another", group: "same-group");
        Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(
            new RoutingDraftRequest("sender-a", null, [reader, duplicateReader],
                [Direct("a", reader), Direct("b", duplicateReader)]), DeploymentEnvironment.Test, Catalog()));
    }

    [TestMethod]
    public void ReceiverAliasMustRoundTripThroughWorkerEnvironmentConfiguration()
    {
        var source = Page();
        foreach (string alias in new[] { "a__b", "a_" })
        {
            var catalog = Catalog() with { SenderGroups = [new("sender-a", alias, "100@g.us", "fixture")] };
            Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(
                Request(source, Direct("route", source, group: alias)), DeploymentEnvironment.Test, catalog));
        }
        var valid = Catalog() with { SenderGroups = [new("sender-a", "a_b", "100@g.us", "fixture")] };
        Assert.AreEqual("a_b", RoutingDraftValidator.Validate(
            Request(source, Direct("route", source, group: "a_b")), DeploymentEnvironment.Test, valid).Routes[0].Destinations[0].GroupAlias);
    }

    [TestMethod]
    public void DuplicateOrAmbiguousSenderAliasDoesNotCreateAnExpandedFanout()
    {
        var page = Page();
        var duplicate = Direct("route", page) with
        {
            Destinations = [new("sender-a", "news"), new("sender-a", "news")]
        };
        Assert.Throws<ArgumentException>(() => RoutingDraftValidator.Validate(
            Request(page, duplicate), DeploymentEnvironment.Test, Catalog()));
        var catalog = Catalog() with
        {
            SenderGroups = [new("sender-a", "news", "100@g.us", "first"),
                new("sender-a", "news", "101@g.us", "duplicate")]
        };
        Assert.Throws<InvalidOperationException>(() => RoutingDraftValidator.Validate(
            Request(page), DeploymentEnvironment.Test, catalog));
        catalog = Catalog() with
        {
            SenderGroups = [new("sender-a", "news", "100@g.us", "first"),
                new("sender-a", "other", "100@g.us", "same physical")]
        };
        var sameAddress = Direct("route", page) with
        {
            Destinations = [new("sender-a", "news"), new("sender-a", "other")]
        };
        Assert.Throws<ArgumentException>(() => RoutingDraftValidator.Validate(
            Request(page, sameAddress), DeploymentEnvironment.Test, catalog));
    }
}
