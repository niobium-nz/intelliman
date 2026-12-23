using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Server.Direct;
using Microsoft.Extensions.Configuration;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class RelaySettingsTests
{
    [TestMethod]
    [DataRow(SourceKind.FacebookPage)]
    [DataRow(SourceKind.WhatsApp)]
    public void ExplicitNextHopAndLegacyProduceTheSameDispatchCommand(SourceKind kind)
    {
        IConfigurationSection before = Section(new()
        {
            ["SourceId"] = "source-a",
            ["Destinations"] = "",
            ["Destinations:0"] = "north",
            ["Destinations:1"] = "south"
        }, "preprocesspostcommand");
        IConfigurationSection after = Section(new()
        {
            ["SourceId"] = "source-a",
            ["Destinations"] = "",
            ["NextHop:Kind"] = "Destination",
            ["NextHop:Destinations:0"] = "north",
            ["NextHop:Destinations:1"] = "south"
        }, "preprocesspostcommand");
        var legacy = new EdgeRoutes("r1", [RelaySettings.ReadRoute(before, kind)]);
        var current = new EdgeRoutes("r1", [RelaySettings.ReadRoute(after, kind)]);
        var post = new RelayPost(new SourceIdentity(kind, "source-a"), "fixture-post",
            DateTimeOffset.Parse("2025-01-01T00:00:00Z"), DateTimeOffset.Parse("2025-01-01T00:00:01Z"), "Caption", [],
            kind == SourceKind.FacebookPage ? "https://www.facebook.com/123/posts/123" : null);
        Assert.AreEqual(JsonSerializer.Serialize(legacy.Route(post)), JsonSerializer.Serialize(current.Route(post)));
    }

    [TestMethod]
    public void QueueNextHopIsNotRoutedToDirectWhilePreprocessorIsUnavailable()
    {
        IConfigurationSection queue = Section(new()
        {
            ["SourceId"] = "alpha",
            ["NextHop:Kind"] = "Queue",
            ["NextHop:Queue"] = "preprocesspostcommand"
        }, "even-a-direct-looking-name");
        var error = Assert.Throws<NotSupportedException>(() => RelaySettings.ReadRoute(queue, SourceKind.WhatsApp));
        Assert.Contains("Preprocessor", error.Message);
    }

    [TestMethod]
    [DataRow("Queue", "NextHop:Queue", "unrecognized-queue")]
    [DataRow("Queue", "NextHop:Destinations:0", "north")]
    [DataRow("Destination", "NextHop:Queue", "preprocesspostcommand")]
    [DataRow("Other", "NextHop:Destinations:0", "north")]
    [DataRow("Destination", "Destinations:0", "north")]
    [DataRow("Destination", "NextHop:Destinations", "not-an-array")]
    [DataRow("Destination", "NextHop:Destinations:arbitrary", "north")]
    public void MixedOrUnknownNextHopsNeverSelectAConsumer(string kind, string setting, string value)
    {
        IConfigurationSection input = Section(new()
        {
            ["SourceId"] = "alpha",
            ["NextHop:Kind"] = kind,
            [setting] = value
        });
        Assert.Throws<InvalidOperationException>(() => RelaySettings.ReadRoute(input, SourceKind.WhatsApp));
    }

    [TestMethod]
    public void RelaySwitchIsIndependentOfTheNextHopAndCanMigrateExistingHosts()
    {
        Assert.IsTrue(RelaySettings.Enabled(Section(new() { ["Relay:Enabled"] = "true" })));
        Assert.IsTrue(RelaySettings.Enabled(Section(new() { ["Direct:Enabled"] = "true" })));
        Assert.IsTrue(RelaySettings.Enabled(Section(new() { ["Relay:Enabled"] = "True", ["Direct:Enabled"] = "true" })));
        Assert.IsFalse(RelaySettings.Enabled(Section(new() { ["Relay:Enabled"] = "false" })));
        Assert.IsFalse(RelaySettings.Enabled(Section(new())));
        Assert.Throws<InvalidOperationException>(() => RelaySettings.Enabled(
            Section(new() { ["Relay:Enabled"] = "false", ["Direct:Enabled"] = "true" })));
        Assert.Throws<InvalidOperationException>(() => RelaySettings.Enabled(Section(new() { ["Relay:Enabled"] = "sometimes" })));
    }

    [TestMethod]
    public void InputsCanRenameTheirRevisionAndCutoffWithoutChangingTheirValue()
    {
        IConfigurationSection legacy = Section(new() { ["ConfigurationVersion"] = "r1", ["StartUtc"] = "legacy-cutoff" });
        IConfigurationSection current = Section(new() { ["RoutingRevision"] = "r1", ["WatchStartUtc"] = "new-cutoff" });
        Assert.AreEqual("r1", RelaySettings.RoutingRevision(legacy));
        Assert.AreEqual("r1", RelaySettings.RoutingRevision(current));
        Assert.AreEqual("legacy-cutoff", RelaySettings.RenamedValue(legacy, "WatchStartUtc", "StartUtc"));
        Assert.AreEqual("new-cutoff", RelaySettings.RenamedValue(current, "WatchStartUtc", "StartUtc"));
        IConfigurationSection conflicting = Section(new() { ["RoutingRevision"] = "r2", ["ConfigurationVersion"] = "r1" });
        Assert.Throws<InvalidOperationException>(() => RelaySettings.RoutingRevision(conflicting));
        IConfigurationSection nested = Section(new() { ["WatchStartUtc:unknown"] = "wrong" });
        Assert.Throws<InvalidOperationException>(() => RelaySettings.RenamedValue(nested, "WatchStartUtc", "StartUtc"));
    }

    [TestMethod]
    public void OneReaderRuntimeOnlyGetsGroupsAssignedToItsSourceAccount()
    {
        var config = new Dictionary<string, string?>
        {
            ["Sources:one:AccountAlias"] = "reader-a",
            ["Sources:one:GroupId"] = "100@g.us",
            ["Sources:two:AccountAlias"] = "reader-b",
            ["Sources:two:GroupId"] = "200@g.us",
        };
        DirectRoute[] routes = [Route("one"), Route("two")];
        Assert.Throws<InvalidOperationException>(() => ReaderSources.Select(Section(config), routes));
        config["Runtime:AccountAlias"] = "reader-a";
        ReaderSources first = ReaderSources.Select(Section(config), routes);
        Assert.AreEqual("reader-a", first.AccountAlias);
        CollectionAssert.AreEqual(new[] { "100@g.us" }, first.Groups.Keys.ToArray());
        config["Runtime:AccountAlias"] = "reader-b";
        ReaderSources second = ReaderSources.Select(Section(config), routes);
        Assert.AreEqual("reader-b", second.AccountAlias);
        CollectionAssert.AreEqual(new[] { "200@g.us" }, second.Groups.Keys.ToArray());
        config["Runtime:AccountAlias"] = "unconfigured";
        Assert.Throws<InvalidOperationException>(() => ReaderSources.Select(Section(config), routes));
    }

    [TestMethod]
    public void AReaderWithOneSourceCanUseTheNewOrLegacyAccountSetting()
    {
        var config = new Dictionary<string, string?>
        {
            ["Sources:one:AccountAlias"] = "owner",
            ["Sources:one:GroupId"] = "100@g.us"
        };
        var chosen = ReaderSources.Select(Section(config), [Route("one")]);
        Assert.AreEqual("owner", chosen.AccountAlias);
        config.Remove("Sources:one:AccountAlias");
        config["AccountAlias"] = "owner";
        Assert.AreEqual(chosen.AccountAlias, ReaderSources.Select(Section(config), [Route("one")]).AccountAlias);
    }

    private static DirectRoute Route(string alias) => new(new SourceIdentity(SourceKind.WhatsApp, alias), alias, ["north"]);

    private static IConfigurationSection Section(Dictionary<string, string?> inputs, string name = "route") =>
        new ConfigurationBuilder().AddInMemoryCollection(inputs.Select(item =>
            KeyValuePair.Create(name + ":" + item.Key, item.Value))).Build().GetSection(name);
}
