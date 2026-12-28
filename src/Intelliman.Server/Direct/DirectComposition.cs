using System.Text.RegularExpressions;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Core.Preprocessing;
using Intelliman.Server.Preprocessing;
using Intelliman.Server.Onboarding;
using Intelliman.Server.Recovery;
using Intelliman.Core.Hosting;
using Niobium;
using Niobium.Database.StorageTable;
using Niobium.File.Blob;
using Niobium.Messaging;
using Niobium.Messaging.Dapr;
using Niobium.Platform;

namespace Intelliman.Server.Direct;

internal static class DirectComposition
{
    // Niobium 5.0.0 registers each storage module once per process. Reuse only its
    // unconfigured descriptors. Each host owns its options, scopes and credentials.
    private static readonly Lazy<IServiceCollection> Blob = new(() => new ServiceCollection().AddFile());
    private static readonly Lazy<IServiceCollection> Table = new(() => new ServiceCollection().AddDatabase());

    public static bool AddDirect(this WebApplicationBuilder builder, HostProfile profile, Func<string?>? nativeAppName = null)
    {
        IConfigurationSection root = builder.Configuration.GetSection(IntellimanOptions.SectionName);
        bool independentQueue = IndependentQueueSettings.Enabled(root);
        if (independentQueue && (DurableDispatchRegistration.Enabled(root)
                || new[] { "Relay:PublicationOutbox:Enabled", "Relay:PublicationRecovery:Enabled",
                    "Relay:PreprocessSource:Enabled", "Relay:PreprocessorDispatch:Enabled",
                    "Relay:HistoryRecovery:Enabled", "Relay:HistoryRecovery:WhatsAppEnabled",
                    "Relay:HistoryRecovery:TargetEnabled", "Relay:RecoveryControl:Enabled",
                    "Relay:DurableDispatch:RepairExecution:Enabled" }.Any(key => root.GetValue<bool>(key))))
            throw new InvalidOperationException("Independent queue MVP does not silently enable legacy durable or preprocessing capabilities.");
        if (root.GetValue<bool>("WhatsApp:LegacyCatalog:Enabled"))
            LegacySenderCatalogScope.RequireCompatibleRole(root, profile, root.GetValue<bool>("Dispatch:Enabled"));
        ConfiguredDeadLetterCustody? repairCustody = root.GetValue<bool>("Relay:DurableDispatch:RepairExecution:Enabled")
            ? ConfiguredDeadLetterCustody.ReadExecution(root, profile) : null;
        bool recovery = root.GetValue<bool>("Relay:PublicationRecovery:Enabled");
        bool preprocessSource=root.GetValue<bool>("Relay:PreprocessSource:Enabled");
        bool preprocessDispatch=root.GetValue<bool>("Relay:PreprocessorDispatch:Enabled");
        bool whatsAppHistory = root.GetValue<bool>("Relay:HistoryRecovery:WhatsAppEnabled");
        bool targetHistory = root.GetValue<bool>("Relay:HistoryRecovery:TargetEnabled");
        if (whatsAppHistory && (profile.Environment == DeploymentEnvironment.Local || profile.Role != HostRole.Edge
            || !profile.WhatsAppWatcherConfigured || !RelaySettings.Enabled(root)
            || !root.GetValue<bool>("Watchers:WhatsApp:Capture:Enabled")
            || !root.GetValue<bool>("Relay:PublicationOutbox:Enabled")))
            throw new InvalidOperationException("WhatsApp history recovery requires the independently configured durable hosted reader.");
        if (targetHistory && (profile.Environment == DeploymentEnvironment.Local || profile.Role != HostRole.Dispatcher
            || !RelaySettings.Enabled(root) || !DurableDispatchRegistration.Enabled(root) || !recovery
            || !root.GetValue<bool>("Dispatch:Enabled") || !root.GetValue<bool>("WhatsApp:Runtime:Enabled")))
            throw new InvalidOperationException("Target history requires the independently configured durable hosted sender.");
#if !INTELLIMAN_WAHA_HISTORY
        if (whatsAppHistory || targetHistory)
            throw new InvalidOperationException("Retained history requires the reviewed optional build.");
#endif
        if (preprocessSource && (profile.Role!=HostRole.Edge || preprocessDispatch || profile.Environment==DeploymentEnvironment.Local)
            || preprocessDispatch && (profile.Role!=HostRole.Dispatcher || !DurableDispatchRegistration.Enabled(root)
                || profile.Environment==DeploymentEnvironment.Local))
            throw new InvalidOperationException("Preprocess roles require durable and independent hosted source/dispatcher configuration.");
        if (DurableDispatchRegistration.Enabled(root) && !recovery)
            throw new InvalidOperationException("Durable dispatch requires cloud recovery.");
        if (root.GetValue<bool>("Relay:RecoveryControl:Enabled") && !DurableDispatchRegistration.Enabled(root))
            throw new InvalidOperationException("Recovery admission control requires durable dispatch.");
        if (root.GetValue<bool>("Relay:SessionNotices:Enabled") &&
            (profile.Role == HostRole.Dispatcher && !DurableDispatchRegistration.Enabled(root)
                || profile.Role == HostRole.Edge && !profile.WhatsAppWatcherConfigured))
            throw new InvalidOperationException("Session notifications require the owning configured WhatsApp runtime.");
        if (recovery && (profile.Environment == DeploymentEnvironment.Local || profile.Role != HostRole.Dispatcher
            || !RelaySettings.Enabled(root) || !root.GetValue<bool>("Dispatch:Enabled")
            || !root.GetValue<bool>("WhatsApp:Runtime:Enabled")))
            throw new InvalidOperationException("Publication recovery requires an explicitly consuming hosted Dispatcher.");

        if (!RelaySettings.Enabled(root))
        {
            return false;
        }

        if (root.GetValue<bool>("SenderSignIn:Enabled") || root.GetValue<bool>("OperatorProbe:Enabled")
            || root.GetSection("DirectProbe").Exists() || root["StartupProbeRunId"] is not null
            || root["TransportProbeRunId"] is not null || profile.Role == HostRole.Preprocessor)
        {
            throw new InvalidOperationException("Direct requires an isolated Edge or Dispatcher host.");
        }

        IServiceCollection services = builder.Services;
        if (repairCustody is not null)
        {
            if (services.Any(s=>s.ServiceType==typeof(ConfiguredDeadLetterCustody)))
                throw new InvalidOperationException("Repair custody registration must be unique.");
            services.AddSingleton(repairCustody);
        }
        services.AddTransient(typeof(Lazy<>), typeof(LazyWrapper<>));
        string blob = Endpoint(root, "Media", "blob");
        foreach (ServiceDescriptor item in Blob.Value)
        {
            services.Add(item);
        }

        services.Configure<StorageBlobOptions>(o => o.FullyQualifiedDomainName = blob);
        if (profile.Role == HostRole.Dispatcher)
        {
            services.Configure<StorageBlobOptions>(o => o.MaximumDownloadBytes = MediaReference.MaximumBytes);
            KeyValuePair<string, string>[] destinations = independentQueue
                ? IndependentQueueSettings.ReadOwnDestinations(root)
                : root.GetSection("Destinations").GetChildren().Select(d => KeyValuePair.Create(d.Key, d["GroupId"] ?? "")).ToArray();
            bool dispatchEnabled = root.GetValue<bool>("Dispatch:Enabled");
            if (dispatchEnabled && destinations.Length == 0)
            {
                throw new InvalidOperationException("Dispatch requires a destination allowlist.");
            }

            // Pair a new account before its groups are known. Only an operator-only
            // profile may be unbound; an enabled consumer still requires the full map.
            SenderDestinations? configuredDestinations = destinations.Length == 0 ? null
                : new SenderDestinations(root["WhatsApp:AccountAlias"] ?? "", destinations);
            if (configuredDestinations is not null)
                services.AddSingleton(configuredDestinations);
            if (independentQueue)
            {
                IndependentQueueSettings.RequireSenderOnly(root);
                if (dispatchEnabled || root.GetSection("SenderRoutes").Exists())
                {
                    if (configuredDestinations is null)
                        throw new InvalidOperationException("Configure the sender-owned destination allowlist.");
                    services.AddSingleton(IndependentQueueSettings.ReadSenderRouting(root, configuredDestinations));
                }
                if (IndependentQueueSettings.ReadRetainedLegacy(root, root["WhatsApp:AccountAlias"] ?? "") is { } retained)
                    services.AddSingleton(retained);
            }

            services.AddTransient<ImageReader>();
            if (recovery)
            {
                KeyValuePair<string, string>[] frozenDestinations = destinations;
                RuntimeRoutes currentSelection=PreprocessRouteSettings.Read(root,Enum.GetValues<SourceKind>(),preprocessDispatch);
                var current=currentSelection.Projection;
                string account = SourceIdentity.RequireAlias(root["WhatsApp:AccountAlias"] ?? "");
                if (current.Count == 0 || current.Any(route => route.Destinations.Any(d =>
                    (d.AccountAlias is not null && d.AccountAlias != account)
                    || !frozenDestinations.Any(item => item.Key == d.DestinationId))))
                    throw new InvalidOperationException("Recovery requires a current route snapshot for this sender.");

                EdgeRoutes routesSnapshot = currentSelection.Edge;
                services.AddSingleton(routesSnapshot);
                RegisterTable(services, root);
                RegisterPublisher(builder, root);
                RegisterOutbox(services, root);
                if(preprocessDispatch) PreprocessRegistration.RegisterDispatcher(services,currentSelection);
                services.AddRepository<PublicationScanCursor>(PublicationIntent.Table);
                services.AddTransient<IPublicationScanStore, TablePublicationScanStore>();
                services.AddScoped(sp => new PublicationRecovery(sp.GetRequiredService<IPublicationScanStore>(),
                    sp.GetRequiredService<PublicationOutbox>(), routesSnapshot.Admits));
                services.AddHostedService<PublicationRecoveryHostedService>();
            }
            builder.AddSenderRuntime(root, profile, nativeAppName);
            return true;
        }

        if (!profile.WhatsAppWatcherConfigured && !profile.FacebookPageWatcherConfigured)
        {
            throw new InvalidOperationException("Direct Edge requires an enabled source.");
        }

        List<SourceKind> enabledSources=[];
        if(profile.FacebookPageWatcherConfigured) enabledSources.Add(SourceKind.FacebookPage);
        if(profile.WhatsAppWatcherConfigured) enabledSources.Add(SourceKind.WhatsApp);
        if (independentQueue)
            return AddIndependentMonitor(builder, root, profile, enabledSources);
        if(enabledSources.Any(kind=>!root.GetSection($"Routes:{kind}").GetChildren().Any()))
            throw new InvalidOperationException("Missing routes for enabled source.");
        RuntimeRoutes routeSelection=PreprocessRouteSettings.Read(root,enabledSources,preprocessSource);
        IReadOnlyList<DirectRoute> routes=routeSelection.Projection;
        services.AddSingleton(routeSelection.Edge);
        RegisterMonitorStorage(services, root);

        bool capture = profile.WhatsAppWatcherConfigured && root.GetValue<bool>("Watchers:WhatsApp:Capture:Enabled");
        bool poll = profile.FacebookPageWatcherConfigured && root.GetValue<bool>("Watchers:FacebookPage:Polling:Enabled");
        bool outbox = root.GetValue<bool>("Relay:PublicationOutbox:Enabled");
        bool history = root.GetValue<bool>("Relay:HistoryRecovery:Enabled");
        if(preprocessSource && (!outbox || !(capture || poll)))
            throw new InvalidOperationException("Preprocess next hop requires enabled durable source capture.");
        if (outbox && !(capture || poll))
            throw new InvalidOperationException("Publication outbox requires a running source.");
        if (history && (!poll || !outbox))
            throw new InvalidOperationException("Page history recovery requires the enabled durable Page source.");
        if (capture || poll)
        {
            RegisterPublisher(builder, root);
        }

        if (outbox)
        {
            RegisterOutbox(services, root);
            if(preprocessSource) PreprocessRegistration.RegisterSource(builder,root,routeSelection);
            if (history || whatsAppHistory)
            {
                services.AddRepository<SourceHistoryWatermark>(SourceHistoryWatermark.Table);
                services.AddRepository<SourceHistoryCoverage>(SourceHistoryCoverage.Table);
                services.AddTransient<IHistoryCoverageStore, TableHistoryCoverageStore>();
                services.AddTransient<HistoryCoveragePersistence>();
                if (history) services.AddTransient<PageHistoryRecovery>(); // No timer, endpoint or extra paid polling.
            }
        }

        if (capture)
        {
            ReaderCapture.Register(builder, routes);
        }

        if (poll)
        {
            builder.AddPagePolling(routes);
        }

        return true;
    }

