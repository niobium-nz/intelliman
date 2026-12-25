using System.Globalization;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;

namespace Intelliman.Server.Onboarding;

internal sealed record RoutingDraftRecord(string DraftId, DeploymentEnvironment Environment, DateTimeOffset CreatedUtc,
    RoutingDraftRequest Draft);
internal sealed record RoutingDraftSummary(string DraftId, DateTimeOffset CreatedUtc, string SenderAccountAlias,
    int SourceCount, int RouteCount);

internal interface IRoutingDraftStore
{
    Task<RoutingDraftRecord?> ReadDraftAsync(string id, CancellationToken token);
    Task<IReadOnlyList<RoutingDraftRecord>> ListDraftsAsync(CancellationToken token);
    Task InsertDraftAsync(RoutingDraftRecord record, CancellationToken token);
}

internal static class RoutingDraftWire
{
    // The actual API will reuse these bounded typed logical contracts. Stored
    // values contain aliases/page settings, never provider addresses or secrets.
    internal const int MaximumJsonLength = 16 * 1024;
    internal static JsonSerializerOptions Options { get; } = new(JsonSerializerDefaults.Web)
    {
        PropertyNameCaseInsensitive = false,
        UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow,
        MaxDepth = 16,
        Converters =
        {
            new JsonStringEnumConverter<SourceKind>(allowIntegerValues: false),
            new JsonStringEnumConverter<DeploymentEnvironment>(allowIntegerValues: false)
        }
    };

    internal static string Json(RoutingDraftRequest draft)
    {
        string value = JsonSerializer.Serialize(draft, Options);
        if (value.Length > MaximumJsonLength) throw new OnboardingException(OnboardingProblem.Invalid);
        return value;
    }

    internal static RoutingDraftRequest Parse(string value)
    {
        if (value.Length is 0 or > MaximumJsonLength) throw new OnboardingException(OnboardingProblem.Unavailable);
        try
        {
            return JsonSerializer.Deserialize<RoutingDraftRequest>(value, Options)
                ?? throw new OnboardingException(OnboardingProblem.Unavailable);
        }
        catch (JsonException) { throw new OnboardingException(OnboardingProblem.Unavailable); }
    }

    internal static string Id(DeploymentEnvironment environment, RoutingDraftRequest normalized)
    {
        _ = Json(normalized);
        byte[] value = JsonSerializer.SerializeToUtf8Bytes(new { schema = 1, environment = environment.ToString(), draft = normalized }, Options);
        return "draft-" + Convert.ToHexStringLower(SHA256.HashData(value));
    }

    internal static string RequireId(string? id)
        => id is not null && Regex.IsMatch(id, @"\Adraft-[a-f0-9]{64}\z") ? id : throw new OnboardingException(OnboardingProblem.Invalid);

    internal static bool Valid(RoutingDraftRecord record, DeploymentEnvironment environment)
    {
        if (environment is not (DeploymentEnvironment.Test or DeploymentEnvironment.Prod)
            || record.Environment != environment || record.CreatedUtc == default || record.CreatedUtc.Offset != TimeSpan.Zero
            || record.Draft?.Sources is not { Count: > 0 } || record.Draft.Routes is null
            || record.Draft.Routes.Count != record.Draft.Sources.Count
            || record.Draft.Sources.Any(source => source is null)
            || record.Draft.Routes.Any(route => route is null || route.Destinations is not { Count: > 0 }
                || route.Destinations.Any(destination => destination is null)))
            return false;
        try { return record.DraftId == Id(environment, record.Draft); }
        catch (OnboardingException) { return false; }
    }

    internal static string Created(DateTimeOffset time) => time.ToString("O", CultureInfo.InvariantCulture);
    internal static DateTimeOffset ReadCreated(string value)
        => DateTimeOffset.TryParseExact(value, "O", CultureInfo.InvariantCulture, DateTimeStyles.None, out var time)
            && time.Offset == TimeSpan.Zero && time != default
            ? time : throw new OnboardingException(OnboardingProblem.Unavailable);
}

