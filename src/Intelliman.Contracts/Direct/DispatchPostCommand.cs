using System.Text.Json.Serialization;

namespace Intelliman.Contracts.Direct;

public sealed record DestinationReference
{
    public DestinationReference(string destinationId, string? accountAlias = null)
    {
        DestinationId = SourceIdentity.RequireAlias(destinationId);
        AccountAlias = accountAlias is null ? null : SourceIdentity.RequireAlias(accountAlias);
    }

    // The original wire name is the logical group alias, never a WhatsApp address.
    public string DestinationId { get; }

    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? AccountAlias { get; }
}

public sealed class DispatchPostCommand
{
    public const int LegacyVersion = 1;
    public const int CurrentVersion = 2;

    public DispatchPostCommand(int schemaVersion, string jobId, string routeId, string configurationVersion,
        RelayPost post, IReadOnlyList<DestinationReference> destinations)
    {
        ArgumentNullException.ThrowIfNull(post);
        ArgumentNullException.ThrowIfNull(destinations);
        int expected = VersionFor(destinations);
        if (schemaVersion != expected)
        {
            throw new ArgumentOutOfRangeException(nameof(schemaVersion));
        }

        if (destinations.Count == 0 || destinations.Any(d => d is null)
            || destinations.Distinct().Count() != destinations.Count)
        {
            throw new ArgumentException("Expected unique logical destinations.", nameof(destinations));
        }

        SchemaVersion = schemaVersion;
        RouteId = SourceIdentity.RequireAlias(routeId);
        ConfigurationVersion = SourceIdentity.RequireAlias(configurationVersion);
        if (jobId != JobIdentity(post, RouteId))
        {
            throw new ArgumentException("Job identity does not match the post and route.", nameof(jobId));
        }

        JobId = jobId;
        Post = post;
        Destinations = Array.AsReadOnly(destinations.ToArray());
    }

    public int SchemaVersion { get; }

    public string JobId { get; }

    public string RouteId { get; }

    public string ConfigurationVersion { get; }

    public RelayPost Post { get; }

    public IReadOnlyList<DestinationReference> Destinations { get; }

    public static DispatchPostCommand Create(string routeId, string configurationVersion,
        RelayPost post, IReadOnlyList<DestinationReference> destinations)

        => new(VersionFor(destinations), JobIdentity(post, routeId), routeId, configurationVersion, post, destinations);

    private static int VersionFor(IReadOnlyList<DestinationReference> destinations)
    {
        ArgumentNullException.ThrowIfNull(destinations);
        // A v1 worker must refuse, rather than silently ignore, an account scope.
        bool scoped = destinations.Any(d => d?.AccountAlias is not null);
        if (scoped && destinations.Any(d => d?.AccountAlias is null))
        {
            throw new ArgumentException("Do not combine scoped and legacy aliases in one route.", nameof(destinations));
        }

        return scoped ? CurrentVersion : LegacyVersion;
    }

    private static string JobIdentity(RelayPost post, string routeId)
        => SourceIdentity.Digest($"{post.Source.SourceKey}/{post.PostKey}/{routeId}");
}
