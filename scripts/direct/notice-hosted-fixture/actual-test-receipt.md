# Actual isolated TEST cloud-sender hosted notice receipt (#24 / IM-118)

> **Historical fixture.** See the [fixture guide](../../../docs/development/native-test-fixture-workflow.md) and [parity requirements](../../../docs/development/environment-parity-audit.md) for current scope. Preserve the original receipt and avoid replaying its operations.

24 December 2026 UTC. One separately authorized isolated no-provider TEST job.
**Succeeded**, with actual same-instance startup and scheduled periodic notice
checks, plus real scoped Azure Table persistence and direct SDK physical row
readback. This is not real sender authentication, WAHA, email, operator
notification receipt, or product deployment.

## Exact source and preflight

- Product source `903af603e90e06f8a4672f4b881626c9d0412139` (tree
  `053ce0a964957f91178fcd5b9444d9c423e152fc`), exact harness
  `877519124673b841866806610d5dc0b76f76b5df`, compiled-model source
  `cd2ef311ef5c013903cabf953f58aecab47dd408` (tree
  `9025950ebf533f083767c744912f3e7212cef9fa`). Independent readback of all
  13 fixture files matched the local Git content hashes. The full pinned
  product hosted file and exact extracted loop were checked, as documented in
  [the model proof](model-proof.md); product registration/provider adapters
  were not modified or linked into this fixture. Previous registration tests
  establish the actual application composition separately.
- Exact Bicep 0.49.2 compiled ARM SHA-256
  `efbe2acc1c1bbaec1fb6f8f0bd35d8489b0faa86ccc59949d5720f97565c9764`;
  verifier passed exact 4-create-only static model. Fresh-empty local restore
  and both builds passed 0 warnings/errors using the same 34 pinned raw
  public package hashes in a sole local flat feed. Offline same-instance
  simulated timer and real 60.187-second wall-clock timer both passed.
- Fresh official immutable Microsoft SDK manifest and config HTTPS readback
  SHA-256 matched `cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17`
  and `e57cb344eee8f79f4c10201e8cc50651ab7877d1986378c200127e07ca30b229`,
  Linux amd64 SDK 10.0.405; bootstrap rechecks SDK/architecture and exact
  package/source hashes. Existing TEST West US 2 ACA Consumption and storage
  shared key disabled verified; no broader role or secret.
- Original five TEST apps stopped with zero replicas, both original queues all
  management counts zero, 18 known required/optional Direct state grants
  present exactly once, 22 unique original group/descendant role assignments,
  seven original jobs, storage/ACA settings and resource inventories read
  before trial. Four exact new IDs absent, no existing fixture grant or
  deployment. Provider validation Succeeded, full What-if exactly 4 Create
  and 22 independently verified existing Ignore, no other changes.

## Native execution and persisted evidence

One incremental exact submission HTTP201, deployment Succeeded. Independent
readback of four exact resources (nonce table, nonce UAMI, table-scoped Data
Contributor grant, manual Job), one exact role to that principal and no
other effective grant. Exact job image, source pin, script, identity scope,
1 replica, 1vCPU/2GiB, 600s outer cap, zero retries, no secrets, volumes or
Dapr. Zero prior executions. After role visibility, repeated exact readiness
readback and submitted one manual no-override start HTTP200.

One execution **Succeeded**, 2026-12-24 21:14:14–21:16:00 UTC (106 seconds).
Actual console retained the following stages in order:

```text
EVIDENCE startup elapsedMs=176 monitorVersion=1 notices=1 handedOff=1
EVIDENCE periodic elapsedMs=185 observedGapMs=60000 monitorVersion=2 notices=2 handedOff=2 priorETagUnchanged=true sameWorker=true noReader=true
PASS offline hosted notice startup/periodic with SDK transport; no Azure or provider
EVIDENCE startup elapsedMs=246 monitorVersion=1 notices=1 handedOff=1
EVIDENCE periodic elapsedMs=60329 observedGapMs=60182 monitorVersion=2 notices=2 handedOff=2 priorETagUnchanged=true sameWorker=true noReader=true
PASS actual isolated cloud sender hosted notice startup/periodic; fictional handoff only
```

The first two lines are **bootstrap synthetic**; only the latter two
EVIDENCE lines are from native Table and real system-clock hosted execution.
Exactly one hosted worker started and remained the same process/service
instance. It used the unchanged product one-minute scheduled loop,
actual scoped Table store, coordinator and delivery. Direct physical SDK
readback (independent of the store adapter, using the dedicated Table-only
identity) verified v1 authentication-needed with first HandedOff intent;
then same-scope fictional verified Working observation after 60,182ms,
v2 closed incident and second distinct HandedOff intent, exact three final
physical rows, exact partition/schema/ETag/identity/due fields, original
first terminal row and ETag unchanged. Two fictional handoff calls total;
no Reader/Edge partition or process, WAHA, email provider, real account or
recipient, queue or existing state data. Individual raw Table row bodies
and concrete ETags were not logged or retained as separate artifacts; the
exact program assertions and sanitized successful markers are the evidence.
No administrative data-plane role was added or data read by administrator.
Worker stopped after the second sweep; terminal and exact after-readback
verify original infrastructure remained unchanged.

## Cleanup

Fresh unique terminal and exact resource owner/identity/grant/script,
one execution and original untouched baseline reconfirmed before cleanup.
One DELETE each of the exact created Job (HTTP202), table-only grant
(HTTP200), nonce Table (HTTP204), and UAMI (HTTP200). All four resource IDs
independently confirmed absent, zero residual principal or fixture scope
grants. Original five apps remained Stopped/zero replicas, both original
queues all management counts zero, exact 22 original group/descendant
role assignments, storage/ACA configuration, original resources and seven
jobs unchanged. No retry, no live fixture resources remain. Deployment
history remains for management audit. Actual billed cost unknown, bounded
600 vCPU-s/1200 GiB-s requested and 106s observed execution plus small
Table operations.

The separate [real cloud cron/scale proof](../../../docs/development/im117-cron-2000-actual-receipt.md)
establishes cloud activation and periodic publication without Edge. This
native same-instance notice proof closes the missing specific scheduled
cloud-sender notice service boundary under fictional observations/handoffs.
It does not claim an actual selected account or email recipient received
anything, nor actual product activation.
