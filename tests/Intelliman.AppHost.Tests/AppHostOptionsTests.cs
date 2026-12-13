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
    }

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public void ExportRequiresAnExplicitEnvironmentAndPrefix(string environment)
    {
        AppHostOptions options = AppHostOptions.Parse(
            ["--export-azure-model", "model-output", "--environment", environment, "--prefix", "samplex"]);

        Assert.IsTrue(options.IsExport);
        Assert.AreEqual(environment, options.Environment);
        Assert.AreEqual("samplex", options.Prefix);
        Assert.AreEqual(Path.GetFullPath("model-output"), options.ExportDirectory);
    }

    [TestMethod]
    [DataRow("LOCAL")]
    [DataRow("test")]
    [DataRow("STAGING")]
    public void ExportRejectsAnUnapprovedEnvironment(string environment)
    {
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(
            ["--export-azure-model", "model-output", "--environment", environment, "--prefix", "samplex"]));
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
            ["--export-azure-model", "model-output", "--environment", "TEST", "--prefix", prefix]));
    }

    [TestMethod]
    public void ExportRejectsMissingDeploymentInputs()
    {
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(["--export-azure-model", "model-output"]));
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(
            ["--export-azure-model", "model-output", "--environment", "TEST"]));
    }

    [TestMethod]
    public void LocalStartupRejectsAzureAndUnsupportedArguments()
    {
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(["--environment", "PROD"]));
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(["--prefix", "samplex"]));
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