using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Server.Direct;
using Microsoft.Extensions.Configuration;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Niobium.Messaging;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class IndependentQueueSettingsTests
{
    private static IConfiguration Root(Dictionary<string, string?> settings)
        => new ConfigurationBuilder().AddInMemoryCollection(settings).Build();

    private static Dictionary<string, string?> Monitor() => new()
    {
        ["Relay:QueueContract"] = IndependentQueueSettings.Contract,
        ["Watchers:WhatsApp:Sources:reader-one:AccountAlias"] = "reader",
        ["Watchers:WhatsApp:Sources:reader-one:GroupId"] = "111@g.us",
        ["Watchers:FacebookPage:Sources:Page-A:PageId"] = "123"
    };

    [TestMethod]
    public void MonitorUsesOnlyItsOwnSources()
    {
        IConfiguration root = Root(Monitor());
        Assert.IsTrue(IndependentQueueSettings.Enabled(root));
        var sources = IndependentQueueSettings.ReadMonitorSources(root, [SourceKind.WhatsApp, SourceKind.FacebookPage]);
        CollectionAssert.AreEquivalent(new[] { new SourceIdentity(SourceKind.WhatsApp, "reader-one"),
            new SourceIdentity(SourceKind.FacebookPage, "Page-A") }, sources.ToArray());
        Assert.AreEqual("reader", ReaderSources.SelectOwnSources(root.GetSection("Watchers:WhatsApp"), sources).AccountAlias);
    }

    [TestMethod]
    [DataRow("RoutingRevision")]
    [DataRow("ConfigurationVersion")]
    [DataRow("Routes:WhatsApp:old:Destinations:0")]
    [DataRow("SenderRoutes:WhatsApp:old:Destinations:0")]
    [DataRow("Destinations:north:GroupId")]
    [DataRow("WhatsApp:AccountAlias")]
    [DataRow("Dapr:PublisherAppId")]
    [DataRow("LegacyDispatch:AccountAlias")]
    public void MonitorRefusesSenderConfiguration(string field)
    {
        var settings = Monitor();
        settings[field] = "private-unrelated";
        Assert.ThrowsExactly<InvalidOperationException>(() => IndependentQueueSettings.ReadMonitorSources(Root(settings), [SourceKind.WhatsApp]));
    }

    private static Dictionary<string, string?> Sender() => new()
    {
        ["Relay:QueueContract"] = IndependentQueueSettings.Contract,
        ["Watchers:WhatsApp:Enabled"] = "false", // the actual shared image defaults
        ["Watchers:FacebookPage:Enabled"] = "false",
        ["Watchers:FacebookPage:AccessMode"] = "PublicThirdPartyPage",
        ["Watchers:FacebookPage:ContentScope"] = "PageAuthoredOnly",
        ["SenderRoutingRevision"] = "own-policy",
        ["SenderRoutes:FacebookPage:Page-A:Destinations:0"] = "south",
        ["SenderRoutes:FacebookPage:Page-A:Destinations:1"] = "north"
    };

    private static SenderDestinations Destinations() => new("sender", [KeyValuePair.Create("north", "222@g.us"),
        KeyValuePair.Create("south", "333@g.us")]);

    private static RelayPost Post() => new(new(SourceKind.FacebookPage, "Page-A"), "fictional", DateTimeOffset.UnixEpoch,
        DateTimeOffset.UnixEpoch, "invented", []);

    [TestMethod]
    public void SenderMapsOwnPolicyAndRetainsExplicitOldAccountSeparately()
    {
        var settings = Sender();
        IConfiguration root = Root(settings);
        IndependentQueueSettings.RequireSenderOnly(root);
        var routing = IndependentQueueSettings.ReadSenderRouting(root, Destinations());
        CollectionAssert.AreEqual(new[] { "333@g.us", "222@g.us" }, routing.Resolve(SourcePostPublication.Create(Post())).ToArray());
        Assert.IsNull(IndependentQueueSettings.ReadRetainedLegacy(root, "sender"));
        settings["LegacyDispatch:RoutingRevision"] = "old";
        settings["LegacyDispatch:Destinations:north:GroupId"] = "444@g.us";
        Assert.ThrowsExactly<InvalidOperationException>(() => IndependentQueueSettings.ReadRetainedLegacy(Root(settings), "sender"));
        settings["LegacyDispatch:AccountAlias"] = "different";
        Assert.ThrowsExactly<InvalidOperationException>(() => IndependentQueueSettings.ReadRetainedLegacy(Root(settings), "sender"));
        settings["LegacyDispatch:AccountAlias"] = "sender";
        var retained = IndependentQueueSettings.ReadRetainedLegacy(Root(settings), "sender")!;
        CollectionAssert.AreEqual(new[] { "444@g.us" }, retained.Resolve(DispatchPostCommand.Create("historic", "old", Post(), [new("north")])).ToArray());
        Assert.ThrowsExactly<InvalidOperationException>(() => retained.Resolve(DispatchPostCommand.Create("historic", "new", Post(), [new("north")])));
    }

    [TestMethod]
    public void SenderDestinationMapUsesOnlyOwnedGroupBinding()
    {
        var settings = Sender();
        settings["Destinations:north:GroupId"] = "123@g.us";
        CollectionAssert.AreEqual(new[] { KeyValuePair.Create("north", "123@g.us") },
            IndependentQueueSettings.ReadOwnDestinations(Root(settings)));
        settings["Destinations:north:AccountAlias"] = "foreign";
        Assert.ThrowsExactly<InvalidOperationException>(() => IndependentQueueSettings.ReadOwnDestinations(Root(settings)));
    }

    [TestMethod]
    [DataRow("Watchers:WhatsApp:Enabled", "true")]
    [DataRow("Watchers:FacebookPage:Sources:Page-A:PageId", "12")]
    [DataRow("Watchers:WhatsApp:AccountAlias", "reader")]
    [DataRow("Watchers:FacebookPage:AccessMode", "private")]
    [DataRow("Routes:FacebookPage:old:SourceId", "Page-A")]
    [DataRow("RoutingRevision", "old")]
    public void SenderRefusesActualMonitorConfiguration(string field, string value)
    {
        var settings = Sender(); settings[field] = value;
        Assert.ThrowsExactly<InvalidOperationException>(() => IndependentQueueSettings.RequireSenderOnly(Root(settings)));
    }
}

// The test-only queue boundary reports an ambiguous publication without
// publishing to any actual broker or modifying the existing endpoint.
internal sealed class RefusingIndependentPublisher : IMessagePublisher<RelayQueueEnvelope>
{
    public List<RelayQueueEnvelope> Observed { get; } = [];
    public Task PublishAsync(RelayQueueEnvelope message, CancellationToken cancellationToken)
    {
        Observed.Add(message);
        return Task.FromException(new IOException("fictional lost publication acknowledgment"));
    }
}
