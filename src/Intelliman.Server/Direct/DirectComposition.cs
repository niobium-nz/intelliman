using System.Text.RegularExpressions;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Core.Hosting;
using Niobium;
using Niobium.Database.StorageTable;
using Niobium.File.Blob;
using Niobium.Messaging.Dapr;
using Niobium.Platform;

namespace Intelliman.Server.Direct;

internal static class DirectComposition
{
    // Niobium 5.0.0 registers each storage module once per process. Reuse only its
    // unconfigured descriptors. Each host owns its options, scopes and credentials.
    private static readonly Lazy<IServiceCollection> Blob = new(() => new ServiceCollection().AddFile());
    private static readonly Lazy<IServiceCollection> Table = new(() => new ServiceCollection().AddDatabase());

    public static bool AddDirect(this WebApplicationBuilder builder, HostProfile profile)
    {
        IConfigurationSection root = builder.Configuration.GetSection(IntellimanOptions.SectionName);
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
            KeyValuePair<string, string>[] destinations = root.GetSection("Destinations").GetChildren()
                .Select(d => KeyValuePair.Create(d.Key, d["GroupId"] ?? "")).ToArray();
            bool dispatchEnabled = root.GetValue<bool>("Dispatch:Enabled");
            if (dispatchEnabled && destinations.Length == 0)
            {
                throw new InvalidOperationException("Dispatch requires a destination allowlist.");
            }

            // Pair a new account before its groups are known. Only an operator-only
            // profile may be unbound; an enabled consumer still requires the full map.
            if (destinations.Length != 0)
            {
                services.AddSingleton(new SenderDestinations(root["WhatsApp:AccountAlias"] ?? "", destinations));
            }

            services.AddTransient<ImageReader>();
            builder.AddSenderRuntime(root);
            return true;
        }

        if (!profile.WhatsAppWatcherConfigured && !profile.FacebookPageWatcherConfigured)
        {
            throw new InvalidOperationException("Direct Edge requires an enabled source.");
        }

        List<DirectRoute> routes = [];
        if (profile.FacebookPageWatcherConfigured)
        {
            routes.AddRange(ReadRoutes(root, SourceKind.FacebookPage));
        }

        if (profile.WhatsAppWatcherConfigured)
        {
            routes.AddRange(ReadRoutes(root, SourceKind.WhatsApp));
        }

        services.AddSingleton(new EdgeRoutes(RelaySettings.RoutingRevision(root), routes));
        services.AddTransient<ImageWriter>();
        string table = Endpoint(root, "ApplicationState", "table");
        foreach (ServiceDescriptor item in Table.Value)
        {
            services.Add(item);
        }

        services.Configure<StorageTableOptions>(o => o.FullyQualifiedDomainName = table);
        services.AddRepository<SourceObservation>(SourceObservation.Table);
        services.AddDomain<ObservationDomain, SourceObservation>();
        services.AddRepository<FacebookPollProgress>(FacebookPollProgress.Table);
        services.AddDomain<PollDomain, FacebookPollProgress>();
        services.AddTransient<SourceTracking>();

        bool capture = profile.WhatsAppWatcherConfigured && root.GetValue<bool>("Watchers:WhatsApp:Capture:Enabled");
        bool poll = profile.FacebookPageWatcherConfigured && root.GetValue<bool>("Watchers:FacebookPage:Polling:Enabled");
        bool outbox = root.GetValue<bool>("Relay:PublicationOutbox:Enabled");
        bool history = root.GetValue<bool>("Relay:HistoryRecovery:Enabled");
        if (outbox && !(capture || poll))
            throw new InvalidOperationException("Publication outbox requires a running source.");
        if (history && (!poll || !outbox))
            throw new InvalidOperationException("Page history recovery requires the enabled durable Page source.");
        if (capture || poll)
        {
            services.AddDaprQueuePublisher(new DaprQueue<DispatchPostCommand>(root["Dapr:PubSubName"] ?? ""),
                builder.Configuration.GetValue("DAPR_HTTP_PORT", 3500));
            services.AddTransient<Func<DispatchPostCommand, CancellationToken, Task>>(sp =>
                sp.GetRequiredService<IDaprQueuePublisher<DispatchPostCommand>>().PublishAsync);
            services.AddSingleton(TimeProvider.System);
        }

        if (outbox)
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
            if (history)
            {
                services.AddRepository<SourceHistoryWatermark>(SourceHistoryWatermark.Table);
                services.AddRepository<SourceHistoryCoverage>(SourceHistoryCoverage.Table);
                services.AddTransient<IHistoryCoverageStore, TableHistoryCoverageStore>();
                services.AddTransient<HistoryCoveragePersistence>();
                services.AddTransient<PageHistoryRecovery>(); // No timer, endpoint or extra paid polling.
            }
        }

        if (capture)
        {
            ReaderCapture.Register(builder, routes);
        }

        if (poll)
        {
            builder.AddPagePolling(profile, routes);
        }

        return true;
    }

    private static List<DirectRoute> ReadRoutes(IConfiguration root, SourceKind kind)
    {
        List<DirectRoute> routes = [];
        foreach (IConfigurationSection route in root.GetSection($"Routes:{kind}").GetChildren())
        {
            routes.Add(RelaySettings.ReadRoute(route, kind));
        }

        return routes.Count > 0 ? routes : throw new InvalidOperationException("Missing routes for enabled source.");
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
