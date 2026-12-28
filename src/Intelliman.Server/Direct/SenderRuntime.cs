using Azure.Data.Tables;
using Azure.Identity;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Core.Hosting;
using Intelliman.Server.Onboarding;
using Intelliman.Server.Recovery;
using Niobium.Messaging;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Direct;

internal sealed class WahaDispatchReadiness(IWahaSender runtime) : IDispatchSenderReadiness
{
    public async Task<DispatchRuntimeState> GetStateAsync(CancellationToken token)
        => await runtime.GetStatusAsync(token) switch
        {
            WahaSessionState.Working => DispatchRuntimeState.Working,
            WahaSessionState.Starting => DispatchRuntimeState.Starting,
            WahaSessionState.Stopped => DispatchRuntimeState.Stopped,
            WahaSessionState.Unavailable => DispatchRuntimeState.Unavailable,
            _ => DispatchRuntimeState.OperatorAttention
        };

    public Task VerifyRuntimeAsync(CancellationToken token) => runtime.VerifyRuntimeAsync(token);
}

internal static class SenderRuntime
{
    internal static bool ValidCredentials(string guard, string op)
        => guard.Length == 64 && guard.All(char.IsAsciiHexDigitLower) && guard != op && SessionOperator.IsSecret(op);

    public static void AddSenderRuntime(this WebApplicationBuilder builder, IConfiguration root, HostProfile profile, Func<string?>? nativeAppName = null)
    {
        bool consuming = root.GetValue<bool>("Dispatch:Enabled");
        bool legacyEnabled = root.GetValue<bool>("WhatsApp:LegacyCatalog:Enabled");
        if (legacyEnabled) LegacySenderCatalogScope.RequireCompatibleRole(root, profile, consuming);
        if (!root.GetValue<bool>("WhatsApp:Runtime:Enabled"))
        {
            if (consuming)
            {
                throw new InvalidOperationException("Dispatch requires an enabled sender runtime.");
            }

            return;
        }

        string key = builder.Configuration["WHATSAPP_SENDER_GUARD_KEY"] ?? "";
        string op = builder.Configuration["WHATSAPP_SENDER_OPERATOR_KEY"] ?? "";
        if (!ValidCredentials(key, op))
        {
            throw new InvalidOperationException("Configure independent supervisor and operator credentials.");
        }

        // This explicitly enabled compatibility capability uses the same owning
        // hosted configuration in either label. Qualify before registering clients.
        LegacySenderCatalogScope? legacy = legacyEnabled
            ? LegacySenderCatalogScope.Read(root, profile, consuming, nativeAppName is null
                ? Environment.GetEnvironmentVariable("CONTAINER_APP_NAME") : nativeAppName(), builder.Configuration["AZURE_CLIENT_ID"])
            : null;
        IServiceCollection services = builder.Services;
        services.AddSingleton(new SessionOperator(root["WhatsApp:AccountAlias"] ?? "", op));
        bool durable = DurableDispatchRegistration.Enabled(root);
        string? fingerprint = durable ? CatalogAccountProof.RequireFingerprint(root["WhatsApp:CatalogAccountFingerprint"]) : null;
        services.AddWahaSocialSender(key);
        if (durable)
            services.AddHttpClient(typeof(IWahaSender).FullName!).AddHttpMessageHandler(() => new CatalogAccountProof(fingerprint!));
        services.AddTransient<IDispatchSenderReadiness, WahaDispatchReadiness>();
        services.AddHttpClient(typeof(IWahaSender).FullName!).AddHttpMessageHandler(() => new GuardProof());
        services.AddTransient<IWahaSession>(sp => sp.GetRequiredService<IWahaSender>());
        if (legacy is not null)
        {
            RegisterLegacyCatalog(builder, root, legacy, key);
        }

        if (consuming)
        {
            services.AddSingleton(TimeProvider.System);
            var subscription = new DispatchSubscription(root, nativeAppName is null
                ? Environment.GetEnvironmentVariable("CONTAINER_APP_NAME") : nativeAppName());
            services.AddSingleton(subscription);
            if (durable)
            {
                services.AddDurableDispatchRuntime(root, fingerprint!, key);
                RecoveryAdmissionEndpoint.Register(services, root, op, profile, subscription);
                SessionNoticeRegistration.Register(builder,root,Intelliman.Core.Recovery.RecoveryRole.Sender,
                    root["WhatsApp:AccountAlias"] ?? "",
                    Enum.GetValues<SourceKind>().SelectMany(kind=>root.GetSection($"Routes:{kind}").GetChildren()
                        .Select(route=>$"{(int)kind}-{SourceIdentity.RequireAlias(route["SourceId"] ?? "")}")).Distinct().ToArray());
            }
            else
            {
                services.AddScoped<DispatchFlow>();
                if (IndependentQueueSettings.Enabled(root))
                    services.AddScoped<IMessageHandler<RelayQueueEnvelope>, IndependentDispatch>();
                else
                    services.AddScoped<IMessageHandler<DispatchPostCommand>, DirectDispatch>();
            }
        }
    }

    private static void RegisterLegacyCatalog(WebApplicationBuilder builder, IConfiguration root, LegacySenderCatalogScope scope, string guard)
    {
        builder.Services.AddSingleton(scope);
        builder.Services.AddSingleton(_ => new LegacySenderCatalogInventory(guard, scope.Fingerprint));
        builder.Services.AddSingleton(services =>
        {
            ManagedIdentityCredential credential = new(ManagedIdentityId.FromUserAssignedClientId(scope.ClientId.ToString("D")));
            TableClientOptions options = new();
            options.Diagnostics.IsLoggingContentEnabled = false;
            TableClient table = new(scope.TableEndpoint, OnboardingEndpoint.CatalogTable(false), credential, options);
            AzureOnboardingStore store = new(table, scope.Partition);
            return new LegacyGroupManager(store, services.GetRequiredService<LegacySenderCatalogInventory>().ReadAsync,
                scope.AccountAlias, root.GetSection("Destinations").GetChildren()
                    .Select(d => KeyValuePair.Create(d.Key, d["GroupId"] ?? "")));
        });
    }
}
