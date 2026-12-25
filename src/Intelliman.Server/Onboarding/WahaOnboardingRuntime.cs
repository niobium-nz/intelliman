using System.Net;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace Intelliman.Server.Onboarding;

// Dedicated loopback service only: the onboarding WAHA instance has its own
// environment/role-scoped key and auth mount, no message hooks, and is never
// the existing default reader/sender runtime (ports 3000/3001).
internal sealed partial class WahaOnboardingRuntime : IOnboardingRuntime, IDisposable
{
    internal const int DedicatedPort = 3108;
    private const int MaxJson = 4 * 1024 * 1024;
    private const int MaxPng = 256 * 1024;
    private const int MaxGroups = 2000;
    private const int MaxParticipants = 1500;
    private readonly HttpClient client;
    private readonly Uri origin;
    private readonly string key;

    internal WahaOnboardingRuntime(string apiKey, int privatePort)
        : this(apiKey, privatePort, null) { }

    // Fixture-only handler has no network transport. Production always owns its handler.
    internal WahaOnboardingRuntime(string apiKey, int privatePort, HttpMessageHandler? fixture)
    {
        if (privatePort != DedicatedPort || apiKey.Length is < 32 or > 128
            || apiKey.Any(c => c is < '!' or > '~'))
        {
            throw new OnboardingException(OnboardingProblem.Invalid);
        }

        origin = new Uri($"http://127.0.0.1:{DedicatedPort}/");
        key = apiKey;
        client = new HttpClient(fixture ?? new SocketsHttpHandler
        {
            UseProxy = false, UseCookies = false, AllowAutoRedirect = false,
            ConnectTimeout = TimeSpan.FromSeconds(3)
        }) { Timeout = Timeout.InfiniteTimeSpan };
    }

    public void Dispose() => client.Dispose();

    public async Task<RuntimeAccount> ReadAsync(string slot, CancellationToken token)
    {
        RequireSlot(slot);
        await VerifyAsync(token);
        return await ReadAccountAsync(slot, token);
    }

    public async Task<RuntimeAccount> ReadPauseStatusAsync(string slot, CancellationToken token)
    {
        RequireSlot(slot);
        await VerifyAsync(token);
        // Only the background named-pause read gets the longer budget.
        // Ordinary requests keep their short client/bridge deadline.
        return await ReadAccountAsync(slot, token, TimeSpan.FromSeconds(100));
    }

    public async Task<RuntimeAccount> ReadGroupStatusAsync(string slot, CancellationToken token)
    {
        RequireSlot(slot);
        await VerifyAsync(token, TimeSpan.FromSeconds(35));
        return await ReadAccountAsync(slot, token, TimeSpan.FromSeconds(100), TimeSpan.FromSeconds(35));
    }

    public async Task<GroupResumeResult> StartExistingForGroupsAsync(string slot, CancellationToken token)
    {
        RequireSlot(slot);
        RuntimeState current;
        try
        {
            await VerifyAsync(token, TimeSpan.FromSeconds(35));
            current = await StateAsync(slot, token, TimeSpan.FromSeconds(100));
        }
        catch (OnboardingException)
        {
            // Before the POST: no start was attempted.
            throw new OnboardingException(OnboardingProblem.GroupResumePreflight);
        }
        if (current is RuntimeState.Working or RuntimeState.Starting) return GroupResumeResult.AlreadyConnecting;
        if (current != RuntimeState.Stopped) throw new OnboardingException(OnboardingProblem.GroupResumeIdentity);
        try
        {
            // This is the one selected existing slot, no new session or QR.
            // Give the native manager time to answer; response loss still
            // requires read-only reconciliation rather than another POST.
            await LifecycleAsync($"api/sessions/{slot}/start", token, TimeSpan.FromSeconds(45));
            return GroupResumeResult.Submitted;
        }
        catch (Exception error) when (error is OnboardingException or HttpRequestException or IOException
            || error is OperationCanceledException && !token.IsCancellationRequested)
        {
            return GroupResumeResult.Unconfirmed;
        }
    }

