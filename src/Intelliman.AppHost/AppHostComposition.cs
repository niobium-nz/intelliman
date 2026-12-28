using System.Text.Json;
using Aspire.Hosting;
using Aspire.Hosting.ApplicationModel;
using Aspire.Hosting.Azure;
using Azure.Core;
using Azure.Provisioning;
using Azure.Provisioning.ServiceBus;
using Azure.Provisioning.Storage;
using Intelliman.Contracts.Direct;

namespace Intelliman.AppHost;

internal static class AppHostComposition
{
    private const string ProductionSenderMount = "direct-sender-prod";
    internal const string DispatchQueue = "dispatchpostcommand";
    internal const string PreprocessQueue = "preprocesspostcommand";
    internal const string MediaContainer = "intelliman-media";
    internal const string ServerProject = "../Intelliman.Server/Intelliman.Server.csproj";

    public static void Configure(IDistributedApplicationBuilder builder, AppHostOptions options)
    {
        if (options.IsExport)
        {
            AddAzureModel(builder, options);
            return;
        }

        AddLocalRole(builder, "Edge");
        AddLocalRole(builder, "Dispatcher");
        if (options.IncludePreprocessor)
        {
            AddLocalRole(builder, "Preprocessor");
        }
    }

    private static void AddLocalRole(IDistributedApplicationBuilder builder, string role)
    {
        builder.AddDotnetProject(
                $"intelliman-{role.ToLowerInvariant()}",
                ServerProject,
                project => project.ExcludeLaunchProfile = true)
            .WithEnvironment("ASPNETCORE_ENVIRONMENT", "Development")
            .WithEnvironment("Intelliman__Role", role)
            .WithEnvironment("Intelliman__Environment", "LOCAL")
            .WithEnvironment("Intelliman__PipelineMode", "Direct")
            .WithEnvironment("Intelliman__Watchers__WhatsApp__Enabled", "false")
            .WithEnvironment("Intelliman__Watchers__FacebookPage__Enabled", "false")
            .WithHttpEndpoint(name: "http", env: "ASPNETCORE_HTTP_PORTS");
    }

    internal static string ReleaseDigest(Stream record)
    {
        const string prefix = "docker.io/niobiumnz/intelliman@sha256:";
        using JsonDocument release = JsonDocument.Parse(record, new JsonDocumentOptions { AllowDuplicateProperties = false });
        string? image = release.RootElement.GetProperty("image").GetString();
        if (image is null || !image.StartsWith(prefix, StringComparison.Ordinal) || image.Length != prefix.Length + 64
            || !image[prefix.Length..].All(char.IsAsciiHexDigitLower))
        {
            throw new InvalidDataException("Invalid Direct release image.");
        }

        return image[prefix.Length..];
    }

    private static void AddAzureModel(IDistributedApplicationBuilder builder, AppHostOptions options)
    {
        string environmentSuffix = options.Environment.ToLowerInvariant();

        if (options.IncludeEdgeIssuer)
        {
            using StreamReader template = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("EdgeIssuer.bicep")!);
            builder.AddBicepTemplateString("intelliman-edge-issuer", template.ReadToEnd());
            return;
        }

