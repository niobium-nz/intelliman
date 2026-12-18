using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Serialization;

namespace Intelliman.Contracts.Direct;

[JsonConverter(typeof(JsonStringEnumConverter<SourceKind>))]
public enum SourceKind
{
    WhatsApp = 1,
    FacebookPage = 2
}

// SourceId is a configured alias for one provider/account/source combination.
// Provider identifiers stay opaque, including any characters forbidden in Table keys.
public sealed record SourceIdentity
{
    public SourceIdentity(SourceKind provider, string sourceId)
    {
        if (!Enum.IsDefined(provider))
        {
            throw new ArgumentOutOfRangeException(nameof(provider));
        }

        Provider = provider;
        SourceId = RequireAlias(sourceId);
    }

    public SourceKind Provider { get; }

    public string SourceId { get; }

    internal string SourceKey => $"{(int)Provider}-{SourceId}";

    public static string RequireAlias(string value)
    {
        if (string.IsNullOrWhiteSpace(value) || value.Length > 128
            || !value.All(c => char.IsAsciiLetterOrDigit(c) || c is '-' or '_' or '.'))
        {
            throw new ArgumentException("Expected a logical identifier.", nameof(value));
        }

        return value;
    }

    internal static string Digest(string value)
        => Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(value)));
}