    public async Task StartNewAsync(string slot, CancellationToken token)
    {
        RequireSlot(slot);
        await VerifyAsync(token);
        if (await StateAsync(slot, token) != RuntimeState.Missing)
        {
            throw new OnboardingException(OnboardingProblem.Conflict);
        }

        using var content = JsonContent.Create(new
        {
            name = slot, start = false,
            config = new { noweb = new { store = new { enabled = false } }, webhooks = Array.Empty<object>() }
        });
        using JsonDocument created = await JsonAsync("api/sessions", token, content);
        if (CheckedState(created.RootElement, slot) != RuntimeState.Stopped)
        {
            throw Unavailable();
        }

        await StartStoppedAsync(slot, token);
    }

    public async Task StartExistingAsync(string slot, CancellationToken token)
    {
        RequireSlot(slot);
        await VerifyAsync(token);
        await StartStoppedAsync(slot, token);
    }

    public async Task StopAsync(string slot, CancellationToken token)
    {
        RequireSlot(slot);
        await VerifyAsync(token);
        RuntimeState state = await StateAsync(slot, token);
        if (state == RuntimeState.Working)
        {
            // The phone might have scanned during cancellation. Reconcile the link.
            throw new OnboardingException(OnboardingProblem.Conflict);
        }

        if (state is not (RuntimeState.Stopped or RuntimeState.Missing))
        {
            await LifecycleAsync($"api/sessions/{slot}/stop", token);
        }
    }

    public async Task PauseLinkedAsync(string slot, string expectedIdentity, CancellationToken token)
    {
        RequireSlot(slot);
        await VerifyAsync(token);
        RuntimeAccount current = await ReadAccountAsync(slot, token);
        if (current.State != RuntimeState.Working || current.Identity != expectedIdentity)
        {
            throw new OnboardingException(OnboardingProblem.Conflict);
        }

        // The provider has its own 30s manager limit. Let the one
        // background named pause observe that response rather than cancel it
        // at the ordinary 12s request budget. Response success or failure
        // still requires separate exact state readback.
        await LifecycleAsync($"api/sessions/{slot}/stop", token, TimeSpan.FromSeconds(35));
    }

    public async Task<byte[]> QrAsync(string slot, CancellationToken token)
    {
        RequireSlot(slot);
        await VerifyAsync(token);
        if (await StateAsync(slot, token) != RuntimeState.ScanQrCode)
        {
            throw new OnboardingException(OnboardingProblem.Conflict);
        }

        byte[] image = (await FetchAsync($"api/{slot}/auth/qr", "image/png", MaxPng, token)).Body;
        if (image.Length <= 8 || !image.AsSpan(0, 8).SequenceEqual(
            new byte[] { 137, 80, 78, 71, 13, 10, 26, 10 }))
        {
            throw Unavailable();
        }

        return image;
    }

    public Task<IReadOnlyList<RuntimeGroup>> EligibleGroupsAsync(string slot, CancellationToken token)
        => ReadGroupInventoryAsync(slot, token, null);

    public Task<IReadOnlyList<RuntimeGroup>> ReadSlowGroupsAsync(string slot, CancellationToken token)
        => ReadGroupInventoryAsync(slot, token, TimeSpan.FromSeconds(35));

    private async Task<IReadOnlyList<RuntimeGroup>> ReadGroupInventoryAsync(string slot, CancellationToken token, TimeSpan? budget)
    {
        RequireSlot(slot);
        // Only the background group path exposes a coarse diagnostic category.
        // No provider response, identity, address, or group name is included.
        OnboardingProblem stage = OnboardingProblem.GroupIdentityUnavailable;
        try
        {
            await VerifyAsync(token, budget);
            AccountIdentity before = await WorkingIdentityAsync(slot, token, budget);
            // The exact NOWEB pin with history storage disabled returns a complete
            // address-keyed map without limit/offset. Independently check its count.
            stage = OnboardingProblem.GroupInventoryRead;
            using JsonDocument groups = await JsonAsync($"api/{slot}/groups", token, budget: budget);
            stage = OnboardingProblem.GroupCountRead;
            using JsonDocument count = await JsonAsync($"api/{slot}/groups/count", token, budget: budget);
            stage = OnboardingProblem.GroupIdentityUnavailable;
            AccountIdentity after = await WorkingIdentityAsync(slot, token, budget);
            if (before != after)
                throw new OnboardingException(OnboardingProblem.Conflict);

            stage = OnboardingProblem.GroupInventoryContract;
            return FilterGroups(groups.RootElement, count.RootElement, before);
        }
        catch (OnboardingException error) when (budget is not null && error.Problem == OnboardingProblem.Unavailable)
        { throw new OnboardingException(stage); }
    }

