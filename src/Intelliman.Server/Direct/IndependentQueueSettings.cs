using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;

namespace Intelliman.Server.Direct;

// This explicitly selected common wire capability depends on role-local
// configuration, never environment name or the other role's installation.
internal static class IndependentQueueSettings
{
    internal const string Contract = "SourcePublicationV3";
    internal const string QueueName = "dispatchpostcommand";

    internal static bool Enabled(IConfiguration root)
    {
        IConfigurationSection section = root.GetSection("Relay:QueueContract");
        if (!section.Exists()) return false; // deployed legacy compatibility
        if (section.GetChildren().Any() || section.Value != Contract)
            throw new InvalidOperationException("Unsupported configured relay queue contract.");
        return true;
    }

    internal static IReadOnlyList<SourceIdentity> ReadMonitorSources(IConfiguration root,
        IEnumerable<SourceKind> enabled)
    {
        // The independent monitor cannot receive the sender's account,
        // destination policy, old shared revision or deployment options.
        string[] senderSettings =
        [
            "Routes", "RoutingRevision", "ConfigurationVersion", "SenderRoutingRevision",
            "SenderRoutes", "LegacyDispatch", "Destinations", "WhatsApp", "Dispatch",
            "Dapr:PublisherAppId", "Dapr:PublisherComponent",
            "Dapr:RecoveryPublisherAppId", "Dapr:PreprocessorPublisherAppId",
            "Dapr:PreprocessorPublisherComponent"
        ];
        if (senderSettings.Any(key => root.GetSection(key).Exists()))
            throw new InvalidOperationException("Independent monitor requires only its own source configuration.");

        List<SourceIdentity> sources = [];
        foreach (SourceKind kind in enabled)
        {
            IConfigurationSection table = root.GetSection($"Watchers:{kind}:Sources");
            IConfigurationSection[] configured = table.GetChildren().ToArray();
            if (HasObjectScalar(table) || configured.Length == 0)
                throw new InvalidOperationException("Configure owned monitored sources.");
            foreach (IConfigurationSection source in configured)
            {
                string[] fields = kind == SourceKind.FacebookPage
                    ? ["PageId", "Url", "WatchStartUtc", "StartUtc", "IntervalSeconds"]
                    : ["AccountAlias", "GroupId", "WatchStartUtc"];
                if (HasObjectScalar(source) || source.GetChildren().Any(field => !fields.Contains(field.Key, StringComparer.OrdinalIgnoreCase)
                        || field.GetChildren().Any()))
                    throw new InvalidOperationException("Configure only the selected monitor's own source properties.");
                sources.Add(new SourceIdentity(kind, source.Key));
            }
        }
        if (sources.Count == 0 || sources.Distinct().Count() != sources.Count)
            throw new InvalidOperationException("Expected unique owned monitored sources.");
        return sources.AsReadOnly();
    }

    internal static void RequireSenderOnly(IConfiguration root)
    {
        if (new[] { "Routes", "RoutingRevision", "ConfigurationVersion" }
            .Any(key => root.GetSection(key).Exists()))
            throw new InvalidOperationException("Independent sender requires its own source-to-destination policy.");
        // The shared image has disabled scaffold Watchers defaults. They are
        // not monitor settings; only the exact inactive defaults are allowed.
        IConfigurationSection watchers = root.GetSection("Watchers");
        if (HasObjectScalar(watchers) || watchers.GetChildren().Any(kind => HasObjectScalar(kind)
                || (kind.Key switch
                {
                    "WhatsApp" => kind.GetChildren().Any(field => !InactiveWatcherField(field, false)),
                    "FacebookPage" => kind.GetChildren().Any(field => !InactiveWatcherField(field, true)),
                    _ => true
                })))
            throw new InvalidOperationException("Independent sender cannot adopt monitor configuration.");
    }

    // Configuration providers may materialize an intermediate path as an
    // empty string (e.g. ASP.NET's deferred test host projects a valid
    // hierarchy through command-line arguments). That carries no scalar
    // meaning only when actual children exist and the caller validates them.
    // Do not accept whitespace/nonempty values or empty standalone nodes.
    private static bool HasObjectScalar(IConfigurationSection section)
        => section.Value is { } value && (value.Length != 0 || !section.GetChildren().Any());

    private static bool InactiveWatcherField(IConfigurationSection field, bool page)
        => !field.GetChildren().Any() && (field.Key switch
        {
            "Enabled" => bool.TryParse(field.Value, out bool enabled) && !enabled,
            "AccessMode" => page && field.Value == "PublicThirdPartyPage",
            "ContentScope" => page && field.Value == "PageAuthoredOnly",
            _ => false
        });

