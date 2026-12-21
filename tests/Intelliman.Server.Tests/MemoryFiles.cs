using Intelliman.Contracts.Poc;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Niobium.File;

namespace Intelliman.Server.Tests;

internal sealed class MemoryFiles(string? failure = null, Func<Stream>? read = null) : IFileService
{
    private readonly Dictionary<string, byte[]> blobs = [];

    public int Count => this.blobs.Count;

    public async Task PutAsync(string partition, string filename, Stream stream, bool replaceIfExist = false,
        IDictionary<string, string>? tags = null, bool createIfNotExist = true, CancellationToken cancellationToken = default)
    {
        Assert.AreEqual(MediaReference.MediaContainer, partition);
        Assert.IsFalse(createIfNotExist);
        Assert.AreEqual(filename.StartsWith("/direct/v1/", StringComparison.Ordinal), replaceIfExist);
        if (this.Count == 1 && failure == "write")
        {
            throw new InvalidDataException();
        }

        using MemoryStream buffer = new();
        await stream.CopyToAsync(buffer, cancellationToken);
        if (replaceIfExist)
        {
            this.blobs[filename] = buffer.ToArray();
        }
        else
        {
            this.blobs.Add(filename, buffer.ToArray());
        }
    }

    public Task<Stream?> GetAsync(string partition, string filename, bool createIfNotExist = true,
        CancellationToken cancellationToken = default)
    {
        Assert.AreEqual(MediaReference.MediaContainer, partition);
        Assert.IsFalse(createIfNotExist);
        return Task.FromResult<Stream?>(read?.Invoke() ?? ((this.Count == 2 ? failure : null) switch
        {
            "missing" => null,
            "modified" => new MemoryStream([42]),
            _ => new MemoryStream(this.blobs[filename])
        }));
    }

    public IAsyncEnumerable<string> GetPartitionsAsync(string? prefix = null, CancellationToken cancellationToken = default)
        => throw new NotSupportedException();
    public IAsyncEnumerable<string> ListAsync(string partition, string? prefix = null, bool createIfNotExist = true,
        CancellationToken cancellationToken = default) => throw new NotSupportedException();
    public Task TagAsync(string partition, string filename, IDictionary<string, string> tags,
        CancellationToken cancellationToken = default) => throw new NotSupportedException();
    public Task DeleteAsync(string partition, IEnumerable<string> filename, bool ignoreIfNotExist = true,
        bool createIfNotExist = true, CancellationToken cancellationToken = default) => throw new NotSupportedException();
}