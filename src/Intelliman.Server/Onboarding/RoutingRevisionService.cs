using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;

namespace Intelliman.Server.Onboarding;

// Private, environment-owned saved catalog data, not an activation request or
// proof of current provider membership.
internal sealed record PreparedAccount(string AccountAlias, string Slot, string AccountFingerprint);
internal sealed record PreparedRoutingPayload(PreparedAccount Sender, IReadOnlyList<PreparedAccount> Readers,
    SortedDictionary<string, string> SenderGroups, SortedDictionary<string, string> WorkerSettings);
internal sealed record PreparedRoutingRevision(string Revision, string DraftId, DeploymentEnvironment Environment,
    DateTimeOffset CreatedUtc, PreparedRoutingPayload Payload);
internal sealed record PreparedRoutingSummary(string Revision, string DraftId, DeploymentEnvironment Environment,
    DateTimeOffset CreatedUtc, string State);

internal interface IRoutingRevisionStore
{
    Task<PreparedRoutingRevision?> ReadRevisionAsync(string revision, CancellationToken token);
    Task InsertRevisionAsync(PreparedRoutingRevision record, CancellationToken token);
}

internal static class PreparedRoutingWire
{
    internal const int MaximumJsonLength = 24 * 1024;
    internal static string Json(PreparedRoutingPayload payload)
    {
        if (!ValidPayload(payload)) throw new OnboardingException(OnboardingProblem.Invalid);
        PreparedRoutingPayload canonical = payload with
        {
            SenderGroups = new SortedDictionary<string, string>(payload.SenderGroups, StringComparer.Ordinal),
            WorkerSettings = new SortedDictionary<string, string>(payload.WorkerSettings, StringComparer.Ordinal)
        };
        string json = JsonSerializer.Serialize(canonical, RoutingDraftWire.Options);
        if (json.Length > MaximumJsonLength) throw new OnboardingException(OnboardingProblem.Invalid);
        return json;
    }

    internal static PreparedRoutingPayload Parse(string json)
    {
        if (json.Length is 0 or > MaximumJsonLength) throw new OnboardingException(OnboardingProblem.Unavailable);
        try
        {
            PreparedRoutingPayload value = JsonSerializer.Deserialize<PreparedRoutingPayload>(json, RoutingDraftWire.Options)
                ?? throw new OnboardingException(OnboardingProblem.Unavailable);
            if (Json(value) != json) throw new OnboardingException(OnboardingProblem.Unavailable);
            return value;
        }
        catch (JsonException) { throw new OnboardingException(OnboardingProblem.Unavailable); }
        catch (OnboardingException) { throw new OnboardingException(OnboardingProblem.Unavailable); }
    }

    internal static string Id(DeploymentEnvironment environment, string draftId, PreparedRoutingPayload payload)
    {
        if (environment is not (DeploymentEnvironment.Test or DeploymentEnvironment.Prod))
            throw new OnboardingException(OnboardingProblem.Invalid);
        _ = RoutingDraftWire.RequireId(draftId);
        string content = Json(payload);
        // Define the digest over length-bounded UTF-8 wire bytes with an
        // unambiguous domain, environment and validated draft ID. A deployment
        // reader in another language can verify the exact saved PayloadJson
        // without reconstructing .NET JSON escaping.
        byte[] bytes = Encoding.UTF8.GetBytes("intelliman/prepared-routing/v1\n" + environment + "\n" + draftId + "\n" + content);
        return "r-" + Convert.ToHexStringLower(SHA256.HashData(bytes));
    }

    internal static string RequireId(string? id)
        => id is not null && Regex.IsMatch(id, @"\Ar-[a-f0-9]{64}\z")
            ? id : throw new OnboardingException(OnboardingProblem.Invalid);

    internal static bool Valid(PreparedRoutingRevision value, DeploymentEnvironment environment)
    {
        try
        {
            return value.Environment == environment && value.CreatedUtc != default && value.CreatedUtc.Offset == TimeSpan.Zero
                && value.Revision == Id(environment, value.DraftId, value.Payload);
        }
        catch (OnboardingException) { return false; }
    }

