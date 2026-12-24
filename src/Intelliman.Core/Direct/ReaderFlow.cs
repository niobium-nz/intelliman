using Intelliman.Contracts.Direct;
using Intelliman.Core.Preprocessing;
using Niobium.WhatsApp.Waha;

namespace Intelliman.Core.Direct;

public enum CaptureStage
{
    Payload,
    Lookup,
    Runtime,
    Image,
    Route,
    Publication,
    Observation
}

// One flow per request. Keep the message and download on the same client instance.
public sealed class ReaderFlow(IWahaReader reader, EdgeRoutes routes, ImageWriter images,
    SourceTracking tracking, Func<DispatchPostCommand, CancellationToken, Task> publish, TimeProvider clock,
    PublicationOutbox? durable = null, PreprocessRoutes? selection = null, PreprocessSourceOutbox? preprocess = null)
{
    public CaptureStage Stage { get; private set; }
    public bool PublicationPending { get; private set; }

    public async Task CaptureAsync(ReadOnlyMemory<byte> envelope, IReadOnlyDictionary<string, SourceIdentity> sources,
        CancellationToken token)
    {
        Stage = CaptureStage.Payload;
        foreach ((string group, SourceIdentity source) in sources)
        {
            WahaMessage? message = reader.ReadMessage(envelope, group);
            if (message == null)
            {
                continue;
            }

            Stage = CaptureStage.Lookup;
            bool observed = await tracking.WasObservedAsync(source, message.MessageId, token);
            if (observed)
            {
                return;
            }

            Stage = CaptureStage.Runtime;
            await reader.VerifyRuntimeAsync(token);
            List<MediaReference> media = [];
            if (message.ImageContentType != null)
            {
                Stage = CaptureStage.Image;
                WahaImage image = await reader.DownloadImageAsync(message, token);
                media.Add(await images.StoreAsync(image.ContentType, image.Bytes.ToArray(), token));
            }

            Stage = CaptureStage.Route;
            RelayPost post = new(source, message.MessageId, message.Timestamp, clock.GetUtcNow(), message.Text, media);
            DispatchPostCommand command = routes.Route(post);
            Stage = CaptureStage.Publication;
            if (durable is null && selection?.IsSelected(command) != true)
            {
                await publish(command, token);
                Stage = CaptureStage.Observation;
                await tracking.RecordAsync(post, token);
            }
            else
            {
                PublicationPending = await SourcePublication.ForwardAsync(command, tracking, routes,
                    durable, publish, token, selection, preprocess) == SourcePublicationOutcome.PersistedPending;
            }
            return;
        }
    }
}
