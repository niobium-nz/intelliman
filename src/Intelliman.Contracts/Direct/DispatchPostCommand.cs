namespace Intelliman.Contracts.Direct;

public sealed record DestinationReference
{
    public DestinationReference(string destinationId)
        => DestinationId = SourceIdentity.RequireAlias(destinationId);

    public string DestinationId { get; }
}

public sealed class DispatchPostCommand
{
    public const int CurrentVersion = 1;

    public DispatchPostCommand(int schemaVersion, string jobId, string routeId, string configurationVersion,
        RelayPost post, IReadOnlyList<DestinationReference> destinations)
    {
        if (schemaVersion != CurrentVersion)
        {
            throw new ArgumentOutOfRangeException(nameof(schemaVersion));
        }

        ArgumentNullException.ThrowIfNull(post);
        ArgumentNullException.ThrowIfNull(destinations);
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
        => new(CurrentVersion, JobIdentity(post, routeId), routeId, configurationVersion, post, destinations);

    private static string JobIdentity(RelayPost post, string routeId)
        => SourceIdentity.Digest($"{post.Source.SourceKey}/{post.PostKey}/{routeId}");
}
