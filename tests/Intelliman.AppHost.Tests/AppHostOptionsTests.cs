using Intelliman.AppHost;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.AppHost.Tests;

[TestClass]
public sealed class AppHostOptionsTests
{
    [TestMethod]
    public void DefaultsToLocalWithoutAzureInputs()
    {
        AppHostOptions options = AppHostOptions.Parse([]);

        Assert.AreEqual("LOCAL", options.Environment);
        Assert.IsFalse(options.IsExport);
        Assert.IsFalse(options.IncludePreprocessor);
        Assert.IsNull(options.Prefix);
        Assert.IsNull(options.Location);
    }

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public void ExportRequiresAnExplicitEnvironmentPrefixAndLocation(string environment)
    {
        AppHostOptions options = AppHostOptions.Parse(
            ["--export-azure-model", "model-output", "--environment", environment, "--prefix", "intelliman", "--location", "westus2"]);

        Assert.IsTrue(options.IsExport);
        Assert.AreEqual(environment, options.Environment);
        Assert.AreEqual("intelliman", options.Prefix);
        Assert.AreEqual("westus2", options.Location);
        Assert.AreEqual(Path.GetFullPath("model-output"), options.ExportDirectory);
    }

    [TestMethod]
    [DataRow("LOCAL")]
    [DataRow("test")]
    [DataRow("STAGING")]
    public void ExportRejectsAnUnapprovedEnvironment(string environment)
    {
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(
            ["--export-azure-model", "model-output", "--environment", environment, "--prefix", "intelliman", "--location", "westus2"]));
    }

    [TestMethod]
    [DataRow("ab")]
    [DataRow("Sample")]
    [DataRow("sample-prefix")]
    [DataRow("1sample")]
    [DataRow("abcdefghijklmnop")]
    public void PrefixMustRemainValidForBothNamespaceAndStorageNames(string prefix)
    {
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(
            ["--export-azure-model", "model-output", "--environment", "TEST", "--prefix", prefix, "--location", "westus2"]));
    }

    [TestMethod]
    [DataRow("West US 2")]
    [DataRow("WestUS2")]
    [DataRow("west-us-2")]
    public void LocationRequiresTheCanonicalRegionCodeShape(string location)
    {
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(
            ["--export-azure-model", "model-output", "--environment", "TEST", "--prefix", "intelliman", "--location", location]));
    }

    [TestMethod]
    public void ExportRejectsMissingDeploymentInputs()
    {
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(["--export-azure-model", "model-output"]));
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(
            ["--export-azure-model", "model-output", "--environment", "TEST"]));
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(
            ["--export-azure-model", "model-output", "--environment", "TEST", "--prefix", "intelliman"]));
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(
            ["--export-azure-model", "model-output", "--environment", "TEST", "--location", "westus2"]));
    }

    [TestMethod]
    [DataRow("PROD", "intelliman", "westus2")]
    [DataRow("TEST", "another", "westus2")]
    [DataRow("TEST", "intelliman", "eastus2")]
    public void TestHostingOnlyAcceptsTheReviewedTarget(string environment, string prefix, string location)
    {
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(
            ["--export-azure-model", "model-output", "--environment", environment, "--prefix", prefix,
                "--location", location, "--include-preprocessor", "--include-test-hosting"]));
    }

    [TestMethod]
    public void TestHostingRequiresExportAndBothQueues()
    {
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(["--include-test-hosting"]));
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(
            ["--export-azure-model", "model-output", "--environment", "TEST", "--prefix", "intelliman",
                "--location", "westus2", "--include-test-hosting"]));
    }

    [TestMethod]
    public void LocalStartupRejectsAzureAndUnsupportedArguments()
    {
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(["--environment", "PROD"]));
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(["--prefix", "intelliman", "--location", "westus2"]));
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(["--location", "westus2"]));
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(["--deploy"]));
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(["--export-azure-model"]));
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(["--environment", "--prefix"]));
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(["--include-preprocessor", "--include-preprocessor"]));
    }

    [TestMethod]
    public void FutureRoleAndHelpAreExplicit()
    {
        AppHostOptions local = AppHostOptions.Parse(["--environment", "LOCAL", "--include-preprocessor"]);
        AppHostOptions help = AppHostOptions.Parse(["--help"]);

        Assert.IsTrue(local.IncludePreprocessor);
        Assert.IsFalse(local.IsExport);
        Assert.IsTrue(help.ShowHelp);
    }
}