    internal static PreparedAccount Account(AccountBinding? account, string alias)
    {
        if (account is not { State: LinkState.Linked, Identity.Length: > 0 } || account.Alias != alias)
            throw new OnboardingException(OnboardingProblem.Conflict);
        var value = new PreparedAccount(account.Alias, account.Slot,
            Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(account.Identity))));
        return ValidAccount(value) ? value : throw new OnboardingException(OnboardingProblem.Unavailable);
    }

    private static bool ValidAccount(PreparedAccount? account)
        => account is not null && account.AccountAlias is not null &&
            Regex.IsMatch(account.AccountAlias, @"\A[a-z0-9][a-z0-9._-]{0,63}\z")
            && account.Slot is not null && Regex.IsMatch(account.Slot, @"\Aim-[a-f0-9]{32}\z")
            && account.AccountFingerprint is not null && Regex.IsMatch(account.AccountFingerprint, @"\A[a-f0-9]{64}\z");

    private static bool ValidPayload(PreparedRoutingPayload? value)
    {
        if (value is null || !ValidAccount(value.Sender) || value.Readers is null || value.Readers.Any(x => !ValidAccount(x))
            || value.Readers.Select(x => x.AccountAlias).Distinct(StringComparer.Ordinal).Count() != value.Readers.Count
            || value.SenderGroups is not { Count: > 0 } || value.WorkerSettings is not { Count: > 0 })
            return false;
        return value.SenderGroups.All(x => Regex.IsMatch(x.Key, @"\A[a-z0-9][a-z0-9._-]{0,63}\z")
                && x.Value is not null && Regex.IsMatch(x.Value, @"\A[0-9]{1,32}(-[0-9]{1,32})?@g\.us\z"))
            && value.SenderGroups.Values.Distinct(StringComparer.Ordinal).Count() == value.SenderGroups.Count
            && value.WorkerSettings.All(x => x.Value is not null && AllowedSetting(x.Key));
    }

    // Keep this contract limited to the source/route values produced by the
    // validator. Runtime credentials and activation switches belong elsewhere.
    private static bool AllowedSetting(string name)
    {
        const string alias = "[a-z0-9._-]{1,128}";
        return name is "Watchers:FacebookPage:Backend" or "Watchers:FacebookPage:Polling:IntervalSeconds"
            or "Watchers:FacebookPage:Polling:TimeoutSeconds" or "Watchers:FacebookPage:Polling:BatchLimit"
            || Regex.IsMatch(name, @"\AWatchers:FacebookPage:Sources:" + alias + @":(PageId|WatchStartUtc|Url|IntervalSeconds)\z")
            || Regex.IsMatch(name, @"\AWatchers:WhatsApp:Sources:" + alias + @":(AccountAlias|GroupId)\z")
            || Regex.IsMatch(name, @"\ARoutes:(FacebookPage|WhatsApp):" + alias +
                @":(SourceId|NextHop:(Kind|Queue)|Preprocess:(ProfileId|ProfileVersion)|(NextHop|Preprocess):Destinations:[0-9]+:(AccountAlias|GroupAlias))\z");
    }
}

internal sealed class RoutingRevisionService(DeploymentEnvironment environment, RoutingDraftService drafts,
    IRoutingDraftCatalogReader catalog, IRoutingRevisionStore store, TimeProvider clock)
{
    internal async Task<PreparedRoutingSummary> PrepareAsync(string id, CancellationToken token)
    {
        RoutingDraftRecord draft = await drafts.GetAsync(id, token);
        RoutingDraftCatalog current = await catalog.ReadAsync(draft.Draft, token);
        RoutingDraftProjection projected;
        try
        {
            projected = RoutingDraftValidator.Project(draft.Draft, environment, current);
        }
        catch (Exception error) when (error is ArgumentException or InvalidOperationException or NotSupportedException)
        {
            throw new OnboardingException(OnboardingProblem.Conflict);
        }
        if (RoutingDraftWire.Id(environment, projected.Draft) != draft.DraftId)
            throw new OnboardingException(OnboardingProblem.Conflict);
        PreparedAccount sender = PreparedRoutingWire.Account(current.SenderAccount, projected.Draft.SenderAccountAlias);
        string[] required = projected.Draft.Sources.Where(x => x.Kind == SourceKind.WhatsApp)
            .Select(x => x.AccountAlias!).Distinct(StringComparer.Ordinal).OrderBy(x => x, StringComparer.Ordinal).ToArray();
        var readers = new List<PreparedAccount>();
        foreach (string alias in required)
        {
            var matches = current.ReaderAccounts?.Where(x => x.Alias == alias).Take(2).ToArray();
            if (matches is not { Length: 1 }) throw new OnboardingException(OnboardingProblem.Conflict);
            readers.Add(PreparedRoutingWire.Account(matches[0], alias));
        }
        var payload = new PreparedRoutingPayload(sender, readers.AsReadOnly(), projected.SenderGroups, projected.WorkerSettings);
        string revision = PreparedRoutingWire.Id(environment, draft.DraftId, payload);
        if (await store.ReadRevisionAsync(revision, token) is { } previous)
            return Summary(RequireSame(previous, revision, draft.DraftId));

        var record = new PreparedRoutingRevision(revision, draft.DraftId, environment, clock.GetUtcNow(), payload);
        try { await store.InsertRevisionAsync(record, token); }
        catch (OnboardingException error) when (error.Problem is OnboardingProblem.Conflict or OnboardingProblem.Unavailable)
        {
            if (await store.ReadRevisionAsync(revision, token) is { } reconciled)
                return Summary(RequireSame(reconciled, revision, draft.DraftId));
            throw;
        }
        PreparedRoutingRevision? confirmed = await store.ReadRevisionAsync(revision, token);
        return confirmed is not null ? Summary(RequireSame(confirmed, revision, draft.DraftId))
            : throw new OnboardingException(OnboardingProblem.Unavailable);
    }

    internal async Task<PreparedRoutingSummary> GetAsync(string revision, CancellationToken token)
    {
        string key = PreparedRoutingWire.RequireId(revision);
        PreparedRoutingRevision? value = await store.ReadRevisionAsync(key, token);
        return value is null ? throw new OnboardingException(OnboardingProblem.Missing)
            : Summary(RequireSame(value, key, value.DraftId));
    }

    private PreparedRoutingRevision RequireSame(PreparedRoutingRevision value, string revision, string draftId)
        => value.Revision == revision && value.DraftId == draftId && PreparedRoutingWire.Valid(value, environment)
            ? value : throw new OnboardingException(OnboardingProblem.Unavailable);

    private static PreparedRoutingSummary Summary(PreparedRoutingRevision value)
        => new(value.Revision, value.DraftId, value.Environment, value.CreatedUtc, "Prepared");
}