    private static bool AddIndependentMonitor(WebApplicationBuilder builder, IConfiguration root,
        HostProfile profile, IReadOnlyList<SourceKind> enabled)
    {
        IServiceCollection services = builder.Services;
        IReadOnlyList<SourceIdentity> sources = IndependentQueueSettings.ReadMonitorSources(root, enabled);
        RegisterMonitorStorage(services, root);
        bool capture = profile.WhatsAppWatcherConfigured && root.GetValue<bool>("Watchers:WhatsApp:Capture:Enabled");
        bool poll = profile.FacebookPageWatcherConfigured && root.GetValue<bool>("Watchers:FacebookPage:Polling:Enabled");
        if (capture || poll)
        {
            services.AddDaprQueuePublisher(new DaprQueue<RelayQueueEnvelope>(root["Dapr:PubSubName"] ?? "",
                IndependentQueueSettings.QueueName), builder.Configuration.GetValue("DAPR_HTTP_PORT", 3500));
            services.AddSingleton(TimeProvider.System);
            services.AddTransient(sp => new MonitorPublication(sources, (post, token) =>
                sp.GetRequiredService<IMessagePublisher<RelayQueueEnvelope>>().PublishAsync(
                    RelayQueueEnvelope.FromNeutral(post), token)));
        }
        if (capture) ReaderCapture.RegisterMonitor(builder, sources);
        if (poll) builder.AddMonitorPagePolling(sources);
        return true;
    }

