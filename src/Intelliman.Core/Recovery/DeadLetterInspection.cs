using System.Security.Cryptography;
using Intelliman.Contracts.Recovery;

namespace Intelliman.Core.Recovery;

// An isolated framework adapter owns the SDK subqueue receiver and uses only Peek.
// This is not a receive/settlement interface; no delete, send or replay operation exists.
public sealed record PeekedDeadLetter(long SequenceNumber, ReadOnlyMemory<byte> Body, string? Reason, int DeliveryCount, string? BrokerMessageIdSha256 = null);

public interface IDeadLetterPeekTransport
{
    // Scope is the configured namespace and exact queue; fromSequenceNumber is inclusive.
    Task<IReadOnlyList<PeekedDeadLetter>> PeekAsync(DeadLetterScope scope, long fromSequenceNumber,
        int maximumMessages, CancellationToken cancellationToken);
}

// Runtime adapter must validate the typed Dapr envelope using the actual producer/queue contract.
// Return only a stable application job digest; null means malformed, unknown schema or invalid envelope.
public interface IDeadLetterJobDecoder
{
    string? DecodeJobId(DeadLetterScope scope, ReadOnlyMemory<byte> body);
}

public enum RecoveryDisposition { Absent, Complete, Ready, Uncertain, Exhausted }
public sealed record FrozenRecoveryState(string JobId, string BodySha256, long Version,
    RecoveryDisposition Disposition, bool HasUncertainTarget, string? OwnershipSha256 = null, bool HasActiveTarget = false, IReadOnlyList<DeadLetterRepairSnapshot>? EligibleTargets = null);

// Authoritative durable job/target state. The adapter checks exact saved envelope relation,
// not a caller-controlled claim. No mutation is available at the preview boundary.
public interface IDeadLetterRecoveryState
{
    Task<FrozenRecoveryState?> ReadAsync(DeadLetterEvidence evidence, ReadOnlyMemory<byte> body, CancellationToken cancellationToken);
}

public interface IDeadLetterReceiptVerifier
{
    // Must resolve a protected operator approval to the exact scope, evidence, action and validity window.
    Task<bool> AuthorizesAsync(DeadLetterRepairRequest request, CancellationToken cancellationToken);
}

public sealed record DeadLetterPage(IReadOnlyList<DeadLetterEvidence> Items, long? NextSequence);

