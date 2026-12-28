using Intelliman.Contracts.Direct;

namespace Intelliman.Core.Direct;

// Derive only query metadata, never authorization. The validated stored state is authoritative.
public sealed record TargetRecoveryIndex(bool Eligible, DateTimeOffset NotBefore, DateTimeOffset Until)
{
    private static readonly DateTimeOffset Unbounded = new(9999, 1, 1, 0, 0, 0, TimeSpan.Zero);
    public static TargetRecoveryIndex From(TargetDeliveryState state)
    {
        TargetDeliveryLedger.ValidateState(state);
        if(state.PendingAcceptedReceipt)return new(true,DateTimeOffset.UnixEpoch,Unbounded);
        bool remaining = !TargetDeliveryLedger.IsExhausted(state);
        bool uncertain = state.State is TargetState.Claimed or TargetState.Uncertain;
        bool historyPending = state.LastHistory is null;
        // A completed bounded history read is not useful to repeat while the
        // reconciliation deadline remains in the future. After attempt cap it
        // is operator evidence, not another automatic dispatch opportunity.
        return new(state.State != TargetState.Complete && (remaining || uncertain && historyPending),
            state.State == TargetState.Claimed ? state.ClaimExpiresAt!.Value
                : state.State == TargetState.Uncertain && !historyPending ? state.ReconcileUntil!.Value
                : state.State == TargetState.Ready && state.RetryNotBefore is { } retryDue ? retryDue
                : DateTimeOffset.UnixEpoch,
            !remaining && uncertain ? state.ReconcileUntil!.Value : Unbounded);
    }

    public bool Due(DateTimeOffset now) => Eligible && NotBefore <= now && now < Until;
}

public sealed record TargetRecoveryKey
{
    public TargetRecoveryKey(string jobId, string targetKey)
    {
        static bool Digest(string? value) => value is { Length: 64 } && value.All(char.IsAsciiHexDigitLower);
        if (!Digest(jobId) || !Digest(targetKey)) throw new InvalidDataException("Invalid recovery target key.");
        JobId = jobId; TargetKey = targetKey;
    }
    public string JobId { get; }
    public string TargetKey { get; }
}

public sealed record TargetRecoveryPage(IReadOnlyList<TargetRecoveryKey> Keys, string? Continuation);
public interface ITargetRecoveryScan
{
    Task<TargetRecoveryCursor?> ReadCursorAsync(CancellationToken token);
    Task<TargetRecoveryPage> ReadPageAsync(DateTimeOffset cutoff, string? continuation, int limit, CancellationToken token);
    Task<bool> TryAdvanceAsync(TargetRecoveryCursor? expected, DateTimeOffset cutoff, string? continuation, CancellationToken token);
}
public sealed record TargetRecoveryReceipt(int Pages, int Examined, int Jobs, int Complete, int Unresolved,
    bool CursorConflict, bool ReachedEnd);

