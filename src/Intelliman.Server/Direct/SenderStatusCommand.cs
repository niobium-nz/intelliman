using System.Net;
using System.Text.Json;
using System.Text.RegularExpressions;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Direct;

// IM-110 (#16). Run inside the private Dispatcher operator replica. The existing
// Server owns the session. Its first authenticated observation can acquire ownership.
internal static class SenderStatusCommand
{
    internal static async Task<int> ExecuteAsync(string[] args)
    {
        using var local = new HttpClient(new SocketsHttpHandler
        {
            UseProxy = false, UseCookies = false, AllowAutoRedirect = false
        }) { MaxResponseContentBufferSize = 4096, Timeout = TimeSpan.FromSeconds(10) };
        IConfiguration settings = new ConfigurationBuilder().AddEnvironmentVariables().Build();
        return await RunAsync(args, settings, local, Console.Out);
    }

    internal static async Task<int> RunAsync(string[] args, IConfiguration settings, HttpClient local, TextWriter output)
    {
        IConfiguration root = settings.GetSection("Intelliman");
        bool enabled;
        try
        {
            enabled = RelaySettings.Enabled(root);
        }
        catch (InvalidOperationException)
        {
            enabled = false;
        }

        string alias = root["WhatsApp:AccountAlias"] ?? "";
        bool catalog = root.GetValue<bool>("WhatsApp:Catalog:Enabled");
        bool validAlias = catalog ? Regex.IsMatch(alias, @"\A[a-z0-9][a-z0-9._-]{0,63}\z") : alias == "sender";
        if (args is not ["--sender-session", "TEST" or "PROD", "status"]
            || root["Environment"] != args[1] || root["Role"] != "Dispatcher"
            || !enabled || root["PipelineMode"] is not (null or "Direct")
            || !validAlias
            || !string.Equals(root["WhatsApp:Runtime:Enabled"], bool.TrueString, StringComparison.OrdinalIgnoreCase)
            || !string.Equals(root["Dispatch:Enabled"], bool.FalseString, StringComparison.OrdinalIgnoreCase)
            || root["Dapr:PubSubName"] != $"intelliman-sender-{args[1].ToLowerInvariant()}-bus"
            || settings["WHATSAPP_SENDER_OPERATOR_KEY"] is not string key
            || !SenderRuntime.ValidCredentials(settings["WHATSAPP_SENDER_GUARD_KEY"] ?? "", key))
        {
            output.WriteLine("Sender command rejected. Check the operator profile and environment.");
            return 2;
        }

        try
        {
            using HttpRequestMessage request = new(HttpMethod.Get, $"http://127.0.0.1:8080/operator/whatsapp/{alias}/status");
            request.Headers.Authorization = new("Bearer", key);
            using HttpResponseMessage response = await local.SendAsync(request);
            if (response.StatusCode == HttpStatusCode.OK && response.Headers.CacheControl?.NoStore == true
                && response.Content.Headers.ContentType?.MediaType == "application/json")
            {
                using JsonDocument body = JsonDocument.Parse(await response.Content.ReadAsByteArrayAsync());
                JsonProperty field = body.RootElement.EnumerateObject().Single();
                if (field.NameEquals("status") && field.Value.GetString() is string value
                    && Enum.TryParse(value, out WahaSessionState state) && Enum.GetName(state) == value)
                {
                    output.WriteLine($"Sender status {state}.");
                    return state == WahaSessionState.Working ? 0 : 3;
                }
            }
        }
        catch (Exception error) when (error is HttpRequestException or TaskCanceledException
            or JsonException or InvalidOperationException or FormatException)
        {
            // Emit neither the local response nor exception details.
        }

        output.WriteLine("Sender status unavailable. Check the private operator replica.");
        return 2;
    }
}
