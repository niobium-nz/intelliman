using Intelliman.Server.Onboarding;
using Microsoft.Extensions.Configuration;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class HostedOperatorAccessTests
{
    [TestMethod]
    [DataRow("qa.fixture.invalid", true)]
    [DataRow("operator.fixture.invalid", true)]
    [DataRow("intelliman-onboarding-prod.fixture.westus2.azurecontainerapps.io", true)]
    [DataRow("https://qa.fixture.invalid", false)]
    [DataRow("qa.fixture.invalid:443", false)]
    [DataRow("qa.fixture.invalid.", false)]
    [DataRow("127.0.0.1", false)]
    [DataRow("localhost", false)]
    public void OnlyCanonicallyConfiguredDnsHostIsAccepted(string host, bool expected)
    {
        var config = new ConfigurationBuilder().AddInMemoryCollection(new Dictionary<string, string?>
        {
            ["Hosted:Enabled"] = "true",
            ["Hosted:Host"] = host,
            ["Hosted:OperatorPrincipals"] = "db73ab01-91df-4260-8879-42cb7b7f3644"
        }).Build().GetSection("Hosted");
        if (expected)
            Assert.AreEqual(host, HostedOperatorAccess.Read(config, reader: false)!.Host);
        else
            Assert.ThrowsExactly<InvalidOperationException>(() => HostedOperatorAccess.Read(config, reader: false));
    }
}
