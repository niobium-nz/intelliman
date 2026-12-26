using System.Collections.Immutable;
using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Recovery;
using Intelliman.Core.Recovery;
using System.Security.Cryptography;

namespace Intelliman.Core.Direct;

public sealed record VerifiedDispatchBinding(string AccountAlias, string GroupAlias, string BindingSha256, bool OwningIdentityVerified);
public sealed record VerifiedDispatchRoute(string ConfigurationVersion, string RouteId, SourceIdentity Source,
    ImmutableArray<VerifiedDispatchBinding> Bindings);

// Server-owned route and worker configuration, not claims carried in a queue message.
// Resolve the exact active route including ordering, and verify owning account/group
// identifiers before returning opaque binding digests. Never infer ownership by content.
public interface IDispatchBindingResolver
{
    Task<VerifiedDispatchRoute> ResolveAsync(DispatchPostCommand command, CancellationToken token);
}

public enum DispatchSubmissionOutcome { Unknown, ProvenBeforeSubmitFailure, ProviderAccepted }
public sealed record DispatchSubmissionResult(DispatchSubmissionOutcome Outcome, string? VerifiedBindingSha256 = null,
    string? VerifiedProviderIdentitySha256 = null);
public sealed record DispatchSubmissionRequest(DispatchPostCommand Command, FrozenTarget Target, int OperationIndex,
    string ClaimId, DateTimeOffset SubmitDeadline);

// Exactly one operation, no internal submit/retry loop. Independently verify current
// revision, owning account/group binding, exact frozen media/text, and selected-engine
// response identity. No submission may begin after SubmitDeadline or cancellation.
// A cancellation/timeout/exception after possible submission is UNKNOWN. Only return
// ProvenBeforeSubmitFailure when the adapter knows no provider submission occurred.
public interface IDurableDispatchTransport
{
    Task<DispatchSubmissionResult> SubmitAsync(DispatchSubmissionRequest request, CancellationToken token);
}

public enum DurableDispatchOutcome { ProviderAccepted, Retryable, InFlight, Uncertain, ActionRequired }
public sealed record DurableDispatchTargetResult(string TargetKey, DurableDispatchOutcome Outcome, int AcceptedOperations);
public sealed record DurableDispatchRepairResult(Guid RepairId,string TargetKey,int OperationIndex,bool GrantConsumed,bool OperationAccepted,
    DurableDispatchOutcome Outcome,int AcceptedOperations);
public sealed record DurableDispatchResult(string JobId, ImmutableArray<DurableDispatchTargetResult> Targets)
{
    public bool AllProviderAccepted => Targets.All(t => t.Outcome == DurableDispatchOutcome.ProviderAccepted);
}

// Only the owning configured role may attach this execution authority. An incoming
// request cannot choose a scope or actor even if it knows a durable grant key.
public sealed record DeadLetterExecutionAuthority(DeadLetterScope Scope, Guid ActorTenant, Guid ActorSubject)
{
    public override string ToString() => nameof(DeadLetterExecutionAuthority);
}

