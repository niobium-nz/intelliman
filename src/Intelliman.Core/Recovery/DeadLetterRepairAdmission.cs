using System.Security.Cryptography;
using System.Text.Json;
using Intelliman.Contracts.Recovery;

namespace Intelliman.Core.Recovery;

public interface IDeadLetterRepairIntentStore
{
    Task<DeadLetterRepairIntent?> ReadAsync(string scopeKey, string ownershipKey, CancellationToken token);
    Task<bool> TryCreateAsync(DeadLetterRepairIntent intent, CancellationToken token);
}

public interface IConfirmedDeadLetterRepairVerifier
{
    Task<bool> AuthorizesAsync(ConfirmedDeadLetterRepair repair, CancellationToken token);
}

// A durable, explicitly approved repair *intent*, not an executable redrive.
// Future consumers must condition on the same current target ETags again.
public sealed class DeadLetterRepairAdmission(DeadLetterInspection inspection,
    IConfirmedDeadLetterRepairVerifier verifier, IDeadLetterRepairIntentStore store, TimeProvider clock)
{
    public async Task<DeadLetterRepairIntent> RecordAsync(ConfirmedDeadLetterRepair repair, CancellationToken token)
    {
        if (repair.RepairId == Guid.Empty || repair.ActorTenant == Guid.Empty || repair.ActorSubject == Guid.Empty
            || string.IsNullOrWhiteSpace(repair.Reason) || repair.Reason.Length > 512 || repair.Reason.Any(char.IsControl)
            || repair.Request.Action == RepairAction.InspectMalformed || !Digest(repair.ExpectedOwnershipSha256))
            throw new InvalidOperationException("Invalid repair intent.");
        if (!await verifier.AuthorizesAsync(repair, token)) throw new UnauthorizedAccessException("Repair denied.");
        var preview = await inspection.PreviewRepairAsync(repair.Request, token);
        if (preview.FrozenJobId == null || preview.OwnershipSha256 != repair.ExpectedOwnershipSha256)
            throw new InvalidOperationException("Repair ownership has changed.");
        DeadLetterRepairSnapshot? selected = preview.ExecutionSnapshot;
        if (repair.Request.Action == RepairAction.ResumeExhausted && selected == null)
            throw new InvalidOperationException("Select one exact exhausted target before admission.");
        string scopeKey = ScopeKey(repair.Request.Evidence.Scope);
        string id = repair.RepairId.ToString("N");
        // Competing operator IDs cannot own the same DLQ evidence and target
        // snapshot. A different snapshot requires a fresh explicit approval.
        long custodySequence = inspection.CustodySequence(repair.Request.Evidence);
        string ownershipKey = OwnershipKey(repair.Request.Evidence,custodySequence,repair.ExpectedOwnershipSha256);
        var intent = new DeadLetterRepairIntent
        {
            ScopeKey = scopeKey, OwnershipKey = ownershipKey, RepairId = id, Fingerprint = Hash(repair), JobId = preview.FrozenJobId,
            OwnershipSha256 = repair.ExpectedOwnershipSha256, RecordedAt = clock.GetUtcNow(),
            ActorTenant = repair.ActorTenant, ActorSubject = repair.ActorSubject, Reason = repair.Reason,
            Action = (int)repair.Request.Action, SequenceNumber = custodySequence,
            EvidenceId = repair.Request.Evidence.EvidenceId, EvidenceReference = repair.Request.Evidence.EvidenceReference,
            BrokerMessageIdSha256 = repair.Request.Evidence.BrokerMessageIdSha256!, BodySha256 = repair.Request.Evidence.BodySha256!,
            PublicationSource = selected?.PublicationSource, PublicationPost = selected?.PublicationPost,
            PublicationETag = selected?.PublicationETag, PlanSha256 = selected?.PlanSha256,
            TargetKey = selected?.Target.TargetKey, TargetETag = selected?.TargetETag,
            OperationIndex = selected?.Target.OperationIndex, TargetVersion = selected?.Target.Version,
            GrantedAttempt = selected == null ? null : checked(selected.Target.Attempts + 1)
        };
        var current = await store.ReadAsync(scopeKey, ownershipKey, token);
        if (current == null)
        {
            // After adoption, new production intents always persist the exact
            // opaque reference. Legacy representation is readback-only for
            // existing keys; it cannot create another native-only grant.
            if (inspection.SupportsOpaqueEvidence && intent.EvidenceReference == null)
                throw new InvalidOperationException("Reinspect using opaque evidence before recording a new intent.");
            try { _ = await store.TryCreateAsync(intent, token); }
            catch (Exception) when (!token.IsCancellationRequested) { /* exact readback only */ }
            current = await store.ReadAsync(scopeKey, ownershipKey, token);
        }
        if (current == null || string.IsNullOrWhiteSpace(current.ETag) || current.ETag == "*"
            || current.ScopeKey != scopeKey || current.OwnershipKey != ownershipKey || current.RepairId != id || current.Fingerprint != intent.Fingerprint
            || current.JobId != intent.JobId || current.OwnershipSha256 != intent.OwnershipSha256
            || current.ActorTenant != intent.ActorTenant || current.ActorSubject != intent.ActorSubject
            || current.Reason != intent.Reason || current.Action != intent.Action || current.SequenceNumber != intent.SequenceNumber
            || current.EvidenceId != intent.EvidenceId || current.EvidenceReference != intent.EvidenceReference
            || current.BrokerMessageIdSha256 != intent.BrokerMessageIdSha256 || current.BodySha256 != intent.BodySha256
            || current.PublicationSource != intent.PublicationSource || current.PublicationPost != intent.PublicationPost
            || current.PublicationETag != intent.PublicationETag || current.PlanSha256 != intent.PlanSha256
            || current.TargetKey != intent.TargetKey || current.TargetETag != intent.TargetETag
            || current.OperationIndex != intent.OperationIndex || current.TargetVersion != intent.TargetVersion || current.GrantedAttempt != intent.GrantedAttempt)
            throw new InvalidOperationException("Repair intent identity conflict or unconfirmed write.");
        return current;
    }

    // Exact point read for the authenticated operator after a lost response,
    // even if the preview receipt has expired. No new admission or execution.
    public async Task<DeadLetterRepairIntent?> ReadRecordedAsync(DeadLetterEvidence evidence, string ownershipSha256,
        Guid repairId, Guid actorTenant, Guid actorSubject, CancellationToken token)
    {
        if (repairId == Guid.Empty || actorTenant == Guid.Empty || actorSubject == Guid.Empty
            || !Digest(evidence.BrokerMessageIdSha256!) || !Digest(evidence.BodySha256!)
            || !Digest(ownershipSha256))
            throw new ArgumentException("Invalid repair readback.");
        long custodySequence = inspection.CustodySequence(evidence);
        string scopeKey = ScopeKey(evidence.Scope), ownershipKey = OwnershipKey(evidence,custodySequence,ownershipSha256);
        var row = await store.ReadAsync(scopeKey,ownershipKey,token);
        if (row == null || row.ScopeKey != scopeKey || row.OwnershipKey != ownershipKey
            || row.RepairId != repairId.ToString("N") || row.ActorTenant != actorTenant || row.ActorSubject != actorSubject
            || row.JobId != evidence.JobId || row.SequenceNumber != custodySequence
            || row.EvidenceId != evidence.EvidenceId || row.EvidenceReference != evidence.EvidenceReference
            || row.BrokerMessageIdSha256 != evidence.BrokerMessageIdSha256 || row.BodySha256 != evidence.BodySha256
            || row.OwnershipSha256 != ownershipSha256 || string.IsNullOrWhiteSpace(row.ETag) || row.ETag == "*")
            return null;
        return row;
    }

    private static string OwnershipKey(DeadLetterEvidence evidence,long custodySequence,string ownershipSha256)
        => Hash(new { SequenceNumber = custodySequence, evidence.BrokerMessageIdSha256, evidence.BodySha256, ExpectedOwnershipSha256 = ownershipSha256 });

    public static string ScopeKey(DeadLetterScope scope) => Hash(scope);

    private static string Hash<T>(T value) => Convert.ToHexStringLower(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(value)));
    private static bool Digest(string value) => value is { Length: 64 } && value.All(char.IsAsciiHexDigitLower);
}
