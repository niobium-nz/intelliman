using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Poc;
using Intelliman.Core.Hosting;
using Niobium.File;

namespace Intelliman.Core.Poc;

// F08 receives only the bounded incoming group sample, never a WAHA session or sending client.
public sealed record WhatsAppSample(
    string GroupId, string MessageId, bool? FromMe, string Text, long Timestamp, DecodedPhoto? Photo);

public static class WhatsAppCaptureProbe
{
    public static async Task CaptureAsync(
        HostProfile profile, string configuredGroupId, WhatsAppSample sample, Guid jobId,
        IFileService files, Func<DispatchPostCommand, CancellationToken, Task> publish, CancellationToken token)
    {
        if (profile.Environment != DeploymentEnvironment.Test || profile.Role != HostRole.Edge
            || !profile.WhatsAppWatcherConfigured || profile.FacebookPageWatcherConfigured || jobId == Guid.Empty)
        {
            throw new InvalidOperationException("F08 requires a WhatsApp-only TEST Edge and a nonempty run UUID.");
        }

        if (string.IsNullOrEmpty(configuredGroupId) || !configuredGroupId.EndsWith("@g.us", StringComparison.Ordinal)
            || configuredGroupId[..^5].Split('-') is not { Length: 1 or 2 } parts
            || parts.Any(part => part.Length == 0 || !part.All(char.IsAsciiDigit))
            || sample.GroupId != configuredGroupId || sample.FromMe is not false
            || string.IsNullOrWhiteSpace(sample.MessageId) || string.IsNullOrWhiteSpace(sample.Text)
            || sample.Timestamp <= 0 || sample.Photo is { } image && (image.ContentType is not ("image/jpeg" or "image/png")
                || image.Bytes.Length is 0 or > 8 * 1024 * 1024))
        {
            throw new ArgumentException("Expected an incoming text or captioned image from the TEST group.", nameof(sample));
        }

        DateTimeOffset created = DateTimeOffset.FromUnixTimeSeconds(sample.Timestamp);
        DateTimeOffset observed = DateTimeOffset.UtcNow;
        MediaReference[] media = await CaptureMedia.StoreAsync(jobId, sample.Photo is null ? [] : [sample.Photo], files, token);
        RelayPost post = new(sample.GroupId, sample.MessageId, sample.Text, "WhatsApp", created, observed, null, media);
        token.ThrowIfCancellationRequested();
        await publish(new DispatchPostCommand(1, jobId, "test-only", "poc-v1", post, [new("no-send")]), token);
    }
}