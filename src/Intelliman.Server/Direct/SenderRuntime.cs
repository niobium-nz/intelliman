using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Niobium.Messaging.Dapr;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Direct;

internal static class SenderRuntime
{
    internal static bool ValidCredentials(string guard, string op)
        => guard.Length == 64 && guard.All(char.IsAsciiHexDigitLower) && guard != op && SessionOperator.IsSecret(op);

    public static void AddSenderRuntime(this WebApplicationBuilder builder, IConfiguration root)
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
        services.AddWahaSender(key);
        services.AddHttpClient(typeof(IWahaSender).FullName!).AddHttpMessageHandler(() => new GuardProof());
        services.AddTransient<IWahaSession>(sp => sp.GetRequiredService<IWahaSender>());
        if (consuming)
        {
            services.AddSingleton(TimeProvider.System);
            services.AddSingleton(new DispatchSubscription(root));
            services.AddScoped<DispatchFlow>();
            services.AddScoped<IDaprQueueHandler<DispatchPostCommand>, DirectDispatch>();
        }
    }
}
