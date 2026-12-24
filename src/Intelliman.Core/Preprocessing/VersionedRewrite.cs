using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Preprocessing;

namespace Intelliman.Core.Preprocessing;

// Only text is writable by the adapter; original identity, timestamps, media and routes are authoritative.
public sealed record RewriteText(string? Text);

public sealed class RewriteProfile
{
    public RewriteProfile(string profileId, string version, string instructions,
        int maximumTextLength, IEnumerable<string> requiredVerbatim, string? providerConfiguration = null)
    {
        ProfileId = SourceIdentity.RequireAlias(profileId);
        Version = SourceIdentity.RequireAlias(version);
        ArgumentException.ThrowIfNullOrWhiteSpace(instructions);
        if (maximumTextLength <= 0)
            throw new ArgumentOutOfRangeException(nameof(maximumTextLength));
        var literals = requiredVerbatim.ToArray();
        if (literals.Any(string.IsNullOrWhiteSpace) ||
            literals.Distinct(StringComparer.Ordinal).Count() != literals.Length)
            throw new ArgumentException("Required literals must be nonempty and unique.", nameof(requiredVerbatim));
        Instructions = instructions;
        MaximumTextLength = maximumTextLength;
        RequiredVerbatim = Array.AsReadOnly(literals);
        if (providerConfiguration is not null && (providerConfiguration.Length is <1 or >256 ||
            providerConfiguration.Any(char.IsControl))) throw new ArgumentException("Invalid provider profile identity.");
        ProviderConfiguration = providerConfiguration;
    }

    public string ProfileId { get; }
    public string Version { get; }
    public string Instructions { get; }
    public int MaximumTextLength { get; }
    public string? ProviderConfiguration { get; }
    // These are profile-selected exact source facts, not model self-attestations.
    public IReadOnlyList<string> RequiredVerbatim { get; }
}

public interface IStructuredPostRewriter
{
    Task<RewriteText?> RewriteAsync(RelayPost original, RewriteProfile profile, CancellationToken cancellationToken);
}

// The adapter persists this immutable result before any dispatch publication.
// TryCreate must be conditional (create-only); false means another writer already committed.
public sealed record SavedRewrite(int SchemaVersion, string RequestDigest, string ProfileDigest,
    string ProfileId, string ProfileVersion, DispatchPostCommand Dispatch, string? ProviderConfiguration = null);

public interface IRewriteResults
{
    Task<SavedRewrite?> ReadAsync(string jobId, CancellationToken cancellationToken);
    Task<bool> TryCreateAsync(string jobId, SavedRewrite result, CancellationToken cancellationToken);
}

public sealed class InvalidRewriteException : Exception
{
    public InvalidRewriteException() : base("Typed rewrite failed validation; no dispatch may be published.") { }
}

public sealed class VersionedRewrite(IStructuredPostRewriter rewriter, IRewriteResults results)
{
    private const int ResultVersion = 1;

    // Returns only a persisted and validated dispatch; publishing/recovery are owned by the durable outbox.
    public async Task<SavedRewrite> PrepareAsync(PreprocessPostCommand command, RewriteProfile profile,
        CancellationToken cancellationToken)
    {
        if (command.ProfileId != profile.ProfileId || command.ProfileVersion != profile.Version ||
            profile.RequiredVerbatim.Any(value => !command.Original.Post.Text.Contains(value, StringComparison.Ordinal)))
            throw new InvalidRewriteException();

        string requestDigest = Digest(command);
        string profileDigest = Digest(profile);
        SavedRewrite? saved = await results.ReadAsync(command.JobId, cancellationToken);
        if (saved is not null)
            return Verify(saved, command, profile, requestDigest, profileDigest);

        RewriteText? candidate = await rewriter.RewriteAsync(command.Original.Post, profile, cancellationToken);
        string text = Validate(candidate?.Text, command, profile);
        SavedRewrite proposed = new(ResultVersion, requestDigest, profileDigest,
            profile.ProfileId, profile.Version, Transform(command, text),profile.ProviderConfiguration);

        // A concurrent or ambiguous publication attempt must reuse the stored winner, not its local candidate.
        // A thrown storage error is deliberately not treated as success; the queue retry rereads first.
        await results.TryCreateAsync(command.JobId, proposed, cancellationToken);
        saved = await results.ReadAsync(command.JobId, cancellationToken)
            ?? throw new InvalidDataException("Saved rewrite could not be verified.");
        return Verify(saved, command, profile, requestDigest, profileDigest);
    }

    private static SavedRewrite Verify(SavedRewrite saved, PreprocessPostCommand command, RewriteProfile profile,
        string requestDigest, string profileDigest)
    {
        if (saved.SchemaVersion != ResultVersion || saved.RequestDigest != requestDigest ||
            saved.ProfileDigest != profileDigest || saved.ProfileId != profile.ProfileId ||
            saved.ProfileVersion != profile.Version || saved.ProviderConfiguration != profile.ProviderConfiguration || saved.Dispatch is null)
            throw new InvalidDataException("Saved rewrite does not match the frozen request and profile.");

        string text = Validate(saved.Dispatch.Post.Text, command, profile);
        if (Digest(saved.Dispatch) != Digest(Transform(command, text)))
            throw new InvalidDataException("Saved rewrite changed authoritative fields.");
        return saved;
    }

    private static string Validate(string? text, PreprocessPostCommand command, RewriteProfile profile)
    {
        if (text is null || text.Length > profile.MaximumTextLength ||
            (string.IsNullOrWhiteSpace(text) && !string.IsNullOrWhiteSpace(command.Original.Post.Text)) ||
            (string.IsNullOrWhiteSpace(text) && command.Original.Post.Media.Count == 0) ||
            profile.RequiredVerbatim.Any(value => !text.Contains(value, StringComparison.Ordinal)))
            throw new InvalidRewriteException();
        return text;
    }

    private static DispatchPostCommand Transform(PreprocessPostCommand command, string text)
    {
        RelayPost original = command.Original.Post;
        RelayPost transformed = new(original.Source, original.ProviderPostId, original.CreatedAt,
            original.ObservedAt, text, original.Media, original.Permalink);
        return DispatchPostCommand.Create(command.Original.RouteId, command.Original.ConfigurationVersion,
            transformed, command.Original.Destinations);
    }

    // Dispatcher owns no provider or rewrite instructions. It verifies that this
    // exact output matches the immutable stored result and unchanged original fields.
    public static void VerifyDispatch(SavedRewrite saved, PreprocessPostCommand original,
        DispatchPostCommand incoming)
    {
        if (saved.SchemaVersion != ResultVersion || saved.RequestDigest != Digest(original)
            || saved.ProfileDigest is not { Length: 64 } || !saved.ProfileDigest.All(char.IsAsciiHexDigitLower)
            || saved.ProfileId != original.ProfileId || saved.ProfileVersion != original.ProfileVersion
            || saved.Dispatch is null || Digest(saved.Dispatch) != Digest(incoming)
            || Digest(saved.Dispatch) != Digest(Transform(original, saved.Dispatch.Post.Text)))
            throw new InvalidDataException("Dispatch does not prove the persisted rewritten output.");
    }

    private static string Digest<T>(T model) =>
        Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(JsonSerializer.Serialize(model))));
}
