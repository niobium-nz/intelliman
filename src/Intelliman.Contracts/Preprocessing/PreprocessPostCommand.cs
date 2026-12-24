using Intelliman.Contracts.Direct;
using System.Text.Json.Serialization;

namespace Intelliman.Contracts.Preprocessing;

// This envelope selects a preprocessor route explicitly. Existing Direct commands and wire stay unchanged.
public sealed class PreprocessPostCommand
{
    public const int CurrentVersion = 1;

    public PreprocessPostCommand(int schemaVersion, DispatchPostCommand original,
        string profileId, string profileVersion)
    {
        if (schemaVersion != CurrentVersion)
            throw new ArgumentOutOfRangeException(nameof(schemaVersion));
        ArgumentNullException.ThrowIfNull(original);
        SchemaVersion = schemaVersion;
        Original = original;
        ProfileId = SourceIdentity.RequireAlias(profileId);
        ProfileVersion = SourceIdentity.RequireAlias(profileVersion);
    }

    public int SchemaVersion { get; }
    public DispatchPostCommand Original { get; }
    public string ProfileId { get; }
    public string ProfileVersion { get; }

    // One dispatch identity for the original source/post/route, independent of rewriting attempts.
    [JsonIgnore]
    public string JobId => Original.JobId;
}