    private async Task VerifyAsync(CancellationToken token, TimeSpan? budget = null)
    {
        using JsonDocument data = await JsonAsync("api/version", token, budget: budget);
        if (Text(data.RootElement, "version") != "2026.11.1" || Text(data.RootElement, "engine") != "NOWEB")
        {
            throw Unavailable();
        }
    }

    private async Task StartStoppedAsync(string slot, CancellationToken token)
    {
        if (await StateAsync(slot, token) != RuntimeState.Stopped)
        {
            throw new OnboardingException(OnboardingProblem.Conflict);
        }

        await LifecycleAsync($"api/sessions/{slot}/start", token);
    }

    private async Task LifecycleAsync(string path, CancellationToken token, TimeSpan? budget = null)
    {
        using var content = JsonContent.Create(new { });
        await FetchAsync(path, null, 65536, token, content, budget: budget);
    }

    private async Task<RuntimeAccount> ReadAccountAsync(string slot, CancellationToken token, TimeSpan? budget = null,
        TimeSpan? identityBudget = null)
    {
        RuntimeState state = await StateAsync(slot, token, budget);
        if (state != RuntimeState.Working)
        {
            return new RuntimeAccount(state, null);
        }

        AccountIdentity account = await IdentityAsync(slot, token, identityBudget);
        return new RuntimeAccount(RuntimeState.Working, account.Primary);
    }

    private async Task<AccountIdentity> WorkingIdentityAsync(string slot, CancellationToken token, TimeSpan? budget = null)
    {
        if (await StateAsync(slot, token, budget) != RuntimeState.Working)
        {
            throw Unavailable();
        }

        return await IdentityAsync(slot, token, budget);
    }

    private async Task<AccountIdentity> IdentityAsync(string slot, CancellationToken token, TimeSpan? budget = null)
    {
        using JsonDocument data = await JsonAsync($"api/sessions/{slot}/me", token, budget: budget);
        return Identity(data.RootElement);
    }

    private static AccountIdentity Identity(JsonElement info)
    {
        string primary = Normalize(Text(info, "id")) ?? throw Unavailable();
        JsonElement extra = Field(info, "lid");
        string? lid = Normalize(Text(info, "lid"));
        if (extra.ValueKind is not (JsonValueKind.Undefined or JsonValueKind.Null)
            && (lid is null || !lid.EndsWith("@lid", StringComparison.Ordinal)))
        {
            throw Unavailable();
        }

        return new AccountIdentity(primary, lid == primary ? null : lid);
    }

    private async Task<RuntimeState> StateAsync(string slot, CancellationToken token, TimeSpan? budget = null)
    {
        (bool missing, byte[] content) = await FetchAsync($"api/sessions/{slot}", "application/json",
            MaxJson, token, allowMissing: true, budget: budget);
        if (missing)
        {
            return RuntimeState.Missing;
        }

        using JsonDocument state = Parse(content);
        RuntimeState result = CheckedState(state.RootElement, slot);
        JsonElement settings = Field(state.RootElement, "config");
        JsonElement hooks = Field(settings, "webhooks");
        if (Field(Field(Field(settings, "noweb"), "store"), "enabled").ValueKind != JsonValueKind.False
            || (hooks.ValueKind is not (JsonValueKind.Undefined or JsonValueKind.Null)
                && (hooks.ValueKind != JsonValueKind.Array || hooks.GetArrayLength() != 0)))
        {
            throw Unavailable();
        }

        return result;
    }

    private static RuntimeState CheckedState(JsonElement state, string slot)
    {
        if (Text(state, "name") != slot)
        {
            throw Unavailable();
        }

        return Text(state, "status") switch
        {
            "STOPPED" => RuntimeState.Stopped,
            "STARTING" => RuntimeState.Starting,
            "SCAN_QR_CODE" => RuntimeState.ScanQrCode,
            "WORKING" => RuntimeState.Working,
            "FAILED" => RuntimeState.Failed,
            _ => throw Unavailable()
        };
    }

