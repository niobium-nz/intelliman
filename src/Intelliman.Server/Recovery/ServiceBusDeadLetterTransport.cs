using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using Intelliman.Contracts.Recovery;
using Intelliman.Core.Recovery;
using Niobium.Messaging;
using Niobium.Messaging.ServiceBus;

namespace Intelliman.Server.Recovery;

// Server composition binds the exact native queue and neutral publisher-owned
// evidence reader. Existing durable repair keys included the legacy sequence;
// maintain that association here without interpreting the framework's opaque
// reference or rekeying previously persisted grants.
public sealed class ServiceBusDeadLetterTransport(DeadLetterScope scope, string expectedNamespace,
    IServiceBusDeadLetterInspector inspector, IDeadLetterEvidenceReader? evidenceReader = null,
    Func<long, CancellationToken, Task<DeadLetterMessage?>>? legacyPoint = null) : IDeadLetterEvidenceTransport
{
    // The legacy bridge maps one exact native read to its neutral reference.
    // Bound the fanout to one page of five independent exact reads; the caller
    // follows the opaque continuation for further rows.
    private const int MaximumBridgePage = 5;
    private string ScopeDigest => Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(
        expectedNamespace.ToUpperInvariant() + "|" + DeadLetterRepairAdmission.ScopeKey(scope))));

    private void RequireScope(DeadLetterScope requested)
    {
        if (requested != scope || !string.Equals(inspector.FullyQualifiedNamespace, expectedNamespace, StringComparison.OrdinalIgnoreCase)
            || inspector.QueueName != scope.QueueName) throw new InvalidOperationException("Dead-letter scope mismatch.");
    }

    private IDeadLetterEvidenceReader Reader => evidenceReader is { } reader && reader.Destination == scope.QueueName
        ? reader : throw new InvalidOperationException("Exact neutral evidence reader is unavailable for the selected queue.");

    private Task<DeadLetterMessage?> ReadLegacyPointAsync(long sequence, CancellationToken token)
        => legacyPoint?.Invoke(sequence, token)
            ?? throw new InvalidOperationException("Exact legacy evidence bridge is unavailable.");

    // Legacy numeric scans remain only for existing private API clients.
    public async Task<IReadOnlyList<PeekedDeadLetter>> PeekAsync(DeadLetterScope requested, long fromSequenceNumber,
        int maximumMessages, CancellationToken cancellationToken)
    {
        RequireScope(requested);
        var rows = await inspector.PeekAsync(fromSequenceNumber, maximumMessages, cancellationToken);
        return rows.Select(row => new PeekedDeadLetter(row.SequenceNumber, row.Body, row.Reason,
            row.DeliveryCount, row.MessageIdSha256)).ToArray();
    }

    public async Task<OpaqueDeadLetterPage> InspectAsync(DeadLetterScope requested, string? continuation,
        int maximumMessages, CancellationToken token)
    {
        RequireScope(requested);
        _ = Reader; // Require the same composition-bound neutral capability before native observation.
        if (maximumMessages is < 1 or > DeadLetterInspection.MaximumPage)
            throw new ArgumentOutOfRangeException(nameof(maximumMessages));
        long start = continuation == null ? 0 : ParsePosition(continuation, "c1", false).Sequence;
        int limit = Math.Min(maximumMessages, MaximumBridgePage);
        var rows = await inspector.PeekAsync(start, limit, token);
        if (rows.Count > limit)
            throw new InvalidDataException("Unexpected legacy evidence page size.");
        long next = start;
        foreach (var row in rows)
        {
            if (row.SequenceNumber < next || row.SequenceNumber == long.MaxValue)
                throw new InvalidDataException("Unexpected legacy evidence ordering.");
            next = row.SequenceNumber + 1;
        }
        var observations = await Task.WhenAll(rows.Select(async row =>
        {
            var mapped = await ReadLegacyPointAsync(row.SequenceNumber, token);
            if (mapped == null || !MatchesNative(row, mapped))
                throw new InvalidOperationException("Native-to-neutral evidence association changed.");
            return Observe(row.SequenceNumber, mapped);
        }));
        return new(observations, rows.Count == 0 || next == long.MaxValue ? null : Position("c1", next));
    }

    // A later row or a different native/reference association must not become
    // the selected evidence. Verify both exact point reads and all metadata.
    public async Task<OpaqueDeadLetterObservation?> ReadEvidenceAsync(DeadLetterScope requested,
        string evidenceReference, CancellationToken token)
    {
        RequireScope(requested);
        var position = ParsePosition(evidenceReference, "r1", true);
        var byReference = Reader.ReadEvidenceAsync(position.Reference!, token);
        var byNative = ReadLegacyPointAsync(position.Sequence, token);
        await Task.WhenAll(byReference, byNative);
        var evidence = await byReference;
        var legacy = await byNative;
        if (evidence == null || legacy == null || evidence.EvidenceReference != position.Reference
            || !MatchesEvidence(evidence, legacy))
            return null;
        OpaqueDeadLetterObservation result = Observe(position.Sequence, evidence);
        return result.EvidenceReference == evidenceReference ? result : null;
    }

    public async Task<PeekedDeadLetter?> ReadLegacyEvidenceAsync(DeadLetterScope requested, long sequence,
        CancellationToken token)
    {
        RequireScope(requested);
        _ = Reader;
        if (sequence < 0 || sequence == long.MaxValue)
            throw new ArgumentException("Invalid legacy evidence position.");
        var mapped = await ReadLegacyPointAsync(sequence, token);
        if (mapped == null || mapped.BodyOmitted || mapped.BodyLength != mapped.Body.Length || mapped.DeliveryCount is not int deliveries)
            return null;
        return new(sequence, mapped.Body, mapped.Reason, deliveries, mapped.MessageIdSha256);
    }

    // This deterministic adapter-local compatibility position is not evidence.
    // Admission independently performed exact ReadEvidenceAsync; readback of a
    // recorded intent may use it only to locate and compare the existing row.
    public long LegacyCustodySequence(DeadLetterScope requested, string evidenceReference)
    {
        RequireScope(requested);
        return ParsePosition(evidenceReference, "r1", true).Sequence;
    }

    private OpaqueDeadLetterObservation Observe(long sequence, DeadLetterMessage evidence)
    {
        if (evidence.DeliveryCount is not int deliveries || evidence.EvidenceReference is not { Length: > 0 and <= 256 })
            throw new InvalidDataException("Incomplete neutral DLQ evidence.");
        string reference = Position("r1", sequence) + "." + Convert.ToBase64String(Encoding.UTF8.GetBytes(evidence.EvidenceReference));
        return new(evidence.EvidenceId, reference, evidence.Body, evidence.BodyLength, evidence.BodyOmitted,
            evidence.Reason, deliveries, evidence.MessageIdSha256);
    }

    private string Position(string kind, long sequence)
        => kind + "." + ScopeDigest + "." + sequence.ToString(CultureInfo.InvariantCulture);

    private (long Sequence, string? Reference) ParsePosition(string value, string kind, bool reference)
    {
        if (value is not { Length: > 0 and <= 512 })
            throw new ArgumentException("Invalid opaque DLQ position.");
        string[] parts = value.Split('.');
        if (parts.Length != (reference ? 4 : 3) || parts[0] != kind || parts[1] != ScopeDigest
            || !long.TryParse(parts[2], NumberStyles.None, CultureInfo.InvariantCulture, out long sequence)
            || sequence == long.MaxValue || parts[2] != sequence.ToString(CultureInfo.InvariantCulture))
            throw new ArgumentException("Invalid opaque DLQ position for this scope.");
        if (!reference) return (sequence, null);
        try
        {
            byte[] bytes = Convert.FromBase64String(parts[3]);
            string providerReference = new UTF8Encoding(false, true).GetString(bytes);
            if (Convert.ToBase64String(bytes) != parts[3] || providerReference is not { Length: > 0 and <= 256 })
                throw new ArgumentException("Invalid opaque evidence reference.");
            return (sequence, providerReference);
        }
        catch (FormatException) { throw new ArgumentException("Invalid opaque evidence reference."); }
        catch (DecoderFallbackException) { throw new ArgumentException("Invalid opaque evidence reference."); }
    }

    private static bool MatchesNative(ServiceBusDeadLetter native, DeadLetterMessage neutral)
        => native.MessageIdSha256 == neutral.MessageIdSha256
            && native.Reason == neutral.Reason && native.DeliveryCount == neutral.DeliveryCount
            && native.Body.Length == neutral.BodyLength
            && neutral.BodyOmitted == (native.Body.Length > DeadLetterInspection.MaximumBody)
            && (neutral.BodyOmitted ? neutral.Body.IsEmpty : native.Body.Span.SequenceEqual(neutral.Body.Span));

    private static bool MatchesEvidence(DeadLetterMessage left, DeadLetterMessage right)
        => left.EvidenceId == right.EvidenceId && left.EvidenceReference == right.EvidenceReference
            && left.MessageIdSha256 == right.MessageIdSha256 && left.BodyLength == right.BodyLength
            && left.BodyOmitted == right.BodyOmitted && left.Reason == right.Reason
            && left.DeliveryCount == right.DeliveryCount && left.Body.Span.SequenceEqual(right.Body.Span);
}
