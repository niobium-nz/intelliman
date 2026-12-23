using System.Net;
using System.Text.Json;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Server.Direct;

// IM-108 (#14). Executed by the private pod operator inside the existing Edge Server
// container. No new HTTP listener, pairing, session creation, logout or delivery API.
internal static class ReaderSessionCommand
{
    private const string Reader = "Intelliman:Watchers:WhatsApp:";
    private const string Bus = "intelliman-edge-queues";

    internal static async Task<int> ExecuteAsync(string[] args)
    {
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(45));
        using var local = new HttpClient(new SocketsHttpHandler
        {
            UseProxy = false, UseCookies = false, AllowAutoRedirect = false
        }) { MaxResponseContentBufferSize = 256 * 1024, Timeout = TimeSpan.FromSeconds(5) };
        IConfiguration settings = new ConfigurationBuilder().AddEnvironmentVariables().Build();
        return await RunAsync(args, settings, new ServiceCollection(), local, Console.Out,
            Path.Combine(Path.GetTempPath(), "intelliman-reader-control.lock"), timeout.Token);
    }

    internal static async Task<int> RunAsync(string[] args, IConfiguration settings, IServiceCollection services,
        HttpClient local, TextWriter output, string lockPath, CancellationToken token)
    {
        bool submitted = false;
        try
        {
            if (args is not ["--reader-session", "TEST" or "PROD", "status" or "resume" or "pause"]
                || settings["Intelliman:Environment"] != args[1] || settings["Intelliman:Role"] != "Edge"
                || settings["Intelliman:PipelineMode"] != "Direct" || !RelaySettings.Enabled(settings.GetSection("Intelliman"))
                || settings[Reader + "Enabled"] != "true" || settings[Reader + "Capture:Enabled"] != "true"
                || settings[Reader + "Waha:Port"] != "3000"
                || settings["ASPNETCORE_URLS"] != "http://127.0.0.1:8080"
                || settings["WHATSAPP_READER_WAHA_API_KEY"] is not string key || !SessionOperator.IsSecret(key))
            {
                output.WriteLine("Reader command rejected. Check the staged Edge profile and command.");
                return 2;
            }

            bool status = args[2] == "status";
            bool resume = args[2] == "resume";
            // The server's private temporary filesystem is shared by its exec processes.
            // Never unlink the lock while another process might be using its inode.
            using FileStream? lease = status ? null : File.Open(lockPath, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
            await using ServiceProvider provider = services.AddWahaReader(key).BuildServiceProvider();
            IWahaReader reader = provider.GetRequiredService<IWahaReader>();
            await reader.VerifyRuntimeAsync(token);
            WahaSessionState state = await reader.GetStatusAsync(token);
            if (status)
            {
                output.WriteLine($"Reader status {state}.");
                return 0;
            }

            WahaSessionState target = resume ? WahaSessionState.Working : WahaSessionState.Stopped;
            if (state == target)
            {
                output.WriteLine($"Reader already {state}. No change requested.");
                return 0;
            }

            if (resume ? state != WahaSessionState.Stopped
                : state is not (WahaSessionState.Working or WahaSessionState.Starting or WahaSessionState.ScanQrCode))
            {
                output.WriteLine($"Reader status {state}. No change requested.");
                return 2;
            }

            if (resume && (settings["DAPR_HTTP_PORT"] != "3500" || settings["Intelliman:Dapr:PubSubName"] != Bus
                || !await ListenerReadyAsync(local, args[1], token)
                || await reader.GetStatusAsync(token) != WahaSessionState.Stopped))
            {
                output.WriteLine("Reader resume checks incomplete. No change requested.");
                return 2;
            }

            token.ThrowIfCancellationRequested();
            submitted = true;
            if (resume)
            {
                await reader.StartAsync(token);
            }
            else
            {
                await reader.StopAsync(token);
            }

            // A successful transition request alone does not establish the resulting state.
            state = await reader.GetStatusAsync(token);
            while (state == WahaSessionState.Starting)
            {
                await Task.Delay(TimeSpan.FromMilliseconds(500), token);
                state = await reader.GetStatusAsync(token);
            }
            if (state == target)
            {
                output.WriteLine($"Reader confirmed {state}.");
                return 0;
            }

            output.WriteLine($"Reader status {state} after request. Inspect privately. Do not retry.");
            return 3;
        }
        catch (Exception)
        {
            output.WriteLine(submitted ? "Reader outcome unknown. Check status privately. Do not retry."
                : "Reader checks incomplete. No change requested.");
            return submitted ? 3 : 2;
        }
    }

    private static async Task<bool> ListenerReadyAsync(HttpClient local, string stage, CancellationToken token)
    {
        const string server = "http://127.0.0.1:8080/";
        const string dapr = "http://127.0.0.1:3500/v1.0/";
        using var live = await local.GetAsync(server + "alive", token);
        using var listener = await local.GetAsync(server + "events/whatsapp/reader", token);
        using var outbound = await local.GetAsync(dapr + "healthz/outbound", token);
        if (live.StatusCode != HttpStatusCode.OK || listener.StatusCode != HttpStatusCode.MethodNotAllowed
            || !listener.Content.Headers.Allow.Contains("POST") || outbound.StatusCode != HttpStatusCode.NoContent)
        {
            return false;
        }

        using var metadata = await local.GetAsync(dapr + "metadata", token);
        if (metadata.StatusCode != HttpStatusCode.OK)
        {
            return false;
        }
        using JsonDocument document = JsonDocument.Parse(await metadata.Content.ReadAsByteArrayAsync(token));
        JsonElement root = document.RootElement;
        return root.GetProperty("id").GetString() == "intelliman-edge-" + stage.ToLowerInvariant()
            && root.GetProperty("components").EnumerateArray().Any(c => c.GetProperty("name").GetString() == Bus
                && c.GetProperty("type").GetString() == "pubsub.azure.servicebus.queues");
    }
}
