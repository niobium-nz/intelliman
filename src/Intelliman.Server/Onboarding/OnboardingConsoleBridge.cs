using System.Diagnostics;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace Intelliman.Server.Onboarding;

// Environment-bound private operator console over an authenticated Azure exec session. This is not
// a general tunnel: no service, account lifecycle, or request outside this UI.
internal sealed partial class OnboardingConsoleBridge(HttpClient client, string? owningOperatorKey = null)
{
    internal const string Prefix = "I171 ";
    internal const string Command = "--onboarding-console-bridge";
    internal const string LegacyCommand = "--onboarding-legacy-console-bridge";
    private const int Limit = 1048576;

    internal static async Task<int> RunAsync(TextReader input, TextWriter output, CancellationToken token, bool legacy = false)
    {
        string? environment = Environment.GetEnvironmentVariable("Intelliman__Environment");
        string? role = Environment.GetEnvironmentVariable("Intelliman__Role");
        string? enabled = Environment.GetEnvironmentVariable("Intelliman__WhatsAppOnboarding__Enabled");
        string? legacyEnabled = Environment.GetEnvironmentVariable("Intelliman__WhatsApp__LegacyCatalog__Enabled");
        string? dispatch = Environment.GetEnvironmentVariable("Intelliman__Dispatch__Enabled");
        string? oldKey = legacy ? Environment.GetEnvironmentVariable("WHATSAPP_SENDER_OPERATOR_KEY") : null;
        if (!ValidProfile(environment, role, enabled, legacyEnabled, dispatch, legacy, oldKey))
        {
            return 2;
        }

        // Azure exec splits the command into argv. Configure its PTY inside the
        // transport process, rather than relying on shell quoting or echoing requests.
        if (!Console.IsInputRedirected && OperatingSystem.IsLinux())
        {
            ProcessStartInfo settings = new("/usr/bin/stty") { UseShellExecute = false };
            settings.ArgumentList.Add("-echo");
            settings.ArgumentList.Add("-icanon");
            using Process? terminal = Process.Start(settings);
            if (terminal is null)
            {
                return 2;
            }

            await terminal.WaitForExitAsync(token);
            if (terminal.ExitCode != 0)
            {
                return 2;
            }
        }

        using HttpClient transport = new(new SocketsHttpHandler
        {
            UseCookies = false, UseProxy = false, AllowAutoRedirect = false,
            ConnectTimeout = TimeSpan.FromSeconds(4)
        })
        {
            BaseAddress = new Uri("http://127.0.0.1:8080"),
            Timeout = TimeSpan.FromSeconds(28),
            MaxResponseContentBufferSize = Limit
        };

        OnboardingConsoleBridge bridge = new(transport, oldKey);
        await output.WriteLineAsync("INTELLIMAN_171_BRIDGE_READY");
        await output.FlushAsync(token);
        while (await input.ReadLineAsync(token) is string line)
        {
            BridgeResponse response = await bridge.ForwardAsync(line, token);
            await output.WriteLineAsync(Prefix + Convert.ToBase64String(JsonSerializer.SerializeToUtf8Bytes(response, JsonSerializerOptions.Web)));
            await output.FlushAsync(token);
        }

        return 0;
    }

    internal static bool ValidProfile(string? environment, string? role, string? enabled,
        string? legacyEnabled, string? dispatch, bool legacy, string? oldKey)
    {
        bool test = string.Equals(environment, "TEST", StringComparison.OrdinalIgnoreCase);
        bool prod = string.Equals(environment, "PROD", StringComparison.OrdinalIgnoreCase);
        if ((!test && !prod) || role != "Dispatcher")
        {
            return false;
        }

        if (legacy)
        {
            return test && bool.TryParse(legacyEnabled, out bool catalogActive) && catalogActive
                && bool.TryParse(dispatch, out bool consuming) && !consuming && oldKey is not null
                && Intelliman.Server.Direct.SessionOperator.IsSecret(oldKey);
        }

        return bool.TryParse(enabled, out bool active) && active
            && (dispatch is null || bool.TryParse(dispatch, out bool queue) && !queue);
    }

