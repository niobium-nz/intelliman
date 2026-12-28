using System.Text.Json;
using System.Text.RegularExpressions;
using Aspire.Hosting;
using Aspire.Hosting.ApplicationModel;
using Aspire.Hosting.Azure;
using Aspire.Hosting.Dotnet;
using Intelliman.AppHost;
using Intelliman.Contracts.Direct;
using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Intelliman.AppHost.Tests;

[TestClass]
public sealed class AppHostModelTests
{
    [TestMethod]
    [DataRow(false)]
    [DataRow(true)]
    public async Task RestrictedProductionExportsPinImageAndDefaultToStandbyAsync(bool pairing)
    {
        DirectoryInfo folder = Directory.CreateTempSubdirectory("im111-standby-");
        try
        {
            string[] args = ["--export-azure-model", folder.FullName, "--environment", "PROD", "--prefix",
                "intelliman", "--location", "westus2", pairing ? "--include-prod-pairing" : "--include-prod-standby"];
            AppHostOptions options = AppHostOptions.Parse(args);
            IDistributedApplicationBuilder builder = CreateBuilder();
            AppHostComposition.Configure(builder, options);
            await AzureModelExporter.ExportAsync(builder, options);

            using Stream record = typeof(AppHostComposition).Assembly.GetManifestResourceStream("direct-release.json")!;
            string digest = AppHostComposition.ReleaseDigest(record);
            string worker = await File.ReadAllTextAsync(Path.Combine(folder.FullName, "intelliman-direct.bicep"));
            string source = worker.ReplaceLineEndings("\n");
            StringAssert.Contains(source, $"@allowed(['{digest}'])\nparam serverDigest string = '{digest}'");
            if (pairing)
            {
                StringAssert.Contains(source, "@allowed(['standby', 'bootstrap'])\nparam mode string = 'standby'");
                StringAssert.Contains(source, "var consuming = false");
                StringAssert.Contains(source, "minReplicas: mode == 'bootstrap' ? 1 : 0");
                StringAssert.Contains(source, "value: mode == 'bootstrap' ? 'bootstrap' : 'operator'");
                Assert.IsFalse(source.Contains("'worker'", StringComparison.Ordinal));
                StringAssert.Contains(source, "@allowed([[]])\nparam destinationAliases string[]");
                StringAssert.Contains(source, "Intelliman__Direct__Enabled', value: 'true'");
            }
            else
            {
                StringAssert.Contains(source, "@allowed(['standby'])\nparam mode string = 'standby'");
                Assert.IsFalse(source.Contains("bootstrap", StringComparison.Ordinal));
                StringAssert.Contains(source, "@allowed([[]])\nparam destinationAliases string[]");
                StringAssert.Contains(source, "Intelliman__Direct__Enabled', value: 'false'");
            }
            StringAssert.Contains(source, "var stage = 'PROD'");
            StringAssert.Contains(source, "name: 'direct-sender-prod'");
            Assert.IsFalse(source.Contains("__MODES__") || source.Contains("__SERVER_DIGEST_PARAMETER__"));
            using JsonDocument model = JsonDocument.Parse(await File.ReadAllTextAsync(Path.Combine(folder.FullName, "model.json")));
            StringAssert.Contains(model.RootElement.GetProperty("scope").GetString(),
                pairing ? "PROD first pairing only" : "PROD standby only");
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args));
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args[..^1]));
        }
        finally
        {
            folder.Delete(true);
        }
    }

    [TestMethod]
    [DataRow("--include-prod-standby")]
    [DataRow("--include-prod-pairing")]
    public void RestrictedProductionModesRequireADedicatedProductionExport(string flag)
    {
        string[] args = ["--export-azure-model", Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N")),
            "--environment", "PROD", "--prefix", "intelliman", "--location", "westus2", flag];
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse([flag]));
        foreach (string other in new[] { "--include-direct-worker", "--include-prod-hosting", "--include-direct-state",
            "--include-preprocessor", "--include-test-files", "--include-test-hosting", "--include-test-sender",
            "--include-edge-identities", "--include-direct-access", "--include-edge-federation",
            "--include-prod-standby", "--include-prod-pairing" })
        {
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse([.. args, other]));
        }

        foreach ((int index, string value) in new[] { (3, "TEST"), (3, "LOCAL"), (5, "other"), (7, "eastus") })
        {
            string[] changed = [.. args];
            changed[index] = value;
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(changed));
        }
    }

    [TestMethod]
    public void ProductionStandbyRejectsUnpinnedAndAmbiguousReleaseReferences()
    {
        const string prefix = "docker.io/niobiumnz/intelliman@sha256:";
        string digest = new('a', 64);
        foreach (string image in new[] { prefix + digest.ToUpperInvariant(), prefix + digest + "\n",
            prefix + digest[..63], prefix + digest[..63] + "'", "other@" + digest, "latest" })
        {
            using MemoryStream input = new(JsonSerializer.SerializeToUtf8Bytes(new { image }));
            Assert.ThrowsExactly<InvalidDataException>(() => AppHostComposition.ReleaseDigest(input));
        }

        using MemoryStream duplicate = new("""{"image":"first","image":"second"}"""u8.ToArray());
        Assert.Throws<JsonException>(() => AppHostComposition.ReleaseDigest(duplicate));
    }

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public async Task PrivateDirectExportSeparatesEnvironmentsAndContainsOnlyTheSelectedWorkerAsync(string stage)
    {
        DirectoryInfo folder = Directory.CreateTempSubdirectory("im111-direct-");
        try
        {
            string[] basic = ["--export-azure-model", folder.FullName, "--environment", stage,
                "--prefix", "intelliman", "--location", "westus2"];
            string[] args = [.. basic, "--include-direct-worker"];
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(["--include-direct-worker"]));
            foreach (string other in new[] { "--include-direct-state", "--include-preprocessor", "--include-test-files", "--include-test-hosting", "--include-test-sender" })
            {
                Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse([.. args, other]));
            }

            AppHostOptions options = AppHostOptions.Parse(args);
            IDistributedApplicationBuilder builder = CreateBuilder();
            AppHostComposition.Configure(builder, options);
            await AzureModelExporter.ExportAsync(builder, options);
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args));
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(basic));
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse([.. basic, "--include-direct-state"]));
            string worker = await File.ReadAllTextAsync(Path.Combine(folder.FullName, "intelliman-direct.bicep"));
            foreach (string required in new[]
            {
                $"var stage = '{stage}'", "param mode string = 'standby'", "var consuming = mode == 'worker'",
                "var queue = 'dispatchpostcommand'", "name: 'intelliman-aca-${suffix}'",
                "name: 'intelliman-dispatcher-${suffix}-identity'", "storageName: mount.name",
                "resource mount 'Microsoft.App/managedEnvironments/storages@2025-07-01' existing",
                stage == "TEST" ? "name: 'im102-sender'" : "name: 'direct-sender-prod'",
                "intellimanstd${suffix}",
                "componentType: 'pubsub.azure.servicebus.queues'", "scopes: [senderName]",
                "name: 'disableEntityManagement', value: 'true'", "activeRevisionsMode: 'Single'",
                "minReplicas: mode == 'operator' ? 1 : 0", "maxReplicas: 1", "rules: consuming ?",
                "ingress: null", "dapr: consuming ?", "identity: identity.id", "mountPath: '/mnt/sender'",
                "image: 'docker.io/niobiumnz/intelliman@sha256:${serverDigest}'",
                "secretRef: 'operator-key'", "secretRef: 'guard-key'", "secretRef: 'destination-${index}'",
                "value: consuming ? 'worker' : 'operator'", "loadTextContent('direct-guard.cjs')"
            })
            {
                StringAssert.Contains(worker, required);
            }

            Assert.AreEqual(3, Regex.Matches(worker, @"@secure\(\)").Count);
            Assert.AreEqual(1, Regex.Matches(worker, "volumeMounts:").Count);
            Assert.IsFalse(Regex.IsMatch(worker, "__STAGE__|__SENDER_MOUNT__|listKeys|accountKey|external: true|preprocesspostcommand|/app/.sessions|WHATSAPP_READER|DirectProbe|tableServices|roleAssignments"));
            Assert.IsFalse(worker.Contains(stage == "TEST" ? "direct-sender-prod" : "im102-sender", StringComparison.Ordinal));
            string guard = await File.ReadAllTextAsync(Path.Combine(folder.FullName, "direct-guard.cjs"));
            StringAssert.Contains(guard, "function senderWebVersion(");
            StringAssert.Contains(guard, "resolve.main = entry;");
            StringAssert.Contains(guard, "if (require.main === module) main();");
            StringAssert.Contains(guard, "X-Intelliman-Guard");
            Assert.IsFalse(Regex.IsMatch(guard, "adapterTrial|directAttempt|INTELLIMAN_QUEUE_RUN|senderTrial|senderDestinations"));
            using JsonDocument description = JsonDocument.Parse(await File.ReadAllTextAsync(Path.Combine(folder.FullName, "model.json")));
            JsonElement model = description.RootElement;
            Assert.AreEqual(stage, model.GetProperty("environment").GetString());
            Assert.AreEqual("Basic", model.GetProperty("serviceBusTier").GetString());
            Assert.AreEqual("dispatchpostcommand", model.GetProperty("queues").EnumerateArray().Single().GetString());
            Assert.IsFalse(model.GetProperty("senderTrialAvailable").GetBoolean());
            Assert.AreEqual(3, model.GetProperty("templates").GetArrayLength());
        }
        finally
        {
            folder.Delete(recursive: true);
        }
    }

    [TestMethod]
    public async Task SenderExportIsTestOnlyWithSeparateObserverAndOptInDeliveryScriptsAsync()
    {
        DirectoryInfo folder = Directory.CreateTempSubdirectory("im102-sender-");
        try
        {
            string[] args = ["--export-azure-model", folder.FullName, "--environment", "TEST",
                "--prefix", "intelliman", "--location", "westus2", "--include-test-sender"];
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(["--include-test-sender"]));
            foreach (string option in new[] { "--include-test-files", "--include-test-hosting", "--include-preprocessor" })
            {
                Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse([.. args, option]));
            }

            foreach ((int index, string value) in new[] { (3, "PROD"), (5, "other"), (7, "eastus") })
            {
                string[] invalid = [.. args];
                invalid[index] = value;
                Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(invalid));
            }

            AppHostOptions options = AppHostOptions.Parse(args);
            IDistributedApplicationBuilder builder = CreateBuilder();
            AppHostComposition.Configure(builder, options);
            await AzureModelExporter.ExportAsync(builder, options);
            string template = await File.ReadAllTextAsync(Path.Combine(folder.FullName, "intelliman-sender.bicep"));
            foreach (string field in new[]
            {
                "name: 'intellimansendtest'", "shareQuota: 1", "loadTextContent('sender.cjs')",
                "activeRevisionsMode: 'Single'", "allowInsecure: false", "targetPort: 8080",
                "minReplicas: 0", "maxReplicas: 1", "name: 'dispatcher'", "name: 'supervisor'",
                "name: 'Intelliman__SenderSignIn__Enabled'", "mountPath: '/mnt/sender'",
                "param mode string = 'observer'", "image: selection ? selectionServer : (queue ? queueServer", "ingress: direct ? null", "dapr: direct ?",
                "rules: direct ?", "queueName: 'dispatchpostcommand'", "name: 'INTELLIMAN_QUEUE_RUN'",
                "Intelliman__SenderSignIn__QueueTrialRunId", "Intelliman__DirectProbe__RunId",
                "Intelliman__DirectProbe__Key", "deliveryTrial ? trialServer : server",
                "deliveryTrial ? 'Intelliman__SenderSignIn__DeliveryTrial' : (selection ? 'Intelliman__SenderSignIn__SelectionTransfer' : 'Intelliman__SenderSignIn__ChooseDestination')",
                "loadTextContent('sender-selection-transfer.cjs')", "var selection = mode == 'selection'",
                "loadTextContent('sender-adapter.cjs')", "adapter ? adapterServer", "adapter ? adapterScript",
                "adapter ? 'Intelliman__SenderSignIn__AdapterTrial'", "deliveryTrial ? trialScript : script", "loadTextContent('sender-trial.cjs')"
            })
            {
                StringAssert.Contains(template, field);
            }

            Assert.AreEqual(3, Regex.Count(template, "@secure"));
            Assert.AreEqual(1, Regex.Count(template, "volumeMounts:"));
            Assert.AreEqual(1, Regex.Count(template, "targetPort:"));
            MatchCollection digests = Regex.Matches(template, "@sha256:[0-9a-f]{64}");
            Assert.AreEqual(5, digests.Count);
            Assert.AreEqual(5, digests.Select(match => match.Value).Distinct().Count());
            Assert.IsFalse(Regex.IsMatch(template, "OperatorProbe|TransportProbe|synthetic|preprocesspostcommand|output "));
            string script = await File.ReadAllTextAsync(Path.Combine(folder.FullName, "sender.cjs"));
            StringAssert.Contains(script, "WAHA_NAMESPACE: 'metadata'");
            StringAssert.Contains(script, "WAHA_PRINT_QR: 'False'");
            StringAssert.Contains(script, "https://web.whatsapp.com/sw.js");
            StringAssert.Contains(script, "const version = await senderWebVersion()");
            StringAssert.Contains(script, "WAHA_NOWEB_WA_VERSION: version");
            StringAssert.Contains(script, "listen(3000, '127.0.0.1')");
            StringAssert.Contains(script, "senderDestinations.observe(");
            StringAssert.Contains(script, "'/api/intelliman/destinations'");
            CollectionAssert.AreEquivalent(new[] { "/api/default/groups", "/api/default/groups/count" },
                Regex.Matches(script, "'([^']*/groups[^']*)'").Select(match => match.Groups[1].Value).ToArray());
            string adapter = await File.ReadAllTextAsync(Path.Combine(folder.FullName, "sender-adapter.cjs"));
            StringAssert.Contains(adapter, "const queueAccess = adapterTrial;");
            StringAssert.Contains(adapter, "adapter-reserve");
            StringAssert.Contains(adapter, "const previewMs = 10 * 60 * 1000;");
            StringAssert.Contains(adapter, "body.previewMs !== previewMs");
            StringAssert.Contains(adapter, "im106-client-v1");
            Assert.IsFalse(adapter.Contains("f02-v1") || adapter.Contains("INTELLIMAN_QUEUE_RUN"));
            string trial = await File.ReadAllTextAsync(Path.Combine(folder.FullName, "sender-trial.cjs"));
            StringAssert.Contains(trial, "const senderTrial =");
            StringAssert.Contains(trial, "'/api/sendText'");
            StringAssert.Contains(trial, "'/api/sendImage'");
            StringAssert.Contains(trial, "files.mkdir(reservation");
            Assert.IsFalse(Regex.IsMatch(trial, "/participants|/join|/leave|console\\."));
            Assert.IsFalse(Regex.IsMatch(script, "sendText|sendImage|/participants|/join|/leave|console\\."));
            string transfer = await File.ReadAllTextAsync(Path.Combine(folder.FullName, "sender-selection-transfer.cjs"));
            StringAssert.Contains(transfer, "const queueAccess = transferModule.exports");
            StringAssert.Contains(transfer, "'/api/intelliman/selection-preview'");
            StringAssert.Contains(transfer, "'/api/intelliman/selection-release'");
            const string fixedSignal = "console.warn(message);";
            StringAssert.Contains(transfer, "const message = diagnostics[name];");
            StringAssert.Contains(transfer, "Object.hasOwn(diagnostics, name)");
            Assert.AreEqual(1, Regex.Matches(transfer, Regex.Escape(fixedSignal)).Count);
            Assert.IsFalse(Regex.IsMatch(transfer.Replace(fixedSignal, "", StringComparison.Ordinal),
                "sendText|sendImage|/participants|/join|/leave|console\\."));
            string consent = await File.ReadAllTextAsync(Path.Combine(folder.FullName, "sender-consent.cjs"));
            StringAssert.Contains(consent, "directConsent.createConsent(");
            Assert.IsFalse(Regex.IsMatch(consent, "sendText|sendImage|directAttempt|const queueConsumer|console\\."));
            string direct = await File.ReadAllTextAsync(Path.Combine(folder.FullName, "sender-direct.cjs"));
            StringAssert.Contains(direct, "const queueConsumer");
            StringAssert.Contains(direct, "directConsent.readConsent(");
            StringAssert.Contains(direct, "directAttempt.attempt(");
            Assert.AreEqual(1, Regex.Count(direct, "'/api/sendText'"));
            Assert.IsFalse(Regex.IsMatch(direct, "sendImage|/participants|/join|/leave|console\\."));
            string bus = await File.ReadAllTextAsync(Path.Combine(folder.FullName, "intelliman-senderbus.bicep"));
            StringAssert.Contains(bus, "pubsub.azure.servicebus.queues");
            StringAssert.Contains(bus, "scopes: ['intelliman-sender-test']");
            StringAssert.Contains(bus, "intelliman-dispatcher-test-identity");
            Assert.IsFalse(Regex.IsMatch(bus, "connectionString|roleAssignments|listKeys|output "));
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args[..^1]));
        }
        finally
        {
            folder.Delete(true);
        }
    }

    [TestMethod]
    public async Task LocalModelUsesTheSameServerForIndependentDisabledProviderRolesAsync()
    {
        IDistributedApplicationBuilder builder = CreateBuilder();
        AppHostComposition.Configure(builder, AppHostOptions.Parse([]));

        DotnetProjectResource[] projects = builder.Resources.OfType<DotnetProjectResource>().ToArray();
        CollectionAssert.AreEquivalent(
            new[] { "intelliman-edge", "intelliman-dispatcher" },
            projects.Select(project => project.Name).ToArray());
        Assert.IsFalse(builder.Resources.OfType<AzureBicepResource>().Any());
        Assert.IsFalse(builder.Resources.OfType<ContainerResource>().Any());

        string expectedProject = Path.GetFullPath(Path.Combine(builder.AppHostDirectory, AppHostComposition.ServerProject));
        foreach (DotnetProjectResource project in projects)
        {
            Assert.AreEqual(expectedProject, project.GetProjectMetadata().ProjectPath);
            Dictionary<string, object> environment = new(StringComparer.Ordinal);
            EnvironmentCallbackContext context = new(builder.ExecutionContext, project, environment, CancellationToken.None);
            foreach (EnvironmentCallbackAnnotation annotation in project.Annotations.OfType<EnvironmentCallbackAnnotation>())
            {
                await annotation.Callback(context);
            }

            Assert.AreEqual("LOCAL", environment["Intelliman__Environment"]);
            Assert.AreEqual("Direct", environment["Intelliman__PipelineMode"]);
            Assert.AreEqual("Development", environment["ASPNETCORE_ENVIRONMENT"]);
            Assert.AreEqual("false", environment["Intelliman__Watchers__WhatsApp__Enabled"]);
            Assert.AreEqual("false", environment["Intelliman__Watchers__FacebookPage__Enabled"]);
            Assert.AreEqual(project.Name == "intelliman-edge" ? "Edge" : "Dispatcher", environment["Intelliman__Role"]);

            EndpointAnnotation endpoint = project.Annotations.OfType<EndpointAnnotation>().Single();
            Assert.AreEqual("http", endpoint.Name);
            Assert.IsNull(endpoint.Port, "Each role needs its own dynamically allocated local port.");
        }
    }

    [TestMethod]
    public void FuturePreprocessorIsAnIndependentLocalProcessOnlyWhenSelected()
    {
        IDistributedApplicationBuilder builder = CreateBuilder();
        AppHostComposition.Configure(builder, AppHostOptions.Parse(["--include-preprocessor"]));

        CollectionAssert.AreEquivalent(
            new[] { "intelliman-edge", "intelliman-dispatcher", "intelliman-preprocessor" },
            builder.Resources.OfType<DotnetProjectResource>().Select(project => project.Name).ToArray());
        Assert.IsFalse(builder.Resources.OfType<AzureBicepResource>().Any());
    }

    [TestMethod]
    public void MvpAzureModelHasOneBasicQueueWithoutUnsupportedBrokerFeatures()
    {
        IDistributedApplicationBuilder builder = CreateBuilder();
        AppHostComposition.Configure(builder, ExportOptions("TEST"));

        AzureServiceBusQueueResource queue = builder.Resources.OfType<AzureServiceBusQueueResource>().Single();
        Assert.AreEqual("dispatchpostcommand", queue.QueueName);
        Assert.IsTrue(queue.RequiresDuplicateDetection is null or false);
        Assert.IsTrue(queue.RequiresSession is null or false);
        Assert.IsNull(queue.ForwardTo);
        Assert.IsNull(queue.ForwardDeadLetteredMessagesTo);
        Assert.IsFalse(builder.Resources.OfType<AzureServiceBusTopicResource>().Any());
        Assert.IsFalse(builder.Resources.OfType<ContainerResource>().Any());
        Assert.IsFalse(builder.Resources.OfType<DotnetProjectResource>().Any());

        string template = builder.Resources.OfType<AzureServiceBusResource>().Single().GetBicepTemplateString();
        StringAssert.Contains(template, "name: 'Basic'");
        Assert.IsFalse(template.Contains("param sku", StringComparison.Ordinal));
        StringAssert.Contains(template, "name: 'intelliman-sb-test'");
        StringAssert.Contains(template, "name: 'dispatchpostcommand'");
        StringAssert.Contains(template, "location: 'westus2'");
        Assert.IsFalse(template.Contains("param location", StringComparison.Ordinal));
        Assert.IsFalse(template.Contains("resourceGroup().location", StringComparison.Ordinal));
        Assert.IsFalse(template.Contains("preprocesspostcommand", StringComparison.Ordinal));
        Assert.IsFalse(template.Contains("requiresDuplicateDetection: true", StringComparison.Ordinal));
        Assert.IsFalse(template.Contains("requiresSession: true", StringComparison.Ordinal));
        Assert.IsFalse(template.Contains("forwardTo:", StringComparison.Ordinal));
    }

    [TestMethod]
    public void ExportUsesTheExplicitLocationInsteadOfAnImplicitDefault()
    {
        // This alternate-region fixture checks argument propagation only. The
        // owner's approved TEST/PROD region remains westus2.
        IDistributedApplicationBuilder builder = CreateBuilder();
        AppHostComposition.Configure(builder, ExportOptions("TEST") with { Location = "eastus2" });

        foreach (AzureBicepResource resource in builder.Resources.OfType<AzureBicepResource>())
        {
            string template = resource.GetBicepTemplateString();
            StringAssert.Contains(template, "location: 'eastus2'");
            Assert.IsFalse(template.Contains("westus2", StringComparison.Ordinal));
            Assert.IsFalse(template.Contains("resourceGroup().location", StringComparison.Ordinal));
        }
    }

    [TestMethod]
    public void OptionalPreprocessingAddsOnlyItsOwnQueueToTheAzureModel()
    {
        IDistributedApplicationBuilder builder = CreateBuilder();
        AppHostComposition.Configure(builder, ExportOptions("TEST") with { IncludePreprocessor = true });

        CollectionAssert.AreEquivalent(
            new[] { "dispatchpostcommand", "preprocesspostcommand" },
            builder.Resources.OfType<AzureServiceBusQueueResource>().Select(queue => queue.QueueName).ToArray());
        Assert.IsFalse(builder.Resources.OfType<AzureServiceBusTopicResource>().Any());
    }

    [TestMethod]
    public void StorageModelKeepsMediaPrivateAndTestProdNamesSeparate()
    {
        IDistributedApplicationBuilder testBuilder = CreateBuilder();
        AppHostComposition.Configure(testBuilder, ExportOptions("TEST"));
        IDistributedApplicationBuilder productionBuilder = CreateBuilder();
        AppHostComposition.Configure(productionBuilder, ExportOptions("PROD"));

        string testStorage = testBuilder.Resources.OfType<AzureStorageResource>().Single().GetBicepTemplateString();
        string productionStorage = productionBuilder.Resources.OfType<AzureStorageResource>().Single().GetBicepTemplateString();
        StringAssert.Contains(testStorage, "name: 'intellimanstdtest'");
        StringAssert.Contains(productionStorage, "name: 'intellimanstdprod'");
        StringAssert.Contains(testStorage, "location: 'westus2'");
        StringAssert.Contains(productionStorage, "location: 'westus2'");
        Assert.IsFalse(testStorage.Contains("param location", StringComparison.Ordinal));
        Assert.IsFalse(productionStorage.Contains("resourceGroup().location", StringComparison.Ordinal));
        StringAssert.Contains(testStorage, "name: 'intelliman-media'");
        StringAssert.Contains(testStorage, "allowBlobPublicAccess: false");
        StringAssert.Contains(testStorage, "name: 'Standard_LRS'");
        Assert.AreEqual(1, testBuilder.Resources.OfType<AzureTableStorageResource>().Count());

        string productionBus = productionBuilder.Resources.OfType<AzureServiceBusResource>().Single().GetBicepTemplateString();
        StringAssert.Contains(productionBus, "name: 'intelliman-sb-prod'");
        StringAssert.Contains(productionBus, "location: 'westus2'");
        Assert.IsFalse(productionBus.Contains("param location", StringComparison.Ordinal));
    }

    [TestMethod]
    [DataRow(false)]
    [DataRow(true)]
    public async Task ExportWritesOnlyLocalDefinitionsAndDescribesUnimplementedDeploymentAsync(bool includePreprocessor)
    {
        string directory = Path.Combine(Path.GetTempPath(), $"intelliman-model-tests-{Guid.NewGuid():N}");
        try
        {
            AppHostOptions options = ExportOptions("TEST") with
            {
                ExportDirectory = directory,
                IncludePreprocessor = includePreprocessor
            };
            IDistributedApplicationBuilder builder = CreateBuilder();
            AppHostComposition.Configure(builder, options);

            await AzureModelExporter.ExportAsync(builder, options);

            CollectionAssert.AreEquivalent(
                new[] { "intelliman-servicebus.bicep", "intelliman-storage.bicep", "model.json" },
                Directory.GetFiles(directory).Select(Path.GetFileName).ToArray());

            using JsonDocument model = JsonDocument.Parse(await File.ReadAllTextAsync(Path.Combine(directory, "model.json")));
            JsonElement description = model.RootElement;
            Assert.AreEqual("TEST", description.GetProperty("environment").GetString());
            Assert.AreEqual("intelliman", description.GetProperty("prefix").GetString());
            Assert.AreEqual("westus2", description.GetProperty("azureLocation").GetString());
            Assert.AreEqual("Basic", description.GetProperty("serviceBusTier").GetString());
            Assert.AreEqual(includePreprocessor ? 2 : 1, description.GetProperty("queues").GetArrayLength());
            Assert.AreEqual(includePreprocessor ? 3 : 2, description.GetProperty("independentRoles").GetArrayLength());
            StringAssert.Contains(description.GetProperty("scope").GetString(), "no deployment");
            StringAssert.Contains(description.GetProperty("tableCreation").GetString(), "not created");
            CollectionAssert.AreEquivalent(
                new[] { "SourceObservations", "FacebookPollProgress" },
                description.GetProperty("applicationTableNames").EnumerateArray().Select(value => value.GetString()).ToArray());
        }
        finally
        {
            if (Directory.Exists(directory))
            {
                Directory.Delete(directory, recursive: true);
            }
        }
    }

    [TestMethod]
    public async Task SyntheticFilesExportRequiresIsolatedTargetAndContainsOnlyManualJobsAsync()
    {
        DirectoryInfo directory = Directory.CreateTempSubdirectory("im102-");
        try
        {
            string[] args = ["--export-azure-model", directory.FullName, "--environment", "TEST", "--prefix",
                "intelliman", "--location", "westus2"];
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(["--include-test-files"]));
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(
                [.. args, "--include-test-files", "--include-test-hosting", "--include-preprocessor"]));
            foreach ((int index, string value) in new[] { (3, "PROD"), (5, "other"), (7, "eastus") })
            {
                string[] invalid = [.. args, "--include-test-files"];
                invalid[index] = value;
                Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(invalid));
            }

            AppHostOptions options = AppHostOptions.Parse([.. args, "--include-test-files"]);
            IDistributedApplicationBuilder builder = CreateBuilder();
            AppHostComposition.Configure(builder, options);
            await AzureModelExporter.ExportAsync(builder, options);
            string target = Path.Combine(directory.FullName, "intelliman-files.bicep");
            string template = await File.ReadAllTextAsync(target);
            foreach (string field in new[]
            {
                "loadTextContent('waha-auth.cjs')", "triggerType: 'Manual'", "replicaRetryLimit: 0",
                "replicaTimeout: 360", "shareQuota: 1", "name: 'intellimanpocfilestest'",
                "accountKey: files.listKeys()", "enabledProtocols: 'SMB'", "mountPath: '/mnt/synthetic'",
                "'owner'", "'peer'", "'seed'", "'update'", "'verify'"
            })
            {
                StringAssert.Contains(template, field);
            }
            foreach (string field in new[] { "intellimanstdtest", "roleAssignments", "ingress:", "servicebus", "output " })
            {
                Assert.IsFalse(template.Contains(field, StringComparison.OrdinalIgnoreCase));
            }
            string script = await File.ReadAllTextAsync(Path.Combine(directory.FullName, "waha-auth.cjs"));
            StringAssert.Contains(script, "NowebAuthFactoryCore");
            StringAssert.Contains(script, "LocalSessionConfigRepository");
            Assert.IsFalse(script.Contains("dist/main", StringComparison.Ordinal));

            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args));
            File.Move(target, Path.ChangeExtension(target, ".json"));
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args));
            File.Delete(Path.ChangeExtension(target, ".json"));
            string guard = await File.ReadAllTextAsync(Path.Combine(directory.FullName, "intelliman-guard.bicep"));
            StringAssert.Contains(guard, "loadTextContent('waha-runtime.cjs')");
            StringAssert.Contains(guard, "loadTextContent('waha-session.mjs')");
            StringAssert.Contains(guard, "loadTextContent('dispatcher-crash.sh')");
            StringAssert.Contains(guard, "storageType: 'EmptyDir'");
            StringAssert.Contains(guard, "name: 'dispatcher'");
            StringAssert.Contains(guard, "docker.io/niobiumnz/intelliman@sha256:");
            string dispatcher = await File.ReadAllTextAsync(Path.Combine(directory.FullName, "dispatcher-crash.sh"));
            StringAssert.Contains(dispatcher, "ASPNETCORE_URLS=http://127.0.0.1:8080");
            StringAssert.Contains(dispatcher, "Intelliman__Role=Dispatcher");
            StringAssert.Contains(guard, "triggerType: 'Manual'");
            StringAssert.Contains(guard, "storages@2025-07-01' existing");
            Assert.IsFalse(guard.Contains("listKeys", StringComparison.OrdinalIgnoreCase));
            Assert.IsFalse(guard.Contains("ingress:", StringComparison.OrdinalIgnoreCase));
            string runtime = await File.ReadAllTextAsync(Path.Combine(directory.FullName, "waha-runtime.cjs"));
            StringAssert.Contains(runtime, "stdio: 'ignore'");
            string check = await File.ReadAllTextAsync(Path.Combine(directory.FullName, "waha-session.mjs"));
            StringAssert.Contains(check, "start: false");
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args));
        }
        finally
        {
            directory.Delete(recursive: true);
        }
    }

    [TestMethod]
    public async Task TestHostingExportsScopedQueueScalingWithoutGrantsOrIngressAsync()
    {
        DirectoryInfo directory = Directory.CreateTempSubdirectory("intelliman-hosting-");
        try
        {
            await CheckTestHostingAsync(directory.FullName);
        }
        finally
        {
            directory.Delete(recursive: true);
        }
    }

    private static async Task CheckTestHostingAsync(string directory)
    {
        AppHostOptions options = AppHostOptions.Parse(
            ["--export-azure-model", directory, "--environment", "TEST", "--prefix", "intelliman",
                "--location", "westus2", "--include-preprocessor", "--include-test-hosting"]);
        IDistributedApplicationBuilder builder = CreateBuilder();
        AppHostComposition.Configure(builder, options);
        await AzureModelExporter.ExportAsync(builder, options);

        using JsonDocument model = JsonDocument.Parse(await File.ReadAllTextAsync(Path.Combine(directory, "model.json")));
        CollectionAssert.AreEquivalent(
            new[] { "intelliman-servicebus.bicep", "intelliman-storage.bicep", "intelliman-hosting.bicep" },
            model.RootElement.GetProperty("templates").EnumerateArray().Select(value => value.GetString()).ToArray());
        StringAssert.Contains(model.RootElement.GetProperty("deferred").ToString(), "Live queue verification");

        string hosting = await File.ReadAllTextAsync(Path.Combine(directory, "intelliman-hosting.bicep"));
        StringAssert.Contains(hosting, "var serviceBus = 'intelliman-sb-test'");
        StringAssert.Contains(hosting, "var location = 'westus2'");
        StringAssert.Contains(hosting, "appLogsConfiguration: {}");
        StringAssert.Contains(hosting, "var server = 'docker.io/niobiumnz/intelliman@sha256:bac2eec4977957499b04f30eb48cb430aea084302ddffdbd7d317bf7ed3cfbcc'");
        StringAssert.Contains(hosting, "var probeRunId = '2f4699e8-bf28-4fa1-99ed-a7985b3b105b'");
        StringAssert.Matches(hosting, new Regex(@"name: 'Intelliman__TransportProbeRunId'\s+value: probeRunId"));
        StringAssert.Matches(hosting, new Regex(@"var server = 'docker\.io/niobiumnz/intelliman@sha256:[0-9a-f]{64}'"));
        StringAssert.Matches(hosting, new Regex(@"name: 'disableEntityManagement'\s+value: 'true'"));
        foreach ((string role, string queue) in new[]
        {
            ("Dispatcher", AppHostComposition.DispatchQueue),
            ("Preprocessor", AppHostComposition.PreprocessQueue)
        })
        {
            string definition = $"role: '{role}'\\s+appId: 'intelliman-{role.ToLowerInvariant()}-test'\\s+queue: '{queue}'";
            StringAssert.Matches(hosting, new Regex(definition));
        }

        foreach (string value in new[]
        {
            "workloadProfileName: 'Consumption'", "type: 'UserAssigned'", "scopes: [role.appId]",
            "componentType: 'pubsub.azure.servicebus.queues'", "activeRevisionsMode: 'Single'",
            "value: identities[i].properties.clientId", "value: role.role", "minReplicas: 0", "maxReplicas: 1",
            "type: 'azure-servicebus'", "queueName: role.queue", "identity: identities[i].id"
        })
        {
            StringAssert.Contains(hosting, value);
        }

        foreach (string forbidden in new[] { "ingress:", "roleAssignments", "registries:", "Microsoft.ContainerRegistry",
            "connectionString", "secrets:", "PROD", "role: 'Edge'" })
        {
            Assert.IsFalse(hosting.Contains(forbidden, StringComparison.OrdinalIgnoreCase), forbidden);
        }

        // Never mix a TEST hosting template into a subsequent PROD export.
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(
            ["--export-azure-model", directory, "--environment", "PROD", "--prefix", "intelliman", "--location", "westus2"]));
    }

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public async Task EdgeExportIsOnlyTwoIndependentIdentitiesAsync(string stage)
    {
        DirectoryInfo folder = Directory.CreateTempSubdirectory("im111-identities-");
        try
        {
            string[] args = ["--export-azure-model", folder.FullName, "--environment", stage, "--prefix",
                "intelliman", "--location", "westus2", "--include-edge-identities"];
            AppHostOptions options = AppHostOptions.Parse(args);
            IDistributedApplicationBuilder builder = CreateBuilder();
            AppHostComposition.Configure(builder, options);
            await AzureModelExporter.ExportAsync(builder, options);

            const string template = "intelliman-edge-identities.bicep";
            CollectionAssert.AreEquivalent(new[] { template, "model.json" }, folder.GetFiles().Select(f => f.Name).ToArray());
            using JsonDocument model = JsonDocument.Parse(await File.ReadAllTextAsync(Path.Combine(folder.FullName, "model.json")));
            Assert.AreEqual(stage, model.RootElement.GetProperty("environment").GetString());
            CollectionAssert.AreEqual(new[] { template }, model.RootElement.GetProperty("templates").Deserialize<string[]>());
            string bicep = await File.ReadAllTextAsync(Path.Combine(folder.FullName, template));
            Assert.AreEqual(2, Regex.Matches(bicep, "(?m)^resource ").Count);
            Assert.AreEqual(2, Regex.Matches(bicep, "userAssignedIdentities@2024-11-30").Count);
            Assert.AreEqual(2, Regex.Matches(bicep, "location: 'westus2'").Count);
            Assert.IsFalse(Regex.IsMatch(bicep, "(?m)^(param|output|module) |__STAGE__|roleAssignments|federatedIdentityCredentials"));
            foreach (string purpose in new[] { "storage", "publisher" })
            {
                string name = $"intelliman-edge-{purpose}-{stage.ToLowerInvariant()}";
                StringAssert.Contains(bicep, $"name: '{name}-identity'");
                StringAssert.Contains(bicep, $"purpose: '{name}'");
            }

            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args));
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args[..^1]));
        }
        finally
        {
            folder.Delete(true);
        }
    }

    [TestMethod]
    [DataRow("TEST")]
    [DataRow("PROD")]
    public async Task DirectAccessIsIsolatedAndDefaultsToNoAssignmentsAsync(string stage)
    {
        DirectoryInfo folder = Directory.CreateTempSubdirectory("im111-access-");
        try
        {
            string[] args = ["--export-azure-model", folder.FullName, "--environment", stage, "--prefix",
                "intelliman", "--location", "westus2", "--include-direct-access"];
            AppHostOptions options = AppHostOptions.Parse(args);
            IDistributedApplicationBuilder builder = CreateBuilder();
            AppHostComposition.Configure(builder, options);
            await AzureModelExporter.ExportAsync(builder, options);

            const string template = "intelliman-direct-access.bicep";
            CollectionAssert.AreEquivalent(new[] { template, "model.json" }, folder.GetFiles().Select(f => f.Name).ToArray());
            using JsonDocument model = JsonDocument.Parse(await File.ReadAllTextAsync(Path.Combine(folder.FullName, "model.json")));
            Assert.AreEqual(stage, model.RootElement.GetProperty("environment").GetString());
            CollectionAssert.AreEqual(new[] { template }, model.RootElement.GetProperty("templates").Deserialize<string[]>());

            string bicep = await File.ReadAllTextAsync(Path.Combine(folder.FullName, template));
            Assert.AreEqual(6, Regex.Matches(bicep, "(?m)^param ").Count);
            Assert.AreEqual(6, Regex.Matches(bicep, @"(?m)^param \w+ bool = false\r?$").Count);
            Assert.AreEqual(6, Regex.Matches(bicep, @"roleAssignments@2022-04-01' = if \(").Count);
            Assert.AreEqual(6, Regex.Matches(bicep, "principalType: 'ServicePrincipal'").Count);
            Assert.IsFalse(Regex.IsMatch(bicep, "(?m)^(output|module) |__|federatedIdentityCredentials"));
            foreach (string name in new[] { "dispatchpostcommand", "intelliman-media", SourceObservation.Table,
                FacebookPollProgress.Table, $"intelliman-sb-{stage.ToLowerInvariant()}", $"intellimanstd{stage.ToLowerInvariant()}" })
            {
                StringAssert.Contains(bicep, $"name: '{name}'");
            }

            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args));
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args[..^1]));
            File.Move(Path.Combine(folder.FullName, template), Path.Combine(folder.FullName, "intelliman-direct-access.json"));
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args[..^1]));
        }
        finally
        {
            folder.Delete(true);
        }
    }

    [TestMethod]
    public async Task CommonEdgeIssuerExportIsIsolatedAndIdenticalForBothOwningLabelsAsync()
    {
        DirectoryInfo folder = Directory.CreateTempSubdirectory("im185-edge-issuer-");
        try
        {
            const string template = "intelliman-edge-issuer.bicep";
            string[] Export(string stage) => ["--export-azure-model", Path.Combine(folder.FullName, stage),
                "--environment", stage, "--prefix", "fixture", "--location", "westus2", "--include-edge-issuer"];
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(["--include-edge-issuer"]));
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(Export("LOCAL")));
            foreach (string stage in new[] { "TEST", "PROD" })
            {
                string[] args = Export(stage);
                foreach (string extra in new[] { "--include-edge-issuer", "--include-test-issuer", "--include-edge-federation",
                    "--include-hosting-foundation", "--include-onboarding-catalog", "--include-direct-worker", "--include-preprocessor" })
                {
                    Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse([.. args, extra]));
                }

                Assert.AreEqual(0, await AppHostEntryPoint.RunAsync(args));
                string directory = args[1];
                CollectionAssert.AreEquivalent(new[] { template, "model.json" },
                    new DirectoryInfo(directory).GetFiles().Select(file => file.Name).ToArray());
                using var manifest = JsonDocument.Parse(await File.ReadAllTextAsync(Path.Combine(directory, "model.json")));
                Assert.AreEqual(stage, manifest.RootElement.GetProperty("environment").GetString());
                CollectionAssert.AreEqual(new[] { template }, manifest.RootElement.GetProperty("templates").Deserialize<string[]>()!);
                string contents = await File.ReadAllTextAsync(Path.Combine(directory, template));
                StringAssert.Contains(contents, "param provision bool = false");
                Assert.AreEqual(2, Regex.Matches(contents, @"= if \(enabled\)").Count);
                Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args));
                Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args[..^1]));
            }

            CollectionAssert.AreEqual(await File.ReadAllBytesAsync(Path.Combine(folder.FullName, "TEST", template)),
                await File.ReadAllBytesAsync(Path.Combine(folder.FullName, "PROD", template)));
            string compiled = Export("TEST")[1] + "-compiled";
            Directory.CreateDirectory(compiled);
            await File.WriteAllTextAsync(Path.Combine(compiled, "intelliman-edge-issuer.json"), "{}");
            string[] ordinary = Export("TEST")[..^1];
            ordinary[1] = compiled;
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(ordinary));
        }
        finally
        {
            folder.Delete(true);
        }
    }

    [TestMethod]
    public async Task TestIssuerExportIsDedicatedAndDoesNotEnableAnonymousListing()
    {
        DirectoryInfo folder = Directory.CreateTempSubdirectory("im111-issuer-");
        try
        {
            string[] baseline = ["--export-azure-model", folder.FullName, "--environment", "TEST", "--prefix", "intelliman", "--location", "westus2"];
            string[] args = [.. baseline, "--include-test-issuer"];
            foreach (string extra in new[] { "--include-test-issuer", "--include-prod-hosting", "--include-edge-federation", "--include-direct-worker", "--include-preprocessor" })
            {
                Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse([.. args, extra]));
            }

            foreach ((int index, string value) in new[] { (3, "LOCAL"), (3, "PROD"), (5, "other"), (7, "eastus") })
            {
                string[] changed = [.. args];
                changed[index] = value;
                Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(changed));
            }

            AppHostOptions options = AppHostOptions.Parse(args);
            IDistributedApplicationBuilder builder = CreateBuilder();
            AppHostComposition.Configure(builder, options);
            await AzureModelExporter.ExportAsync(builder, options);
            const string template = "intelliman-test-issuer.bicep";
            CollectionAssert.AreEquivalent(new[] { template, "model.json" }, folder.GetFiles().Select(f => f.Name).ToArray());
            using JsonDocument model = JsonDocument.Parse(await File.ReadAllTextAsync(Path.Combine(folder.FullName, "model.json")));
            Assert.AreEqual("TEST", model.RootElement.GetProperty("environment").GetString());
            CollectionAssert.AreEqual(new[] { template }, model.RootElement.GetProperty("templates").Deserialize<string[]>());
            string contents = await File.ReadAllTextAsync(Path.Combine(folder.FullName, template));
            foreach (string rule in new[] { "param provision bool = false", "rg-intelliman-test", "publicAccess: 'Blob'",
                         "allowSharedKeyAccess: false", "minimumTlsVersion: 'TLS1_2'", "intelliman-test-public-issuer-only" })
            {
                StringAssert.Contains(contents, rule);
            }

            Assert.IsFalse(Regex.IsMatch(contents, "roleAssignments|intellimanstdtest|intelliman-media|publicAccess: 'Container'"));
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args));
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(baseline));
        }
        finally
        {
            folder.Delete(true);
        }
    }

    [TestMethod]
    public async Task TestFederationTargetsOnlyTheTwoExistingEdgeIdentitiesAsync()
    {
        DirectoryInfo folder = Directory.CreateTempSubdirectory("im111-federation-");
        try
        {
            string[] args = ["--export-azure-model", folder.FullName, "--environment", "TEST", "--prefix",
                "intelliman", "--location", "westus2", "--include-edge-federation"];
            AppHostOptions options = AppHostOptions.Parse(args);
            IDistributedApplicationBuilder builder = CreateBuilder();
            AppHostComposition.Configure(builder, options);
            await AzureModelExporter.ExportAsync(builder, options);

            const string template = "intelliman-edge-federation.bicep";
            CollectionAssert.AreEquivalent(new[] { template, "model.json" }, folder.GetFiles().Select(f => f.Name).ToArray());
            using JsonDocument model = JsonDocument.Parse(await File.ReadAllTextAsync(Path.Combine(folder.FullName, "model.json")));
            Assert.AreEqual("TEST", model.RootElement.GetProperty("environment").GetString());
            CollectionAssert.AreEqual(new[] { template }, model.RootElement.GetProperty("templates").Deserialize<string[]>());
            string bicep = await File.ReadAllTextAsync(Path.Combine(folder.FullName, template));
            StringAssert.Contains(bicep, "param provision bool = false");
            StringAssert.Contains(bicep.ReplaceLineEndings("\n"), "@secure()\nparam bindings object = {}");
            Assert.AreEqual(2, Regex.Matches(bicep, @"federatedIdentityCredentials@2024-11-30' = if \(provision\)").Count);
            Assert.IsFalse(Regex.IsMatch(bicep, "(?m)^(output|module) |dispatcher|roleAssignments|https://"));
            foreach (string purpose in new[] { "storage", "publisher" })
            {
                StringAssert.Contains(bicep, $"name: 'intelliman-edge-{purpose}-test-identity'");
                StringAssert.Contains(bicep, $"subject: bindings.{purpose}.subject");
                StringAssert.Contains(bicep, $"issuer: bindings.{purpose}.issuer");
            }

            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args));
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args[..^1]));
            File.Move(Path.Combine(folder.FullName, template), Path.Combine(folder.FullName, "intelliman-edge-federation.json"));
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args[..^1]));
        }
        finally
        {
            folder.Delete(true);
        }
    }

    [TestMethod]
    public void FederationRequiresADedicatedTestExport()
    {
        const string flag = "--include-edge-federation";
        string[] args = ["--export-azure-model", Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N")),
            "--environment", "TEST", "--prefix", "intelliman", "--location", "westus2", flag];
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse([flag]));
        foreach (string other in new[] { "--include-prod-hosting", "--include-direct-state", "--include-direct-worker",
            "--include-preprocessor", "--include-test-files", "--include-test-hosting", "--include-test-sender",
            "--include-edge-identities", "--include-direct-access", flag })
        {
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse([.. args, other]));
        }

        foreach ((int index, string value) in new[] { (3, "LOCAL"), (3, "PROD"), (5, "other"), (7, "eastus") })
        {
            string[] changed = [.. args];
            changed[index] = value;
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(changed));
        }
    }

    [TestMethod]
    public async Task CommonHostingFoundationExportsSameUnboundTemplateForBothOwningLabelsAsync()
    {
        DirectoryInfo folder=Directory.CreateTempSubdirectory("im185-hosting-foundation-");
        try
        {
            string[] export(string stage)=>["--export-azure-model",Path.Combine(folder.FullName,stage),
                "--environment",stage,"--prefix","fixture","--location","westus2","--include-hosting-foundation"];
            var paths=new List<string>();
            foreach(var stage in new[]{"TEST","PROD"})
            {
                string[] args=export(stage);
                Assert.ThrowsExactly<ArgumentException>(()=>AppHostOptions.Parse([..args,"--include-prod-hosting"]));
                Assert.ThrowsExactly<ArgumentException>(()=>AppHostOptions.Parse([..args,"--include-direct-worker"]));
                Assert.ThrowsExactly<ArgumentException>(()=>AppHostOptions.Parse([..args,"--include-preprocessor"]));
                var options=AppHostOptions.Parse(args);
                Assert.IsTrue(options.IncludeHostingFoundation);Assert.IsFalse(options.IncludeProdHosting);
                var builder=CreateBuilder();AppHostComposition.Configure(builder,options);
                await AzureModelExporter.ExportAsync(builder,options);
                const string template="intelliman-hosting-foundation.bicep";
                CollectionAssert.AreEquivalent(new[]{template,"model.json"},new DirectoryInfo(options.ExportDirectory!).GetFiles().Select(file=>file.Name).ToArray());
                using var manifest=JsonDocument.Parse(await File.ReadAllTextAsync(Path.Combine(options.ExportDirectory!,"model.json")));
                Assert.AreEqual(stage,manifest.RootElement.GetProperty("environment").GetString());
                CollectionAssert.AreEquivalent(new[]{template},manifest.RootElement.GetProperty("templates").Deserialize<string[]>()!);
                var path=Path.Combine(options.ExportDirectory!,template);paths.Add(path);
                string content=await File.ReadAllTextAsync(path);
                StringAssert.Contains(content,"param provision bool = false");
                Assert.AreEqual(5,Regex.Matches(content,@"= if \(provision\)").Count);
                Assert.ThrowsExactly<ArgumentException>(()=>AppHostOptions.Parse(args));
            }
            CollectionAssert.AreEqual(await File.ReadAllBytesAsync(paths[0]),await File.ReadAllBytesAsync(paths[1]));
            Assert.ThrowsExactly<ArgumentException>(()=>AppHostOptions.Parse(["--include-hosting-foundation"]));
            var absent=export("LOCAL");
            Assert.ThrowsExactly<ArgumentException>(()=>AppHostOptions.Parse(absent));
        }
        finally{folder.Delete(true);}
    }

    [TestMethod]
    [DataRow("--include-notice-control-state", "intelliman-notice-control-state.bicep")]
    [DataRow("--include-recovery-state", "intelliman-recovery-state.bicep")]
    [DataRow("--include-preprocessor-host", "intelliman-preprocessor-host.bicep")]
    [DataRow("--include-edge-trust", "intelliman-edge-trust.bicep")]
    public async Task CommonExportIsIsolatedAndIdenticalForBothOwningLabelsAsync(string option, string template)
    {
        DirectoryInfo folder = Directory.CreateTempSubdirectory("im185-common-state-");
        try
        {
            string[] Export(string stage) => ["--export-azure-model", Path.Combine(folder.FullName, stage),
                "--environment", stage, "--prefix", "fixture", "--location", "westus2", option];
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse([option]));
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(Export("LOCAL")));
            foreach (string stage in new[] { "TEST", "PROD" })
            {
                string[] args = Export(stage);
                foreach (string extra in new[] { "--include-edge-trust", "--include-edge-federation", "--include-edge-issuer",
                    "--include-preprocessor-host", "--include-notice-control-state",
                    "--include-recovery-state", "--include-onboarding-catalog", "--include-direct-state", "--include-direct-access",
                    "--include-direct-worker", "--include-preprocessor" })
                {
                    Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse([.. args, extra]));
                }

                Assert.AreEqual(0, await AppHostEntryPoint.RunAsync(args));
                string directory = args[1];
                CollectionAssert.AreEquivalent(new[] { template, "model.json" },
                    new DirectoryInfo(directory).GetFiles().Select(file => file.Name).ToArray());
                using var manifest = JsonDocument.Parse(await File.ReadAllTextAsync(Path.Combine(directory, "model.json")));
                Assert.AreEqual(stage, manifest.RootElement.GetProperty("environment").GetString());
                CollectionAssert.AreEqual(new[] { template }, manifest.RootElement.GetProperty("templates").Deserialize<string[]>()!);
                Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args));
                Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args[..^1]));
            }

            CollectionAssert.AreEqual(await File.ReadAllBytesAsync(Path.Combine(folder.FullName, "TEST", template)),
                await File.ReadAllBytesAsync(Path.Combine(folder.FullName, "PROD", template)));
            string[] ordinary = Export("TEST")[..^1];
            ordinary[1] = folder.CreateSubdirectory("compiled").FullName;
            await File.WriteAllTextAsync(Path.Combine(ordinary[1], Path.ChangeExtension(template, ".json")), "{}");
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(ordinary));
        }
        finally
        {
            folder.Delete(true);
        }
    }

    [TestMethod]
    public async Task CommonOnboardingCatalogExportsSameUnboundTemplateForBothOwningLabelsAsync()
    {
        DirectoryInfo folder = Directory.CreateTempSubdirectory("im185-onboarding-catalog-");
        try
        {
            string[] Export(string stage) => ["--export-azure-model", Path.Combine(folder.FullName, stage),
                "--environment", stage, "--prefix", "fixture", "--location", "westus2", "--include-onboarding-catalog"];
            var paths = new List<string>();
            foreach (string stage in new[] { "TEST", "PROD" })
            {
                string[] args = Export(stage);
                foreach (string mixed in new[] { "--include-hosting-foundation", "--include-prod-hosting",
                    "--include-direct-worker", "--include-test-sender", "--include-preprocessor", "--include-onboarding-catalog" })
                    Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse([..args, mixed]));
                var options = AppHostOptions.Parse(args);
                Assert.IsTrue(options.IncludeOnboardingCatalog);
                Assert.IsFalse(options.IncludeHostingFoundation);
                var builder = CreateBuilder();
                AppHostComposition.Configure(builder, options);
                await AzureModelExporter.ExportAsync(builder, options);
                const string template = "intelliman-onboarding-catalog.bicep";
                CollectionAssert.AreEquivalent(new[] { template, "model.json" },
                    new DirectoryInfo(options.ExportDirectory!).GetFiles().Select(f => f.Name).ToArray());
                using var manifest = JsonDocument.Parse(await File.ReadAllTextAsync(Path.Combine(options.ExportDirectory!, "model.json")));
                Assert.AreEqual(stage, manifest.RootElement.GetProperty("environment").GetString());
                CollectionAssert.AreEquivalent(new[] { template }, manifest.RootElement.GetProperty("templates").Deserialize<string[]>()!);
                string path = Path.Combine(options.ExportDirectory!, template);
                paths.Add(path);
                string content = await File.ReadAllTextAsync(path);
                StringAssert.Contains(content, "param provision bool = false");
                Assert.AreEqual(2, Regex.Matches(content, @"= if \(enabled\)").Count);
                Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args));
                Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args[..^1]));
            }
            CollectionAssert.AreEqual(await File.ReadAllBytesAsync(paths[0]), await File.ReadAllBytesAsync(paths[1]));
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(["--include-onboarding-catalog"]));
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(Export("LOCAL")));
        }
        finally { folder.Delete(true); }
    }

    [TestMethod]
    public async Task ProdHostingExportIsSeparateFromWorkerAndApplicationStorageAsync()
    {
        DirectoryInfo folder = Directory.CreateTempSubdirectory("im111-prod-hosting-");
        try
        {
            string[] export = ["--export-azure-model", folder.FullName, "--environment", "PROD", "--prefix",
                "intelliman", "--location", "westus2"];
            string[] args = [.. export, "--include-prod-hosting"];
            AppHostOptions options = AppHostOptions.Parse(args);
            IDistributedApplicationBuilder builder = CreateBuilder();
            AppHostComposition.Configure(builder, options);
            await AzureModelExporter.ExportAsync(builder, options);

            const string template = "intelliman-prod-hosting.bicep";
            CollectionAssert.AreEquivalent(new[] { template, "model.json" }, folder.GetFiles().Select(f => f.Name).ToArray());
            using JsonDocument model = JsonDocument.Parse(await File.ReadAllTextAsync(Path.Combine(folder.FullName, "model.json")));
            Assert.AreEqual("PROD", model.RootElement.GetProperty("environment").GetString());
            CollectionAssert.AreEqual(new[] { template }, model.RootElement.GetProperty("templates").Deserialize<string[]>());
            string bicep = await File.ReadAllTextAsync(Path.Combine(folder.FullName, template));
            StringAssert.Contains(bicep, "param provision bool = false");
            Assert.AreEqual(5, Regex.Matches(bicep, @"= if \(provision\)").Count);
            foreach (string name in new[] { "intelliman-aca-prod", "intelliman-dispatcher-prod-identity",
                "intellimansendprod", "direct-sender-prod" })
            {
                StringAssert.Contains(bicep, $"name: '{name}'");
            }

            Assert.AreEqual(1, Regex.Matches(bicep, @"\.listKeys\(\)").Count);
            Assert.IsFalse(Regex.IsMatch(bicep, @"(?i)test|im102|intellimanstd|containerApps|roleAssignments|output |__"));
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(args));
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(export));
            File.Move(Path.Combine(folder.FullName, template), Path.Combine(folder.FullName, "intelliman-prod-hosting.json"));
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(export));
        }
        finally
        {
            folder.Delete(true);
        }
    }

    [TestMethod]
    public void ProdHostingRequiresTheDedicatedProductionScope()
    {
        const string flag = "--include-prod-hosting";
        string[] args = ["--export-azure-model", Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N")),
            "--environment", "PROD", "--prefix", "intelliman", "--location", "westus2", flag];
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse([flag]));
        foreach (string other in new[] { "--include-direct-state", "--include-direct-worker", "--include-preprocessor",
            "--include-test-files", "--include-test-hosting", "--include-test-sender", "--include-edge-identities",
            "--include-direct-access", flag })
        {
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse([.. args, other]));
        }

        foreach ((int index, string value) in new[] { (3, "LOCAL"), (3, "TEST"), (5, "other"), (7, "eastus") })
        {
            string[] changed = [.. args];
            changed[index] = value;
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(changed));
        }
    }

    [TestMethod]
    [DataRow("--include-edge-identities", "--include-direct-access")]
    [DataRow("--include-direct-access", "--include-edge-identities")]
    public void AccessAndIdentitiesRequireDedicatedExport(string option, string conflict)
    {
        string[] args = ["--export-azure-model", Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N")),
            "--environment", "TEST", "--prefix", "intelliman", "--location", "westus2", option];
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse([option]));
        foreach (string other in new[] { conflict, "--include-direct-state", "--include-direct-worker", "--include-preprocessor",
            "--include-test-files", "--include-test-hosting", "--include-test-sender" })
        {
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse([.. args, other]));
        }

        foreach ((int index, string value) in new[] { (3, "LOCAL"), (5, "other"), (7, "eastus") })
        {
            string[] changed = [.. args];
            changed[index] = value;
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(changed));
        }
    }

    [TestMethod]
    [DataRow("TEST", "intellimanstdtest")]
    [DataRow("PROD", "intellimanstdprod")]
    public async Task DirectStateTargetsOnlyApplicationTablesOnExistingStorageAsync(string environment, string account)
    {
        string directory = Directory.CreateTempSubdirectory("direct-state-").FullName;
        try
        {
            string[] arguments = ["--export-azure-model", directory, "--environment", environment, "--prefix",
                "intelliman", "--location", "westus2", "--include-direct-state"];
            AppHostOptions options = AppHostOptions.Parse(arguments);
            IDistributedApplicationBuilder builder = CreateBuilder();
            AppHostComposition.Configure(builder, options);
            await AzureModelExporter.ExportAsync(builder, options);

            string state = await File.ReadAllTextAsync(Path.Combine(directory, "intelliman-state.bicep"));
            StringAssert.Contains(state, $"name: '{account}'");
            Assert.AreEqual(2, Regex.Matches(state, " existing = ").Count);
            Assert.AreEqual(2, Regex.Matches(state, "tableServices/tables@").Count);
            Assert.AreEqual(4, Regex.Matches(state, "(?m)^resource ").Count);
            Assert.IsFalse(Regex.IsMatch(state, "(?m)^(param|output|module) |__[A-Z]+__|listKeys|roleAssignments"));
            using JsonDocument model = JsonDocument.Parse(await File.ReadAllTextAsync(Path.Combine(directory, "model.json")));
            string[] tables = [SourceObservation.Table, FacebookPollProgress.Table];
            CollectionAssert.AreEqual(tables, model.RootElement.GetProperty("applicationTableNames").Deserialize<string[]>());
            foreach (string table in tables)
            {
                StringAssert.Contains(state, $"name: '{table}'");
            }

            StringAssert.Contains(model.RootElement.GetProperty("tableCreation").GetString(), "intelliman-state");
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(arguments));
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(arguments[..^1]));
        }
        finally
        {
            Directory.Delete(directory, true);
        }
    }

    [TestMethod]
    public void DirectStateRejectsMixedOrUnapprovedTargets()
    {
        string[] arguments = ["--export-azure-model", Path.Combine(Path.GetTempPath(), Guid.NewGuid().ToString("N")),
            "--environment", "TEST", "--prefix", "intelliman", "--location", "westus2", "--include-direct-state"];
        Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(["--include-direct-state"]));
        foreach (string option in new[] { "--include-test-sender", "--include-test-files", "--include-preprocessor" })
        {
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse([.. arguments, option]));
        }

        foreach ((int index, string value) in new[] { (3, "LOCAL"), (5, "other"), (7, "eastus") })
        {
            string[] changed = [.. arguments];
            changed[index] = value;
            Assert.ThrowsExactly<ArgumentException>(() => AppHostOptions.Parse(changed));
        }
    }

    [TestMethod]
    public async Task ExportRejectsLocalStartupOptionsAsync()
    {
        await Assert.ThrowsExactlyAsync<ArgumentException>(() => AzureModelExporter.ExportAsync(CreateBuilder(), new()));
    }

    private static IDistributedApplicationBuilder CreateBuilder()
        => DistributedApplication.CreateBuilder(new DistributedApplicationOptions
        {
            Args = [],
            AssemblyName = typeof(AppHostComposition).Assembly.GetName().Name,
            DisableDashboard = true
        });

    private static AppHostOptions ExportOptions(string environment)
        => AppHostOptions.Parse(
            ["--export-azure-model", "model-output", "--environment", environment, "--prefix", "intelliman", "--location", "westus2"]);
}