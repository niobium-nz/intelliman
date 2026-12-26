using System.Diagnostics;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using Intelliman.Contracts.Direct;
using Intelliman.Server.Direct;

namespace Intelliman.Server.Dashboard;

// This bridge runs only as an explicit command inside the already-running owning
// configured hosted recovery Dispatcher. It never reads/injects the operator key, creates a
// host, starts a replica, or relays an arbitrary local HTTP request.
internal sealed class DashboardConsoleBridge(HttpClient client)
{
    internal const string Command = "--dashboard-console-bridge";
    internal const string Ready = "INTELLIMAN_31_DASHBOARD_BRIDGE_READY";
    internal const string Prefix = "I31 ";
    private const int MaximumFrame = 65536;
    private const int MaximumReply = 1048576;
    private const string DashboardPath = "/operator/dashboard";
    private const string RecoveryPath = "/operator/recovery";

    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web)
    {
        AllowDuplicateProperties = false, UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow,
        RespectNullableAnnotations = true, RespectRequiredConstructorParameters = true, PropertyNameCaseInsensitive = false
    };

    internal static bool ValidRoleProfile(Func<string, string?> setting)
    {
        string? Get(string name) => setting("Intelliman__" + name);
        bool IsEnabled(string name) => bool.TryParse(Get(name), out bool enabled) && enabled;
        bool IsAbsentOrOff(string name) => Get(name) is null
            || bool.TryParse(Get(name), out bool enabled) && !enabled;
        return (Get("Environment")?.ToUpperInvariant() is "TEST" or "PROD")
            && Get("Role") == "Dispatcher" && Get("PipelineMode") is null or "Direct"
            && IsEnabled("Relay__Enabled")
            && (Get("Direct__Enabled") is null || IsEnabled("Direct__Enabled"))
            && IsEnabled("Relay__PublicationRecovery__Enabled")
            && IsEnabled("Relay__DurableDispatch__Enabled")
            && IsEnabled("Relay__RecoveryControl__Enabled")
            && IsEnabled("Dispatch__Enabled") && IsEnabled("WhatsApp__Runtime__Enabled")
            && IsAbsentOrOff("WhatsApp__LegacyCatalog__Enabled")
            && IsAbsentOrOff("WhatsAppOnboarding__Enabled") && IsAbsentOrOff("SenderSignIn__Enabled")
            && IsAbsentOrOff("OperatorProbe__Enabled");
    }

    // Qualify the local nonsecret configuration using the same publisher/receiver
    // and route metadata contract as the owning Dispatcher. Verify the native local app
    // name and independent pairs before opening the console. This projection
    // deliberately reads only a fixed allowlist of nonsecret role metadata. It
    // cannot prove the current listener exists or its configuration is identical;
    // the downstream mapped private endpoints remain the actual authority.
    internal static bool ValidProfile(Func<string, string?> setting)
    {
        if (!ValidRoleProfile(setting)) return false;
        // A console is not an alternate startup path for an incompatible role.
        // Do not enumerate process environment or read probe/operator secrets.
        string[] competing = ["Invitation__Enabled", "GroupAdministration__Enabled",
            "Preprocessing__Enabled", "DeadLetterOperator__Enabled", "Relay__PreprocessSource__Enabled"];
        if (competing.Any(name =>
            setting("Intelliman__" + name) is string value && (!bool.TryParse(value, out bool enabled) || enabled)))
            return false;
        string[] probes = ["StartupProbeRunId", "TransportProbeRunId", "DirectProbe",
            "DirectProbe__RunId", "DirectProbe__Target"];
        if (probes.Any(name => setting("Intelliman__" + name) is not null)) return false;
        var fields = new[] { "RoutingRevision", "ConfigurationVersion",
            "Dapr:PubSubName", "Dapr:PublisherAppId", "Dapr:PublisherComponent",
            "Dapr:RecoveryPublisherAppId", "Relay:PublicationRecovery:Enabled",
            "Relay:DurableDispatch:Enabled", "Relay:PreprocessorDispatch:Enabled",
            "Dapr:PreprocessorPublisherAppId", "Dapr:PreprocessorPublisherComponent" };
        var root = new ConfigurationBuilder().AddInMemoryCollection(fields.Select(name =>
            KeyValuePair.Create(name, setting("Intelliman__" + name.Replace(":", "__"))))).Build();
        try
        {
            string ownComponent = SourceIdentity.RequireAlias(root["Dapr:PubSubName"] ?? "");
            string incomingComponent = SourceIdentity.RequireAlias(root["Dapr:PublisherComponent"] ?? "");
            if (string.Equals(ownComponent, incomingComponent, StringComparison.OrdinalIgnoreCase)
                || string.Equals(root["Dapr:RecoveryPublisherAppId"], root["Dapr:PublisherAppId"], StringComparison.OrdinalIgnoreCase))
                return false;
            var subscription = new DispatchSubscription(root, setting("CONTAINER_APP_NAME"));
            return subscription.MatchesVerifiedRecoveryOwner(root);
        }
        catch (Exception error) when (error is ArgumentException or InvalidOperationException)
        { return false; }
    }

    internal static async Task<int> RunAsync(TextReader input, TextWriter output, CancellationToken token)
    {
        if (!ValidProfile(Environment.GetEnvironmentVariable))
            return 2;

        // Azure exec allocates a PTY. Disable echo so the browser bearer never
        // reappears in the terminal stream, and use framing rather than shell input.
        if (!Console.IsInputRedirected && OperatingSystem.IsLinux())
        {
            ProcessStartInfo settings = new("/usr/bin/stty") { UseShellExecute = false };
            settings.ArgumentList.Add("-echo");
            settings.ArgumentList.Add("-icanon");
            using Process? terminal = Process.Start(settings);
            if (terminal is null) return 2;
            await terminal.WaitForExitAsync(token);
            if (terminal.ExitCode != 0) return 2;
        }

        using HttpClient transport = new(new SocketsHttpHandler
        {
            UseCookies = false, UseProxy = false, AllowAutoRedirect = false,
            ConnectTimeout = TimeSpan.FromSeconds(4)
        })
        {
            BaseAddress = new Uri("http://127.0.0.1:8080"),
            Timeout = Timeout.InfiniteTimeSpan
        };
        DashboardConsoleBridge bridge = new(transport);
        await output.WriteLineAsync(Ready);
        await output.FlushAsync(token);
        try
        {
            while (await ReadBoundedLineAsync(input, token) is string line)
            {
                BridgeResponse response = await bridge.ForwardAsync(line, token);
                await output.WriteLineAsync(Prefix + Convert.ToBase64String(JsonSerializer.SerializeToUtf8Bytes(response, Json)));
                await output.FlushAsync(token);
            }
        }
        catch (InvalidDataException) { return 2; }
        return 0;
    }

    // A malicious or broken terminal frame must not allocate an unbounded line.
    private static async Task<string?> ReadBoundedLineAsync(TextReader input, CancellationToken token)
    {
        StringBuilder line = new();
        char[] next = new char[1];
        while (await input.ReadAsync(next.AsMemory(), token) != 0)
        {
            if (next[0] == '\n') return line.ToString().TrimEnd('\r');
            if (line.Length == MaximumFrame) throw new InvalidDataException("Oversized console frame.");
            line.Append(next[0]);
        }
        if (line.Length != 0) throw new InvalidDataException("Incomplete console frame.");
        return null;
    }

    internal sealed record Target(string? Operation, int MaximumBody, int Seconds, bool RequiresBearer);

    internal static Target? Select(string method, string path)
        => (method, path) switch
        {
            ("GET", DashboardPath or DashboardPath + "/app.js" or DashboardPath + "/style.css")
                => new(null, 0, 15, false),
            ("GET", DashboardPath + "/api/catalog" or RecoveryPath + "/admission") => new(null, 0, 55, true),
            ("POST", DashboardPath + "/api/status") => new("dashboard", 4096, 55, true),
            ("POST", RecoveryPath + "/admission/pause") => new("pause", 1024, 55, true),
            ("POST", RecoveryPath + "/admission/resume") => new("resume", 1024, 55, true),
            ("POST", RecoveryPath + "/resume-job" or RecoveryPath + "/replay/preview" or RecoveryPath + "/replay/admit"
                or RecoveryPath + "/replay/status" or RecoveryPath + "/replay/execute")
                => new("recovery", 4096, 120, true),
            _ => null
        };

    internal async Task<BridgeResponse> ForwardAsync(string line, CancellationToken token)
    {
        if (line.Length is < 8 or > MaximumFrame || line.Any(char.IsWhiteSpace))
            return new BridgeResponse(400, null, "");
        string? requestId = null;
        try
        {
            BridgeRequest? input = JsonSerializer.Deserialize<BridgeRequest>(Convert.FromBase64String(line), Json);
            requestId = input?.RequestId is { Length: 24 } id && id.All(char.IsAsciiHexDigitLower) ? id : null;
            Target? target = input is null ? null : Select(input.Method, input.Path);
            if (input is null || requestId is null || target is null || input.Operation != target.Operation
                || target.RequiresBearer && input.Authorization is null
                || input.Authorization is string value && (!value.StartsWith("Bearer ", StringComparison.Ordinal)
                    || !SessionOperator.IsSecret(value[7..]))
                || target.MaximumBody == 0 && input.Body is not null
                || target.MaximumBody != 0 && (input.Body is null
                    || Encoding.UTF8.GetByteCount(input.Body) < 2
                    || Encoding.UTF8.GetByteCount(input.Body) > target.MaximumBody))
                return new BridgeResponse(400, null, "", requestId);

            using HttpRequestMessage request = new(new HttpMethod(input.Method), new Uri(input.Path, UriKind.Relative));
            if (input.Authorization is string bearer)
                request.Headers.TryAddWithoutValidation("Authorization", bearer);
            if (input.Body is string body)
            {
                request.Content = new StringContent(body, Encoding.UTF8, "application/json");
                request.Headers.Add("X-Intelliman-Operation", target.Operation!);
            }

            // Each operation has exactly one downstream invocation. On timeout
            // report unavailable, never resend a potentially completed action.
            using var budget = CancellationTokenSource.CreateLinkedTokenSource(token);
            budget.CancelAfter(TimeSpan.FromSeconds(target.Seconds));
            using HttpResponseMessage response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, budget.Token);
            string? type = response.Content.Headers.ContentType?.ToString();
            if ((int)response.StatusCode is < 200 or > 599
                || type is not (null or "text/html; charset=utf-8" or "text/css; charset=utf-8"
                    or "text/javascript; charset=utf-8" or "application/json; charset=utf-8"
                    or "application/json" or "application/problem+json; charset=utf-8")
                || response.Content.Headers.ContentLength is > MaximumReply)
                return new BridgeResponse(503, null, "", requestId);

            await using Stream stream = await response.Content.ReadAsStreamAsync(budget.Token);
            byte[] bytes = new byte[MaximumReply + 1];
            int used = 0, read;
            while (used < bytes.Length && (read = await stream.ReadAsync(bytes.AsMemory(used), budget.Token)) > 0)
                used += read;
            return used <= MaximumReply
                ? new BridgeResponse((int)response.StatusCode, type, Convert.ToBase64String(bytes, 0, used), requestId)
                : new BridgeResponse(503, null, "", requestId);
        }
        catch (Exception error) when (error is FormatException or JsonException)
        { return new BridgeResponse(400, null, "", requestId); }
        catch (Exception error) when (error is HttpRequestException or IOException
                                      || error is OperationCanceledException && !token.IsCancellationRequested)
        { return new BridgeResponse(503, null, "", requestId); }
    }

    internal sealed record BridgeRequest(string Method, string Path, string? Authorization, string? Body,
        string? Operation, string RequestId);
    internal sealed record BridgeResponse(int Status, string? Type, string Body, string? RequestId = null);
}
