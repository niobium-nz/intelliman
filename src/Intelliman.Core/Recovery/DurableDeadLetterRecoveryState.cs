using System.Security.Cryptography;
using System.Text.Json;
using Intelliman.Contracts.Direct;
using Intelliman.Contracts.Recovery;
using Intelliman.Core.Direct;

namespace Intelliman.Core.Recovery;

// Exact existing #19 and #20 point reads. The supplied route authorization must
// verify the active owned route and every frozen sender/group binding from the
// server configuration; an envelope is not authority. No provider I/O.
public sealed class DurableDeadLetterRecoveryState(DeadLetterScope scope, DaprDispatchDeadLetterDecoder decoder,
    IPublicationIntentStore publications, IPublicationPayloadStore payloads, ITargetDeliveryStore targets,
    Func<DispatchPostCommand, FrozenDispatchPlan, bool> ownsCurrentRoute, TimeProvider clock,
    int maximumAttempts = 3) : IDeadLetterRecoveryState
{
    public async Task<FrozenRecoveryState?> ReadAsync(DeadLetterEvidence evidence, ReadOnlyMemory<byte> body,
        CancellationToken cancellationToken)
    {
        if (scope != evidence.Scope || maximumAttempts is < 1 or > 10
            || body.Length != evidence.BodyLength || body.Length > DeadLetterInspection.MaximumBody
            || Convert.ToHexStringLower(SHA256.HashData(body.Span)) != evidence.BodySha256)
            return null;
        var command = decoder.DecodeCommand(scope, body);
        if (command == null || command.JobId != evidence.JobId) return null;
        var key = SourceObservation.Identity(command.Post.Source, command.Post.ProviderPostId);
        var saved = await publications.ReadAsync(key.Source, key.Post, cancellationToken);
        if (saved == null || saved.Intent.Source != key.Source || saved.Intent.Post != key.Post
            || saved.Intent.JobId != command.JobId) return null;
        var intent = saved.Intent;
        if (intent.State is not (PublicationIntent.Publishing or PublicationIntent.Acknowledged)) return null;
        byte[] payload = await payloads.ReadAsync(intent.PayloadSha256, intent.PayloadLength, cancellationToken);
        _ = PublicationIntentTransitions.Decode(intent, payload);
        if (!payload.AsSpan().SequenceEqual(JsonSerializer.SerializeToUtf8Bytes(command, JsonSerializerOptions.Web))) return null;
        var plan = await targets.ReadPlanAsync(command.JobId, cancellationToken);
        if (plan == null) return null;
        _ = TargetDeliveryLedger.ValidatePayload(plan, payload);
        if (!ownsCurrentRoute(command, plan)) return null;

        long version = intent.Version;
        bool allComplete = true, uncertain = false, active = false, exhausted = false;
        List<TargetDeliveryState> rows = [];
        List<DeadLetterRepairSnapshot> eligible = [];
        foreach (var target in plan.Targets)
        {
            var row = await targets.ReadAsync(plan.JobId, target.TargetKey, cancellationToken);
            if (row == null || string.IsNullOrWhiteSpace(row.StoreETag) || row.StoreETag == "*") return null;
            TargetDeliveryLedger.ValidateState(row);
            TargetDeliveryLedger.RequireSameSnapshot(row, target);
            rows.Add(row);
            if (row.State == TargetState.Ready && row.Attempts >= maximumAttempts)
                eligible.Add(new(intent.Source,intent.Post,saved.ETag,plan.PlanSha256,
                    new(target.TargetKey,row.Index,row.Version,row.Attempts),row.StoreETag));
            version = Math.Max(version, row.Version);
            allComplete &= row.State == TargetState.Complete;
            active |= row.State == TargetState.Claimed && clock.GetUtcNow() < row.ClaimExpiresAt;
            uncertain |= row.State == TargetState.Uncertain || (row.State == TargetState.Claimed && clock.GetUtcNow() >= row.ClaimExpiresAt);
            exhausted |= row.State == TargetState.Ready && row.Attempts >= maximumAttempts;
        }
        string digest = DeadLetterOwnership.Compute(scope,saved,plan,rows);
        RecoveryDisposition disposition = allComplete ? RecoveryDisposition.Complete
            : uncertain || active ? RecoveryDisposition.Uncertain : exhausted ? RecoveryDisposition.Exhausted : RecoveryDisposition.Ready;
        // Any outstanding claim blocks ResumeExhausted. An ownership digest is
        // a point-in-time set of ETags, not a cross-partition atomic snapshot.
        return new(command.JobId, evidence.BodySha256!, version, disposition, uncertain, digest, active, eligible);
    }
}
