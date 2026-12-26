using System.Globalization;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Intelliman.Server.Direct;
using Intelliman.Server.Preprocessing;
using Microsoft.Extensions.Configuration;

namespace Intelliman.Server.Onboarding;

// Logical operator input only. These contracts deliberately never contain phone/group IDs,
// credentials, runtime slots, activation switches, delivery requests or provider response data.
internal sealed record RoutingDraftPageSettings(string Backend, int IntervalSeconds = 1800,
    int TimeoutSeconds = 90, int BatchLimit = 4);
internal sealed record RoutingDraftSource(SourceKind Kind, string Alias, string? PageId = null,
    string? PageUrl = null, string? WatchStartUtc = null, int? IntervalSeconds = null,
    string? AccountAlias = null, string? GroupAlias = null);
internal sealed record RoutingDraftDestination(string AccountAlias, string GroupAlias);
internal sealed record RoutingDraftRoute(string Alias, SourceKind SourceKind, string SourceAlias, string NextHop,
    IReadOnlyList<RoutingDraftDestination> Destinations, string? RewriteProfileId = null, string? RewriteProfileVersion = null);
internal sealed record RoutingDraftRequest(string SenderAccountAlias, RoutingDraftPageSettings? PageSettings,
    IReadOnlyList<RoutingDraftSource> Sources, IReadOnlyList<RoutingDraftRoute> Routes);
internal sealed record RoutingDraftRewriteProfile(string ProfileId, string Version);

// Supplied by the owning operator's authorized catalog readers, never by the browser.
// Private addresses remain in memory only for validation against existing runtime contracts.
internal sealed record RoutingDraftCatalog(DeploymentEnvironment Environment, IReadOnlyCollection<string> LinkedSenders,
    IReadOnlyCollection<string> LinkedReaders, IReadOnlyList<GroupBinding> SenderGroups,
    IReadOnlyList<GroupBinding> ReaderGroups, bool PreprocessingEnabled,
    IReadOnlyCollection<RoutingDraftRewriteProfile> RewriteProfiles,
    AccountBinding? SenderAccount = null, IReadOnlyList<AccountBinding>? ReaderAccounts = null);

internal sealed record RoutingDraftProjection(RoutingDraftRequest Draft,
    SortedDictionary<string, string> WorkerSettings, SortedDictionary<string, string> SenderGroups);

internal static class RoutingDraftValidator
{
    internal static RoutingDraftRequest Validate(RoutingDraftRequest input, DeploymentEnvironment environment, RoutingDraftCatalog catalog)
        => Project(input, environment, catalog).Draft;

