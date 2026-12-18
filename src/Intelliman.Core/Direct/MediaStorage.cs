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
        using MemoryStream output = new();
        await stored.CopyToAsync(output, token);
        byte[] bytes = output.ToArray();
        reference.Verify(bytes);
        return bytes;
    }
}
