using System.Diagnostics;
using System.Net;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using Intelliman.Server.Direct;

namespace Intelliman.Server.Onboarding;

// This command runs only inside the already-open isolated TEST hosted operator.
// It uses its existing loopback operator key IN PROCESS. No key, account alias,
// group identity, group name, QR or response body is returned to Actions.
internal static class OnboardingLinkedTestAcceptance
{
    internal const string Command = "--onboarding-linked-test-acceptance";
    internal const string ReceiptPrefix = "INTELLIMAN_LINKED_TEST_RECEIPT ";
    private const string Api = OnboardingEndpoint.Page + "/api";
    private const string Section = "Intelliman__WhatsAppOnboarding__Test__";
    private const int Limit = 1024 * 1024;

    internal static bool ValidProfile(Func<string, string?> read)
    {
        bool FalseOrAbsent(string name) => read(name) is null
            || bool.TryParse(read(name), out bool value) && !value;
        return string.Equals(read("Intelliman__Environment"), "TEST", StringComparison.OrdinalIgnoreCase)
            && read("Intelliman__Role") == "Dispatcher"
            && bool.TryParse(read("Intelliman__WhatsAppOnboarding__Enabled"), out bool enabled) && enabled
            && bool.TryParse(read(Section + "HostedAccess__Enabled"), out bool hosted) && hosted
            && read(Section + "HostedAccess__Host") == "test.intelliman.niobium.co.nz"
            && SessionOperator.IsSecret(read(Section + "OperatorKey") ?? "")
            && new[] { "Intelliman__Dispatch__Enabled", "Intelliman__Relay__Enabled",
                "Intelliman__WhatsApp__Runtime__Enabled", "Intelliman__Watchers__WhatsApp__Enabled",
                "Intelliman__Watchers__FacebookPage__Enabled", "Intelliman__SenderSignIn__Enabled",
                "Intelliman__OperatorProbe__Enabled" }.All(FalseOrAbsent);
    }