    private static void RegisterMonitorStorage(IServiceCollection services, IConfiguration root)
    {
        services.AddTransient<ImageWriter>();
        RegisterTable(services, root);
        services.AddRepository<SourceObservation>(SourceObservation.Table);
        services.AddDomain<ObservationDomain, SourceObservation>();
        services.AddRepository<FacebookPollProgress>(FacebookPollProgress.Table);
        services.AddDomain<PollDomain, FacebookPollProgress>();
        services.AddTransient<SourceTracking>();
    }

    internal static void RegisterPreprocessorStorageAndDispatch(WebApplicationBuilder builder,IConfiguration root)
    {
        var services=builder.Services;
        services.AddTransient(typeof(Lazy<>),typeof(LazyWrapper<>));
        foreach(var item in Blob.Value) services.Add(item);
        string blob=Endpoint(root,"Media","blob");
        services.Configure<StorageBlobOptions>(o=>o.FullyQualifiedDomainName=blob);
        RegisterTable(services,root);
        RegisterPublisher(builder,root);
        RegisterOutbox(services,root);
    }

    private static void RegisterTable(IServiceCollection services, IConfiguration root)
    {
        string table = Endpoint(root, "ApplicationState", "table");
        foreach (ServiceDescriptor item in Table.Value)
            services.Add(item);
        services.Configure<StorageTableOptions>(o => o.FullyQualifiedDomainName = table);
    }

