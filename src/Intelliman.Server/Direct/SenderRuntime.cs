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
        if (root.GetValue<bool>("WhatsApp:LegacyCatalog:Enabled"))
        {
            RegisterLegacyCatalog(builder, root, consuming, key);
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
                services.AddScoped<IMessageHandler<DispatchPostCommand>, DirectDispatch>();
            }
        }
    }

    private static void RegisterLegacyCatalog(WebApplicationBuilder builder, IConfiguration root, bool consuming, string guard)
    {
        string clientId = builder.Configuration["AZURE_CLIENT_ID"] ?? "";
        if (consuming || !string.Equals(root["Environment"], "TEST", StringComparison.OrdinalIgnoreCase)
            || !Guid.TryParseExact(clientId, "D", out Guid identity) || identity == Guid.Empty)
        {
            throw new InvalidOperationException("Legacy group management requires the private TEST sender operator.");
        }

        builder.Services.AddSingleton(_ => new LegacySenderCatalogInventory(guard));
        builder.Services.AddSingleton(services =>
        {
            ManagedIdentityCredential credential = new(ManagedIdentityId.FromUserAssignedClientId(clientId));
            TableClientOptions options = new();
            options.Diagnostics.IsLoggingContentEnabled = false;
            TableClient table = new(new Uri("https://intellimanstdtest.table.core.windows.net"),
                OnboardingEndpoint.CatalogTable(false), credential, options);
            AzureOnboardingStore store = new(table, "Test-Sender");
            return new LegacyGroupManager(store, services.GetRequiredService<LegacySenderCatalogInventory>().ReadAsync,
                root["WhatsApp:AccountAlias"] ?? "", root.GetSection("Destinations").GetChildren()
                    .Select(d => KeyValuePair.Create(d.Key, d["GroupId"] ?? "")));
        });
    }
}