public sealed class TargetRecovery(ITargetRecoveryScan scan, ITargetDeliveryStore targets,
    IPublicationIntentStore publications, IPublicationPayloadStore payloads,
    DurableDispatchCoordinator coordinator, TimeProvider clock)
{
    public async Task<TargetRecoveryReceipt> SweepAsync(int maxPages, int pageSize, CancellationToken token)
    {
        if (maxPages is < 1 or > 16 || pageSize is < 1 or > 100)
            throw new ArgumentOutOfRangeException(nameof(maxPages));
        int pages = 0, examined = 0, jobs = 0, complete = 0, unresolved = 0;
        HashSet<string> seen = new(StringComparer.Ordinal);
        HashSet<string> interruptedDispatches = new(StringComparer.Ordinal);
        TargetRecoveryReceipt Receipt(bool conflict, bool end) =>
            new(pages, examined, jobs, complete, unresolved + interruptedDispatches.Count, conflict, end);

        var cursor = await scan.ReadCursorAsync(token);
        Validate(cursor);
        // A resumed query keeps its fixed cutoff; due work that became eligible is picked up next pass.
        DateTimeOffset cutoff = cursor?.Cutoff ?? clock.GetUtcNow().ToUniversalTime();
        for (; pages < maxPages;)
        {
            token.ThrowIfCancellationRequested();
            string? previous = cursor?.Continuation;
            var page = await scan.ReadPageAsync(cutoff, previous, pageSize, token);
            PublicationRecovery.ValidateContinuation(page.Continuation);
            if (page.Keys.Count > pageSize || page.Keys.Distinct().Count() != page.Keys.Count ||
                (page.Continuation != null && page.Continuation == previous))
                throw new InvalidDataException("Unbounded target scan page.");
            pages++;
            foreach (var key in page.Keys)
            {
                token.ThrowIfCancellationRequested();
                examined++;
                try
                {
                    var row = await targets.ReadAsync(key.JobId, key.TargetKey, token);
                    if (row is null || row.Target.JobId != key.JobId || row.Target.TargetKey != key.TargetKey
                        || !TargetRecoveryIndex.From(row).Due(clock.GetUtcNow()))
                        continue;
                    // A failed live binding can prevent the coordinator from ever reaching
                    // a sibling with durable acceptance. Allow one storage-only pass for
                    // that job, even on a later page. Never dispatch the job twice.
                    bool firstVisit = seen.Add(key.JobId);
                    if (!firstVisit && (!row.PendingAcceptedReceipt || !interruptedDispatches.Remove(key.JobId)))
                        continue;
                    var plan = await targets.ReadPlanAsync(key.JobId, token)
                        ?? throw new InvalidDataException("Missing target recovery manifest.");
                    if (plan.JobId != key.JobId || !plan.Targets.Any(t => t.TargetKey == key.TargetKey))
                        throw new InvalidDataException("Target does not match recovery manifest.");
                    var payload = await payloads.ReadAsync(plan.PayloadSha256, plan.PayloadLength, token);
                    var command = TargetDeliveryLedger.ValidatePayload(plan, payload);
                    var identity = SourceObservation.Identity(command.Post.Source, command.Post.ProviderPostId);
                    var publication = await publications.ReadAsync(identity.Source, identity.Post, token)
                        ?? throw new InvalidDataException("Missing acknowledged publication.");
                    if (publication.Intent.State != PublicationIntent.Acknowledged ||
                        publication.Intent.JobId != key.JobId || publication.Intent.PayloadSha256 != plan.PayloadSha256 ||
                        publication.Intent.PayloadLength != plan.PayloadLength)
                        throw new InvalidDataException("Target recovery publication is not acknowledged.");
                    _ = PublicationIntentTransitions.Decode(publication.Intent, payload);
                    if (firstVisit) jobs++;
                    if(row.PendingAcceptedReceipt)
                    {
                        // This verified receipt is already durable. Finalize its
                        // historical provider evidence independently of a live
                        // sender, current session availability, or send admission.
                        var selected=plan.Targets.Single(t=>t.TargetKey==key.TargetKey);
                        TargetDeliveryLedger.RequireSameSnapshot(row,selected);
                        var completedReceipt=TargetDeliveryLedger.CompletePendingAcceptedReceipt(row);
                        try{_=await targets.TryReplaceAsync(row,completedReceipt,token);}
                        catch(Exception)when(!token.IsCancellationRequested){/* exact readback */}
                        var restored=await targets.ReadAsync(key.JobId,key.TargetKey,token);
                        if(restored is null){unresolved++;continue;}
                        TargetDeliveryLedger.ValidateState(restored);
                        TargetDeliveryLedger.RequireSameSnapshot(restored,selected);
                        if(restored.Index<=row.Index||!restored.Receipts.Take(row.Index).SequenceEqual(row.Receipts)
                            ||restored.Receipts[row.Index]!=completedReceipt.Receipts[row.Index])
                        {unresolved++;continue;}
                        bool allComplete=true;
                        foreach(var item in plan.Targets)
                        {
                            var state=item.TargetKey==key.TargetKey?restored:
                                await targets.ReadAsync(key.JobId,item.TargetKey,token);
                            if(state is null){allComplete=false;break;}
                            TargetDeliveryLedger.ValidateState(state);
                            TargetDeliveryLedger.RequireSameSnapshot(state,item);
                            if(state.State!=TargetState.Complete){allComplete=false;break;}
                        }
                        if(allComplete)complete++;else unresolved++;
                        // Remaining ordinary operations use a later bounded
                        // scan/queue invocation and its normal live binding.
                        continue;
                    }
                    // Coordinator independently rereads authoritative publication, plan, binding and target claims;
                    // completed targets are skipped and unknown operations remain durable.
                    try
                    {
                        var result = await coordinator.RunAsync(command, token);
                        if (result.AllProviderAccepted) complete++;
                        else unresolved++;
                    }
                    catch (Exception) when (!token.IsCancellationRequested)
                    {
                        // This job stays unresolved unless a later receipt proves completion.
                        interruptedDispatches.Add(key.JobId);
                    }
                }
                catch (OperationCanceledException) when (token.IsCancellationRequested) { throw; }
                catch (Exception) { unresolved++; }
            }
            if (!await scan.TryAdvanceAsync(cursor, cutoff, page.Continuation, token))
                return Receipt(true, false);
            if (page.Continuation is null) return Receipt(false, true);
            var next = await scan.ReadCursorAsync(token);
            Validate(next);
            if (next is null || next.Version != checked((cursor?.Version ?? 0) + 1) ||
                next.Continuation != page.Continuation || next.Cutoff != cutoff)
                return Receipt(true, false);
            cursor = next;
        }
        return Receipt(false, false);
    }

    public static void Validate(TargetRecoveryCursor? cursor)
    {
        if (cursor is null) return;
        PublicationRecovery.ValidateContinuation(cursor.Continuation);
        if (cursor.SchemaVersion != 1 || cursor.PartitionKey != TargetRecoveryCursor.Partition ||
            cursor.RowKey != TargetRecoveryCursor.Row || cursor.Version < 1 || string.IsNullOrWhiteSpace(cursor.ETag) ||
            cursor.ETag == "*" || (cursor.Continuation is null) != (cursor.Cutoff is null) ||
            (cursor.Cutoff is { } cutoff && cutoff.Offset != TimeSpan.Zero))
            throw new InvalidDataException("Invalid target recovery checkpoint.");
    }
}
