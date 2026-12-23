using Azure.Core;
using Intelliman.Server.Direct;
using Microsoft.Extensions.Configuration;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.Server.Tests;

[TestClass]
public sealed class EdgeIdentityCommandTests
{
    private static Dictionary<string,string?> Settings() => new()
    {
        ["Intelliman:Environment"] = "PROD", ["Intelliman:Role"] = "Edge",
        ["AZURE_AUTHORITY_HOST"] = "https://login.microsoftonline.com/",
        ["AZURE_FEDERATED_TOKEN_FILE"] = "/run/intelliman-identity/token",
        ["AZURE_TENANT_ID"] = "11111111-1111-1111-1111-111111111111",
        ["AZURE_CLIENT_ID"] = "22222222-2222-2222-2222-222222222222"
    };

    [TestMethod]
    [DataRow("storage", "https://storage.azure.com/.default")]
    [DataRow("publisher", "https://servicebus.azure.net/.default")]
    public async Task SelectedEnvironmentExchangesOnlyTheChosenScope(string role, string scope)
    {
        RecordingCredential credential = new();
        using StringWriter report = new();
        Assert.AreEqual(0, await EdgeIdentityCommand.RunAsync(["--edge-identity", "PROD", role],
            new ConfigurationBuilder().AddInMemoryCollection(Settings()).Build(), report, (_, _) => credential));
        CollectionAssert.AreEqual(new[] { scope }, credential.Scopes.ToArray());
        Assert.IsFalse(report.ToString().Contains("private-fixture-token", StringComparison.Ordinal));
        Assert.IsTrue(report.ToString().Contains("No data operation", StringComparison.Ordinal));
    }

    [TestMethod]
    public async Task IncorrectScopeOrCredentialFailureNeverPrintsSensitiveResponse()
    {
        RecordingCredential credential = new() { Failed = true };
        using StringWriter report = new();
        var settings = Settings();
        foreach (string[] args in new[] { new[] { "--edge-identity", "TEST", "storage" }, new[] { "--edge-identity", "PROD", "wrong" } })
            Assert.AreEqual(2, await EdgeIdentityCommand.RunAsync(args, new ConfigurationBuilder().AddInMemoryCollection(settings).Build(), report, (_, _) => credential));
        Assert.HasCount(0, credential.Scopes);
        Assert.AreEqual(2, await EdgeIdentityCommand.RunAsync(["--edge-identity", "PROD", "storage"],
            new ConfigurationBuilder().AddInMemoryCollection(settings).Build(), report, (_, _) => credential));
        Assert.HasCount(1, credential.Scopes);
        Assert.IsFalse(report.ToString().Contains("private-fixture-token", StringComparison.Ordinal));
    }

    private sealed class RecordingCredential : TokenCredential
    {
        internal bool Failed { get; init; }
        internal List<string> Scopes { get; } = [];
        public override AccessToken GetToken(TokenRequestContext context, CancellationToken cancellationToken)
        {
            Scopes.Add(context.Scopes.Single());
            if (Failed) throw new InvalidOperationException("private-fixture-token");
            return new("private-fixture-token", DateTimeOffset.UtcNow.AddMinutes(1));
        }
        public override ValueTask<AccessToken> GetTokenAsync(TokenRequestContext context, CancellationToken cancellationToken)
            => ValueTask.FromResult(GetToken(context,cancellationToken));
    }
}
