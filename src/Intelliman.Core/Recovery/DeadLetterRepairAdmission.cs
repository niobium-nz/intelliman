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
        string scopeKey = Hash(repair.Request.Evidence.Scope);
        string id = repair.RepairId.ToString("N");
        // Competing operator IDs cannot own the same DLQ evidence and target
        // snapshot. A different snapshot requires a fresh explicit approval.
        string ownershipKey = Hash(new { repair.Request.Evidence.SequenceNumber, repair.Request.Evidence.BrokerMessageIdSha256,
            repair.Request.Evidence.BodySha256, repair.ExpectedOwnershipSha256 });
        var intent = new DeadLetterRepairIntent
        {
            ScopeKey = scopeKey, OwnershipKey = ownershipKey, RepairId = id, Fingerprint = Hash(repair), JobId = preview.FrozenJobId,
            OwnershipSha256 = repair.ExpectedOwnershipSha256, RecordedAt = clock.GetUtcNow(),
            ActorTenant = repair.ActorTenant, ActorSubject = repair.ActorSubject, Reason = repair.Reason,
            Action = (int)repair.Request.Action, SequenceNumber = repair.Request.Evidence.SequenceNumber,
            BrokerMessageIdSha256 = repair.Request.Evidence.BrokerMessageIdSha256!, BodySha256 = repair.Request.Evidence.BodySha256!
        };
        var current = await store.ReadAsync(scopeKey, ownershipKey, token);
        if (current == null)
        {
            try { _ = await store.TryCreateAsync(intent, token); }
            catch (Exception) when (!token.IsCancellationRequested) { /* exact readback only */ }
            current = await store.ReadAsync(scopeKey, ownershipKey, token);
        }
        if (current == null || string.IsNullOrWhiteSpace(current.ETag) || current.ETag == "*"
            || current.ScopeKey != scopeKey || current.OwnershipKey != ownershipKey || current.RepairId != id || current.Fingerprint != intent.Fingerprint
            || current.JobId != intent.JobId || current.OwnershipSha256 != intent.OwnershipSha256
            || current.ActorTenant != intent.ActorTenant || current.ActorSubject != intent.ActorSubject
            || current.Reason != intent.Reason || current.Action != intent.Action || current.SequenceNumber != intent.SequenceNumber
            || current.BrokerMessageIdSha256 != intent.BrokerMessageIdSha256 || current.BodySha256 != intent.BodySha256)
            throw new InvalidOperationException("Repair intent identity conflict or unconfirmed write.");
        return current;
    }

    private static string Hash<T>(T value) => Convert.ToHexStringLower(SHA256.HashData(JsonSerializer.SerializeToUtf8Bytes(value)));
    private static bool Digest(string value) => value is { Length: 64 } && value.All(char.IsAsciiHexDigitLower);
}
