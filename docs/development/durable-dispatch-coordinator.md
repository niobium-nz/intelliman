# Durable dispatch coordinator (IM-114 / #20)

<a id="rule-ledger"></a>

<!-- rule:ledger -->
Require cloud publication recovery for durable dispatch. Match the exact persisted publication, job bytes and current route. Freeze the verified account, destination bindings and ordered operations before claiming a target. Check claim, deadline, media and sender identity before each provider call. Preserve earlier successful operations on partial failure. Record ambiguous submissions as uncertain and reconcile before any further send.
<!-- /rule -->

**Implementation**  [DurableDispatchCoordinator.cs](../../src/Intelliman.Core/Direct/DurableDispatchCoordinator.cs), [TargetDeliveryLedger.cs](../../src/Intelliman.Core/Direct/TargetDeliveryLedger.cs), [DurableDispatchRuntime.cs](../../src/Intelliman.Server/Direct/DurableDispatchRuntime.cs)

**Checks**  [DurableDispatchCoordinatorTests.cs](../../tests/Intelliman.Core.Tests/DurableDispatchCoordinatorTests.cs), [TargetDeliveryLedgerTests.cs](../../tests/Intelliman.Core.Tests/TargetDeliveryLedgerTests.cs), [DurableDispatchRuntimeTests.cs](../../tests/Intelliman.Server.Tests/DurableDispatchRuntimeTests.cs), [TargetDeliveryStorageTests.cs](../../tests/Intelliman.Server.Tests/TargetDeliveryStorageTests.cs)

[DirectComposition](../../src/Intelliman.Server/Direct/DirectComposition.cs) requires publication recovery when durable dispatch is selected. The sender registers the coordinator only for the enabled durable path. Check the selected account proof and publication custody before following this flow.

1. Point-read the existing #19 publication by source/post. Verify its
   authoritative ETag, publication identity/state, exact durable payload bytes,
   and the received queue command. Publishing is admitted because a broker
   callback can arrive before publication acknowledgement; an initial Ready
   publication cannot authorize a send.
2. Resolve the entire exact current route, ordered aliases, owning account and
   distinct verified group-binding digests using trusted server configuration.
   Freeze and compare the immutable #20 manifest; a changed route/revision or
   binding cannot create a different target under the same job.
3. Create-if-absent and read all target rows before any transport call. A
   partial failed fanout create can be repaired by a later invocation, but
   cannot authorize an earlier target send. This is not a multi-entity
   transaction. Each later target state is read again with an actual ETag.
4. For the next unfinished operation, make a unique claim and conditionally
   replace the target state. Even success must be confirmed by exact readback
   with a changed real ETag. Lost claim responses are safe only with the exact
   unique claim; foreign or stale claims never submit. No use of wildcard
   ETags. Completed targets and completed album operations are skipped.
5. The transport adapter must independently verify current route/binding,
   owning sender, exact current operation/media and provider response
   identity. It may submit once, never after cancellation/deadline. A
   20-second call budget plus 15-second cleanup budget must fit inside the
   existing one-minute claim. Cancellation, timeout, exceptions, missing or
   mismatched receipts become uncertainty. Only an explicitly proven
   pre-submission failure returns the target to Ready.
6. Persist accepted operation receipt by conditional transition and verify
   exact readback, including its operation index, attempt and provider identity.
   On a lost write, retry only the storage transition while the same claim and
   ETag remain live; do not resubmit. If a verified receipt cannot be
   acknowledged but the same claim remains, persist it as known identity in
   uncertainty. If storage is unavailable or claim has expired, state remains
   durable claimed/uncertain, never guessed accepted.
7. Reserve one bounded history attempt by affirmative CAS of an Inconclusive
   marker before the read (ten seconds, existing 50-entry limit, fixed
   reconciliation deadline). A lost reservation response consumes the attempt
   conservatively. Only exact independently verified known provider identity
   may reconcile the operation. Weak evidence, absent history or content/time
   matches cannot suppress delivery. WAHA target history is unavailable by default.
   Enabling it requires a verified optional build, the TargetEnabled setting
   and a guarded client bound to the sender and groups. See the
   [runtime registration](../../src/Intelliman.Server/Direct/DurableDispatchRuntime.cs)
   and [history tests](../../tests/Intelliman.Server.Tests/ScopedWahaHistoryTests.cs).
