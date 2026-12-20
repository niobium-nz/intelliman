// IM-109 (#15). No application Blob upserts. Match the trial's bytes and create once.
using System.Buffers.Binary;
using System.IO.Hashing;
using System.Text;
using Azure;
using Azure.Storage.Blobs;
using Azure.Storage.Blobs.Models;
using Intelliman.Contracts.Direct;
using Niobium.File;
using static Intelliman.EdgeStorageCheck.StorageCheck;

namespace Intelliman.EdgeStorageCheck;

internal sealed class HostedAlbum(BlobContainerClient container, Guid id) : IFileService
{
    internal byte[][] Photos { get; } =
    [
        Photo("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC", id),
        Photo("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNgYPgPAAEDAQAIicLsAAAAAElFTkSuQmCC", id)
    ];

    private readonly Dictionary<string, ETag> versions = [];

    // A valid PNG tEXt chunk before IEND keeps both content addresses unique to this trial.
    private static byte[] Photo(string png, Guid id)
    {
        byte[] image = Convert.FromBase64String(png);
        byte[] chunk = Encoding.ASCII.GetBytes($"tEXtTrial\0{id:N}");
        byte[] crc = new byte[4];
        BinaryPrimitives.WriteUInt32BigEndian(crc, Crc32.HashToUInt32(chunk));
        return [.. image[..^12], 0, 0, 0, (byte)(chunk.Length - 4), .. chunk, .. crc, .. image[^12..]];
    }

    private static string PathFor(byte[] bytes) => MediaReference.Create("image/png", bytes).BlobName;

    internal async Task<bool> AbsentAsync(CancellationToken token)
    {
        bool absent = true;
        foreach (byte[] photo in Photos)
        {
            absent &= !await HasBlobAsync(container.GetBlobClient(PathFor(photo)), token);
        }
        return absent;
    }

    public async Task PutAsync(string partition, string filename, Stream stream, bool replaceIfExist = false,
        IDictionary<string, string>? tags = null, bool createIfNotExist = true, CancellationToken cancellationToken = default)
    {
        Require(partition == MediaReference.Container && replaceIfExist && !createIfNotExist && tags == null);
        byte[] photo = Photos[versions.Count];
        Require(filename == PathFor(photo) && versions.TryAdd(filename, default));
        var data = await BinaryData.FromStreamAsync(stream, cancellationToken);
        Require(data.ToMemory().Span.SequenceEqual(photo));
        BlobUploadOptions options = new() { Conditions = new() { IfNoneMatch = ETag.All } };
        var saved = await container.GetBlobClient(filename).UploadAsync(data, options, cancellationToken);
        versions[filename] = Exact(saved.Value.ETag);
    }

    public async Task<Stream?> GetAsync(string partition, string filename, bool createIfNotExist = true,
        CancellationToken cancellationToken = default)
    {
        Require(partition == MediaReference.Container && !createIfNotExist);
        ETag tag = Exact(versions[filename]);
        BlobDownloadOptions options = new() { Conditions = new() { IfMatch = tag } };
        var read = await container.GetBlobClient(filename).DownloadContentAsync(options, cancellationToken);
        Require(read.Value.Details.ETag == tag);
        return read.Value.Content.ToStream();
    }

    internal async Task RemoveAsync(CancellationToken token)
    {
        Require(versions.Count == Photos.Length);
        foreach (var (path, version) in versions)
        {
            BlobRequestConditions match = new() { IfMatch = Exact(version) };
            var removed = await container.GetBlobClient(path).DeleteAsync(conditions: match, cancellationToken: token);
            Require(removed.Status == 202);
        }
    }

    public IAsyncEnumerable<string> GetPartitionsAsync(string? prefix, CancellationToken token) => throw new NotSupportedException();
    public IAsyncEnumerable<string> ListAsync(string partition, string? prefix, bool create, CancellationToken token) => throw new NotSupportedException();
    public Task TagAsync(string partition, string name, IDictionary<string, string> tags, CancellationToken token) => throw new NotSupportedException();
    public Task DeleteAsync(string partition, IEnumerable<string> names, bool ignore, bool create, CancellationToken token) => throw new NotSupportedException();
}