internal sealed record RoutingDraftChoices(IReadOnlyList<string> LinkedReaders, IReadOnlyList<string> PageBackends,
    IReadOnlyList<RoutingDraftRewriteProfile> RewriteProfiles);
internal interface IRoutingDraftCatalogReader
{
    Task<RoutingDraftCatalog> ReadAsync(RoutingDraftRequest input, CancellationToken token);
    Task<RoutingDraftChoices> ChoicesAsync(CancellationToken token);
    Task<IReadOnlyList<string>> ReaderGroupsAsync(string alias, CancellationToken token);
}

// This reader is attached to existing role-specific catalogs by the owning
// operator, not a browser or a provider. It never starts WAHA to list aliases.
internal sealed class RoutingDraftCatalogReader(DeploymentEnvironment environment, IOnboardingStore sender,
    IOnboardingStore? reader, bool preprocessingEnabled, IReadOnlyCollection<RoutingDraftRewriteProfile> rewriteProfiles)
    : IRoutingDraftCatalogReader
{
    public async Task<RoutingDraftChoices> ChoicesAsync(CancellationToken token)
    {
        IReadOnlyList<AccountBinding> accounts = reader is null ? [] : await reader.AccountsAsync(token);
        var linked = accounts.Where(a => a is { State: LinkState.Linked, Identity.Length: > 0 })
            .Select(a => a.Alias).OrderBy(a => a, StringComparer.Ordinal).ToArray();
        return new RoutingDraftChoices(linked, ["ScrapeCreatorsPublic", "LurkApiPublic"],
            preprocessingEnabled ? rewriteProfiles.OrderBy(p => p.ProfileId, StringComparer.Ordinal)
                .ThenBy(p => p.Version, StringComparer.Ordinal).ToArray() : []);
    }

    public async Task<IReadOnlyList<string>> ReaderGroupsAsync(string alias, CancellationToken token)
    {
        string selected = WhatsAppOnboarding.RequireAlias(alias);
        IOnboardingStore owner = reader ?? throw new OnboardingException(OnboardingProblem.Unavailable);
        if (await owner.AccountAsync(selected, token) is not { State: LinkState.Linked, Identity.Length: > 0 } account
            || account.Alias != selected)
            throw new OnboardingException(OnboardingProblem.Conflict);
        return (await owner.GroupsAsync(selected, token)).Select(g =>
        {
            if (g.AccountAlias != selected || WhatsAppOnboarding.RequireAlias(g.Alias) != g.Alias)
                throw new OnboardingException(OnboardingProblem.Unavailable);
            return g.Alias;
        }).OrderBy(a => a, StringComparer.Ordinal).ToArray();
    }

    public async Task<RoutingDraftCatalog> ReadAsync(RoutingDraftRequest input, CancellationToken token)
    {
        if (input.Sources is not { Count: > 0 } || input.Sources.Any(x => x is null || x.Kind is not (SourceKind.FacebookPage or SourceKind.WhatsApp))
            || input.Routes is null || input.Routes.Count != input.Sources.Count)
            throw new OnboardingException(OnboardingProblem.Invalid);
        string senderAlias = WhatsAppOnboarding.RequireAlias(input.SenderAccountAlias);
        AccountBinding? active = await sender.AccountAsync(senderAlias, token);
        if (active is not { State: LinkState.Linked, Identity.Length: > 0 } || active.Alias != senderAlias)
            throw new OnboardingException(OnboardingProblem.Conflict);
        IReadOnlyList<GroupBinding> senderGroups = await sender.GroupsAsync(senderAlias, token);
        string[] readerAliases = input.Sources.Where(s => s.Kind == SourceKind.WhatsApp)
            .Select(s => WhatsAppOnboarding.RequireAlias(s.AccountAlias)).Distinct(StringComparer.Ordinal).ToArray();
        List<GroupBinding> readerGroups = [];
        List<AccountBinding> readerAccounts = [];
        if (readerAliases.Length > 0 && reader is null) throw new OnboardingException(OnboardingProblem.Unavailable);
        foreach (string alias in readerAliases)
        {
            IOnboardingStore owner = reader ?? throw new OnboardingException(OnboardingProblem.Unavailable);
            AccountBinding? selected = await owner.AccountAsync(alias, token);
            if (selected is not { State: LinkState.Linked, Identity.Length: > 0 } || selected.Alias != alias)
                throw new OnboardingException(OnboardingProblem.Conflict);
            readerAccounts.Add(selected);
            readerGroups.AddRange(await owner.GroupsAsync(alias, token));
        }
        return new RoutingDraftCatalog(environment, [senderAlias], readerAliases, senderGroups, readerGroups.AsReadOnly(),
            preprocessingEnabled, rewriteProfiles, active, readerAccounts.AsReadOnly());
    }
}

