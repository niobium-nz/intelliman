using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Server.Direct;
using Microsoft.Extensions.Configuration;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class ScopedRoutingTests
{
    [TestMethod]
    public void ScopedNextHopPreservesAccountAndOriginalAliases()
    {
        DirectRoute legacy = RelaySettings.ReadRoute(Route(new()
        {
            ["Destinations:0"] = "MyLegacyAlias"
        }), SourceKind.WhatsApp);
        Assert.AreEqual("MyLegacyAlias", legacy.Destinations.Single().DestinationId);
        Assert.IsNull(legacy.Destinations.Single().AccountAlias);

        DirectRoute scoped = RelaySettings.ReadRoute(Route(new()
        {
            ["NextHop:Kind"] = "Destination",
            ["NextHop:Destinations:0:AccountAlias"] = "second",
            ["NextHop:Destinations:0:GroupAlias"] = "news",
            ["NextHop:Destinations:1:AccountAlias"] = "second",
            ["NextHop:Destinations:1:GroupAlias"] = "another"
        }), SourceKind.FacebookPage);
        Assert.AreEqual("second", scoped.Destinations.First().AccountAlias);
        Assert.AreEqual("news", scoped.Destinations.First().DestinationId);
    }

    [TestMethod]
    [DataRow("GroupAlias", "")]
    [DataRow("AccountAlias", null)]
    [DataRow("Unknown", "some-value")]
    [DataRow("AccountAlias:Sub", "some-value")]
    public void ScopedNextHopRequiresExactFlatAliases(string field, string? value)
    {
        Dictionary<string, string?> inputs = new()
        {
            ["NextHop:Kind"] = "Destination",
            ["NextHop:Destinations:0:AccountAlias"] = "sender",
            ["NextHop:Destinations:0:GroupAlias"] = "news"
        };
        inputs["NextHop:Destinations:0:" + field] = value;
        Assert.ThrowsExactly<InvalidOperationException>(() => RelaySettings.ReadRoute(Route(inputs), SourceKind.FacebookPage));
    }

    private static IConfigurationSection Route(Dictionary<string, string?> inputs)
    {
        Dictionary<string, string?> contents = inputs.ToDictionary(e => "route:" + e.Key, e => e.Value);
        contents["route:SourceId"] = "source";
        return new ConfigurationBuilder().AddInMemoryCollection(contents).Build().GetSection("route");
    }
}
