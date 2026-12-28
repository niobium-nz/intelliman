using Aspire.Hosting;

namespace Intelliman.AppHost;

internal static class AppHostEntryPoint
{
    internal const string Usage = """
        intelliman AppHost — IM-101 scaffold

        Local process-only roles, with providers disabled:
          dotnet run --project src/Intelliman.AppHost
          dotnet run --project src/Intelliman.AppHost -- --include-preprocessor

        Export Azure resource definitions without deploying or starting resources:
          dotnet src/Intelliman.AppHost/bin/Debug/net10.0/Intelliman.AppHost.dll --export-azure-model <directory> --environment TEST|PROD --prefix intelliman --location westus2

        For IM-111, add --include-direct-state alone in an empty export directory to define
        the two Direct tables under the existing intelliman TEST or PROD account in westus2.
        Add --include-preprocessor to model the separate future role and its queue.
        The prefix must contain 3–15 lowercase letters or digits, starting with a letter.
        Prefix, location and TEST/PROD are explicit inputs; there are no Azure export defaults.
        Owner-confirmed prefix/region: intelliman / westus2. No subscription or account is selected.
        For IM-103 synthetic queue verification, add --include-test-hosting to the intelliman / westus2
        TEST export with --include-preprocessor. It models Container Apps, Dapr and queue scaling.
        For IM-102 synthetic NOWEB storage checks, add --include-test-files to a separate
        intelliman TEST export in westus2. The guard jobs run WAHA with an unpaired, stopped session.
        For IM-102 operator access, add --include-test-sender alone to a separate intelliman TEST
        export in westus2. It adds a sender with no queue subscription and no send operation.
        Add --include-hosting-foundation alone in an empty TEST or PROD export directory
        for one common unbound model of the environment, Dispatcher identity and dedicated sender storage.
        The owning protected deployment supplies explicit resource names and location; export does not deploy.
        Add --include-preprocessor-host alone in an empty TEST or PROD export directory
        for the unbound Preprocessor app and its scoped dependencies. Provisioning and activation default to disabled.
        Add --include-recovery-state alone in an empty TEST or PROD export directory
        for unbound publication, replay, history and dashboard state. All four default to disabled.
        Add --include-notice-control-state alone in an empty TEST or PROD export directory
        for unbound notice and recovery control tables with scoped grants. Both default to disabled.
        Add --include-onboarding-catalog alone for the common unbound role-specific catalog.
        Its one table and one existing-identity scoped assignment default to disabled; no deployment.
        The historical --include-prod-hosting export remains pinned for existing release evidence.
        Add --include-direct-access alone in an empty intelliman TEST or PROD export directory
        to plan the six scoped Direct assignments. Every assignment defaults to disabled.
        Add --include-edge-issuer alone in an empty TEST or PROD export directory for the
        common unbound public issuer metadata account and container. Both default to disabled.
        Add --include-edge-trust alone in an empty TEST or PROD export directory
        for unbound trust bindings on the existing Edge storage and publisher identities. Both default to disabled.
        Add --include-test-issuer alone to export only dedicated TEST public metadata storage.
        Add --include-edge-federation alone in an empty intelliman TEST export directory
        for two opt-in Edge trust bindings in westus2. Both are disabled by default.
        Add --include-edge-identities alone in an empty intelliman TEST or PROD export directory
        for separate storage and publishing identities in westus2. No role or trust is included.
        Add --include-prod-standby alone in an empty intelliman PROD export directory
        for a standby candidate restricted to the reviewed Direct release in westus2.
        Use --include-prod-pairing instead for the separate first-link definition.
        It defaults to standby and cannot enable the queue worker.
        Add --include-direct-worker alone to an empty TEST or PROD export directory for the
        private Direct Dispatcher model. Activation and permissions are separate operations.
        Export alone never deploys hosting or grants access.
        """;

    public static async Task<int> RunAsync(string[] arguments)
    {
        AppHostOptions options;
        try
        {
            options = AppHostOptions.Parse(arguments);
        }
        catch (ArgumentException exception)
        {
            await Console.Error.WriteLineAsync(exception.Message);
            return 2;
        }

        if (options.ShowHelp)
        {
            await Console.Out.WriteLineAsync(Usage);
            return 0;
        }

        IDistributedApplicationBuilder builder = DistributedApplication.CreateBuilder(new DistributedApplicationOptions
        {
            Args = [],
            AssemblyName = typeof(AppHostEntryPoint).Assembly.GetName().Name,
            DisableDashboard = true
        });

        AppHostComposition.Configure(builder, options);

        if (options.IsExport)
        {
            await AzureModelExporter.ExportAsync(builder, options);
            await Console.Out.WriteLineAsync($"Exported resource definitions to {options.ExportDirectory}. No resources were deployed or started.");
            return 0;
        }

        await using DistributedApplication application = builder.Build();
        await application.RunAsync();
        return 0;
    }
}