// One bounded, read-only page. A short or empty peek does not establish permanent absence.
public sealed class DeadLetterInspection(DeadLetterScope scope, IDeadLetterPeekTransport transport,
    IDeadLetterJobDecoder decoder, IDeadLetterRecoveryState recovery, IDeadLetterReceiptVerifier receipts)
{
    public const int MaximumPage = 50;
    public const int MaximumBody = 256 * 1024;

    public async Task<DeadLetterPage> InspectAsync(long fromSequenceNumber, int maximumMessages,
        CancellationToken cancellationToken)
    {
        if (fromSequenceNumber < 0 || maximumMessages is <= 0 or > MaximumPage)
            throw new ArgumentOutOfRangeException(nameof(maximumMessages));
        IReadOnlyList<PeekedDeadLetter> rows = await transport.PeekAsync(scope,
            fromSequenceNumber, maximumMessages, cancellationToken);
        if (rows.Count > maximumMessages)
            throw new InvalidDataException("Unexpected DLQ page size.");

        List<DeadLetterEvidence> evidence = [];
        long minimum = fromSequenceNumber;
        foreach (PeekedDeadLetter row in rows)
        {
            if (row.SequenceNumber < minimum || row.SequenceNumber == long.MaxValue || row.DeliveryCount < 0)
                throw new InvalidDataException("Unexpected DLQ sequence or delivery metadata.");
            evidence.Add(ToEvidence(row));
            minimum = row.SequenceNumber + 1;
        }

        return new(evidence.AsReadOnly(), evidence.Count == 0 ? null : minimum);
    }

    public async Task<DeadLetterRepairPreview> PreviewRepairAsync(DeadLetterRepairRequest request,
        CancellationToken cancellationToken)
    {
        if (request.Evidence.Scope != scope || !Enum.IsDefined(request.Action))
            throw new InvalidOperationException("Repair scope does not match configured inspection.");
        if (!await receipts.AuthorizesAsync(request, cancellationToken))
            throw new UnauthorizedAccessException("Repair authorization was not verified.");
        // Peek exactly at the recorded sequence; a vanished/gapped row or changed bytes is not the same evidence.
        if (request.Evidence.SequenceNumber < 0 || request.Evidence.SequenceNumber == long.MaxValue)
            throw new InvalidOperationException("Invalid DLQ sequence.");
        var rows = await transport.PeekAsync(scope, request.Evidence.SequenceNumber, 1, cancellationToken);
        if (rows.Count != 1 || ToEvidence(rows[0]) != request.Evidence ||
            !Digest(request.Evidence.BodySha256) || !Digest(request.Evidence.BrokerMessageIdSha256))
            throw new InvalidOperationException("DLQ evidence is no longer verified.");
        DeadLetterEvidence evidence = request.Evidence;
        if (evidence.JobId is null)
        {
            if (request.Action != RepairAction.InspectMalformed)
                throw new InvalidOperationException("Malformed work remains preserved for inspection.");
            return new(evidence, request.Action, null, null);
        }

        FrozenRecoveryState? state = await recovery.ReadAsync(evidence, rows[0].Body, cancellationToken);
        if (state is null || state.JobId != evidence.JobId || state.BodySha256 != evidence.BodySha256 ||
            state.Version <= 0 || !Digest(state.OwnershipSha256))
            throw new InvalidOperationException("A matching durable job was not established.");

        bool allowed = request.Action switch
        {
            RepairAction.ReconcileUncertain =>
                state.Disposition == RecoveryDisposition.Uncertain || state.HasUncertainTarget,
            RepairAction.ResumeExhausted =>
                state.Disposition == RecoveryDisposition.Exhausted && !state.HasUncertainTarget,
            _ => false
        };
        if (!allowed || state.HasActiveTarget)
            throw new InvalidOperationException("Requested action does not match current recovery state.");

        // Preview only. The future durable repair execution must condition on the same current version
        // and receipt; a preview cannot authorize external delivery or settle a dead-letter.
        var eligible = state.EligibleTargets ?? [];
        var selected = request.TargetKey == null ? null : eligible.SingleOrDefault(t => t.Target.TargetKey == request.TargetKey);
        if (request.TargetKey != null && (request.Action != RepairAction.ResumeExhausted || selected == null))
            throw new InvalidOperationException("Selected repair target is not eligible.");
        return new(evidence, request.Action, state.JobId, state.Version, state.OwnershipSha256,
            eligible.Select(t => t.Target).ToArray()) { ExecutionSnapshot = selected };
    }

    private DeadLetterEvidence ToEvidence(PeekedDeadLetter row)
    {
        if (row.SequenceNumber < 0 || row.SequenceNumber == long.MaxValue || row.DeliveryCount < 0)
            throw new InvalidDataException("Invalid DLQ metadata.");
        string? messageId = Digest(row.BrokerMessageIdSha256) ? row.BrokerMessageIdSha256 : null;
        if (row.Body.Length > MaximumBody)
            return new(scope, row.SequenceNumber, null, row.Body.Length, DeadLetterKind.Malformed, row.DeliveryCount, null, messageId);
        string bodyHash = Convert.ToHexStringLower(SHA256.HashData(row.Body.Span));
        string? job = decoder.DecodeJobId(scope, row.Body);
        if (!Digest(job)) job = null;
        DeadLetterKind kind = job is null ? DeadLetterKind.Malformed : row.Reason switch
        {
            "MaxDeliveryCountExceeded" => DeadLetterKind.DeliveryLimit,
            "TTLExpiredException" => DeadLetterKind.Expired,
            _ => DeadLetterKind.Unknown
        };
        return new(scope, row.SequenceNumber, bodyHash, row.Body.Length, kind, row.DeliveryCount, job, messageId);
    }

    private static bool Digest(string? value) => value is { Length: 64 } && value.All(char.IsAsciiHexDigitLower);
}