    internal static async Task<int> RunAsync(TextWriter output, CancellationToken token)
    {
        if (!ValidProfile(Environment.GetEnvironmentVariable))
        {
            await output.WriteLineAsync("INTELLIMAN_LINKED_TEST_UNCONFIRMED profile");
            return 2;
        }

        using HttpClient client = new(new SocketsHttpHandler
        {
            UseProxy = false, UseCookies = false, AllowAutoRedirect = false,
            ConnectTimeout = TimeSpan.FromSeconds(4)
        })
        {
            BaseAddress = new Uri("http://127.0.0.1:8080"),
            Timeout = TimeSpan.FromSeconds(25), MaxResponseContentBufferSize = Limit
        };
        client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer",
            Environment.GetEnvironmentVariable(Section + "OperatorKey"));
        using CancellationTokenSource deadline = CancellationTokenSource.CreateLinkedTokenSource(token);
        deadline.CancelAfter(TimeSpan.FromMinutes(12));
        try
        {
            Receipt result = await VerifyAsync(client, Task.Delay, deadline.Token);
            await output.WriteLineAsync(ReceiptPrefix + JsonSerializer.Serialize(result, JsonSerializerOptions.Web));
            return 0;
        }
        catch (Unconfirmed error)
        {
            await output.WriteLineAsync("INTELLIMAN_LINKED_TEST_UNCONFIRMED " + error.Stage);
            return 2;
        }
        catch (Exception error) when (error is HttpRequestException or OperationCanceledException or IOException
            or JsonException or InvalidOperationException or ArgumentException or OnboardingException)
        {
            await output.WriteLineAsync("INTELLIMAN_LINKED_TEST_UNCONFIRMED transport-or-contract");
            return 2;
        }
    }

    internal sealed record Receipt(int Schema, string Environment, int ManagedLinkedAccounts, int HistoricalAccounts,
        int SavedAliases, int FirstEligibleGroups, int RestoredEligibleGroups, long PauseElapsedMilliseconds,
        bool ConfirmedIndividualStopped, bool SameSavedLinkRestored, bool NoSend, bool NewQr,
        bool CatalogBindingsUnchanged, int PauseSubmissions);

    private sealed class Unconfirmed(string stage) : Exception("Linked TEST acceptance unconfirmed.")
    {
        internal string Stage { get; } = stage;
    }

    private static void Require(bool condition, string stage)
    {
        if (!condition) throw new Unconfirmed(stage);
    }

    private sealed record Reply(HttpStatusCode Status, JsonElement Value);
    private static async Task<Reply> Read(HttpClient client, HttpMethod method, string path,
        CancellationToken token, bool allowLostReply = false)
    {
        // Callers only construct this fixed route using a validated, existing
        // logical account alias. Every POST body is empty; no catalog mutation.
        using HttpRequestMessage request = new(method, Api + path);
        if (method == HttpMethod.Post)
        {
            request.Content = new StringContent("{}", Encoding.UTF8, "application/json");
            request.Headers.Add("X-Intelliman-Operation", "onboarding");
        }
        try
        {
            using HttpResponseMessage response = await client.SendAsync(request, HttpCompletionOption.ResponseContentRead, token);
            if (response.Content.Headers.ContentType?.MediaType != "application/json")
                return new Reply(response.StatusCode, default);
            byte[] bytes = await response.Content.ReadAsByteArrayAsync(token);
            if (bytes.Length == 0 && !response.IsSuccessStatusCode)
                return new Reply(response.StatusCode, default);
            Require(bytes.Length is > 0 and <= Limit, "response-size");
            using JsonDocument json = JsonDocument.Parse(bytes, new JsonDocumentOptions { MaxDepth = 32 });
            return new Reply(response.StatusCode, json.RootElement.Clone());
        }
        catch (Exception error) when (allowLostReply && (error is HttpRequestException or IOException
            || error is OperationCanceledException && !token.IsCancellationRequested))
        {
            // Only readback is allowed after loss of a named pause response.
            return new Reply(HttpStatusCode.ServiceUnavailable, default);
        }
    }

    private static string? Text(JsonElement value, string field) =>
        value.ValueKind == JsonValueKind.Object && value.TryGetProperty(field, out JsonElement item)
        && item.ValueKind == JsonValueKind.String ? item.GetString() : null;

    private static JsonElement Array(JsonElement value, string name, string stage)
    {
        Require(value.ValueKind == JsonValueKind.Object && value.TryGetProperty(name, out JsonElement array)
            && array.ValueKind == JsonValueKind.Array && array.GetArrayLength() <= 2000, stage);
        return value.GetProperty(name);
    }

    private static string[] Aliases(JsonElement array, string stage)
    {
        Require(array.ValueKind == JsonValueKind.Array && array.GetArrayLength() <= 2000, stage);
        string[] aliases = array.EnumerateArray().Select(row => WhatsAppOnboarding.RequireAlias(Text(row, "alias")))
            .Order(StringComparer.Ordinal).ToArray();
        Require(aliases.Length == aliases.Distinct(StringComparer.Ordinal).Count(), stage);
        return aliases;
    }

    private static async Task<string> Status(HttpClient client, string account, string path, CancellationToken token)
    {
        Reply reply = await Read(client, HttpMethod.Post, path + "/status", token, allowLostReply: true);
        if (reply.Status == HttpStatusCode.ServiceUnavailable) return "Unavailable";
        Require(reply.Status == HttpStatusCode.OK && Text(reply.Value, "alias") == account, "status");
        return Text(reply.Value, "status") ?? throw new Unconfirmed("status");
    }

    private static async Task<int> CheckGroups(HttpClient client, string account, string path, string[] saved,
        Func<TimeSpan, CancellationToken, Task> delay, CancellationToken token)
    {
        Reply reply = await Read(client, HttpMethod.Post, path + "/groups/check", token);
        if (reply.Status == HttpStatusCode.ServiceUnavailable && Text(reply.Value,"code") == "account-starting")
        {
            // Do not repeat the potentially starting request. Read status
            // until the same saved account is linked, then one group read.
            bool connected = false;
            long started = Stopwatch.GetTimestamp();
            for (int i = 0; i < 18 && Stopwatch.GetElapsedTime(started) < TimeSpan.FromSeconds(90); i++)
            {
                string status = await Status(client, account, path, token);
                if (status == "Linked") { connected = true; break; }
                Require(status is "Starting" or "Unavailable", "saved-link-connection");
                await delay(TimeSpan.FromSeconds(5), token);
            }
            Require(connected, "saved-link-connection");
            reply = await Read(client, HttpMethod.Post, path + "/groups/check", token);
        }
        Require(reply.Status == HttpStatusCode.OK, "group-access");
        JsonElement actualSaved = Array(reply.Value, "saved", "group-access");
        JsonElement available = Array(reply.Value, "available", "group-access");
        Require(Aliases(actualSaved, "group-access").SequenceEqual(saved) && available.GetArrayLength() > 0
            && actualSaved.EnumerateArray().Any(row => row.TryGetProperty("selectable", out var selectable)
                && selectable.ValueKind == JsonValueKind.True), "group-access");
        Require(await Status(client, account, path, token) == "Linked", "saved-link-identity");
        return available.GetArrayLength();
    }

    internal static async Task<Receipt> VerifyAsync(HttpClient client, Func<TimeSpan, CancellationToken, Task> delay,
        CancellationToken token)
    {
        Reply list = await Read(client, HttpMethod.Get, "/accounts", token);
        Require(list.Status == HttpStatusCode.OK && Text(list.Value,"environment") == "TEST"
            && Text(list.Value,"role") == "Sender" && list.Value.TryGetProperty("legacyGroupChecks",out var capability)
            && capability.ValueKind == JsonValueKind.False, "hosted-catalog-capability");
        JsonElement historical = Array(list.Value,"legacyAccounts","hosted-catalog-capability");
        string[] linked = Array(list.Value,"accounts","managed-account-selection").EnumerateArray()
            .Where(row => Text(row,"status") == "Linked")
            .Select(row => WhatsAppOnboarding.RequireAlias(Text(row,"alias"))).ToArray();
        // No public workflow alias input. If there are several saved links,
        // never choose an arbitrary one; use a separately bound private fixture.
        Require(linked.Length == 1, "managed-account-selection");
        string account = linked[0], path = "/accounts/" + Uri.EscapeDataString(account);
        Reply prior = await Read(client, HttpMethod.Get, path + "/groups", token);
        Require(prior.Status == HttpStatusCode.OK, "saved-aliases");
        string[] saved = Aliases(prior.Value,"saved-aliases");
        Require(saved.Length > 0, "saved-aliases");
        int before = await CheckGroups(client, account, path, saved, delay, token);

        // Exactly one named stop. A lost/503 receipt may mean submitted; only
        // status reads follow. A later Stopped before host shutdown is mandatory.
        long started = Stopwatch.GetTimestamp();
        Reply pause = await Read(client, HttpMethod.Post, path + "/pause", token, allowLostReply: true);
        Require(pause.Status == HttpStatusCode.ServiceUnavailable ||
            pause.Status == HttpStatusCode.OK && Text(pause.Value,"alias") == account
                && Text(pause.Value,"status") is "Pausing" or "Stopped", "pause-request");
        bool stopped = false;
        // Use the actual browser's four-minute acceptance boundary, not a
        // more generous diagnostic window that could hide another UI failure.
        for (int i = 0; i < 48 && Stopwatch.GetElapsedTime(started) < TimeSpan.FromMinutes(4); i++)
        {
            string current = await Status(client,account,path,token);
            if (current == "Stopped") { stopped = true; break; }
            if (current == "PauseUnconfirmed") throw new Unconfirmed("pause-not-confirmed");
            Require(current is "Pausing" or "Linked" or "Starting" or "Unavailable", "pause-state");
            await delay(TimeSpan.FromSeconds(5),token);
        }
        long elapsed = (long)Stopwatch.GetElapsedTime(started).TotalMilliseconds;
        Require(stopped && elapsed <= 240000, "pause-not-confirmed");
        int restored = await CheckGroups(client,account,path,saved,delay,token);
        Reply after = await Read(client,HttpMethod.Get,path + "/groups",token);
        Require(after.Status == HttpStatusCode.OK && Aliases(after.Value,"saved-aliases").SequenceEqual(saved), "saved-aliases");
        return new Receipt(1,"TEST",linked.Length,historical.GetArrayLength(),saved.Length,before,restored,elapsed,
            ConfirmedIndividualStopped:true, SameSavedLinkRestored:true, NoSend:true, NewQr:false,
            CatalogBindingsUnchanged:true, PauseSubmissions:1);
    }
}
