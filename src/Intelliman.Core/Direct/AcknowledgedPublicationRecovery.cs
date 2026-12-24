using Intelliman.Contracts.Direct;

namespace Intelliman.Core.Direct;

public interface IAcknowledgedPublicationScan
{
    Task<AcknowledgedPublicationCursor?> ReadCursorAsync(CancellationToken token);
    Task<PublicationScanPage> ReadPageAsync(string? continuation, int limit, CancellationToken token);
    Task<bool> TryAdvanceAsync(AcknowledgedPublicationCursor? expected, string? continuation, CancellationToken token);
}

public sealed record AcknowledgedRecoveryReceipt(int Pages, int Examined, int Materialized, int Existing,
    int Unresolved, bool CursorConflict, bool ReachedEnd);

// Separate from publication and target due work. The only purpose of this fixed
// acknowledged-state scan is discovering absent manifests/partially created target rows.
public sealed class AcknowledgedPublicationRecovery(IAcknowledgedPublicationScan scan,
    IPublicationIntentStore publications, IPublicationPayloadStore payloads, ITargetDeliveryStore targets,
    DurableDispatchCoordinator coordinator)
{
    public async Task<AcknowledgedRecoveryReceipt> SweepAsync(int maxPages, int pageSize, CancellationToken token)
    {
        if (maxPages is < 1 or > 16 || pageSize is < 1 or > 100)
            throw new ArgumentOutOfRangeException(nameof(maxPages));
        int pages = 0, examined = 0, materialized = 0, existing = 0, unresolved = 0;
        var cursor = await scan.ReadCursorAsync(token);
        Validate(cursor);
        for (; pages < maxPages;)
        {
            token.ThrowIfCancellationRequested();
            string? previous = cursor?.Continuation;
            var page = await scan.ReadPageAsync(previous, pageSize, token);
            PublicationRecovery.ValidateContinuation(page.Continuation);
            if (page.Keys.Count > pageSize || page.Keys.Distinct().Count() != page.Keys.Count ||
                (page.Continuation != null && page.Continuation == previous))
                throw new InvalidDataException("Unbounded acknowledged publication scan page.");
            pages++;
            foreach (var key in page.Keys)
            {
                token.ThrowIfCancellationRequested();
                examined++;
                try
                {
                    var row = await publications.ReadAsync(key.Source, key.Post, token);
                    if (row is null || row.Intent.State != PublicationIntent.Acknowledged)
                        continue;
                    PublicationIntent intent = row.Intent;
                    PublicationIntentTransitions.Validate(intent);
                    if (intent.Source != key.Source || intent.Post != key.Post)
                        throw new InvalidDataException("Acknowledged publication key mismatch.");
                    if (await FullyMaterializedAsync(intent, token))
                    {
                        existing++;
                        continue; // no payload read, binding resolver/session/history or provider call for existing rows
                    }
                    var bytes = await payloads.ReadAsync(intent.PayloadSha256, intent.PayloadLength, token);
                    DispatchPostCommand command = PublicationIntentTransitions.Decode(intent, bytes);
                    // Coordinator rereads authoritative publication/payload/current route, verifies
                    // exact manifest, and creates and reads EVERY target before any claimed submit.
                    var result = await coordinator.RunAsync(command, token);
                    if (await FullyMaterializedAsync(intent, token)) materialized++;
                    if (!result.AllProviderAccepted) unresolved++;
                }
                catch (OperationCanceledException) when (token.IsCancellationRequested) { throw; }
                catch (Exception) { unresolved++; }
            }
            if (!await scan.TryAdvanceAsync(cursor, page.Continuation, token))
                return new(pages, examined, materialized, existing, unresolved, true, false);
            if (page.Continuation is null)
                return new(pages, examined, materialized, existing, unresolved, false, true);
            var next = await scan.ReadCursorAsync(token);
            Validate(next);
            if (next is null || next.Version != checked((cursor?.Version ?? 0) + 1)
                || next.Continuation != page.Continuation)
                return new(pages, examined, materialized, existing, unresolved, true, false);
            cursor = next;
        }
        return new(pages, examined, materialized, existing, unresolved, false, false);
    }

    private async Task<bool> FullyMaterializedAsync(PublicationIntent intent, CancellationToken token)
    {
        FrozenDispatchPlan? plan = await targets.ReadPlanAsync(intent.JobId, token);
        if (plan is null) return false;
        TargetDeliveryLedger.ValidatePlan(plan);
        if (plan.JobId != intent.JobId || plan.PayloadSha256 != intent.PayloadSha256 ||
            plan.PayloadLength != intent.PayloadLength)
            throw new InvalidDataException("Frozen target manifest differs from acknowledged publication.");
        bool all = true;
        foreach (FrozenTarget target in plan.Targets)
        {
            token.ThrowIfCancellationRequested();
            var state = await targets.ReadAsync(target.JobId, target.TargetKey, token);
            if (state is null) { all = false; continue; }
            TargetDeliveryLedger.ValidateState(state);
            TargetDeliveryLedger.RequireSameSnapshot(state, target);
        }
        return all;
    }

    public static void Validate(AcknowledgedPublicationCursor? cursor)
    {
        if (cursor is null) return;
        PublicationRecovery.ValidateContinuation(cursor.Continuation);
        if (cursor.SchemaVersion != 1 || cursor.PartitionKey != AcknowledgedPublicationCursor.Partition ||
            cursor.RowKey != AcknowledgedPublicationCursor.Row || cursor.Version < 1 ||
            string.IsNullOrWhiteSpace(cursor.ETag) || cursor.ETag == "*")
            throw new InvalidDataException("Invalid acknowledged publication checkpoint.");
    }
}
