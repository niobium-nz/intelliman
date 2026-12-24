using Intelliman.Contracts.Direct;

namespace Intelliman.Core.Direct;

internal enum SourcePublicationOutcome
{
    Published,
    PersistedPending
}

// The legacy default is unchanged. The staged durable path acknowledges source
// capture only after the immutable payload and intent are durable. A subsequent
// failed broker call leaves one recoverable intent, rather than a false receipt.
internal static class SourcePublication
{
    private static readonly TimeSpan Lease = TimeSpan.FromMinutes(2);

    internal static async Task<SourcePublicationOutcome> ForwardAsync(DispatchPostCommand command,
        SourceTracking tracking, EdgeRoutes routes, PublicationOutbox? durable,
        Func<DispatchPostCommand, CancellationToken, Task> publish, CancellationToken token)
    {
        if (durable is null)
        {
            await publish(command, token);
            await tracking.RecordAsync(command.Post, token);
            return SourcePublicationOutcome.Published;
        }

        PublicationIntent intent = await durable.CaptureAsync(command, token);
        if (intent.State == PublicationIntent.Acknowledged)
            return SourcePublicationOutcome.Published;

        // No catch covers CaptureAsync. A missing or unconfirmed Table/Blob
        // write must never become a successful source acknowledgment.
        try
        {
            return await durable.TryPublishAsync(intent.Source, intent.Post, Lease, token, routes.Admits)
                ? SourcePublicationOutcome.Published : SourcePublicationOutcome.PersistedPending;
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested)
        {
            throw;
        }
        catch (Exception)
        {
            // Durable intent existed before this failure; do not log provider
            // bodies. Recovery must inspect this row, never rebuild the post.
            return SourcePublicationOutcome.PersistedPending;
        }
    }
}