8. Ordinary relay favors eventual delivery over duplicate-free certainty.
   Resume a Ready operation only at/after its persisted retry due time after
   a proven pre-submit failure, or an unresolved operation only after its
   persisted reconciliation deadline. Reverify the
   entire current route and binding on the new invocation, then admit a
   distinct conditional claim, accepting the possibility of a duplicate.
   Each new claim clears the previous attempt's history reservation. At most
   the target's frozen configured attempt cap per operation (default three);
   an already confirmed operation is never replayed. See
   [target retry policy](target-retry-policy.md). The coordinator returns ActionRequired for exhausted Ready
   attempts or an exhausted ambiguous attempt after its deadline. This outcome
   is deterministically derived from persisted counters/deadline, not a new
   persisted target-state enum. [Operator recovery](../../src/Intelliman.Core/Recovery/OperatorRecovery.cs)
   and the [dashboard](../../src/Intelliman.Core/Dashboard/OperatorDashboard.cs)
   derive ActionRequired for exhausted Ready targets, or exhausted Claimed or
   Uncertain targets at or past the reconciliation deadline, provided no
   accepted receipt is pending. Exhaustion does not complete the target. Invitation #172 is different and never
   automatically resubmits an uncertain result.

## Integration and proof gaps

> **Original implementation checkpoint.** The registration and adapter gaps below describe the initial slice. Use the [current Server wiring](../../src/Intelliman.Server/Direct/DurableDispatchRuntime.cs), [retry policy](target-retry-policy.md) and [release checkpoint](current-engineering-status.md) for subsequent work.

- Bind the publication intent, payload, and target delivery stores to the
  owning environment's existing actual Niobium Table/Blob adapters; no broad
  query or cross-partition transaction.
- Implement the trusted resolver from actual active routing revision and the
  worker's configured owning sender/group identity. The transport port must
  reverify the same route/binding at submission, retrieve actual media through
  existing hash verification, and use the separately reviewed WAHA receipt
  adapter only after its approved package release. Cancellation of a request
  does not prove cancellation at the provider; never convert it to pre-submit
  failure. The adapter must prevent late starts even if I/O ignores cancellation.
- Wire #24 pause/permit admission with the actual gate and target CAS before
  activating any transport. This coordinator alone does not consume a recovery
  permit. Explicit replay must use a distinct audited business request; no
  operator replay of expired unknown work is implemented here. An ordinary
  bounded same-operation relay retry after the deadline is not a new replay.
- Map target outcomes to broker settlement and scheduled/recovery admission.
  Retryable means an existing same-job operation may be considered later,
  not an instruction to retry in a tight loop. Define operational backoff and
  a bounded broker policy, and surface ActionRequired in #24/#31. Do not
  route live delivery around the coordinator's attempt cap. Stale claims
  cannot start a new submission after their local lease/deadline or overwrite
  a new claim. Actual remote provider processing may still outlive the local
  request; that is the explicitly accepted duplicate possibility.
- A backend rejecting all state writes after a known provider reply cannot
  preserve that reply; the existing expired claim remains uncertain, not
  evidence of absence. If an outcome arrives after lease expiry the
  coordinator does not write across a claim boundary. A separate operator
  workflow is needed for that unresolved evidence.
- Synthetic tests verify manifest/fanout fail-closed, exact claim and ack
  lost-response readback, partial album restart, changed route and binding,
  stale claims, bounded attempts and new post-deadline eligibility, unchanged
  route/binding on retry, exact known provider history, and history reservation
  once per attempt. This is not a real provider or Azure TEST
  acceptance; actual integration and a separately approved controlled TEST
  receipt remain necessary.