    internal static LegacyLiveGroupSnapshot ParseOwnedLegacyInventory(byte[] payload)
    {
        using JsonDocument document = Parse(payload);
        JsonElement root = document.RootElement;
        AccountIdentity owner = Identity(Field(root, "account"));
        return new LegacyLiveGroupSnapshot(owner.Primary,
            FilterGroups(Field(root, "groups"), Field(root, "count"), owner));
    }

    private static IReadOnlyList<RuntimeGroup> FilterGroups(JsonElement groups, JsonElement count,
        AccountIdentity identity)
    {
        if (groups.ValueKind != JsonValueKind.Object || Integer(Field(count, "count")) is not long expected
            || expected is < 0 or > MaxGroups)
        {
            throw Unavailable();
        }

        HashSet<string> seen = new(StringComparer.Ordinal);
        List<(RuntimeGroup Group, bool Eligible)> candidates = [];
        foreach (JsonProperty row in groups.EnumerateObject())
        {
            if (seen.Count >= MaxGroups || !seen.Add(row.Name) || row.Value.ValueKind != JsonValueKind.Object
                || Text(row.Value, "id") != row.Name)
            {
                throw Unavailable();
            }

            if (!GroupPattern().IsMatch(row.Name))
            {
                continue;
            }

            string? label = Text(row.Value, "subject");
            JsonElement members = Field(row.Value, "participants");
            if (label is null || label.Length is < 1 or > 256 || label.Any(IsUnsafeLabel)
                || string.IsNullOrWhiteSpace(label) || members.ValueKind != JsonValueKind.Array
                || members.GetArrayLength() is < 1 or > MaxParticipants)
            {
                continue;
            }

            long? creation = Integer(Field(row.Value, "creation"));
            var item = new RuntimeGroup(row.Name, label.Trim().Normalize(NormalizationForm.FormC),
                members.GetArrayLength(), creation is > 0 and <= 253402300799 ? creation : null);
            bool eligible = Ordinary(row.Value, "isCommunity") && Ordinary(row.Value, "isCommunityAnnounce")
                && CanPost(row.Value, members, identity);
            candidates.Add((item, eligible));
        }

        if (seen.Count != expected)
        {
            throw Unavailable();
        }

        return candidates.GroupBy(x => (x.Group.Label, x.Group.MemberCount, x.Group.CreatedAt))
            .Where(g => g.Count() == 1 && g.Single().Eligible)
            .Select(g => g.Single().Group).OrderBy(x => x.Label, StringComparer.Ordinal).ToArray();
    }

    private static bool Ordinary(JsonElement group, string property)
        => Field(group, property).ValueKind is JsonValueKind.Undefined or JsonValueKind.False;

    private static bool CanPost(JsonElement group, JsonElement members, AccountIdentity identity)
    {
        var unique = new HashSet<string>(StringComparer.Ordinal);
        int self = 0;
        bool admin = false;
        foreach (JsonElement participant in members.EnumerateArray())
        {
            string[] ids = new[] { "id", "phoneNumber", "lid" }
                .Select(name => Normalize(Text(participant, name))).OfType<string>()
                .Distinct(StringComparer.Ordinal).ToArray();
            if (ids.Length == 0 || ids.Any(id => !unique.Add(id)))
            {
                return false;
            }

            if (ids.Contains(identity.Primary) || (identity.Lid is not null && ids.Contains(identity.Lid)))
            {
                self++;
                admin = Text(participant, "admin") is "admin" or "superadmin"
                    || Field(participant, "isAdmin").ValueKind == JsonValueKind.True
                    || Field(participant, "isSuperAdmin").ValueKind == JsonValueKind.True;
            }
        }

        return self == 1 && (Field(group, "announce").ValueKind switch
        {
            JsonValueKind.False => true,
            JsonValueKind.True => admin,
            _ => false
        });
    }

    private static bool IsUnsafeLabel(char c)
        => char.IsControl(c) || c is '\u061c' or '\u200e' or '\u200f'
            or >= '\u202a' and <= '\u202e' or >= '\u2066' and <= '\u2069';

