using System.Net;
using Azure;
using Intelliman.Contracts.Recovery;
using Intelliman.Core.Recovery;
using Niobium;

namespace Intelliman.Server.Recovery;

public sealed class TableDeadLetterRepairIntentStore(IRepository<DeadLetterRepairIntent> repository) : IDeadLetterRepairIntentStore
{
    public async Task<DeadLetterRepairIntent?> ReadAsync(string scopeKey, string ownershipKey, CancellationToken token)
    {
        var row = await repository.RetrieveAsync(scopeKey, ownershipKey, cancellationToken: token);
        if (row != null)
        {
            Validate(row);
            if (row.ScopeKey != scopeKey || row.OwnershipKey != ownershipKey || string.IsNullOrWhiteSpace(row.ETag) || row.ETag == "*")
                throw new InvalidDataException("Unexpected repair intent row.");
        }
        return row;
    }

    public async Task<bool> TryCreateAsync(DeadLetterRepairIntent intent, CancellationToken token)
    {
        Validate(intent);
        if (intent.ETag != null) throw new InvalidOperationException("Expected a fresh repair intent.");
        try
        {
            _ = await repository.CreateAsync([intent], replaceIfExist: false, cancellationToken: token);
            return true;
        }
        catch (RequestFailedException e) when (e.Status == 409 && e.ErrorCode == "EntityAlreadyExists") { return false; }
        catch (HttpRequestException e) when (e.StatusCode == HttpStatusCode.Conflict
            && e.InnerException is RequestFailedException { ErrorCode: "EntityAlreadyExists" }) { return false; }
    }

    private static void Validate(DeadLetterRepairIntent row)
    {
        static bool Digest(string value) => value is { Length: 64 } && value.All(char.IsAsciiHexDigitLower);
        bool executable = row.Action == (int)RepairAction.ResumeExhausted;
        if (executable && (!Digest(row.TargetKey!) || !Digest(row.PlanSha256!) || !Digest(row.PublicationPost!)
            || string.IsNullOrWhiteSpace(row.PublicationSource) || string.IsNullOrWhiteSpace(row.PublicationETag) || row.PublicationETag == "*"
            || string.IsNullOrWhiteSpace(row.TargetETag) || row.TargetETag == "*" || row.OperationIndex is null or < 0
            || row.TargetVersion is null or < 0 || row.GrantedAttempt is null or < 2))
            throw new InvalidDataException("Executable repair grant is incomplete.");
        if (!Digest(row.ScopeKey) || !Digest(row.OwnershipKey) || !Guid.TryParseExact(row.RepairId, "N", out var id) || id == Guid.Empty
            || !Digest(row.Fingerprint) || !Digest(row.JobId) || !Digest(row.OwnershipSha256)
            || !Digest(row.BrokerMessageIdSha256) || !Digest(row.BodySha256) || row.SequenceNumber < 0 || row.SequenceNumber == long.MaxValue
            || ((row.EvidenceId != null || row.EvidenceReference != null) && (!Digest(row.EvidenceId!)
                || row.EvidenceReference is not { Length: > 0 and <= 512 }))
            || row.ActorTenant == Guid.Empty || row.ActorSubject == Guid.Empty
            || string.IsNullOrWhiteSpace(row.Reason) || row.Reason.Length > 512 || row.Reason.Any(char.IsControl)
            || row.Action is not ((int)RepairAction.ReconcileUncertain or (int)RepairAction.ResumeExhausted)
            || row.RecordedAt == default || row.RecordedAt.Offset != TimeSpan.Zero)
            throw new InvalidDataException("Invalid repair intent.");
    }
}
