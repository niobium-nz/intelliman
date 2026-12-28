using System.Text.Json;
using Aspire.Hosting;
using Aspire.Hosting.Azure;
using Intelliman.Contracts.Direct;

namespace Intelliman.AppHost;

internal static class AzureModelExporter
{
    private static readonly JsonSerializerOptions SerializerOptions = new(JsonSerializerDefaults.Web)
    {
        WriteIndented = true
    };

    public static async Task ExportAsync(IDistributedApplicationBuilder builder, AppHostOptions options)
    {
        if (!options.IsExport)
        {
            throw new ArgumentException("An Azure model export directory is required.", nameof(options));
        }

        // Template generation is local. Do not Build/Run/Start this model: Azure
        // provisioning and the eventual deployment pipeline belong to IM-111.
        var templates = builder.Resources.OfType<AzureBicepResource>()
            .Select(resource => new
            {
                FileName = $"{resource.Name}.bicep",
                Content = resource.GetBicepTemplateString()
            })
            .ToArray();

        Directory.CreateDirectory(options.ExportDirectory!);
        foreach (var template in templates)
        {
            await File.WriteAllTextAsync(
                Path.Combine(options.ExportDirectory!, template.FileName),
                template.Content);
        }

        if (options.IncludeEdgeIdentities || options.IncludeDirectAccess || options.IncludeEdgeFederation || options.IncludeProdHosting || options.IncludeTestIssuer
            || options.IncludeHostingFoundation || options.IncludeOnboardingCatalog || options.IncludeEdgeIssuer || options.IncludeEdgeTrust
            || options.IncludeNoticeControlState || options.IncludeRecoveryState || options.IncludePreprocessorHost)
        {
            var modelInfo = new
            {
                Scope = options switch
                {
                    { IncludeEdgeIssuer: true } => "Common unbound Edge issuer metadata account and public document container. Disabled by default. No keys, trust or roles.",
                    { IncludeEdgeTrust: true } => "Common unbound Edge trust for two existing identities. Disabled by default. No grants or workloads.",
                    { IncludeTestIssuer: true } => "Separate TEST public identity metadata account and one container only. Disabled by default. No keys, trust or roles.",
                    { IncludePreprocessorHost: true } => "Common unbound Preprocessor app, Dapr component, two tables and ten scoped assignments. Provisioning and activation default to disabled.",
                    { IncludeRecoveryState: true } => "Common unbound publication, replay, history and dashboard state with nine scoped assignments. All four capabilities default to disabled.",
                    { IncludeNoticeControlState: true } => "Common unbound notice and recovery control tables with three table-scoped assignments. Both tables default to disabled.",
                    { IncludeOnboardingCatalog: true } => "Common unbound onboarding catalog: one role-specific table and its exact table-scoped grant. Disabled by default. No workload activation or account selection.",
                    { IncludeHostingFoundation: true } => "Common unbound hosting foundation: environment, Dispatcher identity and dedicated sender storage. Disabled by default. No apps or grants.",
                    { IncludeProdHosting: true } => "PROD environment, Dispatcher identity and dedicated sender storage. Disabled by default. No apps or grants.",
                    { IncludeEdgeFederation: true } => "Two TEST Edge trust bindings on existing identities. Disabled by default. No role or workload changes.",
                    { IncludeDirectAccess: true } => "Opt-in data assignments only. All disabled by default. No issuer trust or workload changes.",
                    _ => "Edge storage and publisher identities only. No issuer trust or data permissions."
                },
                options.Environment,
                options.Prefix,
                AzureLocation = options.Location,
                Templates = templates.Select(template => template.FileName).ToArray()
            };
            await File.WriteAllTextAsync(Path.Combine(options.ExportDirectory!, "model.json"),
                JsonSerializer.Serialize(modelInfo, SerializerOptions));
            return;
        }

        if (options.IncludeDirectWorker)
        {
            // The pinned sidecar accepts one Node command. Bind the reviewed version selector
            // and the guard as CommonJS modules without needing a writable code mount.
            using StreamReader selector = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("sender-version.cjs")!);
            using StreamReader guard = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("direct-guard.cjs")!);
            string script = $$$"""
                'use strict';
                const selection = {exports: {}};
                ((module) => {
                {{{await selector.ReadToEndAsync()}}}
                })(selection);
                const entry = {exports: {}};
                const resolve = name => name === '../poc/sender-version.cjs' ? selection.exports : require(name);
                resolve.main = entry;
                ((module, require) => {
                {{{await guard.ReadToEndAsync()}}}
                })(entry, resolve);
                """;
            await File.WriteAllTextAsync(Path.Combine(options.ExportDirectory!, "direct-guard.cjs"), script);
        }

        if (options.IncludeTestSender)
        {
            // The pinned WAHA container runs a single Node command with no mounted application code.
            using StreamReader inventory = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("sender-destinations.cjs")!);
            using StreamReader version = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("sender-version.cjs")!);
            using StreamReader script = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("sender.cjs")!);
            using StreamReader trial = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("sender-trial.cjs")!);
            string common = await inventory.ReadToEndAsync() + await version.ReadToEndAsync();
            string supervisor = await script.ReadToEndAsync();
            await File.WriteAllTextAsync(Path.Combine(options.ExportDirectory!, "sender.cjs"), common + supervisor);
            await File.WriteAllTextAsync(Path.Combine(options.ExportDirectory!, "sender-trial.cjs"),
                common + await trial.ReadToEndAsync() + supervisor);
            // The existing restricted supervisor accepts one access module at a time.
            // This export has no queue commands or deployment binding.
            using StreamReader adapter = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("sender-adapter.cjs")!);
            await File.WriteAllTextAsync(Path.Combine(options.ExportDirectory!, "sender-adapter.cjs"),
                common + await adapter.ReadToEndAsync() + "\nconst queueAccess = adapterTrial;\n" + supervisor);
            await SenderQueueExport.WriteAsync(options.ExportDirectory!, common, supervisor);
            using StreamReader selection = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("direct-selection.cjs")!);
            using StreamReader transfer = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream("sender-selection-transfer.cjs")!);
            string selectionHost = $$$"""
                const selectionModule = {exports:{}};
                (module => {
                {{{await selection.ReadToEndAsync()}}}
                })(selectionModule);
                const transferModule = {exports:{}};
                ((module, require) => {
                {{{await transfer.ReadToEndAsync()}}}
                })(transferModule, id => id === '../direct/selection.cjs' ? selectionModule.exports : require(id));
                const queueAccess = transferModule.exports;
                """;
            await File.WriteAllTextAsync(Path.Combine(options.ExportDirectory!, "sender-selection-transfer.cjs"),
                common + selectionHost + "\n" + supervisor);
        }

        if (options.IncludeTestFiles)
        {
            foreach (string name in new[] { "waha-auth.cjs", "waha-runtime.cjs", "waha-session.mjs", "dispatcher-crash.sh" })
            {
                using StreamReader script = new(typeof(AppHostComposition).Assembly.GetManifestResourceStream(name)!);
                await File.WriteAllTextAsync(Path.Combine(options.ExportDirectory!, name), await script.ReadToEndAsync());
            }
        }

        var description = new
        {
            Scope = options.IncludeProdStandby
                ? "PROD standby only with the reviewed image. No deployment or activation."
                : options.IncludeProdPairing
                ? "PROD first pairing only with the reviewed image. Defaults to standby. No delivery."
                : options.IncludeDirectWorker
                ? "Direct worker resource definitions only. No deployment or activation."
                : "Resource definitions only; no deployment or runtime providers are implemented by this scaffold.",
            options.Environment,
            options.Prefix,
            AzureLocation = options.Location,
            ServiceBusNamespace = $"{options.Prefix}-sb-{options.Environment.ToLowerInvariant()}",
            ServiceBusTier = "Basic",
            Queues = options.IncludePreprocessor
                ? new[] { AppHostComposition.DispatchQueue, AppHostComposition.PreprocessQueue }
                : [AppHostComposition.DispatchQueue],
            StorageAccount = $"{options.Prefix}std{options.Environment.ToLowerInvariant()}",
            MediaContainer = AppHostComposition.MediaContainer,
            ApplicationTableNames = new[] { SourceObservation.Table, FacebookPollProgress.Table },
            TableCreation = options.IncludeDirectState
                ? "The separate intelliman-state template defines the two tables under the existing storage account."
                : options.IncludeDirectWorker
                ? "Prepare and verify the two application tables separately before activating the Direct worker."
                : "Table service is modeled. Individual application tables are reserved names, not created by this scaffold.",
            IndependentRoles = options.IncludePreprocessor
                ? new[] { "Edge", "Dispatcher", "Preprocessor" }
                : ["Edge", "Dispatcher"],
            SyntheticFilesProbe = options.IncludeTestFiles,
            SenderObservation = options.IncludeTestSender,
            SenderTrialAvailable = options.IncludeTestSender,
            SenderQueueTemplates = options.IncludeTestSender,
            Deferred = options.IncludeDirectWorker
                ? new[] { "Existing environment, identity and auth share", "Role assignments", "Worker activation", "Live verification" }
                : options.IncludeTestSender
                ? new[] { "Trial activation", "Operator confirmation", "Dapr", "Queue scaling" }
                : options.IncludeTestHosting
                ? new[] { "Queue grants", "Initial publisher", "WAHA", "Live queue verification" }
                : ["Container Apps", "Dapr", "WAHA", "Identity and role assignments", "KEDA", "Deployment workflows"],
            Templates = templates.Select(template => template.FileName).ToArray()
        };

        await File.WriteAllTextAsync(
            Path.Combine(options.ExportDirectory!, "model.json"),
            JsonSerializer.Serialize(description, SerializerOptions));
    }
}