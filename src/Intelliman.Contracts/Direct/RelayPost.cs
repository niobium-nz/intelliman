using System.Text.RegularExpressions;
using System.Text.Json.Serialization;

namespace Intelliman.Contracts.Direct;

public sealed class RelayPost
{
    public RelayPost(SourceIdentity source, string providerPostId, DateTimeOffset createdAt,
        DateTimeOffset observedAt, string text, IReadOnlyList<MediaReference> media, string? permalink = null)
    {
        ArgumentNullException.ThrowIfNull(source);
        ArgumentException.ThrowIfNullOrWhiteSpace(providerPostId);
        ArgumentNullException.ThrowIfNull(text);
        ArgumentNullException.ThrowIfNull(media);
        if (createdAt == default || observedAt == default || media.Any(item => item is null)
            || (string.IsNullOrWhiteSpace(text) && media.Count == 0))
        {
            throw new ArgumentException("Invalid post content or timestamp.");
        }

        if (permalink is not null && (source.Provider != SourceKind.FacebookPage
            || !Uri.TryCreate(permalink, UriKind.Absolute, out Uri? link) || link.Scheme != Uri.UriSchemeHttps
            || !(link.IdnHost == "facebook.com" || link.IdnHost.EndsWith(".facebook.com", StringComparison.Ordinal))
            || !link.IsDefaultPort || !string.IsNullOrEmpty(link.UserInfo)
            || (link.Query.Length > 0 && !Regex.IsMatch(link.PathAndQuery,
                @"\A/(?:(?:permalink|story)\.php\?(?:story_fbid=[a-zA-Z0-9]+&id=[0-9]+|id=[0-9]+&story_fbid=[a-zA-Z0-9]+)|photo(?:\.php|/?)\?fbid=[0-9]+)\z"))
            || !string.IsNullOrEmpty(link.Fragment)))
        {
            throw new ArgumentException("Expected a public Page permalink without credentials.", nameof(permalink));
        }

        Source = source;
        ProviderPostId = providerPostId;
        CreatedAt = createdAt;
        ObservedAt = observedAt;
        Text = text;
        Media = Array.AsReadOnly(media.ToArray());
        Permalink = permalink;
    }

    public SourceIdentity Source { get; }

    public string ProviderPostId { get; }

    public DateTimeOffset CreatedAt { get; }

    public DateTimeOffset ObservedAt { get; }

    public string Text { get; }

    public IReadOnlyList<MediaReference> Media { get; }

    public string? Permalink { get; }

    [JsonIgnore]
    public string PostKey => SourceObservation.Identity(Source, ProviderPostId).Post;
}
