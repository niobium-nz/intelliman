using Intelliman.Contracts.Configuration;
using Intelliman.Server.Onboarding;
using Microsoft.Extensions.Configuration;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class HostedOperatorAccessTests
{
    [TestMethod]
    [DataRow(DeploymentEnvironment.Test, "test.intelliman.niobium.co.nz", true)]
    [DataRow(DeploymentEnvironment.Prod, "intelliman.niobium.co.nz", true)]
    [DataRow(DeploymentEnvironment.Test, "intelliman.niobium.co.nz", false)]
    [DataRow(DeploymentEnvironment.Prod, "test.intelliman.niobium.co.nz", false)]
    [DataRow(DeploymentEnvironment.Prod, "intelliman.niobium.co.nz.invalid", false)]
    [DataRow(DeploymentEnvironment.Prod, "intelliman-onboarding-prod.fixture.westus2.azurecontainerapps.io", true)]
    [DataRow(DeploymentEnvironment.Prod, "intelliman-onboarding-test.fixture.westus2.azurecontainerapps.io", false)]
    public void OnlyTheSelectedEnvironmentPermanentOrNativeHostIsAccepted(DeploymentEnvironment stage, string host, bool expected)
    {
        var config = new ConfigurationBuilder().AddInMemoryCollection(new Dictionary<string, string?>
        {
            ["Hosted:Enabled"] = "true",
            ["Hosted:Host"] = host,
            ["Hosted:OperatorPrincipals"] = "db73ab01-91df-4260-8879-42cb7b7f3644"
        }).Build().GetSection("Hosted");
        if (expected)
            Assert.AreEqual(host, HostedOperatorAccess.Read(config, stage, reader: false)!.Host);
        else
            Assert.ThrowsExactly<InvalidOperationException>(() => HostedOperatorAccess.Read(config, stage, reader: false));
    }
}