    internal async Task<BridgeResponse> ForwardAsync(string line, CancellationToken token)
    {
        if (line.Length is < 8 or > 8192)
        {
            return new BridgeResponse(400, null, "");
        }

        string? requestId = null;
        try
        {
            BridgeRequest? input = JsonSerializer.Deserialize<BridgeRequest>(Convert.FromBase64String(line), JsonSerializerOptions.Web);
            requestId = input?.RequestId is { Length: 24 } id && id.All(char.IsAsciiHexDigitLower) ? id : null;
            if (input is null || requestId is null || input.Path is not { Length: <= 512 } path
                || !(owningOperatorKey is null ? AllowedPath() : LegacyPath()).IsMatch(path)
                || owningOperatorKey is not null && input.Authorization is not null
                || input.Method is not ("GET" or "POST")
                || input.Authorization is { } authorization && (!authorization.StartsWith("Bearer ", StringComparison.Ordinal)
                    || authorization.Length is < 39 or > 135 || authorization.Any(c => c is < ' ' or > '~'))
                || input.Method == "GET" && input.Body is not null
                || input.Method == "POST" && input.Body is not { Length: >= 2 and <= 1024 })
            {
                return new BridgeResponse(400, null, "", requestId);
            }

            using HttpRequestMessage request = new(new HttpMethod(input.Method), new Uri(path, UriKind.Relative));
            if (owningOperatorKey is string key)
            {
                request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", key);
            }
            else if (input.Authorization is string bearer)
            {
                request.Headers.Authorization = AuthenticationHeaderValue.Parse(bearer);
            }

            if (input.Body is string body)
            {
                if (Encoding.UTF8.GetByteCount(body) > 1024)
                {
                    return new BridgeResponse(400, null, "", requestId);
                }

                request.Content = new StringContent(body, Encoding.UTF8, "application/json");
                request.Content.Headers.ContentLength = Encoding.UTF8.GetByteCount(body);
                request.Headers.Add("X-Intelliman-Operation", "onboarding");
            }

            using HttpResponseMessage response = await client.SendAsync(request, token);
            string? type = response.Content.Headers.ContentType?.ToString();
            if (type is not (null or "text/html; charset=utf-8" or "text/css; charset=utf-8" or "text/javascript; charset=utf-8"
                or "application/json; charset=utf-8" or "application/json" or "image/png" or "application/problem+json; charset=utf-8"))
            {
                return new BridgeResponse(503, null, "", requestId);
            }

            byte[] bytes = await response.Content.ReadAsByteArrayAsync(token);
            return bytes.Length <= Limit
                ? new BridgeResponse((int)response.StatusCode, type, Convert.ToBase64String(bytes), requestId)
                : new BridgeResponse(503, null, "", requestId);
        }
        catch (Exception error) when (error is FormatException or JsonException)
        {
            return new BridgeResponse(400, null, "", requestId);
        }
        catch (HttpRequestException)
        {
            return new BridgeResponse(503, null, "", requestId);
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested)
        {
            return new BridgeResponse(503, null, "", requestId);
        }
    }

    [GeneratedRegex(@"\A/operator/whatsapp/onboarding(?:/(?:style\.css|app\.js|api/accounts(?:/[A-Za-z0-9][A-Za-z0-9._-]{0,63}/(?:qr|status|refresh|cancel|pause|groups(?:/check|/export|/[A-Za-z0-9][A-Za-z0-9._-]{0,63}/reference)?))?))?\z")]
    private static partial Regex AllowedPath();

    [GeneratedRegex(@"\A/operator/whatsapp/[A-Za-z0-9][A-Za-z0-9._-]{0,127}/legacy-catalog/groups\z")]
    private static partial Regex LegacyPath();

    internal sealed record BridgeRequest(string Method, string Path, string? Authorization, string? Body, string RequestId);
    internal sealed record BridgeResponse(int Status, string? Type, string Body, string? RequestId = null);
}
