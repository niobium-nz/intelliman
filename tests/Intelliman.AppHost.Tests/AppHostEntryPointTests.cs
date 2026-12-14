using Intelliman.AppHost;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.AppHost.Tests;

[TestClass]
public sealed class AppHostEntryPointTests
{
    [TestMethod]
    public async Task HelpAndInvalidArgumentsExitBeforeCreatingARuntimeAsync()
    {
        TextWriter originalOutput = Console.Out;
        TextWriter originalError = Console.Error;
        using StringWriter output = new();
        using StringWriter error = new();
        try
        {
            Console.SetOut(output);
            Console.SetError(error);

            int helpExitCode = await AppHostEntryPoint.RunAsync(["--help"]);
            int invalidExitCode = await AppHostEntryPoint.RunAsync(["--environment", "PROD"]);

            Assert.AreEqual(0, helpExitCode);
            Assert.AreEqual(2, invalidExitCode);
            StringAssert.Contains(output.ToString(), "--export-azure-model");
            StringAssert.Contains(error.ToString(), "Local startup uses LOCAL");
        }
        finally
        {
            Console.SetOut(originalOutput);
            Console.SetError(originalError);
        }
    }

    [TestMethod]
    public async Task ExportCommandReturnsAfterWritingDefinitionsWithoutStartingTheAppAsync()
    {
        string directory = Path.Combine(Path.GetTempPath(), $"intelliman-entrypoint-tests-{Guid.NewGuid():N}");
        try
        {
            int exitCode = await AppHostEntryPoint.RunAsync(
                ["--export-azure-model", directory, "--environment", "PROD", "--prefix", "intelliman", "--location", "westus2"]);

            Assert.AreEqual(0, exitCode);
            string serviceBus = await File.ReadAllTextAsync(Path.Combine(directory, "intelliman-servicebus.bicep"));
            StringAssert.Contains(serviceBus, "name: 'intelliman-sb-prod'");
            StringAssert.Contains(serviceBus, "name: 'Basic'");
            StringAssert.Contains(serviceBus, "location: 'westus2'");
            Assert.IsFalse(serviceBus.Contains("resourceGroup().location", StringComparison.Ordinal));
        }
        finally
        {
            if (Directory.Exists(directory))
            {
                Directory.Delete(directory, recursive: true);
            }
        }
    }
}