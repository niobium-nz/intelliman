using System.Security.Cryptography;
using Intelliman.Contracts.Poc;
using Niobium.File;

namespace Intelliman.Core.Poc;

public sealed record DecodedPhoto(string ContentType, byte[] Bytes);

internal static class CaptureMedia
{
    public static async Task<MediaReference[]> StoreAsync(
        Guid jobId, DecodedPhoto[] photos, IFileService files, CancellationToken token)
    {
        MediaReference[] media = new MediaReference[photos.Length];
        for (int index = 0; index < media.Length; index++)
        {
            DecodedPhoto photo = photos[index];
            MediaReference item = MediaReference.Create(jobId, index, photo.ContentType, photo.Bytes);
            using MemoryStream input = new(photo.Bytes, writable: false);
            await files.PutAsync(item.Container, item.BlobName, input, replaceIfExist: false,
                createIfNotExist: false, cancellationToken: token);
            using Stream? stored = await files.GetAsync(item.Container, item.BlobName,
                createIfNotExist: false, cancellationToken: token);
            if (stored is null || Convert.ToHexStringLower(await SHA256.HashDataAsync(stored, token)) != item.Sha256)
            {
                throw new InvalidDataException("Stored photo missing or changed.");
            }

            media[index] = item;
        }

        return media;
    }
}