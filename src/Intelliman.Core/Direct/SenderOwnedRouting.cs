using Intelliman.Contracts.Direct;

namespace Intelliman.Core.Direct;

// This configuration exists only in the sender. A queue publication may
// identify a monitored source but can never supply or select recipients.
public sealed class SenderSourceRoute
{
    public SenderSourceRoute(SourceIdentity source, IEnumerable<string> destinationAliases)
    {
        ArgumentNullException.ThrowIfNull(source);
        ArgumentNullException.ThrowIfNull(destinationAliases);
        var aliases = destinationAliases.Select(SourceIdentity.RequireAlias).ToArray();
        if (aliases.Length == 0 || aliases.Distinct(StringComparer.Ordinal).Count() != aliases.Length)
            throw new ArgumentException("Expected unique configured sender destinations.", nameof(destinationAliases));
        Source = source;
        DestinationAliases = Array.AsReadOnly(aliases);
    }

    public SourceIdentity Source { get; }
    public IReadOnlyList<string> DestinationAliases { get; }
}

public sealed class SenderOwnedRouting
{
    private readonly Dictionary<SourceIdentity, IReadOnlyList<string>> groups = [];

    public SenderOwnedRouting(string policyRevision, IEnumerable<SenderSourceRoute> routes,
        SenderDestinations destinations)
    {
        ArgumentNullException.ThrowIfNull(routes);
        ArgumentNullException.ThrowIfNull(destinations);
        PolicyRevision = SourceIdentity.RequireAlias(policyRevision);
        foreach (SenderSourceRoute route in routes)
        {
            if (route is null || !groups.TryAdd(route.Source, destinations.ResolveOwnedAliases(route.DestinationAliases)))
                throw new ArgumentException("Expected one sender-owned route per configured source.", nameof(routes));
        }
        if (groups.Count == 0)
            throw new ArgumentException("Expected at least one configured source route.", nameof(routes));
    }

    // This is the sender's own policy lineage, never compared with a producer
    // version. Plain MVP does not freeze mappings across retry/restart.
    public string PolicyRevision { get; }

    public IReadOnlyList<string> Resolve(SourcePostPublication publication)
    {
        ArgumentNullException.ThrowIfNull(publication);
        return groups.TryGetValue(publication.Post.Source, out IReadOnlyList<string>? selected)
            ? selected : throw new InvalidOperationException("Source is not admitted by the sender.");
    }
}

// Only explicitly retained sender-owned historical configuration can accept
// an old message. This does not reinterpret old aliases using the new policy.
public sealed class LegacyDispatchBinding
{
    private readonly SenderDestinations destinations;

    public LegacyDispatchBinding(string routingRevision, SenderDestinations destinations)
    {
        ArgumentNullException.ThrowIfNull(destinations);
        RoutingRevision = SourceIdentity.RequireAlias(routingRevision);
        this.destinations = destinations;
    }

    public string RoutingRevision { get; }

    public IReadOnlyList<string> Resolve(DispatchPostCommand command)
    {
        ArgumentNullException.ThrowIfNull(command);
        if (command.ConfigurationVersion != RoutingRevision)
            throw new InvalidOperationException("Historical routing revision not retained.");
        return destinations.Resolve(command);
    }
}