// No worker wiring or delivery activation. All durable state is #19 publication and
// #20 manifest/target state. A queue retry invokes this coordinator, not the transport.
public sealed class DurableDispatchCoordinator(IPublicationIntentStore publications, IPublicationPayloadStore payloads,
    ITargetDeliveryStore targets, IDispatchBindingResolver bindings, IDurableDispatchTransport transport,
    ITargetHistory history, TimeProvider clock, IDispatchAdmissionGate? gate = null, IDeadLetterRepairIntentStore? repairIntents = null,
    TargetRetryPolicy? retryPolicy = null, DeadLetterExecutionAuthority? repairAuthority = null)
{
    // Compatibility name for existing callers/tests; actual limit is per target.
    public const int MaximumAttemptsPerOperation = TargetRetryPolicy.DefaultAttemptLimit;
    private readonly TargetRetryPolicy configuredRetryPolicy = retryPolicy ?? TargetRetryPolicy.Default;
    private static readonly TimeSpan OperationBudget = TimeSpan.FromSeconds(20);
    private static readonly TimeSpan PersistenceBudget = TimeSpan.FromSeconds(15);
    private static readonly TimeSpan HistoryBudget = TimeSpan.FromSeconds(10);

    public async Task<DurableDispatchResult> RunAsync(DispatchPostCommand received, CancellationToken token)
    {
        var (publication,command,plan) = await PrepareAsync(received,true,token);
        var results = ImmutableArray.CreateBuilder<DurableDispatchTargetResult>();
        foreach (var target in plan.Targets)
        {
            token.ThrowIfCancellationRequested();
            results.Add(await RunTargetAsync(publication,command,plan,target,token));
        }
        return new(command.JobId,results.ToImmutable());
    }

    public async Task<DurableDispatchTargetResult> RunSelectedAsync(DispatchPostCommand received,string targetKey,CancellationToken token)
    {
        var (publication,command,plan)=await PrepareAsync(received,false,token);
        var target=plan.Targets.SingleOrDefault(t=>t.TargetKey==targetKey)
            ??throw new InvalidOperationException("Selected target is not part of the existing frozen job.");
        return await RunTargetAsync(publication,command,plan,target,token);
    }

    private async Task<(StoredPublicationIntent Publication,DispatchPostCommand Command,FrozenDispatchPlan Plan)> PrepareAsync(
        DispatchPostCommand received,bool allowCreate,CancellationToken token)
    {
        var key = SourceObservation.Identity(received.Post.Source, received.Post.ProviderPostId);
        StoredPublicationIntent row = await publications.ReadAsync(key.Source, key.Post, token)
            ?? throw new InvalidOperationException("Missing authoritative publication.");
        var intent = row.Intent;
        if (intent.Source != key.Source || intent.Post != key.Post || intent.JobId != received.JobId
            || intent.State is not (PublicationIntent.Publishing or PublicationIntent.Acknowledged))
            throw new InvalidOperationException("Publication is not an admitted queue handoff.");
        byte[] payload = await payloads.ReadAsync(intent.PayloadSha256, intent.PayloadLength, token);
        DispatchPostCommand command = PublicationIntentTransitions.Decode(intent, payload);
        if (!payload.AsSpan().SequenceEqual(JsonSerializer.SerializeToUtf8Bytes(received, JsonSerializerOptions.Web)))
            throw new InvalidOperationException("Queue command differs from frozen publication.");

        VerifiedDispatchRoute route = await bindings.ResolveAsync(command, token);
        if (route.ConfigurationVersion != command.ConfigurationVersion || route.RouteId != command.RouteId
            || route.Source != command.Post.Source || route.Bindings.IsDefaultOrEmpty
            || route.Bindings.Length != command.Destinations.Count || route.Bindings.Length > TargetDeliveryLedger.MaximumTargets
            || route.Bindings.Any(b => !b.OwningIdentityVerified || b.AccountAlias != route.Bindings[0].AccountAlias)
            || !route.Bindings.Select(b => b.GroupAlias).SequenceEqual(command.Destinations.Select(d => d.DestinationId)))
            throw new InvalidOperationException("Route ownership or revision not verified.");

        var expected = TargetDeliveryLedger.FreezePlan(command, route.Bindings[0].AccountAlias,
            route.Bindings.Select(b => b.BindingSha256).ToArray());
        _ = TargetDeliveryLedger.ValidatePayload(expected, payload);
        var plan = await targets.ReadPlanAsync(command.JobId, token);
        if (plan == null)
        {
            if (!allowCreate) throw new InvalidOperationException("Repair requires an existing frozen manifest.");
            // A lost create response is safe only after exact manifest readback.
            try { _ = await targets.TryCreatePlanAsync(expected, token); }
            catch (Exception) when (!token.IsCancellationRequested) { /* read back */ }
            plan = await targets.ReadPlanAsync(command.JobId, token)
                ?? throw new InvalidOperationException("Manifest creation unconfirmed.");
        }
        TargetDeliveryLedger.RequireSamePlan(plan, expected);
        _ = TargetDeliveryLedger.ValidatePayload(plan, payload);

        // Resolve/freeze/create/read EVERY target before any transport call. No
        // cross-entity atomicity assumed; a later invocation repairs partial creates.
        foreach (var target in plan.Targets)
        {
            var state = await targets.ReadAsync(target.JobId, target.TargetKey, token);
            if (state == null)
            {
                if (!allowCreate) throw new InvalidOperationException("Repair requires existing target rows.");
                try { _ = await targets.TryCreateAsync(TargetDeliveryLedger.Initial(target, configuredRetryPolicy), token); }
                catch (Exception) when (!token.IsCancellationRequested) { /* read back */ }
            }
            _ = await ReadAsync(target, token);
        }
        return (row,command,plan);
    }

    private async Task<DurableDispatchTargetResult> RunTargetAsync(StoredPublicationIntent publication,
        DispatchPostCommand command,FrozenDispatchPlan plan,FrozenTarget target,CancellationToken token)
    {
        // Each successful iteration completes exactly one ordered operation. Stop
        // immediately on a refused/unknown operation; other targets remain independent.
        for (int operation = 0; operation < target.Operations.Length; operation++)
        {
            var state = await ReadAsync(target, token);
            var now = clock.GetUtcNow();
            if (state.State == TargetState.Complete)
                return Result(state, DurableDispatchOutcome.ProviderAccepted);
            if (state.PendingAcceptedReceipt)
            {
                // Finalize only the durable direct evidence. This is an
                // ordinary conditional storage transition, not a provider call
                // or history probe, and remains recoverable after the deadline.
                var completed=await ReplaceReadAsync(state,TargetDeliveryLedger.CompletePendingAcceptedReceipt(state),token);
                if(completed==null)return Result(state,DurableDispatchOutcome.Uncertain);
                if(completed.State==TargetState.Complete)return Result(completed,DurableDispatchOutcome.ProviderAccepted);
                continue;
            }
            if (state.State == TargetState.Claimed && now < state.ClaimExpiresAt)
                return Result(state, DurableDispatchOutcome.InFlight);
            if (state.State is TargetState.Claimed or TargetState.Uncertain && now < state.ReconcileUntil)
            {
                // While the durable reconciliation window is open, no new send.
                // Once it expires, ordinary relay may claim the same unfinished
                // operation again, accepting possible duplicates within its cap.
                if (state.State == TargetState.Claimed)
                {
                    var expired = TargetDeliveryLedger.Admit(state, now, Guid.NewGuid().ToString("N")).State;
                    var replacement = await ReplaceReadAsync(state, expired, token);
                    if (replacement == null)
                        return Result(state, DurableDispatchOutcome.Uncertain);
                    state = replacement;
                }
                var reconciled = await TryHistoryAsync(state, token);
                if (reconciled == null || reconciled.Index == state.Index)
                    return Result(reconciled ?? state, DurableDispatchOutcome.Uncertain);
                if (reconciled.State == TargetState.Complete)
                    return Result(reconciled, DurableDispatchOutcome.ProviderAccepted);
                continue;
            }
            // Durable attempt count and deadline make exhaustion deterministic
            // across restarts without a second authoritative state store.
            if (TargetDeliveryLedger.IsExhausted(state))
                return Result(state, DurableDispatchOutcome.ActionRequired);
            if (state.RetryNotBefore is { } retryDue && now < retryDue)
                return Result(state, DurableDispatchOutcome.Retryable);

            string claimId = Guid.NewGuid().ToString("N");
            var permit = gate == null ? null : await gate.TryGrantAsync(command,publication,plan,state,claimId,null,token);
            if (gate != null && !ValidPermit(permit,state,claimId,clock.GetUtcNow()))
                return Result(state,DurableDispatchOutcome.Retryable);
            var admission = TargetDeliveryLedger.Admit(state, clock.GetUtcNow(), claimId, configuredRetryPolicy);
            if (admission.Admission != TargetAdmission.Claimed)
                return Result(state, admission.Admission == TargetAdmission.Exhausted
                    ? DurableDispatchOutcome.ActionRequired : DurableDispatchOutcome.Retryable);
            var admitted = await ReplaceReadAsync(state,admission.State,token);
            if (admitted == null) return Result(state,DurableDispatchOutcome.InFlight);
            var (recorded,outcome) = await SubmitClaimAsync(command,target,admitted,permit,token);
            if (recorded.Index <= admitted.Index || recorded.State == TargetState.Complete)
                return Result(recorded,outcome);
            token.ThrowIfCancellationRequested();
        }
        // Concurrency may have progressed a row between iterations; final read is
        // authoritative, and an incomplete row is not claimed as accepted.
        var final = await ReadAsync(target, token);
        return Result(final, final.State == TargetState.Complete ? DurableDispatchOutcome.ProviderAccepted : DurableDispatchOutcome.Retryable);
    }

    private async Task<(TargetDeliveryState State,DurableDispatchOutcome Outcome)> SubmitClaimAsync(
        DispatchPostCommand command,FrozenTarget target,TargetDeliveryState admitted,DispatchAdmissionPermit? permit,CancellationToken token)
    {
        string claimId = admitted.ClaimId!;
            // Unique claim AND fresh read ETag are required even when CAS returned
            // success; if the response was lost, exact readback may prove ownership.
            var now = clock.GetUtcNow();
            var deadline = now + OperationBudget;
            if (permit != null && permit.ExpiresAt < deadline) deadline = permit.ExpiresAt;
            if (deadline <= now)
                return (admitted,DurableDispatchOutcome.Uncertain);
            var callBudget = deadline - now;
            if (admitted.ClaimExpiresAt <= deadline + PersistenceBudget)
                return (admitted,DurableDispatchOutcome.Uncertain);
            token.ThrowIfCancellationRequested();

            DispatchSubmissionResult response;
            using (var budget = new CancellationTokenSource(callBudget, clock))
            using (var call = CancellationTokenSource.CreateLinkedTokenSource(token, budget.Token))
            {
                try
                {
                    response = await transport.SubmitAsync(new(command, target, admitted.Index, claimId, deadline), call.Token)
                        .WaitAsync(callBudget, clock, token);
                }
                catch (Exception)
                {
                    response = new(DispatchSubmissionOutcome.Unknown);
                }
            }
            // After possible submission, persist uncertainty/receipt even if caller
            // canceled. Bounded independent cleanup never issues a second send.
            using var cleanup = new CancellationTokenSource(PersistenceBudget, clock);
            now = clock.GetUtcNow();
            bool hasVerifiedIdentity = response.VerifiedBindingSha256 == target.BindingSha256
                && Digest(response.VerifiedProviderIdentitySha256);
            bool accepted = response.Outcome == DispatchSubmissionOutcome.ProviderAccepted && hasVerifiedIdentity;
            bool refused = response.Outcome == DispatchSubmissionOutcome.ProvenBeforeSubmitFailure
                && response.VerifiedProviderIdentitySha256 == null;
            if(now>=admitted.ClaimExpiresAt)
            {
                if(accepted)
                {
                    // The response is known; if the exact old claim still
                    // owns the row, CAS can preserve its receipt without
                    // reopening a send. A newer claim/state always wins.
                    var late=await ReadAsync(target,cleanup.Token);
                    if(ExactReceipt(late,admitted,response.VerifiedProviderIdentitySha256!))
                        return (late,late.State==TargetState.Complete?DurableDispatchOutcome.ProviderAccepted:DurableDispatchOutcome.Retryable);
                    if(Exact(late,admitted)&&late.StoreETag==admitted.StoreETag)
                    {
                        var evidence=TargetDeliveryLedger.PreserveAcceptedReceipt(late,late.Version,claimId,response.VerifiedProviderIdentitySha256!);
                        var preserved=await ReplaceReadAsync(late,evidence,cleanup.Token);
                        return (preserved??admitted,DurableDispatchOutcome.Uncertain);
                    }
                }
                return (admitted,DurableDispatchOutcome.Uncertain);
            }
            TargetDeliveryState next = accepted
                ? TargetDeliveryLedger.Acknowledge(admitted, admitted.Version, claimId, now, response.VerifiedProviderIdentitySha256!)
                : refused
                    ? TargetDeliveryLedger.RefuseBeforeSubmit(admitted, admitted.Version, claimId, now)
                    : TargetDeliveryLedger.MarkUncertain(admitted, admitted.Version, claimId, now,
                        hasVerifiedIdentity ? response.VerifiedProviderIdentitySha256 : null);
            TargetDeliveryState? recorded = await ReplaceReadAsync(admitted, next, cleanup.Token);
            if (recorded == null)
            {
                // Retry only the identical storage transition when the exact original
                // claim/ETag still exists and is live. Never re-submit the operation.
                var current = await ReadAsync(target, cleanup.Token);
                if (Exact(current, admitted) && current.StoreETag == admitted.StoreETag
                    && clock.GetUtcNow() < admitted.ClaimExpiresAt)
                    recorded = await ReplaceReadAsync(current, next, cleanup.Token);
                else if (accepted && ExactReceipt(current, admitted, response.VerifiedProviderIdentitySha256!))
                    recorded = current;
            }
            if (recorded == null && accepted)
            {
                // A known accepted receipt whose acknowledgement could not be
                // written remains proof of provider acceptance, distinct from
                // an ambiguous provider identity. Preserve only on exact CAS.
                var current = await ReadAsync(target, cleanup.Token);
                now = clock.GetUtcNow();
                if (Exact(current, admitted) && current.StoreETag == admitted.StoreETag)
                {
                    var uncertain = TargetDeliveryLedger.PreserveAcceptedReceipt(current, current.Version, claimId,
                        response.VerifiedProviderIdentitySha256!);
                    var preserved = await ReplaceReadAsync(current, uncertain, cleanup.Token);
                    return (preserved ?? admitted,DurableDispatchOutcome.Uncertain);
                }
                if (ExactReceipt(current, admitted, response.VerifiedProviderIdentitySha256!))
                    recorded = current;
            }
            if (recorded == null)
                return (admitted,DurableDispatchOutcome.Uncertain);
            if (!accepted)
                return (recorded,refused
                    ? TargetDeliveryLedger.IsExhausted(recorded) ? DurableDispatchOutcome.ActionRequired : DurableDispatchOutcome.Retryable
                    : DurableDispatchOutcome.Uncertain);
        return (recorded,recorded.State == TargetState.Complete ? DurableDispatchOutcome.ProviderAccepted : DurableDispatchOutcome.Retryable);
    }

    private static bool ValidPermit(DispatchAdmissionPermit? permit,TargetDeliveryState target,string claimId,DateTimeOffset now)
        => permit != null && permit.JobId == target.Target.JobId && permit.TargetKey == target.Target.TargetKey
            && permit.TargetVersion == target.Version && permit.TargetETag == target.StoreETag && permit.ClaimId == claimId
            && permit.ExpiresAt.Offset == TimeSpan.Zero && permit.ExpiresAt > now;

    // Explicit one admitted repair grant, exactly one operation. It never
    // requeues a message, recreates a plan, resets attempts, or processes siblings.
    // The normal Dispatcher must supply its actual gate and authoritative store.
    public async Task<DurableDispatchRepairResult> RunRepairAsync(DeadLetterScope scope,string ownershipKey,Guid repairId,Guid actorTenant,Guid actorSubject,CancellationToken token)
    {
        if (gate == null || repairIntents == null || repairAuthority is null || scope is null || repairAuthority.Scope != scope
            || repairAuthority.ActorTenant != actorTenant || repairAuthority.ActorSubject != actorSubject || scope.Queue != RelayQueue.Dispatch
            || repairId == Guid.Empty || actorTenant == Guid.Empty || actorSubject == Guid.Empty || !Digest(ownershipKey))
            throw new InvalidOperationException("Audited repair execution is unavailable.");
        string scopeKey = DeadLetterRepairAdmission.ScopeKey(scope);
        var grant = await repairIntents.ReadAsync(scopeKey,ownershipKey,token);
        if (grant == null || grant.ScopeKey != scopeKey || grant.OwnershipKey != ownershipKey || grant.RepairId != repairId.ToString("N")
            || string.IsNullOrWhiteSpace(grant.ETag) || grant.ETag == "*" || grant.Action != (int)RepairAction.ResumeExhausted
            || grant.ActorTenant != actorTenant || grant.ActorSubject != actorSubject || string.IsNullOrWhiteSpace(grant.Reason)
            || !Digest(grant.JobId) || !Digest(grant.Fingerprint) || !Digest(grant.OwnershipSha256) || !Digest(grant.PlanSha256)
            || !Digest(grant.TargetKey) || !Digest(grant.PublicationPost) || string.IsNullOrWhiteSpace(grant.PublicationSource)
            || string.IsNullOrWhiteSpace(grant.PublicationETag) || grant.PublicationETag == "*"
            || string.IsNullOrWhiteSpace(grant.TargetETag) || grant.TargetETag == "*" || grant.OperationIndex is null or < 0
            || grant.TargetVersion is null or < 0 || grant.GrantedAttempt is null or < 2
            || grant.RecordedAt.Offset != TimeSpan.Zero || grant.RecordedAt > clock.GetUtcNow())
            throw new InvalidOperationException("Exact durable repair grant unavailable.");
        var saved = await publications.ReadAsync(grant.PublicationSource,grant.PublicationPost!,token)
            ?? throw new InvalidOperationException("Repair publication missing.");
        if (saved.Intent.JobId != grant.JobId || saved.Intent.Source != grant.PublicationSource || saved.Intent.Post != grant.PublicationPost)
            throw new InvalidOperationException("Repair publication identity changed.");
        var bytes = await payloads.ReadAsync(saved.Intent.PayloadSha256,saved.Intent.PayloadLength,token);
        var received = PublicationIntentTransitions.Decode(saved.Intent,bytes);
        var (publication,command,plan) = await PrepareAsync(received,false,token);
        var target = plan.Targets.SingleOrDefault(t => t.TargetKey == grant.TargetKey)
            ?? throw new InvalidOperationException("Repair target not in frozen manifest.");
        var current = await ReadAsync(target,token);
        string fingerprint = Convert.ToHexStringLower(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(grant)));
        var audit = new TargetRepairClaim(repairId,fingerprint,grant.OperationIndex.Value,grant.GrantedAttempt.Value,grant.TargetVersion.Value);
        if (current.LastRepairClaim?.RepairId == repairId)
        {
            if (current.LastRepairClaim != audit) throw new InvalidOperationException("Repair identity conflict.");
            // The grant was consumed atomically with its claim; restart or lost
            // acknowledgement may read status only, never invoke transport again.
            return RepairResult(current,audit);
        }
        if (publication.ETag != grant.PublicationETag || plan.PlanSha256 != grant.PlanSha256
            || current.StoreETag != grant.TargetETag || current.Version != grant.TargetVersion || current.Index != grant.OperationIndex
            || current.State != TargetState.Ready || !TargetDeliveryLedger.IsExhausted(current)
            || grant.GrantedAttempt != checked(current.Attempts + 1))
            throw new InvalidOperationException("Repair ownership or operation changed.");
        List<TargetDeliveryState> rows = [];
        foreach (var frozen in plan.Targets) rows.Add(await ReadAsync(frozen,token));
        if (DeadLetterOwnership.Compute(scope,publication,plan,rows) != grant.OwnershipSha256
            || rows.Any(r => r.State is TargetState.Claimed or TargetState.Uncertain))
            throw new InvalidOperationException("Repair ownership evidence changed or unresolved target remains.");
        string claimId = Guid.NewGuid().ToString("N");
        var permit = await gate.TryGrantAsync(command,publication,plan,current,claimId,repairId,token);
        if (!ValidPermit(permit,current,claimId,clock.GetUtcNow()))
            return new(repairId,target.TargetKey,audit.OperationIndex,false,false,DurableDispatchOutcome.Retryable,current.Index);
        var claimed = TargetDeliveryLedger.AdmitRepair(current,clock.GetUtcNow(),claimId,audit);
        var admitted = await ReplaceReadAsync(current,claimed,token);
        if (admitted == null)
        {
            var observed = await ReadAsync(target,token);
            if (observed.LastRepairClaim == audit) return RepairResult(observed,audit);
            throw new InvalidOperationException("Repair claim ownership lost.");
        }
        var (recorded,_) = await SubmitClaimAsync(command,target,admitted,permit,token);
        return RepairResult(recorded,audit);
    }

    private DurableDispatchRepairResult RepairResult(TargetDeliveryState state,TargetRepairClaim audit)
    {
        bool accepted = state.Index > audit.OperationIndex;
        DurableDispatchOutcome outcome = accepted ? DurableDispatchOutcome.ProviderAccepted
            : state.State == TargetState.Claimed && clock.GetUtcNow() < state.ClaimExpiresAt ? DurableDispatchOutcome.InFlight
            : state.State is TargetState.Claimed or TargetState.Uncertain ? DurableDispatchOutcome.Uncertain
            : DurableDispatchOutcome.ActionRequired;
        return new(audit.RepairId,state.Target.TargetKey,audit.OperationIndex,true,accepted,outcome,state.Index);
    }

    private async Task<TargetDeliveryState?> TryHistoryAsync(TargetDeliveryState state, CancellationToken token)
    {
        if (state.LastHistory != null || clock.GetUtcNow() + HistoryBudget >= state.ReconcileUntil)
            return null;
        // Reserve the single history read durably as Inconclusive before I/O.
        // Only an affirmative CAS, not an identical readback, grants this read:
        // two workers could write the same marker. A lost reservation response
        // is deliberately treated as consumed, sacrificing availability.
        var reserved = TargetDeliveryLedger.Reconcile(state, state.Version, clock.GetUtcNow(),
            new(HistoryStrength.Inconclusive, 0, null));
        bool won;
        try { won = await targets.TryReplaceAsync(state, reserved, token); }
        catch (Exception) when (!token.IsCancellationRequested) { return null; }
        if (!won) return null;
        var current = await ReadAsync(state.Target, token);
        if (!Exact(current, reserved)) return null;
        using var budget = new CancellationTokenSource(HistoryBudget, clock);
        using var call = CancellationTokenSource.CreateLinkedTokenSource(token, budget.Token);
        TargetHistoryEvidence evidence;
        try
        {
            evidence = await history.ReadAsync(TargetDeliveryLedger.HistoryRequest(current, clock.GetUtcNow()), call.Token)
                .WaitAsync(HistoryBudget, clock, token);
        }
        catch (Exception) { return current; }
        var now = clock.GetUtcNow();
        if (now >= current.ReconcileUntil) return current;
        if (evidence.Strength == HistoryStrength.ExactVerifiedIdentity &&
            (!Digest(current.PendingProviderIdentity) || evidence.ProviderIdentitySha256 != current.PendingProviderIdentity))
            return current; // weak/content-only evidence cannot suppress delivery
        TargetDeliveryState next;
        try { next = TargetDeliveryLedger.Reconcile(current, current.Version, now, evidence); }
        catch (InvalidOperationException) { return current; }
        return await ReplaceReadAsync(current, next, token);
    }

    private async Task<TargetDeliveryState> ReadAsync(FrozenTarget target, CancellationToken token)
    {
        var state = await targets.ReadAsync(target.JobId, target.TargetKey, token)
            ?? throw new InvalidOperationException("Frozen target row missing.");
        TargetDeliveryLedger.ValidateState(state);
        TargetDeliveryLedger.RequireSameSnapshot(state, target);
        if (string.IsNullOrWhiteSpace(state.StoreETag) || state.StoreETag == "*")
            throw new InvalidOperationException("Target ETag unavailable.");
        return state;
    }

    private async Task<TargetDeliveryState?> ReplaceReadAsync(TargetDeliveryState old, TargetDeliveryState next, CancellationToken token)
    {
        try { _ = await targets.TryReplaceAsync(old, next, token); }
        catch (Exception) when (!token.IsCancellationRequested) { /* ambiguous write: verify exact state */ }
        var read = await ReadAsync(old.Target, token);
        return Exact(read, next) && read.StoreETag != old.StoreETag ? read : null;
    }

    private static bool Exact(TargetDeliveryState a, TargetDeliveryState b)
        => JsonSerializer.SerializeToUtf8Bytes(a with { StoreETag = null }).AsSpan()
            .SequenceEqual(JsonSerializer.SerializeToUtf8Bytes(b with { StoreETag = null }));

    private static bool ExactReceipt(TargetDeliveryState current, TargetDeliveryState claim, string identity)
        => current.Index > claim.Index && current.Receipts.Take(claim.Index).SequenceEqual(claim.Receipts)
            && current.Receipts[claim.Index] == new TargetReceipt(claim.Index,claim.Attempts,identity,false,
                claim.LastRepairClaim is { } repair && repair.OperationIndex == claim.Index && repair.GrantedAttempt == claim.Attempts
                    ? repair.RepairId : null);

    private static DurableDispatchTargetResult Result(TargetDeliveryState state, DurableDispatchOutcome outcome)
        => new(state.Target.TargetKey, outcome, state.Index);

    private static bool Digest(string? value) => value is { Length: 64 } && value.All(char.IsAsciiHexDigitLower);
}
