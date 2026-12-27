# Audited deliberate replay and same-job resume (#24)

<a id="rule-replay"></a>

<!-- rule:replay -->
Use the registered sender scope and authorized actor on the private gated Dispatcher. Preserve paused state and existing permits. Resume the exact original job and target only under the normal ledger checks. Treat deliberate replay as a new audited action with its own ID, reason, evidence preview, confirmation and execution record. Read status before any follow-up. Never use replay to resolve uncertainty.
<!-- /rule -->

**Implementation**  [RecoveryReplayEndpoint.cs](../../src/Intelliman.Server/Recovery/RecoveryReplayEndpoint.cs), [RecoveryAdmissionEndpoint.cs](../../src/Intelliman.Server/Recovery/RecoveryAdmissionEndpoint.cs), [OperatorJobResume.cs](../../src/Intelliman.Core/Recovery/OperatorJobResume.cs)

**Checks**  [OperatorRecoveryTests.cs](../../tests/Intelliman.Core.Tests/OperatorRecoveryTests.cs), [ReplayExecutionTests.cs](../../tests/Intelliman.Core.Tests/ReplayExecutionTests.cs), [ReplayOperatorEndpointTests.cs](../../tests/Intelliman.Server.Tests/ReplayOperatorEndpointTests.cs), [RecoveryGateStorageTests.cs](../../tests/Intelliman.Server.Tests/RecoveryGateStorageTests.cs)

The gated durable Dispatcher accepts its owning TEST or PROD scope. [Replay custody](replay-owned-custody.md) and the [recovery control store](../../src/Intelliman.Server/Recovery/TableRecoveryControlStore.cs) must agree on the registered actor, account and ownership. The [historical bootstrap](recovery-gate-bootstrap.md) remains limited to its original TEST profile. Use loopback-only recovery POSTs with the existing `WHATSAPP_SENDER_OPERATOR_KEY` and `X-Intelliman-Operation: recovery` header.

- /operator/recovery/replay/preview: replayId (new UUID), reason, sourceKey,
  jobId, targetKey. Returns exact evidence digest and operation count.
- /operator/recovery/replay/admit: same fields plus expectedEvidenceSha256
  and confirm=true. Existing conditional gate/action audit binds exact
  replay evidence, then create-only replay custody.
- /operator/recovery/replay/status: replayId, status-only. Audit-only
  AwaitingCustody means no executable row, never fabricate operation counts.
  Exact same approved admission may complete custody when original unchanged.
- /operator/recovery/replay/execute: replayId, confirm=true. At most three
  ordered operations per explicit call, continue same replay ID for larger
  albums. Already accepted operations never repeat.
- /operator/recovery/resume-job: actionId, reason, sourceKey, jobId,
  targetKey, confirm=true. Existing job/target via normal coordinator and
  normal gate/cap, not replay or a new operation identity.

Replay is distinct from #22 explicit repair. Original completed operation
may deliberately duplicate; uncertain original only after its ordinary
reconciliation deadline/cap exhausted, no overlap with ordinary retry.
Exact source partition + job lookup at most two rows and no continuation;
read existing immutable payload, frozen plan and target ETags. Replay
snapshot original source/post/job, plan and target snapshot, publication
and target ETags/version, operation count, actor/reason, replay ID hashed
into RecoveryAction.ReplayEvidenceSha256. Audit precedes separate
OperatorReplayExecutions row (no cross-table transaction). Loss after audit
before create requires status-only AwaitingCustody or explicit exact retry;
no row executes without matching audit. Replay claim CAS uses its own
actual ETag and unique claim, not original target ETag or a fabricated
ordinary claim. Mandatory gate permit is distinct replay variant, tied to
replay row version/ETag/claim and existing scope. Recheck deadline before
receipt transport and independently verify current owning route/group.
Existing receipt transport gets immutable original command and selected
frozen operation with unique replay claim; original provider post and job
identity unchanged. Replay receipts separate and original state unchanged.
Known result persisted before next operation. Ambiguous result or expired
claim is terminal Uncertain; proven pre-submit failure ActionRequired;
no automatic retry. Storage acknowledgement retry only, no duplicate
transport. Explicit new replay requires new UUID/current evidence.
No queue publication or broker settlement, purge, redrive, or provider
output from this task.

The [dashboard](private-dashboard-runtime.md) uses the same actions and confirmation boundaries. Verify actual installation, grants and evidence separately.

## Fresh verification after recovery

> **Historical evidence.** The recovered branch initially passed 12 Core and one private HTTP/SDK check before workspace loss. The following retest predates shared package and gate registration. See the [current checkpoint](current-engineering-status.md).

Recovered source was verified again with .NET 10.0.405: warning-free Core build, 13/13 targeted replay and OperatorRecovery tests passed. A fresh clone of recovered commit bc89429a75ef051dcffc16496274874008b799cc was built in a disposable Server proof checkout with exact rebuilt private 91c778f Waha/Dapr/ServiceBus adapter assemblies and public Niobium.Platform.Notification.Email.Resend 5.0.94 and Azure.Messaging.ServiceBus 7.20.2. Warning-free Server Release build and 1/1 private HTTP/Niobium Table SDK replay test passed. Product package references/locks remain unchanged. Actual parent-owned replay permit transaction integration and separately controlled TEST acceptance remain outstanding; no real provider/queue operation occurred.
