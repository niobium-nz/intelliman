using Aspire.Hosting;
using Aspire.Hosting.ApplicationModel;
using Aspire.Hosting.Azure;
using Azure.Provisioning;
using Azure.Provisioning.ServiceBus;
using Azure.Provisioning.Storage;

namespace Intelliman.AppHost;

internal static class AppHostComposition
{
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

    private static void AddAzureModel(IDistributedApplicationBuilder builder, AppHostOptions options)
    {
        string environmentSuffix = options.Environment.ToLowerInvariant();

        IResourceBuilder<AzureServiceBusResource> serviceBus = builder.AddAzureServiceBus("intelliman-servicebus");
        serviceBus.ConfigureInfrastructure(infrastructure =>
        {
            ServiceBusNamespace serviceBusNamespace = infrastructure.GetProvisionableResources()
                .OfType<ServiceBusNamespace>()
                .Single();

            serviceBusNamespace.Name = $"{options.Prefix}-sb-{environmentSuffix}";
            serviceBusNamespace.Sku = new ServiceBusSku { Name = ServiceBusSkuName.Basic };

            // The hosting integration adds an unused Standard SKU parameter.
            // Remove it so the exported model has no misleading tier input.
            ProvisioningParameter defaultSku = infrastructure.GetProvisionableResources()
                .OfType<ProvisioningParameter>()
                .Single(parameter => parameter.BicepIdentifier == "sku");
            infrastructure.Remove(defaultSku);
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
            account.Sku = new StorageSku { Name = StorageSkuName.StandardLrs };
            account.AllowBlobPublicAccess = false;
        });

        storage.AddBlobs("intelliman-blobs");
        storage.AddTables("intelliman-tables");
        storage.AddBlobContainer(MediaContainer, blobContainerName: MediaContainer);
    }
}