    internal static KeyValuePair<string, string>[] ReadOwnDestinations(IConfiguration root)
    {
        IConfigurationSection table = root.GetSection("Destinations");
        if (HasObjectScalar(table))
            throw new InvalidOperationException("Expected sender-owned destination map.");
        return table.GetChildren().Select(destination =>
        {
            IConfigurationSection group = destination.GetSection("GroupId");
            if (HasObjectScalar(destination) || !destination.GetChildren().Select(field => field.Key)
                    .SequenceEqual(["GroupId"], StringComparer.Ordinal)
                || group.GetChildren().Any() || group.Value is null)
                throw new InvalidOperationException("Expected only the sender's approved group mapping.");
            return KeyValuePair.Create(destination.Key, group.Value);
        }).ToArray();
    }

    internal static SenderOwnedRouting ReadSenderRouting(IConfiguration root, SenderDestinations destinations)
    {
        List<SenderSourceRoute> routes = [];
        IConfigurationSection table = root.GetSection("SenderRoutes");
        if (HasObjectScalar(table))
            throw new InvalidOperationException("Expected configured sender source routes.");
        foreach (IConfigurationSection provider in table.GetChildren())
        {
            SourceKind kind = provider.Key switch
            {
                "WhatsApp" => SourceKind.WhatsApp,
                "FacebookPage" => SourceKind.FacebookPage,
                _ => throw new InvalidOperationException("Unsupported sender source kind.")
            };
            if (HasObjectScalar(provider) || !provider.GetChildren().Any())
                throw new InvalidOperationException("Expected configured routes for the source kind.");
            foreach (IConfigurationSection source in provider.GetChildren())
            {
                IConfigurationSection list = source.GetSection("Destinations");
                IConfigurationSection[] entries = list.GetChildren().ToArray();
                if (HasObjectScalar(source) || !source.GetChildren().Select(child => child.Key)
                        .SequenceEqual(["Destinations"], StringComparer.Ordinal)
                    || HasObjectScalar(list) || entries.Length == 0
                    || entries.Where((entry, index) => entry.Key != index.ToString(System.Globalization.CultureInfo.InvariantCulture)
                        || entry.Value is null || entry.GetChildren().Any()).Any())
                    throw new InvalidOperationException("Expected only ordered sender-owned destination aliases.");
                routes.Add(new(new SourceIdentity(kind, source.Key), entries.Select(entry => entry.Value!)));
            }
        }
        IConfigurationSection revision = root.GetSection("SenderRoutingRevision");
        if (revision.GetChildren().Any())
            throw new InvalidOperationException("Expected independent sender policy revision.");
        return new SenderOwnedRouting(revision.Value ?? "", routes, destinations);
    }

    internal static LegacyDispatchBinding? ReadRetainedLegacy(IConfiguration root, string ownAccountAlias)
    {
        IConfigurationSection retained = root.GetSection("LegacyDispatch");
        if (!retained.Exists()) return null;
        if (HasObjectScalar(retained) || !retained.GetChildren().Select(s => s.Key).ToHashSet(StringComparer.Ordinal)
                .SetEquals(["AccountAlias", "Destinations", "RoutingRevision"]))
            throw new InvalidOperationException("Expected an explicit retained legacy binding.");
        IConfigurationSection revision = retained.GetSection("RoutingRevision");
        IConfigurationSection account = retained.GetSection("AccountAlias");
        IConfigurationSection bindings = retained.GetSection("Destinations");
        if (account.GetChildren().Any() || account.Value != ownAccountAlias || string.IsNullOrEmpty(account.Value)
            || revision.GetChildren().Any() || HasObjectScalar(bindings))
            throw new InvalidOperationException("Malformed retained legacy binding.");
        List<KeyValuePair<string, string>> groups = [];
        foreach (IConfigurationSection destination in bindings.GetChildren())
        {
            IConfigurationSection group = destination.GetSection("GroupId");
            if (HasObjectScalar(destination) || !destination.GetChildren().Select(s => s.Key)
                    .SequenceEqual(["GroupId"], StringComparer.Ordinal)
                || group.GetChildren().Any() || group.Value is null)
                throw new InvalidOperationException("Expected retained sender-owned group mapping.");
            groups.Add(KeyValuePair.Create(destination.Key, group.Value));
        }
        return new LegacyDispatchBinding(revision.Value ?? "", new SenderDestinations(account.Value, groups));
    }
}
