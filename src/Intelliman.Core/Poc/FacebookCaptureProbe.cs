using System.Security.Cryptography;
using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Poc;
using Intelliman.Core.Hosting;
using Niobium.File;

namespace Intelliman.Core.Poc;

// F07 starts after the public reader's Page, publication and image decoding checks.
// No polling, provider credentials, user-facing endpoint or background execution.
public sealed record DecodedPhoto(string ContentType, byte[] Bytes);

public sealed record FacebookSample(
    string PageId, string? AuthorId, string PostId, string Text, long PublishTime,
    string Permalink, DecodedPhoto[] Photos);

public static class FacebookCaptureProbe
{
    public static async Task CaptureAsync(
        HostProfile profile, string configuredPageId, FacebookSample sample, Guid jobId,
        IFileService files, Func<DispatchPostCommand, CancellationToken, Task> publish, CancellationToken token)
    {
        if (profile.Environment != DeploymentEnvironment.Test || profile.Role != HostRole.Edge
            || !profile.FacebookPageWatcherConfigured || profile.WhatsAppWatcherConfigured
            || jobId == Guid.Empty)
        {
            throw new InvalidOperationException("F07 requires a Facebook-only TEST Edge and a nonempty run UUID.");
        }

        if (string.IsNullOrEmpty(configuredPageId) || !configuredPageId.All(char.IsAsciiDigit)
            || sample.PageId != configuredPageId || sample.AuthorId != configuredPageId
            || string.IsNullOrWhiteSpace(sample.PostId) || sample.PublishTime <= 0
            || !sample.Permalink.StartsWith("https://www.facebook.com/", StringComparison.Ordinal)
            || sample.Photos.Length > 12 || (sample.Photos.Length == 0 && string.IsNullOrWhiteSpace(sample.Text))
            || sample.Photos.Any(p => p.ContentType is not ("image/jpeg" or "image/png" or "image/webp")
                || p.Bytes.Length is 0 or > 8 * 1024 * 1024))
        {
            throw new ArgumentException("Unverified Page, post or photo.", nameof(sample));
        }

        DateTimeOffset created = DateTimeOffset.FromUnixTimeSeconds(sample.PublishTime);
        DateTimeOffset observed = DateTimeOffset.UtcNow;
        MediaReference[] media = new MediaReference[sample.Photos.Length];
        for (int index = 0; index < media.Length; index++)
        {
            DecodedPhoto photo = sample.Photos[index];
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

        RelayPost post = new(sample.PageId, sample.PostId, sample.Text, "Facebook", created, observed, sample.Permalink, media);
        token.ThrowIfCancellationRequested();
        await publish(new DispatchPostCommand(1, jobId, "test-only", "poc-v1", post, [new("no-send")]), token);
    }
}