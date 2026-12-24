# IM-117 actual ACA cron/queue recovery fixture — source-only candidate

This is not deployment authorization or an actual KEDA result. Product baseline
8ebb2d22b2b6440baece3669dac267427ef6a693, linked harness pinned at
5a442cf652ed6510fdeaaf47af30f8a9e2ddcd08, framework
91c778f1e0bcf6a176ed6393b822bcc1b9cdd2b4. Only fixture code was added. The prior
actual IM-116 Phase B receipt establishes the same real conditional Table/Blob
and Dapr transport on the pinned SDK; it did not prove KEDA.

## Exact candidate and evidence

The actual product PublicationRecoveryHostedService is linked without edits:
startup sweep, awaited 30s interval, 25s sweep budget and 2 pages of 25. It
resolves actual PublicationRecovery, TablePublicationScanStore and
PublicationOutbox with the fixture-only exact route and actual pinned Niobium
Dapr publisher. The worker never directly invokes SweepAsync. The scanner's
hardcoded logical table name is mapped by a TableServiceClient override to the
one nonce-owned physical table; both fixture-only identity grants and the
override refuse original Table scope. Evidence monitoring point-reads the exact Table state every 15 seconds and only downloads unchanged Blob bytes at captured/acknowledged transitions, independent of product 30s sweep cadence. Actual SDK immutable Blob hash and byte
custody, conditional intent claims and durable scan cursor are used; no raw
source, provider account, WAHA, recipient, AI, real delivery or Edge code.

A one-shot seed job captures two deterministic fictional intents and verifies
exact source/post/Blob/hash inventory. First is already due; second gets a
durable claim through the established outbox path and a known injected
pre-Dapr exception (no actual broker operation), expiring at schedule +16min.
Seed identity has **no broker role**, no Dapr download or provider operation.
Storage stays intact while the recovery app is zero. Seed is manual, one
replica, 450s maximum, zero retry.

Recovery app runs only in the one specified UTC hour, with min=0/max=1,
Single revision, existing 00–15 Etc/UTC cron and fixture queue scaler;
polling=30s, cooldown=300s. No ingress, no mounted session or provider, no
public image; official immutable SDK bootstrap builds linked product source
and starts a pinned standalone Dapr component scoped to one nonce app and
one nonce queue. No managed Dapr app or component is mutated, and no
scheduled job is represented as the Dispatcher activation mechanism.

First startup sweep must acknowledge the pre-existing due job at attempt 1
before the second is due; the native fixture queue must contain exactly
its original synthetic Dapr message. Keep this message active (peek only,
no lock) so queue scaling remains asserted across the actual +15 cron end.
Periodic sweep must acknowledge the second same immutable existing job at
attempt 2 after +16 (known earlier claim and payload preserved). Exactly
two matching native synthetic messages are peeked, checked by original
bytes, job ID and exact Dapr envelope, then received and completed only
on the nonce queue. Read exact two source rows + one durable cursor and
two Blob payloads. Final fixture queue empty; product hosted loop stays
alive until ACA terminates it on actual scale-down. Additional app shell
deadline +24min; startup refuses outside the single authorized window.
The fixture additionally allows exactly one actual Dapr transport invocation per fictional job in its process; an ambiguous call is not followed by another actual broker submission even if product retry later becomes due. An application restart after first claim/ack fails closed rather than republishing. The refusal is verified with an offline duplicate invocation test.
An initial ACA provisioning replica is permissible only while inert before the selected UTC hour: shell validates time/mode and executes a bounded 600s sleep, without starting SDK, Git/Dapr, token lookup, storage, queue or product code. Management records it as initialization only, observes scale-back-to-zero within 8 minutes and before seed, or stops and reconciles. That initial process cannot switch itself into the real schedule. If ACA restarts the active-window product worker, management must stop and reconcile, not deliberately retry. No provider operation is in the executable.

The seed and recovery roles are separate. Only the recovery identity is
attached to the app, its queue scaler and the exact fixture queue.
No real Dispatcher session is involved. Actual queue scaler/replica
single-ownership proof is distinct from actual WAHA session exclusivity
and preprocessor-owned scheduled recovery acceptance. Previous offline tests
cover the respective product composition; don't claim those actual runtimes
were exercised by this fixture.

## Exact proposed management scope

13 new IDs in existing TEST resource group only: one nonce queue in existing
Basic namespace (no namespace change or new namespace); one nonce Table and
private Blob container; separate seed and recovery UAMIs; six exact child
roles (each identity Table/Blob contributor for its single nonce resource,
recovery only Sender+Receiver at nonce queue); one manual seed job and one
isolated ACA app. No account keys, secret, broad role, routing, existing
queue, existing app, existing grant or normal data changes. The inherited
existing production deployment grants are not reused by this app.

At current UTC 18:10 on 24 Dec, the next practical slot if separately
authorized is 19:00–19:15 UTC (08:00–08:15 25 Dec NZDT), with the independent
queue-active observation through +16 and expected scale-to-zero by +24.
Do not deploy during the current 00–15 interval; choose 18:20–18:35 for
preflight/create, verify roles and app zero, seed by ~18:45 (at least 10
minutes before selected window; seed must complete at least 3m before).
If exact preflight/role/readiness cannot finish promptly, select the
following UTC hour **before** any deployment or seed; don't move an
existing fixture's window, start manually, or shorten the product cadence.

