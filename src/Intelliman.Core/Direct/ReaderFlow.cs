using Intelliman.Contracts.Direct;
using Intelliman.Core.Preprocessing;
using Niobium.SNS;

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

// One flow per request. Native ingress and account authority remain at the host edge.
public sealed class ReaderFlow
{
    private readonly EdgeRoutes? routes;
    private readonly ImageWriter images;
    private readonly SourceTracking tracking;
    private readonly Func<DispatchPostCommand, CancellationToken, Task>? publish;
    private readonly TimeProvider clock;
    private readonly PublicationOutbox? durable;
    private readonly PreprocessRoutes? selection;
    private readonly PreprocessSourceOutbox? preprocess;
    private readonly MonitorPublication? monitor;

    private ReaderFlow(ImageWriter images, SourceTracking tracking, TimeProvider clock)
    {
        this.images = images;
        this.tracking = tracking;
        this.clock = clock;
    }

    public ReaderFlow(EdgeRoutes routes, ImageWriter images, SourceTracking tracking,
        Func<DispatchPostCommand, CancellationToken, Task> publish, TimeProvider clock,
        PublicationOutbox? durable = null, PreprocessRoutes? selection = null, PreprocessSourceOutbox? preprocess = null)
        : this(images, tracking, clock)
    {
        this.routes = routes;
        this.publish = publish;
        this.durable = durable;
        this.selection = selection;
        this.preprocess = preprocess;
    }

    public ReaderFlow(MonitorPublication monitor, ImageWriter images, SourceTracking tracking, TimeProvider clock)
        : this(images, tracking, clock)
    {
        this.monitor = monitor;
    }

    public CaptureStage Stage { get; private set; }
    public bool PublicationPending { get; private set; }

    public async Task CaptureAsync(SocialPublication publication, SocialEndpoint expectedSource,
        SourceIdentity source, ISocialMediaReader originatingReader, Func<CancellationToken,Task> verifyRuntime,
        CancellationToken token)
    {
        Stage = CaptureStage.Payload;
        if (expectedSource.Channel != SocialChannel.WhatsApp || publication.Source != expectedSource
            || source.Provider != SourceKind.WhatsApp || publication.UnsupportedMedia)
            throw new InvalidDataException("Unexpected or unsupported selected inbound publication.");

        monitor?.RequireSource(source);
        Stage = CaptureStage.Lookup;
        bool observed = await tracking.WasObservedAsync(source, publication.Id, token);
        if (observed)
            return;

        // Runtime/account proof is the explicit owning host's native action,
        // performed after deduplication and before any media/publication.
        Stage = CaptureStage.Runtime;
        await verifyRuntime(token);
        List<MediaReference> media = [];
        foreach (SocialMediaReference reference in publication.Media)
        {
            Stage = CaptureStage.Image;
            SocialMediaContent image = await originatingReader.DownloadAsync(reference, token);
            media.Add(await images.StoreAsync(image.ContentType, image.Bytes.ToArray(), token));
        }

        Stage = CaptureStage.Route;
        RelayPost post = new(source, publication.Id, publication.PublishedAt, clock.GetUtcNow(), publication.Text, media);
        if (monitor is not null)
        {
            SourcePostPublication publicationToQueue = monitor.Prepare(post);
            Stage = CaptureStage.Publication;
            await monitor.PublishAsync(publicationToQueue, token);
            Stage = CaptureStage.Observation;
            await tracking.RecordAsync(post, token);
            return;
        }
        DispatchPostCommand command = routes!.Route(post);
        Stage = CaptureStage.Publication;
        if (durable is null && selection?.IsSelected(command) != true)
        {
            await publish!(command, token);
            Stage = CaptureStage.Observation;
            await tracking.RecordAsync(post, token);
        }
        else
        {
            PublicationPending = await SourcePublication.ForwardAsync(command, tracking, routes!,
                durable, publish!, token, selection, preprocess) == SourcePublicationOutcome.PersistedPending;
        }
    }
}