    private static void RegisterPublisher(WebApplicationBuilder builder, IConfiguration root)
    {
        IServiceCollection services = builder.Services;
        services.AddDaprQueuePublisher(new DaprQueue<DispatchPostCommand>(root["Dapr:PubSubName"] ?? ""),
            builder.Configuration.GetValue("DAPR_HTTP_PORT", 3500));
        services.AddTransient<Func<DispatchPostCommand, CancellationToken, Task>>(sp =>
            sp.GetRequiredService<IMessagePublisher<DispatchPostCommand>>().PublishAsync);
        services.AddSingleton(TimeProvider.System);
    }

    private static void RegisterOutbox(IServiceCollection services, IConfiguration root)
    {
        var settings = root.GetSection("Relay:PublicationOutbox");
        var retry = new PublicationRetryPolicy(settings.GetValue("AttemptLimit", 5),
            TimeSpan.FromSeconds(settings.GetValue("InitialBackoffSeconds", 30)),
            TimeSpan.FromSeconds(settings.GetValue("MaximumBackoffSeconds", 600)));
        services.AddSingleton(retry);
        services.AddRepository<PublicationIntent>(PublicationIntent.Table);
        services.AddTransient<IPublicationIntentStore, TablePublicationIntentStore>();
        services.AddTransient<IPublicationPayloadStore, BlobPublicationPayloadStore>();
        services.Configure<StorageBlobOptions>(o => o.MaximumDownloadBytes = MediaReference.MaximumBytes);
        services.AddTransient<ImageReader>();
        services.AddTransient(sp => new PublicationOutbox(
            sp.GetRequiredService<IPublicationIntentStore>(),
            sp.GetRequiredService<IPublicationPayloadStore>(),
            async (media, token) => { _ = await sp.GetRequiredService<ImageReader>().ReadAsync(media, token); },
            sp.GetRequiredService<Func<DispatchPostCommand, CancellationToken, Task>>(),
            sp.GetRequiredService<TimeProvider>(), sp.GetRequiredService<PublicationRetryPolicy>()));
    }

    private static string Endpoint(IConfiguration root, string purpose, string service)
    {
        string value = root[$"Storage:{purpose}"] ?? "";
        if (!Regex.IsMatch(value, $@"\Ahttps://[a-z0-9]{{3,24}}\.{service}\.core\.windows\.net/?\z"))
        {
            throw new InvalidOperationException($"Invalid Azure Storage endpoint for {purpose}.");
        }

        return value;
    }
}
