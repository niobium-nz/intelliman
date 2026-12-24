using Intelliman.Contracts.Configuration;
using Intelliman.Contracts.Direct;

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
    string? BodySha256, int BodyLength, DeadLetterKind Kind, int DeliveryCount, string? JobId);

// Receipt reference is not authorization by itself. A trusted verifier must grant the exact action and evidence scope.
public sealed record DeadLetterRepairRequest(DeadLetterEvidence Evidence, RepairAction Action, string ReceiptReference);

public sealed record DeadLetterRepairPreview(DeadLetterEvidence Evidence, RepairAction Action,
    string? FrozenJobId, long? RecoveryVersion);