        if (options.IncludeEdgeTrust)
        {
            using StreamReader template = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("EdgeTrust.bicep")!);
            builder.AddBicepTemplateString("intelliman-edge-trust", template.ReadToEnd());
            return;
        }

        if (options.IncludeTestIssuer)
        {
            using StreamReader template = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("TestIssuer.bicep")!);
            builder.AddBicepTemplateString("intelliman-test-issuer", template.ReadToEnd());
            return;
        }

        if (options.IncludePreprocessorHost)
        {
            using StreamReader template = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("PreprocessorHost.bicep")!);
            builder.AddBicepTemplateString("intelliman-preprocessor-host", template.ReadToEnd());
            return;
        }

        if (options.IncludeRecoveryState)
        {
            using StreamReader template = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("RecoveryState.bicep")!);
            builder.AddBicepTemplateString("intelliman-recovery-state", template.ReadToEnd());
            return;
        }

        if (options.IncludeNoticeControlState)
        {
            using StreamReader template = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("NoticeControlState.bicep")!);
            builder.AddBicepTemplateString("intelliman-notice-control-state", template.ReadToEnd());
            return;
        }

        if (options.IncludeOnboardingCatalog)
        {
            using StreamReader template = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("OnboardingCatalog.bicep")!);
            builder.AddBicepTemplateString("intelliman-onboarding-catalog", template.ReadToEnd());
            return;
        }

        if (options.IncludeHostingFoundation)
        {
            using StreamReader template = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("HostingFoundation.bicep")!);
            builder.AddBicepTemplateString("intelliman-hosting-foundation", template.ReadToEnd());
            return;
        }

        if (options.IncludeProdHosting)
        {
            using StreamReader template = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("ProdHosting.bicep")!);
            builder.AddBicepTemplateString("intelliman-prod-hosting", template.ReadToEnd()
                .Replace("__SENDER_MOUNT__", ProductionSenderMount, StringComparison.Ordinal));
            return;
        }

        if (options.IncludeDirectAccess)
        {
            using StreamReader template = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("DirectAccess.bicep")!);
            builder.AddBicepTemplateString("intelliman-direct-access", template.ReadToEnd()
                .Replace("__STAGE__", environmentSuffix, StringComparison.Ordinal)
                .Replace("__QUEUE__", DispatchQueue, StringComparison.Ordinal)
                .Replace("__MEDIA__", MediaContainer, StringComparison.Ordinal)
                .Replace("__OBSERVATIONS__", SourceObservation.Table, StringComparison.Ordinal)
                .Replace("__PROGRESS__", FacebookPollProgress.Table, StringComparison.Ordinal));
            return;
        }

        if (options.IncludeEdgeFederation)
        {
            using StreamReader template = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("EdgeFederation.bicep")!);
            builder.AddBicepTemplateString("intelliman-edge-federation", template.ReadToEnd());
            return;
        }

        if (options.IncludeEdgeIdentities)
        {
            using StreamReader template = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("EdgeIdentities.bicep")!);
            builder.AddBicepTemplateString("intelliman-edge-identities", template.ReadToEnd()
                .Replace("__STAGE__", environmentSuffix, StringComparison.Ordinal));
            return;
        }

        IResourceBuilder<AzureServiceBusResource> serviceBus = builder.AddAzureServiceBus("intelliman-servicebus");
        serviceBus.ConfigureInfrastructure(infrastructure =>
        {
            ServiceBusNamespace serviceBusNamespace = infrastructure.GetProvisionableResources()
                .OfType<ServiceBusNamespace>()
                .Single();

            serviceBusNamespace.Name = $"{options.Prefix}-sb-{environmentSuffix}";
            serviceBusNamespace.Location = new AzureLocation(options.Location!);
            serviceBusNamespace.Sku = new ServiceBusSku { Name = ServiceBusSkuName.Basic };

            // The hosting integration adds an unused Standard SKU parameter.
            // Remove it so the exported model has no misleading tier input.
            ProvisioningParameter defaultSku = infrastructure.GetProvisionableResources()
                .OfType<ProvisioningParameter>()
                .Single(parameter => parameter.BicepIdentifier == "sku");
            infrastructure.Remove(defaultSku);
            ProvisioningParameter defaultLocation = infrastructure.GetProvisionableResources()
                .OfType<ProvisioningParameter>()
                .Single(parameter => parameter.BicepIdentifier == "location");
            infrastructure.Remove(defaultLocation);
        });

        serviceBus.AddServiceBusQueue(DispatchQueue);
        if (options.IncludePreprocessor)
        {
            serviceBus.AddServiceBusQueue(PreprocessQueue);
        }

        IResourceBuilder<AzureStorageResource> storage = builder.AddAzureStorage("intelliman-storage");
        storage.ConfigureInfrastructure(infrastructure =>
        {
            StorageAccount account = infrastructure.GetProvisionableResources()
                .OfType<StorageAccount>()
                .Single();

            account.Name = $"{options.Prefix}std{environmentSuffix}";
            account.Location = new AzureLocation(options.Location!);
            account.Sku = new StorageSku { Name = StorageSkuName.StandardLrs };
            account.AllowBlobPublicAccess = false;
            ProvisioningParameter defaultLocation = infrastructure.GetProvisionableResources()
                .OfType<ProvisioningParameter>()
                .Single(parameter => parameter.BicepIdentifier == "location");
            infrastructure.Remove(defaultLocation);
        });

        storage.AddBlobs("intelliman-blobs");
        storage.AddTables("intelliman-tables");
        storage.AddBlobContainer(MediaContainer, blobContainerName: MediaContainer);

        if (options.IncludeDirectState)
        {
            using StreamReader template = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("DirectState.bicep")!);
            builder.AddBicepTemplateString("intelliman-state", template.ReadToEnd()
                .Replace("__ACCOUNT__", $"{options.Prefix}std{environmentSuffix}", StringComparison.Ordinal)
                .Replace("__OBSERVATIONS__", SourceObservation.Table, StringComparison.Ordinal)
                .Replace("__PROGRESS__", FacebookPollProgress.Table, StringComparison.Ordinal));
        }

        if (options.IncludeDirectWorker)
        {
            using StreamReader worker = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("DirectWorker.bicep")!);
            string mount = options.Environment == "TEST" ? "im102-sender" : ProductionSenderMount;
            string digestParameter = "param serverDigest string";
            bool pairing = options.IncludeProdPairing;
            if (options.IncludeProdStandby || pairing)
            {
                using Stream record = typeof(AppHostComposition).Assembly.GetManifestResourceStream("direct-release.json")!;
                string digest = ReleaseDigest(record);
                digestParameter = $"@allowed(['{digest}'])\nparam serverDigest string = '{digest}'";
            }

            string modes = options.IncludeProdStandby ? "['standby']"
                : pairing ? "['standby', 'bootstrap']" : "['standby', 'operator', 'worker']";
            string template = worker.ReadToEnd()
                .Replace("__SERVER_DIGEST_PARAMETER__", digestParameter, StringComparison.Ordinal)
                .Replace("__MODES__", modes, StringComparison.Ordinal)
                .Replace("__DESTINATION_ALIASES_CONSTRAINT__", options.IncludeProdStandby || pairing ? "@allowed([[]])" : "@minLength(1)", StringComparison.Ordinal)
                .Replace("__DIRECT_ENABLED__", options.IncludeProdStandby ? "false" : "true", StringComparison.Ordinal)
                .Replace("__CONSUMING__", pairing ? "false" : "mode == 'worker'", StringComparison.Ordinal)
                .Replace("__INTERACTIVE_MODE__", pairing ? "bootstrap" : "operator", StringComparison.Ordinal)
                .Replace("__SUPERVISOR_MODE__", pairing ? "mode == 'bootstrap' ? 'bootstrap' : 'operator'"
                    : "consuming ? 'worker' : 'operator'", StringComparison.Ordinal)
                .Replace("__STAGE__", options.Environment, StringComparison.Ordinal)
                .Replace("__SENDER_MOUNT__", mount, StringComparison.Ordinal);
            builder.AddBicepTemplateString("intelliman-direct", template);
        }

        if (options.IncludeTestHosting)
        {
            using StreamReader template = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("TestHosting.bicep")!);
            builder.AddBicepTemplateString("intelliman-hosting", template.ReadToEnd());
        }

        if (options.IncludeTestSender)
        {
            using StreamReader template = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("TestSender.bicep")!);
            builder.AddBicepTemplateString("intelliman-sender", template.ReadToEnd());
            using StreamReader bus = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("TestSenderBus.bicep")!);
            builder.AddBicepTemplateString("intelliman-senderbus", bus.ReadToEnd());
        }

        if (options.IncludeTestFiles)
        {
            using StreamReader template = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("TestFiles.bicep")!);
            builder.AddBicepTemplateString("intelliman-files", template.ReadToEnd());
            using StreamReader guard = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("TestGuard.bicep")!);
            builder.AddBicepTemplateString("intelliman-guard", guard.ReadToEnd());
        }
    }
}