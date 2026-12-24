using Intelliman.Contracts.Recovery;
using Intelliman.Core.Recovery;
using Niobium.Messaging.ServiceBus;

namespace Intelliman.Server.Recovery;

// Server composition must construct the framework inspector with the exact
// namespace/queue behind this environment-scoped alias. No request-selected client.
public sealed class ServiceBusDeadLetterTransport(DeadLetterScope scope, string expectedNamespace, IServiceBusDeadLetterInspector inspector)
    : IDeadLetterPeekTransport
{
    public async Task<IReadOnlyList<PeekedDeadLetter>> PeekAsync(DeadLetterScope requested, long fromSequenceNumber,
        int maximumMessages, CancellationToken cancellationToken)
    {
        if (requested != scope || !string.Equals(inspector.FullyQualifiedNamespace, expectedNamespace, StringComparison.OrdinalIgnoreCase)
            || inspector.QueueName != scope.QueueName) throw new InvalidOperationException("Dead-letter scope mismatch.");
        var rows = await inspector.PeekAsync(fromSequenceNumber, maximumMessages, cancellationToken);
        return rows.Select(row => new PeekedDeadLetter(row.SequenceNumber, row.Body, row.Reason,
            row.DeliveryCount, row.MessageIdSha256)).ToArray();
    }
}
