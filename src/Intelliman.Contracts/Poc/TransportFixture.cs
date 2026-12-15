using System.Security.Cryptography;
using System.Text.Json.Serialization;

namespace Intelliman.Contracts.Poc;

// IM-103 synthetic fixtures only. Keep the original F06 wire shape when metadata is absent.
public sealed record RelayPost(
    string SourceId,
    string ProviderPostId,
    string Text,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string? Provider = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] DateTimeOffset? CreatedAt = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] DateTimeOffset? ObservedAt = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string? Permalink = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] MediaReference[]? Media = null);

public sealed record MediaReference(string Container, string BlobName, string ContentType, string Sha256)
{
    public const string MediaContainer = "intelliman-media";

    public static MediaReference Create(Guid jobId, int index, string contentType, byte[] bytes)
    {
        string digest = Convert.ToHexStringLower(SHA256.HashData(bytes));
        return new(MediaContainer, $"poc/{jobId:N}/{index}-{digest}", contentType, digest);
    }
}

public sealed record DestinationReference(string DestinationId);

public sealed record DispatchPostCommand(
    int SchemaVersion,
    Guid JobId,
    string RouteId,
    string ConfigurationVersion,
    RelayPost Post,
    DestinationReference[] Destinations);

public sealed record PreprocessPostCommand(DispatchPostCommand Dispatch, string ProfileVersion);