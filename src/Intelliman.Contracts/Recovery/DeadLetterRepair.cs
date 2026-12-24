using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;
using Niobium;

namespace Intelliman.Contracts.Recovery;

public enum RelayQueue { Dispatch = 1, Preprocess = 2 }
public enum DeadLetterKind { Unknown, Malformed, DeliveryLimit, Expired }
public enum RepairAction { InspectMalformed = 1, ReconcileUncertain = 2, ResumeExhausted = 3 }

public sealed record DeadLetterScope
{
    public DeadLetterScope(DeploymentEnvironment environment, string namespaceAlias, RelayQueue queue)
    {
        if (environment is not (DeploymentEnvironment.Test or DeploymentEnvironment.Prod) || !Enum.IsDefined(queue))
            throw new ArgumentException("Expected a configured cloud relay queue.");
        Environment = environment;
        NamespaceAlias = SourceIdentity.RequireAlias(namespaceAlias);
        Queue = queue;
    }

    public DeploymentEnvironment Environment { get; }
    public string NamespaceAlias { get; }
    public RelayQueue Queue { get; }
    public string QueueName => Queue == RelayQueue.Dispatch ? "dispatchpostcommand" : "preprocesspostcommand";
}

// Safe operator evidence. No raw message body, reason description, address, or broker MessageId.
public sealed record DeadLetterEvidence(DeadLetterScope Scope, long SequenceNumber,
    string? BodySha256, int BodyLength, DeadLetterKind Kind, int DeliveryCount, string? JobId, string? BrokerMessageIdSha256 = null);

// Receipt reference is not authorization by itself. A trusted verifier must grant the exact action and evidence scope.
public sealed record DeadLetterRepairRequest(DeadLetterEvidence Evidence, RepairAction Action, string ReceiptReference);

public sealed record DeadLetterRepairPreview(DeadLetterEvidence Evidence, RepairAction Action,
    string? FrozenJobId, long? RecoveryVersion, string? OwnershipSha256 = null);

// An explicit repair intent is not a send or queue settlement authorization.
// The protected receipt verifier must bind every field, including actor/reason.
public sealed record ConfirmedDeadLetterRepair(Guid RepairId, Guid ActorTenant, Guid ActorSubject,
    string Reason, DeadLetterRepairRequest Request, string ExpectedOwnershipSha256)
{
    public override string ToString() => nameof(ConfirmedDeadLetterRepair);
}

public sealed record DeadLetterRepairIntent
{
    public const string Table = "DeadLetterRepairIntents";
    [EntityKey(EntityKeyKind.PartitionKey)]
    public string ScopeKey { get; init; } = null!;
    [EntityKey(EntityKeyKind.RowKey)]
    public string OwnershipKey { get; init; } = null!;
    public string RepairId { get; init; } = null!;
    [EntityKey(EntityKeyKind.ETag)]
    public string? ETag { get; init; }
    public string Fingerprint { get; init; } = null!;
    public string JobId { get; init; } = null!;
    public string OwnershipSha256 { get; init; } = null!;
    public Guid ActorTenant { get; init; }
    public Guid ActorSubject { get; init; }
    public string Reason { get; init; } = null!;
    public int Action { get; init; }
    public long SequenceNumber { get; init; }
    public string BrokerMessageIdSha256 { get; init; } = null!;
    public string BodySha256 { get; init; } = null!;
    public DateTimeOffset RecordedAt { get; init; }
}
