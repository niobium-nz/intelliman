using System.Text.RegularExpressions;
using Intelliman.Contracts.Direct;

namespace Intelliman.Core.Direct;

public sealed class DirectRoute
{
    public DirectRoute(SourceIdentity source, string routeId, IEnumerable<string> destinations)

        : this(source, routeId, destinations.Select(id => new DestinationReference(id)))
    {
    }

    private DirectRoute(SourceIdentity source, string routeId, IEnumerable<DestinationReference> destinations)
    {
        Source = source;
        RouteId = SourceIdentity.RequireAlias(routeId);
        Destinations = Array.AsReadOnly(destinations.ToArray());
        if (Destinations.Count == 0 || Destinations.Distinct().Count() != Destinations.Count
            || (Destinations.Any(d => d.AccountAlias is not null) && Destinations.Any(d => d.AccountAlias is null)))
        {
            throw new ArgumentException("A route requires unique destination IDs.", nameof(destinations));
        }
    }

    public static DirectRoute ForReferences(SourceIdentity source, string routeId, IEnumerable<DestinationReference> destinations)
        => new(source, routeId, destinations);

    public SourceIdentity Source { get; }

    public string RouteId { get; }

    public IReadOnlyList<DestinationReference> Destinations { get; }
}

public sealed class EdgeRoutes
{
    private readonly Dictionary<SourceIdentity, DirectRoute> routes = [];

    public EdgeRoutes(string version, IEnumerable<DirectRoute> configured)
    {
        ConfigurationVersion = SourceIdentity.RequireAlias(version);
        HashSet<string> ids = new(StringComparer.Ordinal);
        foreach (DirectRoute route in configured)
        {
            if (!ids.Add(route.RouteId) || !routes.TryAdd(route.Source, route))
            {
                throw new ArgumentException("Duplicate route or source.");
            }
        }
    }

    public string ConfigurationVersion { get; }

    // A persisted command keeps its original selection. Do not republish into a
    // new route or silently reinterpret a revision with different actual aliases.
    public bool Admits(DispatchPostCommand command)
        => command.ConfigurationVersion == ConfigurationVersion
            && routes.TryGetValue(command.Post.Source, out DirectRoute? route)
            && route.RouteId == command.RouteId
            && route.Destinations.SequenceEqual(command.Destinations);

    public DispatchPostCommand Route(RelayPost post)
    {
        if (!routes.TryGetValue(post.Source, out DirectRoute? route))
        {
            throw new InvalidOperationException("Source has no configured route.");
        }

        return DispatchPostCommand.Create(route.RouteId, ConfigurationVersion, post, route.Destinations);
    }
}

public sealed class SenderDestinations
{
    private readonly Dictionary<string, string> groups = new(StringComparer.Ordinal);

    public SenderDestinations(string accountAlias, IEnumerable<KeyValuePair<string, string>> destinations)
    {
        AccountAlias = SourceIdentity.RequireAlias(accountAlias);
        HashSet<string> targets = new(StringComparer.Ordinal);
        foreach ((string id, string group) in destinations)
        {
            if (!Regex.IsMatch(group, @"\A[0-9]{1,32}(-[0-9]{1,32})?@g\.us\z") || !targets.Add(group)
                || !groups.TryAdd(SourceIdentity.RequireAlias(id), group))
            {
                throw new ArgumentException("Invalid or duplicate group in Dispatcher settings.");
            }
        }

        if (groups.Count == 0)
        {
            throw new ArgumentException("Dispatcher requires a destination allowlist.");
        }
    }

    public string AccountAlias { get; }

    // Called only for sender-owned configuration, never for a neutral payload.
    internal IReadOnlyList<string> ResolveOwnedAliases(IReadOnlyList<string> aliases)
    {
        string[] selected = aliases.Select(alias => groups.TryGetValue(alias, out string? group)
            ? group : throw new InvalidOperationException("Configured destination is not allowed for this sender.")).ToArray();
        if (selected.Length == 0 || selected.Distinct(StringComparer.Ordinal).Count() != selected.Length)
            throw new InvalidOperationException("Expected unique sender-owned targets.");
        return Array.AsReadOnly(selected);
    }

    // Resolve the complete fanout before a caller can start the first send.
    public IReadOnlyList<string> Resolve(DispatchPostCommand command)
    {
        string[] selected = command.Destinations.Select(d => (d.AccountAlias is null || d.AccountAlias == AccountAlias)
            && groups.TryGetValue(d.DestinationId, out string? group)
            ? group : throw new InvalidOperationException("Destination is not allowed for this sender.")).ToArray();
        if (selected.Distinct(StringComparer.Ordinal).Count() != selected.Length)
        {
            throw new InvalidOperationException("The route selects the same sender group more than once.");
        }

        return selected;
    }
}
