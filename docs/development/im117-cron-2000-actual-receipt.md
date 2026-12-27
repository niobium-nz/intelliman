# IM-117 actual isolated UTC cron + queue recovery receipt

> **Historical record.** [Schedule cloud recovery and materialize missing targets](publication-recovery-runtime.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

**Result: passed the bounded actual ACA scheduled/periodic synthetic Dispatcher
publication fixture.** No Edge watcher, real account, provider, recipient,
WAHA, AI processor or original application/queue data was used. Independent
actual native management observations and actual product storage/Dapr assertions
are distinct; no production rollout or real Dispatcher session ownership
acceptance is implied.

## Exact source, build and configuration

- Product baseline `8ebb2d22b2b6440baece3669dac267427ef6a693`; one-shot
  harness `5a442cf652ed6510fdeaaf47af30f8a9e2ddcd08`; candidate shared
  framework `91c778f1e0bcf6a176ed6393b822bcc1b9cdd2b4`. Product
  PublicationRecoveryHostedService, PublicationRecovery, TablePublicationScanStore,
  PublicationOutbox and immutable payload store linked without edits.
- Exact inert model source `92eddd7c8d1d85fa74b368e72d045ee39029fbed`;
  corrected observer source `0dbe1dd4af42e402d023896edfc05c8e80f8d0a8`;
  compiled ARM SHA-256
  `2e0f7b71657c42523fd0926f6eb9a5640968105366096d97dfb604d765c0576d`
  (42,744 bytes, Bicep 0.49.2). Independently fetched source and matched
  exact remote observer, bootstrap, restore and 70 package inventory.
- Fresh-empty sole flat local hash-verified public package graph source
  builds/fixture self-test passed; exact original hosted composition 2/2,
  pure native replica readiness metadata tests 8/8, inert early shell
  test and static 13-resource model passed. No runtime package was
  published by this fixture.
- Immutable official SDK manifest SHA-256
  `cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17`,
  config SHA-256
  `e57cb344eee8f79f4c10201e8cc50651ab7877d1986378c200127e07ca30b229`,
  live registry readback matched Linux amd64 SDK 10.0.405; Dapr v1.19.3
  stablecomponents official asset HTTPS200 and bootstrap verified pinned
  archive/binary SHA before actual worker used it.
- Exact existing operational cadence: UTC `Etc/UTC`, cron start `0 * * * *`,
  end `15 * * * *`, desired 1; queue scaler threshold 1; minReplicas=0,
  maxReplicas=1, Single revision, polling 30s, cooldown 300s. No ingress,
  managed Dapr sidecar, provider token, public image or volume. Standalone
  pinned Dapr scoped exclusively to the nonce-owned app and queue. Seed
  and recovery use separate credentials (seed storage-only, recovery exact
  nonce storage and queue grants). Fixture authorized only for the 20:00
  UTC hour on 24 Dec 2026, not a recurring actual test.

## Actual independent TEST management proof

Fresh original baseline: same five original apps stopped with zero replicas,
both original dispatch/preprocess queues all five management counts zero,
18 exact original scoped role tuples and same storage, original namespace,
ACA configuration/revisions. All thirteen new exact IDs absent and no
fixture grant. Provider validation Succeeded, full What-if precisely thirteen
Create operations; only independently verified unchanged existing Ignore
rows, no unrelated changes.

One incremental submission HTTP201 terminal Succeeded. Independently verified
exact 13 fixture resources (one nonce queue in existing Basic namespace,
one nonce Table, one private Blob container, two UAMIs, six exact child grants,
one manual seed job and one no-ingress Consumption app), exact resolved
manifests, image, Single revision and scale configuration. No actual normal
queue data or original state/grant changes. Initial revision provisioning
observed separately: actual inert shell marker, 13 samples over 284s, restart
count 0, then operational zero, with zero fixture broker messages and seed
executions. Repeated exact post-propagation 13-resource role/configuration and
operational zero/empty readback before the one seed.

### Exact chronological actual evidence (UTC)

| Time (24 Dec 2026 UTC) | Independent or actual fixture result |
|---|---|
| 19:27:28–19:28:57 | One manual seed HTTP200, one terminal Succeeded. Actual storage-only seed verified two source intents and immutable Blob bytes; known simulated failure before Dapr on second creates persisted attempt1 future due at 20:16; zero real broker calls. |
| 19:59:53.55 | Last pre-window management sample: zero replicas, fixture queue empty. Same revision as earlier, no Edge and no ordinary message. |
| 20:00:11 | Management still zero, queue empty. |
| 20:00:29.02 | Natural cron activated exactly one new fixture replica; native status proof name present, Waiting, ready=false, started=false, restart0. No manual app start. |
| 20:00:51.62 | Exactly one ready proof container, unchanged independently read app spec and revision, known restart baseline0. |
| 20:01:10.09 | First actual fixture queue active=1 independently observed. Actual product startup sweep acknowledged pre-existing due source intent at attempt1. |
| 20:15:03.24 and 20:15:44 | After authorized cron window ended, same exact replica, unchanged restart baseline0, first actual synthetic message still active; native queue scale overlaps and carries the app beyond cron end. |
| After 20:16 | Actual periodic product hosted sweep reopened the same second immutable job and acknowledged at attempt2, with first original actual synthetic broker record retained; exact cursor/row/Blob inventory and byte/hash readback verified by fixture. Exactly two original synthetic messages inspected then completed on nonce fixture only. |
| 20:16:41.27 | First observed fixture queue empty after due second sweep; same replica still ready, restart0. All other queue counts zero. |
| 20:21:45.34 | Natural native scale-down to zero—approximately 304s after first observed drain. No manual stop caused this transition. |
| 20:21:50.05 | Explicit exact fixture app stop after scale-zero, HTTP202 reconciled Stopped/0 to prevent another hourly activation. |

Eighty-seven independent ARM samples were retained with SHA-256 sanitized
revision/replica identities, readiness fields and replica/queue counts;
no raw IDs or data. The actual scheduled replica remained the same, maximum
one, ready baseline restart=0 through queue/cron overlap, periodic recovery,
drain and cooldown. Independent sample evidence file:
[im117-cron-2000-actual.json](evidence/im117-cron-2000-actual.json)
SHA-256 `a124fb03089da193b1b40cc5fe5668c1565a5ba7cd9df2e454ad7d2a4f2a180a`
(50,831 bytes).

Actual sanitized app console proofs retained:

```
PASS offline exact nonce manifest, scoped Table mapping, UTC interval, fictional queue decode; no token/network.
PASS startup hosted sweep: due durable row acknowledged; one actual fixture broker message retained active for queue scaling.
PASS periodic hosted sweep after cron end with retained first actual queue message; same immutable second job acknowledged at attempt two.
PASS fixture queue drained exactly two original synthetic messages; no provider action; await ACA scale-down.
```

The actual source is not a simulated timer callback: it links the product
HostedService startup sweep then the real 30s awaited periodic loop (25s
budget, at most 2 pages × 25 rows), actual conditional Table ETags and
cursor, versioned immutable Blob bytes, established outbox/Dapr publisher.
Seed process finished before scheduled activation, and its later due recovery
used the same retained job/payload rather than resetting evidence.
Fixture intended exactly one actual Dapr invocation per fictional job; its
duplicate guard and immutable start state refuse an unsafe repeated
invocation, no unknown ambiguity observed. Raw provider/watcher/recipient
operations do not exist in fixture.

## Cleanup and acceptance boundaries

Independent pre-cleanup exact ownership, all six scoped grants, exact app
Stopped/zero, unique seed terminal and empty nonce queue; one DELETE per
thirteen new fixture IDs accepted HTTP200/202/204. All thirteen independently
absent afterward; zero residual fixture principal/scope grants. Original five
apps stopped and zero replicas, both original queue management counts zero,
18 original grants, original storage Tables/containers and ACA
configuration/revisions exactly unchanged. Other separate TEST fixture
resources are outside this existing RG and no other ACA job overlapped this
scheduled proof. No existing account or state deletion, no queue purge,
no provider access, no repeated execution.

The actual scheduling proof covers zero-to-native activation, queue/cron
coexistence with one recovery replica, cloud-owned immutable row retry via
startup and periodic product HostedService, drain and actual cooldown with
no Edge. UTC cadence gives an opportunity, not guaranteed delivery at an
exact minute. If a real product schedule is missed while replicas are zero,
no in-process method ran or fabricated timer invocation exists: persisted
due intents remain authoritative. The next actual queue or cron activation
starts the worker and immediately sweeps, with subsequent awake periodic
checks and ordinary conditional retry/route protections. No specific
activation latency or delivery SLO is established. This fixture itself
refuses another window and was stopped and deleted; do not interpret
20:00 as an indefinitely recurring test.

Actual per-provider session ownership, real dispatch/recipient activation,
preprocessor-owned cloud schedule and current production rollout remain
separate from this isolated actual Dispatcher fixture. Earlier source-only
and initial 19:00 activation-only receipts explicitly preserve the prior
observer/provisioning limitations, with no ambiguous or same-nonce rerun.

Actual billed cost not measured. Observed seed 89s, inert initialization 284s
of samples, scheduled active replica ~1,276s (sampled intervals, not billed
duration). Bounded requested compute, Basic broker/Storage calls and any
logs/egress may be billed; no cost quote.