    internal static RoutingDraftProjection Project(RoutingDraftRequest input, DeploymentEnvironment environment, RoutingDraftCatalog catalog)
    {
        if (environment is not (DeploymentEnvironment.Test or DeploymentEnvironment.Prod) || catalog.Environment != environment)
            throw new InvalidOperationException("Choose the owning operator environment, not a different catalog.");
        string sender = WhatsAppOnboarding.RequireAlias(input.SenderAccountAlias);
        if (!catalog.LinkedSenders.Contains(sender, StringComparer.Ordinal) || input.Sources is not { Count: > 0 }
            || input.Routes is null || input.Routes.Count != input.Sources.Count)
            throw new InvalidOperationException("Choose a linked sender and one route per configured source.");

        HashSet<SourceIdentity> sourceNames = [];
        List<RoutingDraftSource> normalizedSources = [];
        Dictionary<string, string?> pages = new(StringComparer.Ordinal);
        Dictionary<string, string?> readers = new(StringComparer.Ordinal);
        HashSet<string> readerAccounts = new(StringComparer.Ordinal);

        foreach (RoutingDraftSource source in input.Sources)
        {
            if (source is null) throw new InvalidOperationException("A source is required.");
            string alias = Logical(source.Alias);
            var identity = new SourceIdentity(source.Kind, alias);
            if (!sourceNames.Add(identity))
                throw new InvalidOperationException("Each source alias must be unique within its kind.");
            RoutingDraftSource normalized = source with { Alias = alias };
            if (source.Kind == SourceKind.FacebookPage)
            {
                if (source.AccountAlias is not null || source.GroupAlias is not null
                    || source.PageId is null || source.WatchStartUtc is null)
                    throw new InvalidOperationException("A Page source requires its numeric ID and UTC cutoff, not a WhatsApp account.");
                string prefix = $"Pages:Sources:{alias}:";
                pages.Add(prefix + "PageId", source.PageId);
                pages.Add(prefix + "WatchStartUtc", source.WatchStartUtc);
                if (source.PageUrl is not null) pages.Add(prefix + "Url", source.PageUrl);
                if (source.IntervalSeconds.HasValue) pages.Add(prefix + "IntervalSeconds", Number(source.IntervalSeconds.Value));
            }
            else
            {
                if (source.PageId is not null || source.PageUrl is not null || source.WatchStartUtc is not null
                    || source.IntervalSeconds.HasValue)
                    throw new InvalidOperationException("A WhatsApp source uses its saved account and group aliases, not Page settings.");
                string account = WhatsAppOnboarding.RequireAlias(source.AccountAlias);
                string group = WhatsAppOnboarding.RequireAlias(source.GroupAlias);
                if (!catalog.LinkedReaders.Contains(account, StringComparer.Ordinal))
                    throw new InvalidOperationException("The selected reader account is not linked.");
                GroupBinding binding = Resolve(catalog.ReaderGroups, account, group);
                readers.Add($"Reader:Sources:{alias}:AccountAlias", account);
                readers.Add($"Reader:Sources:{alias}:GroupId", binding.Address);
                readerAccounts.Add(account);
                normalized = normalized with { AccountAlias = account, GroupAlias = group };
            }
            normalizedSources.Add(normalized);
        }

        HashSet<SourceIdentity> remaining = sourceNames.ToHashSet();
        HashSet<string> routeNames = new(StringComparer.Ordinal);
        SortedDictionary<string, string> senderBindings = new(StringComparer.Ordinal);
        SortedDictionary<string, string> workerSettings = new(StringComparer.Ordinal);
        List<DirectRoute> projections = [];
        List<RoutingDraftRoute> normalizedRoutes = [];

        foreach (RoutingDraftRoute route in input.Routes)
        {
            if (route is null) throw new InvalidOperationException("A route is required.");
            string alias = Logical(route.Alias);
            string sourceAlias = Logical(route.SourceAlias);
            if (!routeNames.Add(alias) || !remaining.Remove(new SourceIdentity(route.SourceKind, sourceAlias))
                || route.Destinations is not { Count: > 0 })
                throw new InvalidOperationException("Each named route must select one distinct configured source and destinations.");

            bool queue = route.NextHop == "Queue";
            if (route.NextHop != "Destination" && !queue)
                throw new InvalidOperationException("Choose Destination or Queue as the next hop.");
            if (!queue && (route.RewriteProfileId is not null || route.RewriteProfileVersion is not null))
                throw new InvalidOperationException("Destination routes cannot use a rewrite profile.");

            Dictionary<string, string?> values = new()
            {
                ["Route:SourceId"] = sourceAlias, ["Route:NextHop:Kind"] = route.NextHop
            };
            string destinationPath = "Route:NextHop:Destinations:";
            if (queue)
            {
                if (!catalog.PreprocessingEnabled)
                    throw new InvalidOperationException("Queue routes require an enabled preprocessing deployment.");
                string profileId = SourceIdentity.RequireAlias(route.RewriteProfileId ?? "");
                string version = SourceIdentity.RequireAlias(route.RewriteProfileVersion ?? "");
                if (!catalog.RewriteProfiles.Contains(new RoutingDraftRewriteProfile(profileId, version)))
                    throw new InvalidOperationException("Choose an available rewrite profile revision.");
                values.Add("Route:NextHop:Queue", "preprocesspostcommand");
                values.Add("Route:Preprocess:ProfileId", profileId);
                values.Add("Route:Preprocess:ProfileVersion", version);
                destinationPath = "Route:Preprocess:Destinations:";
            }

            List<RoutingDraftDestination> normalizedDestinations = [];
            for (int index = 0; index < route.Destinations.Count; index++)
            {
                RoutingDraftDestination destination = route.Destinations[index]
                    ?? throw new InvalidOperationException("A destination is required.");
                string account = WhatsAppOnboarding.RequireAlias(destination.AccountAlias);
                string group = WhatsAppOnboarding.RequireAlias(destination.GroupAlias);
                // The actual CatalogWorker ARM model encodes receiving aliases in
                // double-underscore configuration keys. Avoid saving a route the
                // worker cannot reconstruct from its environment variables.
                if (group.Contains("__", StringComparison.Ordinal) || group.EndsWith('_'))
                    throw new InvalidOperationException("Receiving group aliases cannot contain two adjacent underscores or end with an underscore.");
                if (account != sender) throw new InvalidOperationException("The destination is not owned by the selected sender.");
                GroupBinding binding = Resolve(catalog.SenderGroups, account, group);
                senderBindings[group] = binding.Address;
                string prefix = destinationPath + Number(index) + ":";
                values.Add(prefix + "AccountAlias", account);
                values.Add(prefix + "GroupAlias", group);
                normalizedDestinations.Add(new RoutingDraftDestination(account, group));
            }
            var configuration = new ConfigurationBuilder().AddInMemoryCollection(values.Select(item =>
                KeyValuePair.Create(alias + item.Key["Route".Length..], item.Value))).Build().GetSection(alias);
            var (projection, _) = PreprocessRouteSettings.Read(configuration, route.SourceKind, catalog.PreprocessingEnabled);
            projections.Add(projection);
            foreach (var item in values)
                workerSettings.Add($"Routes:{route.SourceKind}:{alias}" + item.Key["Route".Length..], item.Value!);
            normalizedRoutes.Add(route with { Alias = alias, SourceAlias = sourceAlias,
                Destinations = normalizedDestinations.AsReadOnly() });
        }
        if (remaining.Count != 0) throw new InvalidOperationException("Every configured source requires one route.");
        _ = new EdgeRoutes("draft", projections);
        _ = new SenderDestinations(sender, senderBindings);

        if (pages.Count > 0)
        {
            RoutingDraftPageSettings settings = input.PageSettings
                ?? throw new InvalidOperationException("Choose the public Page provider.");
            pages.Add("Pages:Backend", settings.Backend);
            pages.Add("Pages:Polling:IntervalSeconds", Number(settings.IntervalSeconds));
            pages.Add("Pages:Polling:TimeoutSeconds", Number(settings.TimeoutSeconds));
            pages.Add("Pages:Polling:BatchLimit", Number(settings.BatchLimit));
            _ = PagePolling.ReadConfiguration(new ConfigurationBuilder().AddInMemoryCollection(pages).Build().GetSection("Pages"),
                projections);
            foreach (var item in pages)
                workerSettings.Add("Watchers:FacebookPage" + item.Key["Pages".Length..], item.Value!);
        }
        else if (input.PageSettings is not null)
        {
            throw new InvalidOperationException("Page provider settings need a configured Page source.");
        }

        foreach (string account in readerAccounts)
        {
            readers["Reader:Runtime:AccountAlias"] = account;
            _ = ReaderSources.Select(new ConfigurationBuilder().AddInMemoryCollection(readers).Build().GetSection("Reader"), projections);
        }
        foreach (var item in readers.Where(item => item.Key != "Reader:Runtime:AccountAlias"))
            workerSettings.Add("Watchers:WhatsApp" + item.Key["Reader".Length..], item.Value!);
        return new(new RoutingDraftRequest(sender, input.PageSettings, normalizedSources.AsReadOnly(), normalizedRoutes.AsReadOnly()),
            workerSettings, senderBindings);
    }

    private static GroupBinding Resolve(IReadOnlyList<GroupBinding> groups, string account, string alias)
    {
        GroupBinding[] matches = groups.Where(group => group.AccountAlias == account && group.Alias == alias).Take(2).ToArray();
        if (matches.Length != 1) throw new InvalidOperationException("The selected scoped group alias is not uniquely saved.");
        return matches[0];
    }

    private static string Logical(string value) => SourceIdentity.RequireAlias(value).ToLowerInvariant();
    private static string Number(int value) => value.ToString(CultureInfo.InvariantCulture);
}
