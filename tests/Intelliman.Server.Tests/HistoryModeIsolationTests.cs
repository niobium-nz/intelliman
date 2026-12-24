using Intelliman.Contracts.Configuration;
using Intelliman.Core.Hosting;
using Intelliman.Server.Direct;
using Microsoft.AspNetCore.Builder;
using Microsoft.Extensions.Configuration;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class HistoryModeIsolationTests
{
    [TestMethod]
    [DataRow(DeploymentEnvironment.Test, HostRole.Dispatcher, "WhatsAppEnabled")]
    [DataRow(DeploymentEnvironment.Test, HostRole.Edge, "TargetEnabled")]
    [DataRow(DeploymentEnvironment.Prod, HostRole.Edge, "WhatsAppEnabled")]
    [DataRow(DeploymentEnvironment.Prod, HostRole.Dispatcher, "TargetEnabled")]
    [DataRow(DeploymentEnvironment.Test, HostRole.Edge, "WhatsAppEnabled")]
    [DataRow(DeploymentEnvironment.Test, HostRole.Dispatcher, "TargetEnabled")]
    public void ExplicitHistoryCannotFallThroughToAnotherOrInactiveHost(DeploymentEnvironment stage, HostRole role, string mode)
    {
        var builder = WebApplication.CreateSlimBuilder();
        builder.Configuration.AddInMemoryCollection(new Dictionary<string,string?>
        {
            ["Intelliman:Environment"] = stage.ToString().ToUpperInvariant(),
            ["Intelliman:Relay:Enabled"] = "false",
            ["Intelliman:Relay:HistoryRecovery:" + mode] = "true"
        });
        var profile = HostProfile.Create(new IntellimanOptions { Environment = stage, Role = role });
        Assert.ThrowsExactly<InvalidOperationException>(() => builder.AddDirect(profile));
    }
}
