using System.Net;
using System.Security.Cryptography;
using Azure;
using Intelliman.Contracts.Direct;
using Intelliman.Core.Direct;
using Niobium;
using Niobium.File;

namespace Intelliman.Server.Direct;

// These narrow adapters reuse the existing Niobium repository and private Blob
// service. No table/container creation, unconditional replacement, or provider calls.
internal sealed class TablePublicationIntentStore(IRepository<PublicationIntent> repository) : IPublicationIntentStore
{
    public async Task<StoredPublicationIntent?> ReadAsync(string source, string post, CancellationToken token)
    {
        PublicationIntent? row = await repository.RetrieveAsync(source, post, cancellationToken: token);
        if (row is null)
            return null;
        PublicationIntentTransitions.Validate(row);
        if (row.Source != source || row.Post != post)
            throw new InvalidDataException("Unexpected publication intent identity.");
        return new StoredPublicationIntent(row, row.ETag ?? "");
    }

    public async Task<bool> TryCreateAsync(PublicationIntent intent, CancellationToken token)
    {
        PublicationIntentTransitions.Validate(intent);
        if (intent.State != PublicationIntent.Ready || intent.Version != 1 || intent.Attempts != 0 || intent.ETag is not null)
            throw new InvalidOperationException("Expected a new ready intent.");
        try
        {
            // The adapter's response mapper may omit the write ETag. Read it on
            // the next point read; never manufacture a token from write success.
            _ = await repository.CreateAsync([intent], replaceIfExist: false, cancellationToken: token);
            return true;
        }
        catch (RequestFailedException error) when (error.Status == 409 && error.ErrorCode == "EntityAlreadyExists")
        {
            return false;
        }
        catch (HttpRequestException error) when (error.StatusCode == HttpStatusCode.Conflict
            && error.InnerException is RequestFailedException { ErrorCode: "EntityAlreadyExists" })
        {
            return false;
        }
    }

    public async Task<bool> TryReplaceAsync(string expectedETag, PublicationIntent replacement, CancellationToken token)
    {
        _ = new StoredPublicationIntent(replacement, expectedETag);
        PublicationIntentTransitions.Validate(replacement);
        if (replacement.Version < 2 || replacement.ETag is not null || expectedETag.Trim() != expectedETag)
            throw new InvalidOperationException("Expected a conditional publication transition.");
        try
        {
            _ = await repository.UpdateAsync([replacement with { ETag = expectedETag }],
                preconditionCheck: true, mergeIfExists: false, cancellationToken: token);
            return true;
        }
        catch (RequestFailedException error) when (error.Status == 412)
        {
            return false;
        }
        catch (HttpRequestException error) when (error.StatusCode == HttpStatusCode.PreconditionFailed)
        {
            return false;
        }
    }
}

internal sealed class BlobPublicationPayloadStore(IFileService files) : IPublicationPayloadStore
{
    private static string PathOf(string sha256)
        => sha256 is { Length: 64 } && sha256.All(char.IsAsciiHexDigitLower)
            ? $"/publication/v1/{sha256}"
            : throw new ArgumentException("Expected a SHA-256 content address.");

    public async Task PutAsync(string sha256, ReadOnlyMemory<byte> bytes, CancellationToken token)
    {
        string path = PathOf(sha256);
        if (bytes.Length is < 1 or > PublicationIntentTransitions.MaximumPayloadBytes
            || Convert.ToHexStringLower(SHA256.HashData(bytes.Span)) != sha256)
            throw new InvalidDataException("Publication payload does not match its content address.");
        using MemoryStream input = new(bytes.ToArray(), writable: false);
        try
        {
            await files.PutAsync(MediaReference.Container, path, input, replaceIfExist: false,
                createIfNotExist: false, cancellationToken: token);
        }
        catch (RequestFailedException error) when (
            error.Status == 409 && error.ErrorCode == "BlobAlreadyExists"
            || error.Status == 412 && error.ErrorCode == "ConditionNotMet")
        {
            // A repeated immutable upload or accepted upload with lost response
            // may already exist. Only exact readback proves that result.
        }
        byte[] stored = await ReadAsync(sha256, bytes.Length, token);
        if (!stored.AsSpan().SequenceEqual(bytes.Span))
            throw new InvalidDataException("Publication payload readback differs.");
    }

    public async Task<byte[]> ReadAsync(string sha256, int maximumBytes, CancellationToken token)
    {
        string path = PathOf(sha256);
        if (maximumBytes is < 1 or > PublicationIntentTransitions.MaximumPayloadBytes)
            throw new ArgumentOutOfRangeException(nameof(maximumBytes));
        // The host must also configure the existing CloudBlobRepository's
        // MaximumDownloadBytes to bound its internal buffered read.
        await using Stream input = await files.GetAsync(MediaReference.Container, path,
            createIfNotExist: false, cancellationToken: token)
            ?? throw new InvalidDataException("Publication payload is missing.");
        if (input.CanSeek && input.Length - input.Position != maximumBytes)
            throw new InvalidDataException("Unexpected publication payload length.");
        byte[] payload = new byte[maximumBytes];
        await input.ReadExactlyAsync(payload, token);
        if (await input.ReadAsync(new byte[1], token) != 0
            || Convert.ToHexStringLower(SHA256.HashData(payload)) != sha256)
            throw new InvalidDataException("Publication payload does not match its durable reference.");
        return payload;
    }
}
