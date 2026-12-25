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

// Provider-neutral observations at the application boundary. The explicit
// host adapter owns the original native custody association, not the caller.
public sealed record OpaqueDeadLetterObservation(string EvidenceId, string EvidenceReference,
    ReadOnlyMemory<byte> Body, int BodyLength, bool BodyOmitted, string? Reason, int DeliveryCount, string MessageIdSha256)
{
    public override string ToString() => nameof(OpaqueDeadLetterObservation);
}
public sealed record OpaqueDeadLetterPage(IReadOnlyList<OpaqueDeadLetterObservation> Items, string? Continuation)
{
    public override string ToString() => nameof(OpaqueDeadLetterPage);
}

public interface IDeadLetterEvidenceTransport : IDeadLetterPeekTransport
{
    Task<OpaqueDeadLetterPage> InspectAsync(DeadLetterScope scope, string? continuation,
        int maximumMessages, CancellationToken token);
    Task<OpaqueDeadLetterObservation?> ReadEvidenceAsync(DeadLetterScope scope, string evidenceReference, CancellationToken token);
    Task<PeekedDeadLetter?> ReadLegacyEvidenceAsync(DeadLetterScope scope, long sequence, CancellationToken token);

    // Only used to preserve the old intent partition/ownership key and to read
    // back existing persisted rows. It does NOT establish live broker evidence.
    long LegacyCustodySequence(DeadLetterScope scope, string evidenceReference);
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

public sealed record DeadLetterPage(IReadOnlyList<DeadLetterEvidence> Items, long? NextSequence)
{
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public string? Continuation { get; init; }
}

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

    public async Task<DeadLetterPage> InspectAsync(string? continuation, int maximumMessages, CancellationToken token)
    {
        if (maximumMessages is <= 0 or > MaximumPage || continuation is { Length: > 512 or 0 })
            throw new ArgumentOutOfRangeException(nameof(maximumMessages));
        var page = await EvidenceTransport().InspectAsync(scope, continuation, maximumMessages, token);
        if (page.Items.Count > maximumMessages || page.Continuation is { Length: > 512 or 0 }
            || (page.Items.Count != 0 && page.Continuation != null && page.Continuation == continuation)
            || page.Items.Select(row => row.EvidenceId).Distinct(StringComparer.Ordinal).Count() != page.Items.Count
            || page.Items.Select(row => row.EvidenceReference).Distinct(StringComparer.Ordinal).Count() != page.Items.Count)
            throw new InvalidDataException("Unexpected opaque DLQ page.");
        return new(page.Items.Select(ToEvidence).ToArray(), null) { Continuation = page.Continuation };
    }

    internal bool SupportsOpaqueEvidence => transport is IDeadLetterEvidenceTransport;

    private IDeadLetterEvidenceTransport EvidenceTransport() => transport as IDeadLetterEvidenceTransport
        ?? throw new InvalidOperationException("This inspection transport has no exact evidence capability.");

    // Internal legacy custody compatibility only; all public new scan and
    // point lookup use the opaque reference, never a broker sequence.
    internal long CustodySequence(DeadLetterEvidence evidence)
    {
        if (evidence.Scope != scope)
            throw new InvalidOperationException("Dead-letter custody scope mismatch.");
        long sequence;
        if (evidence.EvidenceId is null && evidence.EvidenceReference is null)
            sequence = evidence.SequenceNumber;
        else if (evidence.SequenceNumber == -1 && Digest(evidence.EvidenceId)
            && evidence.EvidenceReference is { Length: > 0 and <= 512 })
            sequence = EvidenceTransport().LegacyCustodySequence(scope, evidence.EvidenceReference);
        else throw new InvalidOperationException("Invalid exact evidence reference.");
        if (sequence < 0 || sequence == long.MaxValue)
            throw new InvalidOperationException("Invalid DLQ custody position.");
        return sequence;
    }

    public async Task<DeadLetterRepairPreview> PreviewRepairAsync(DeadLetterRepairRequest request,
        CancellationToken cancellationToken)
    {
        if (request.Evidence.Scope != scope || !Enum.IsDefined(request.Action))
            throw new InvalidOperationException("Repair scope does not match configured inspection.");
        if (!await receipts.AuthorizesAsync(request, cancellationToken))
            throw new UnauthorizedAccessException("Repair authorization was not verified.");
        // Resolve only the exact selected observation. A removed/gapped or
        // changed row is never substituted. Legacy and neutral evidence share
        // the original custody key, but neutral point verification uses both
        // source-bound reference and the adapter's legacy association.
        DeadLetterEvidence evidence = request.Evidence;
        long sequence = CustodySequence(evidence);
        ReadOnlyMemory<byte> body;
        DeadLetterEvidence? observed;
        if (evidence.EvidenceReference is { } reference)
        {
            var row = await EvidenceTransport().ReadEvidenceAsync(scope, reference, cancellationToken);
            observed = row == null ? null : ToEvidence(row);
            body = row?.Body ?? ReadOnlyMemory<byte>.Empty;
        }
        else
        {
            PeekedDeadLetter? row;
            if (transport is IDeadLetterEvidenceTransport exact)
                row = await exact.ReadLegacyEvidenceAsync(scope, sequence, cancellationToken);
            else
            {
                var rows = await transport.PeekAsync(scope, sequence, 1, cancellationToken);
                row = rows.Count == 1 && rows[0].SequenceNumber == sequence ? rows[0] : null;
            }
            observed = row == null ? null : ToEvidence(row);
            body = row?.Body ?? ReadOnlyMemory<byte>.Empty;
        }
        if (observed != evidence || !Digest(evidence.BodySha256) || !Digest(evidence.BrokerMessageIdSha256))
            throw new InvalidOperationException("DLQ evidence is no longer verified.");
        if (evidence.JobId is null)
        {
            if (request.Action != RepairAction.InspectMalformed)
                throw new InvalidOperationException("Malformed work remains preserved for inspection.");
            return new(evidence, request.Action, null, null);
        }

        FrozenRecoveryState? state = await recovery.ReadAsync(evidence, body, cancellationToken);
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

    private DeadLetterEvidence ToEvidence(OpaqueDeadLetterObservation row)
    {
        if (!Digest(row.EvidenceId) || !Digest(row.MessageIdSha256)
            || row.EvidenceReference is not { Length: > 0 and <= 512 } || row.DeliveryCount < 0
            || row.BodyLength < 0 || row.BodyOmitted != (row.BodyLength > MaximumBody)
            || (row.BodyOmitted ? !row.Body.IsEmpty : row.BodyLength != row.Body.Length))
            throw new InvalidDataException("Invalid opaque DLQ evidence.");
        string? bodyHash = row.BodyOmitted ? null : Convert.ToHexStringLower(SHA256.HashData(row.Body.Span));
        string? job = row.BodyOmitted ? null : decoder.DecodeJobId(scope, row.Body);
        if (!Digest(job)) job = null;
        DeadLetterKind kind = job is null ? DeadLetterKind.Malformed : row.Reason switch
        {
            "MaxDeliveryCountExceeded" => DeadLetterKind.DeliveryLimit,
            "TTLExpiredException" => DeadLetterKind.Expired,
            _ => DeadLetterKind.Unknown
        };
        return new(scope, -1, bodyHash, row.BodyLength, kind, row.DeliveryCount, job, row.MessageIdSha256)
        { EvidenceId = row.EvidenceId, EvidenceReference = row.EvidenceReference };
    }

    private static bool Digest(string? value) => value is { Length: 64 } && value.All(char.IsAsciiHexDigitLower);
}
