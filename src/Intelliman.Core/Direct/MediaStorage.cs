using Intelliman.Contracts.Direct;
using Niobium.File;

namespace Intelliman.Core.Direct;

public sealed class ImageWriter(IFileService files)
{
    public async Task<MediaReference> StoreAsync(string contentType, byte[] bytes, CancellationToken token)
    {
        MediaReference reference = MediaReference.Create(contentType, bytes);
        using MemoryStream input = new(bytes, writable: false);
        await files.PutAsync(MediaReference.Container, reference.BlobName, input,
            replaceIfExist: true, createIfNotExist: false, cancellationToken: token);
        return reference;
    }
}

public sealed class ImageReader(IFileService files)
{
    public async Task<byte[]> ReadAsync(MediaReference reference, CancellationToken token)
    {
        await using Stream stored = await files.GetAsync(MediaReference.Container, reference.BlobName,
            createIfNotExist: false, cancellationToken: token) ?? throw new InvalidDataException("Image is missing.");
        byte[] bytes = await ReadBoundedAsync(stored, token);
        reference.Verify(bytes);
        return bytes;
    }

    private static async Task<byte[]> ReadBoundedAsync(Stream stream, CancellationToken token)
    {
        // The current Blob adapter returns a seekable stream. Allocate just the
        // result array rather than copying that stream into a growing buffer.
        if (stream.CanSeek)
        {
            long remaining = stream.Length - stream.Position;
            if (remaining is < 0 or > MediaReference.MaximumBytes)
            {
                throw new InvalidDataException("Image exceeds the supported size.");
            }

            byte[] exact = new byte[(int)remaining];
            await stream.ReadExactlyAsync(exact, token);
            if (await stream.ReadAsync(new byte[1], token) != 0)
            {
                throw new InvalidDataException("Image length changed during download.");
            }

            return exact;
        }

        using MemoryStream output = new();
        byte[] buffer = new byte[16384];
        while (true)
        {
            // A single extra byte distinguishes a full valid image from an oversized one.
            int left = MediaReference.MaximumBytes - (int)output.Length;
            int count = await stream.ReadAsync(buffer.AsMemory(0, Math.Min(buffer.Length, left + 1)), token);
            if (count == 0)
            {
                return output.ToArray();
            }

            if (count > left)
            {
                throw new InvalidDataException("Image exceeds the supported size.");
            }

            output.Write(buffer, 0, count);
        }
    }
}