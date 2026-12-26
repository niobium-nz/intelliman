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
    internal const string GroupsCommand = "--onboarding-linked-test-groups";
    private const string FailurePrefix = "INTELLIMAN_LINKED_TEST_UNCONFIRMED ";
    internal const string ReceiptPrefix = "INTELLIMAN_LINKED_TEST_RECEIPT ";
    private const string Api = OnboardingEndpoint.Page + "/api";
    private const string Section = "Intelliman__WhatsAppOnboarding__";
    private const int Limit = 1024 * 1024;

    internal static bool ValidProfile(Func<string, string?> read, string expectedHost)
    {
        bool FalseOrAbsent(string name) => read(name) is null
            || bool.TryParse(read(name), out bool value) && !value;
        return string.Equals(read("Intelliman__Environment"), "TEST", StringComparison.OrdinalIgnoreCase)
            && read("Intelliman__Role") == "Dispatcher"
            && bool.TryParse(read("Intelliman__WhatsAppOnboarding__Enabled"), out bool enabled) && enabled
            && bool.TryParse(read(Section + "HostedAccess__Enabled"), out bool hosted) && hosted
            && HostedOperatorAccess.IsCanonicalHost(expectedHost)
            && read(Section + "HostedAccess__Host") == expectedHost
            && SessionOperator.IsSecret(read(Section + "OperatorKey") ?? "")
            && new[] { "Intelliman__Dispatch__Enabled", "Intelliman__Relay__Enabled",
                "Intelliman__WhatsApp__Runtime__Enabled", "Intelliman__Watchers__WhatsApp__Enabled",
                "Intelliman__Watchers__FacebookPage__Enabled", "Intelliman__SenderSignIn__Enabled",
                "Intelliman__OperatorProbe__Enabled" }.All(FalseOrAbsent);
    }

    internal static async Task<int> RunAsync(TextWriter output, CancellationToken token, string expectedHost, bool groupsOnly = false)
    {
        if (!ValidProfile(Environment.GetEnvironmentVariable, expectedHost))
        {
            await Failure(output, new Unconfirmed("profile"));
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
        deadline.CancelAfter(TimeSpan.FromMinutes(14));
        try
        {
            Receipt result = await VerifyAsync(client, Task.Delay, deadline.Token, groupsOnly);
            await output.WriteLineAsync(ReceiptPrefix + JsonSerializer.Serialize(result, JsonSerializerOptions.Web));
            return 0;
        }
        catch (Unconfirmed error)
        {
            await Failure(output,error);
            return 2;
        }
        catch (Exception error) when (error is HttpRequestException or OperationCanceledException or IOException
            or JsonException or InvalidOperationException or ArgumentException or OnboardingException)
        {
            await Failure(output,new Unconfirmed("transport-or-contract"));
            return 2;
        }
    }

    internal sealed record Receipt(int Schema, string Mode, string Environment, int ManagedLinkedAccounts, int HistoricalAccounts,
        int SavedAliases, int FirstEligibleGroups, int RestoredEligibleGroups, long PauseElapsedMilliseconds,
        bool ConfirmedIndividualStopped, bool SameSavedLinkRestored, bool SameSavedLinkVerified, bool NoSend, bool NewQr,
        bool CatalogBindingsUnchanged, int PauseSubmissions);

    internal sealed class Unconfirmed(string stage, int? http = null, int? saved = null,
        int? eligible = null, int? selectable = null, string? provider = null) : Exception("Linked TEST acceptance unconfirmed.")
    {
        internal string Stage { get; } = stage;
        internal int? HttpStatus { get; } = http;
        internal int? SavedAliases { get; } = saved;
        internal int? EligibleGroups { get; } = eligible;
        internal int? SelectableSavedAliases { get; } = selectable;
        internal string? ProviderCode { get; } = provider;
        internal int? InitialEligibleGroups { get; private set; }
        internal bool? ConfirmedIndividualStopped { get; private set; }
        internal int? PauseSubmissions { get; private set; }

        internal void ObserveStopped(int initial)
        {
            InitialEligibleGroups = initial;
            ConfirmedIndividualStopped = true;
            PauseSubmissions = 1;
        }
    }

    private static Task Failure(TextWriter output, Unconfirmed error) => output.WriteLineAsync(FailurePrefix
        + JsonSerializer.Serialize(new { error.Stage, error.HttpStatus, error.SavedAliases,
            error.EligibleGroups, error.SelectableSavedAliases, error.ProviderCode,
            error.InitialEligibleGroups, error.ConfirmedIndividualStopped, error.PauseSubmissions }, JsonSerializerOptions.Web));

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
        string phase, Func<TimeSpan, CancellationToken, Task> delay, CancellationToken token)
    {
        long started = Stopwatch.GetTimestamp();
        async Task<Reply> ReadGroups()
        {
            try { return await Read(client, HttpMethod.Post, path + "/groups/check", token); }
            catch (Exception error) when (error is HttpRequestException or IOException
                || error is OperationCanceledException && !token.IsCancellationRequested)
            { throw new Unconfirmed(phase + "-group-transport"); }
        }
        Reply reply = await ReadGroups();
        for (int i = 0; reply.Status == HttpStatusCode.ServiceUnavailable
            && Text(reply.Value,"code") == "groups-loading"; i++)
        {
            Require(i < 124 && Stopwatch.GetElapsedTime(started) < TimeSpan.FromSeconds(245), phase+"-group-load-timeout");
            // The real app owns one selected-account pending task. Polls never
            // repeat its start or membership operation.
            await delay(TimeSpan.FromSeconds(2),token);
            reply = await ReadGroups();
        }
        if (reply.Status == HttpStatusCode.ServiceUnavailable && Text(reply.Value,"code") == "account-starting")
        {
            // A terminal connecting response is followed by selected status
            // only, never another uncertain start. Read groups when linked.
            bool connected = false;
            for (int i = 0; i < 48 && Stopwatch.GetElapsedTime(started) < TimeSpan.FromSeconds(245); i++)
            {
                string status = await Status(client, account, path, token);
                if (status == "Linked") { connected = true; break; }
                Require(status is "Starting" or "Unavailable", phase+"-group-connection");
                await delay(TimeSpan.FromSeconds(5), token);
            }
            Require(connected, phase+"-group-connection");
            reply = await ReadGroups();
            for (int i = 0; reply.Status == HttpStatusCode.ServiceUnavailable
                && Text(reply.Value,"code") == "groups-loading"; i++)
            {
                Require(i < 124 && Stopwatch.GetElapsedTime(started) < TimeSpan.FromSeconds(245), phase+"-group-load-timeout");
                await delay(TimeSpan.FromSeconds(2),token);
                reply = await ReadGroups();
            }
        }
        if (reply.Status != HttpStatusCode.OK)
        {
            string? code=Text(reply.Value,"code");
            throw new Unconfirmed(phase+"-group-http",(int)reply.Status,provider:
                code is "group-provider-identity" or "group-provider-inventory-read" or "group-provider-count-read"
                    or "group-provider-contract" or "group-resume-state-read" or "group-resume-preflight"
                    or "group-resume-submission" or "group-resume-connection" or "group-resume-identity"
                    or "group-window-timeout" or "group-catalog-read" ? code : null);
        }
        JsonElement actualSaved = Array(reply.Value, "saved", phase+"-group-contract");
        JsonElement available = Array(reply.Value, "available", phase+"-group-contract");
        int count=actualSaved.GetArrayLength(), eligible=available.GetArrayLength();
        int selectable=actualSaved.EnumerateArray().Count(row => row.ValueKind == JsonValueKind.Object
            && row.TryGetProperty("selectable", out var slot) && slot.ValueKind == JsonValueKind.True);
        if (!Aliases(actualSaved, phase+"-group-contract").SequenceEqual(saved))
            throw new Unconfirmed(phase+"-group-aliases",200,count,eligible,selectable);
        if (eligible == 0) throw new Unconfirmed(phase+"-group-empty",200,count,eligible,selectable);
        if (selectable == 0) throw new Unconfirmed(phase+"-group-saved-unavailable",200,count,eligible,selectable);
        string verified = await Status(client, account, path, token);
        for (int i = 0; verified == "Unavailable" && i < 3
            && Stopwatch.GetElapsedTime(started) < TimeSpan.FromSeconds(245); i++)
        {
            await delay(TimeSpan.FromSeconds(5), token);
            verified = await Status(client, account, path, token);
        }
        Require(verified == "Linked", phase+"-group-identity");
        return eligible;
    }

    internal static async Task<Receipt> VerifyAsync(HttpClient client, Func<TimeSpan, CancellationToken, Task> delay,
        CancellationToken token, bool groupsOnly = false)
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
        int before = await CheckGroups(client, account, path, saved, "initial", delay, token);
        if (groupsOnly)
        {
            Reply readback=await Read(client,HttpMethod.Get,path+"/groups",token);
            Require(readback.Status==HttpStatusCode.OK && Aliases(readback.Value,"saved-aliases").SequenceEqual(saved),"saved-aliases");
            return new Receipt(2,"groups-only","TEST",linked.Length,historical.GetArrayLength(),saved.Length,before,0,0,
                ConfirmedIndividualStopped:false,SameSavedLinkRestored:false,SameSavedLinkVerified:true,NoSend:true,NewQr:false,
                CatalogBindingsUnchanged:true,PauseSubmissions:0);
        }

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
        int restored;
        try { restored = await CheckGroups(client,account,path,saved,"restored",delay,token); }
        catch (Unconfirmed error) { error.ObserveStopped(before); throw; }
        Reply after = await Read(client,HttpMethod.Get,path + "/groups",token);
        Require(after.Status == HttpStatusCode.OK && Aliases(after.Value,"saved-aliases").SequenceEqual(saved), "saved-aliases");
        return new Receipt(2,"full","TEST",linked.Length,historical.GetArrayLength(),saved.Length,before,restored,elapsed,
            ConfirmedIndividualStopped:true, SameSavedLinkRestored:true, SameSavedLinkVerified:true, NoSend:true, NewQr:false,
            CatalogBindingsUnchanged:true, PauseSubmissions:1);
    }
}