internal sealed class RoutingDraftService(DeploymentEnvironment environment, IRoutingDraftCatalogReader catalog,
    IRoutingDraftStore store, TimeProvider clock)
{
    internal Task<RoutingDraftChoices> ChoicesAsync(CancellationToken token) => catalog.ChoicesAsync(token);
    internal Task<IReadOnlyList<string>> ReaderGroupsAsync(string alias, CancellationToken token) => catalog.ReaderGroupsAsync(alias, token);

    internal async Task<RoutingDraftRequest> PreviewAsync(RoutingDraftRequest input, CancellationToken token)
    {
        _ = RoutingDraftWire.Json(input);
        RoutingDraftCatalog snapshot = await catalog.ReadAsync(input, token);
        try
        {
            var normalized = RoutingDraftValidator.Validate(input, environment, snapshot);
            _ = RoutingDraftWire.Json(normalized);
            return normalized;
        }
        catch (Exception error) when (error is ArgumentException or InvalidOperationException or NotSupportedException)
        {
            throw new OnboardingException(OnboardingProblem.Invalid);
        }
    }

    // The stable draft identity is distinct from a later activated routing
    // revision. Retries/concurrent saves of the same logical input never
    // create another draft or repeat an uncertain write.
    internal async Task<RoutingDraftRecord> SaveAsync(RoutingDraftRequest input, CancellationToken token)
    {
        RoutingDraftRequest normalized = await PreviewAsync(input, token);
        string id = RoutingDraftWire.Id(environment, normalized);
        if (await store.ReadDraftAsync(id, token) is { } previous) return RequireSame(previous, id);
        var record = new RoutingDraftRecord(id, environment, clock.GetUtcNow(), normalized);
        try
        {
            await store.InsertDraftAsync(record, token);
        }
        catch (OnboardingException error) when (error.Problem is OnboardingProblem.Conflict or OnboardingProblem.Unavailable)
        {
            if (await store.ReadDraftAsync(id, token) is { } reconciled) return RequireSame(reconciled, id);
            throw;
        }
        RoutingDraftRecord? confirmed = await store.ReadDraftAsync(id, token);
        return confirmed is not null ? RequireSame(confirmed, id) : throw new OnboardingException(OnboardingProblem.Unavailable);
    }

    internal async Task<RoutingDraftRecord> GetAsync(string id, CancellationToken token)
    {
        string key = RoutingDraftWire.RequireId(id);
        RoutingDraftRecord? record = await store.ReadDraftAsync(key, token);
        return record is null ? throw new OnboardingException(OnboardingProblem.Missing) : RequireSame(record, key);
    }

    internal async Task<IReadOnlyList<RoutingDraftSummary>> ListAsync(CancellationToken token)
        => (await store.ListDraftsAsync(token)).Select(record => RequireSame(record, record.DraftId))
            .OrderByDescending(record => record.CreatedUtc).ThenBy(record => record.DraftId, StringComparer.Ordinal)
            .Select(record => new RoutingDraftSummary(record.DraftId, record.CreatedUtc, record.Draft.SenderAccountAlias,
                record.Draft.Sources.Count, record.Draft.Routes.Count)).ToArray();

    private RoutingDraftRecord RequireSame(RoutingDraftRecord record, string id)
        => record.DraftId == id && RoutingDraftWire.Valid(record, environment)
            ? record : throw new OnboardingException(OnboardingProblem.Unavailable);
}
