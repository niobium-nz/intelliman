using Intelliman.Contracts.Direct;

namespace Intelliman.Core.Direct;

// The monitor knows only its configured own sources and the publication
// contract. It does not choose a sender account, destination or sender release.
public sealed class MonitorPublication
{
    private readonly HashSet<SourceIdentity> sources;
    private readonly Func<SourcePostPublication, CancellationToken, Task> publish;

    public MonitorPublication(IEnumerable<SourceIdentity> allowedSources,
        Func<SourcePostPublication, CancellationToken, Task> publish)
    {
        ArgumentNullException.ThrowIfNull(allowedSources);
        ArgumentNullException.ThrowIfNull(publish);
        sources = [];
        foreach (SourceIdentity source in allowedSources)
            if (source is null || !sources.Add(source))
                throw new ArgumentException("Expected unique monitored sources.", nameof(allowedSources));
        if (sources.Count == 0)
            throw new ArgumentException("Expected an independently configured source.", nameof(allowedSources));
        this.publish = publish;
    }

    public void RequireSource(SourceIdentity source)
    {
        if (source is null || !sources.Contains(source))
            throw new InvalidOperationException("Source is not admitted by the monitor.");
    }

    public SourcePostPublication Prepare(RelayPost post)
    {
        ArgumentNullException.ThrowIfNull(post);
        RequireSource(post.Source);
        return SourcePostPublication.Create(post);
    }

    public Task PublishAsync(SourcePostPublication publication, CancellationToken token)
    {
        ArgumentNullException.ThrowIfNull(publication);
        RequireSource(publication.Post.Source);
        token.ThrowIfCancellationRequested();
        return publish(publication, token);
    }
}