1. Independently verify present TEST account, exact original group, five
   stopped/zero apps, two normal queues all management counts zero,
   original exact role tuples, existing ACA and storage/namespace metadata.
   Check current scope capacity, new nonce 16 lowercase hex and all 13
   IDs independently absent, complete RG role inventory no nonce grants.
   Verify exact compiled Bicep hash and pinned official SDK/Dapr artifact.
   Provider validation + FullResourcePayloads What-if: 13 exact Creates,
   no unrelated operations; normalize only independently existing unchanged
   Ignore rows. Require recognized exact role assignments, identities, two
   sourced executable args, scale and private settings. One incremental
   submission; verify terminal and every ID/role/manifest; no retries.
2. Verify app configuration exact Single active revision, no ingress/dapr/
   registry/secret/volume, correct UAMI, queue rule named exact nonce,
   min=0/max=1, exact UTC cron, desired=1, 30s polling and 300s cooldown.
   Independently observe no replica, normal baseline unchanged and nonce
   queue all zero. If ACA initially provisions a replica, record its identity and the inert-only receipt, require scale-back-to-zero within 8 minutes and before the seed; do not represent it as scheduled activation. Wait role propagation and repeat exact readback. Only then
   start the one manual seed with no override; require unique terminal
   succeeded and seed marker. No broker credentials for seed, nonce queue
   management all zero and app replica count zero before selected minute.
3. Do not call app start. Observe active revision/replica management every
   30s across the window; retain exact safe replica name/UID/restart counter
   digest and timestamp without exposing IDs. Before 00 require zero app
   replica and zero fixture queue; around 00 independently require actual
   zero→one (never >1) on exact unchanged revision. Confirm startup marker
   and fixture active=1. Sample ~+14:45 and +15:30 with first fixture
   message retained active, same single replica and no restart. Require
   periodic marker after +16 with same replica, second immutable job at
   attempt 2; drain marker and independent fixture queue all zero including
   DLQ. Never settle anything except two exact synthetic fixture messages.
4. Require real zero replicas after cooldown (bounded +24); record actual
   times/markers and original state. If scaler fails, unexpected replica
   or nonterminal app, explicitly stop only exact fixture app after
   reconciliation; readback Stopped/zero, and never allow subsequent hourly
   activation. ACA management readback of exact app revision/replica state
   is the independent scale proof; a process self-exit is not.
5. Cleanup exact thirteen IDs only after proof/reconciliation: app and
   seed job, six roles, two identities, one nonce queue, one nonce table
   and one nonce container. For app cleanup, explicitly confirm stopped/0
   or observed 0 and remove before next hour; no new starts. Independent
   all-13 absence and zero residual grants, original app revisions/
   zero counts, original queues, original grants and storage/ACA unchanged.
   No original data reads, no provider change, no rollback deletion of
   existing state. No manual repeated start, no second schedule or grant
   extension if an actual gate occurs.

## Practicality, bounded cost and prerequisites

The actual native 00–15 rule is not a scheduled method invocation; the
startup host runs when KEDA wakes a replica. KEDA queue scale and cron
can coexist; min0/max1 is not proof of actual session exclusivity. The
same first synthetic queue message keeps the queue scaler active across
end; +16 second due proves periodic cloud-owned recovery while awake.
Without queue scaler activity the app should shut down after cooldown.
After a missed schedule, normal queue wake or next hourly 00–15 window
is product behavior; this single-window fixture specifically refuses
re-entry and must be removed before a next hour. It intentionally does
not fake a scheduled invocation at zero replicas.

The 15-minute cron window plus ~1m subsequent queue activity and ~5m
cooldown is practical with a continuous observer. Prior Phase B official
SDK build+broker execution took 91s; this is not a startup guarantee.
Bootstrap refuses >250s, actual scheduled app must first start within +6min and startup
sweep acknowledge by +8; second acknowledgment deadline +19; management
stop/cleanup by +24 initially. Seed max450s; possible inert provisioning cap 480s, monitored separately. Conservative requested compute
upper bound 2,370 vCPU-sec and 4,740 GiB-sec (450s seed + 1,440s app + 480s bounded initial provisioning),
not billed amount. Actual free allowances and operation/log/egress price
not verified. Basic broker operations may be charged. No new namespace,
public image, permanent compute or normal workload is required. Continuous
observer with available authorized management context until exact cleanup is
essential; if this cannot be assured, do not deploy. Existing queue-scoped
Receiver role follows established Direct scale setup; actual metric readback
still required. If it fails, stop; do not add a broader Manage/DataOwner role
or connection string. KEDA Shared Access Policy Manage note refers to SAS;
this fixture uses managed identity only.

Official source references:
- https://learn.microsoft.com/en-us/azure/container-apps/scale-app
- https://keda.sh/docs/2.21/scalers/azure-service-bus/
- https://keda.sh/docs/2.21/scalers/cron/
- https://azure.microsoft.com/en-us/pricing/details/service-bus/

## Offline proof

The 70 raw exact nupkg SHA256 entries and sole flat local feed are reused from
successful Phase B. Fresh-empty actual helper built all three pinned
candidate framework projects zero warnings/errors, harness Release zero
errors with 6 source checkout-only SourceLink warnings, scope/time/physical
Table mapping and fictional queue decoder self-test passed. Actual original
product PublicationRecoveryCompositionTests 2/2 passed using direct .NET
test application invocation. Static Bicep 0.49.2 model verifier passed:
13 exact resource types, six exact child roles and identities, seed limits,
single-revision app, 0→1, exact UTC cron and queue, explicit cooldown.
No Azure or provider calls made by these proofs.