    private static string? Normalize(string? id)
        => id is not null && AccountPattern().IsMatch(id)
            ? id.Replace("@s.whatsapp.net", "@c.us", StringComparison.Ordinal) : null;

    private static void RequireSlot(string slot)
    {
        if (slot is null || !SlotPattern().IsMatch(slot))
        {
            throw new OnboardingException(OnboardingProblem.Invalid);
        }
    }

    [GeneratedRegex(@"\Aim-[a-f0-9]{32}\z")]
    private static partial Regex SlotPattern();

    [GeneratedRegex(@"\A[0-9]{1,32}@(c\.us|s\.whatsapp\.net|lid)\z")]
    private static partial Regex AccountPattern();

    [GeneratedRegex(@"\A[0-9]{1,32}(-[0-9]{1,32})?@g\.us\z")]
    private static partial Regex GroupPattern();

    private async Task<JsonDocument> JsonAsync(string path, CancellationToken token, HttpContent? post = null, TimeSpan? budget = null)
        => Parse((await FetchAsync(path, "application/json", MaxJson, token, post, budget: budget)).Body);

    private static JsonDocument Parse(byte[] content)
    {
        try { return JsonDocument.Parse(content, new JsonDocumentOptions { MaxDepth = 32 }); }
        catch (JsonException) { throw Unavailable(); }
    }

    private static JsonElement Field(JsonElement parent, string name)
    {
        if (parent.ValueKind != JsonValueKind.Object)
        {
            return default;
        }

        JsonElement found = default;
        foreach (JsonProperty field in parent.EnumerateObject())
        {
            if (field.NameEquals(name))
            {
                if (found.ValueKind != JsonValueKind.Undefined)
                {
                    throw Unavailable();
                }

                found = field.Value;
            }
        }

        return found;
    }

    private static string? Text(JsonElement parent, string name)
        => Field(parent, name) is { ValueKind: JsonValueKind.String } value ? value.GetString() : null;

    private static long? Integer(JsonElement value)
        => value.ValueKind == JsonValueKind.Number && value.TryGetInt64(out long number) ? number : null;

    private async Task<(bool Missing, byte[] Body)> FetchAsync(string path, string? contentType, int limit,
        CancellationToken token, HttpContent? post = null, bool allowMissing = false, TimeSpan? budget = null)
    {
        using var deadline = CancellationTokenSource.CreateLinkedTokenSource(token);
        deadline.CancelAfter(budget ?? TimeSpan.FromSeconds(12));
        using var request = new HttpRequestMessage(post is null ? HttpMethod.Get : HttpMethod.Post,
            new Uri(origin, path)) { Content = post };
        request.Headers.Add("X-Api-Key", key);
        if (contentType is not null)
        {
            request.Headers.Accept.ParseAdd(contentType);
        }

        try
        {
            using HttpResponseMessage response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead,
                deadline.Token);
            if (allowMissing && response.StatusCode == HttpStatusCode.NotFound)
            {
                return (true, []);
            }

            if (response.StatusCode == HttpStatusCode.Conflict)
            {
                throw new OnboardingException(OnboardingProblem.Conflict);
            }

            if (!response.IsSuccessStatusCode || response.Content.Headers.ContentLength > limit
                || (contentType is not null && !string.Equals(response.Content.Headers.ContentType?.MediaType,
                    contentType, StringComparison.OrdinalIgnoreCase)))
            {
                throw Unavailable();
            }

            await using Stream body = await response.Content.ReadAsStreamAsync(deadline.Token);
            using var sink = new MemoryStream();
            var buffer = new byte[8192];
            int size;
            while ((size = await body.ReadAsync(buffer, deadline.Token)) != 0)
            {
                if (sink.Length + size > limit)
                {
                    throw Unavailable();
                }

                sink.Write(buffer, 0, size);
            }

            return (false, sink.ToArray());
        }
        catch (Exception error) when (error is HttpRequestException or IOException
            || error is OperationCanceledException && !token.IsCancellationRequested)
        {
            throw Unavailable();
        }
    }

    private static OnboardingException Unavailable() => new(OnboardingProblem.Unavailable);

    private sealed record AccountIdentity(string Primary, string? Lid);
}
