# IM-116 / #22 native frozen target retry policy fixture

**Fixture-only; no deployment in this source.** Earlier native Basic Phase A/B
proved original broker/Dapr and durable repair boundaries before the changed
retry policy. This independent scenario establishes the changed application's
actual Table custody using the official public 5.0.122 package graph.

Exact released baseline `3db4ce845946decd38dc04a63eb9e1cd41801ebf` (tree
`36dced62159488f19435e6d8e19987c6330091b8`). Compile unchanged normal
Server/Core/Contracts projects by reference, no candidate assemblies or
source overrides. Actual public Waha, Dapr and ServiceBus 5.0.122 repository
signatures verified; sole local flat feed, 89 exact raw packages checked pre/
post fresh-empty locked restore. The fixture uses existing Server test
internal visibility, not replacement product implementation.

The real run uses one nonce-only physical Table in existing TEST storage
with one Table-scoped UAMI. Actual target store, query scan, recovery sweep,
DurableQueueDispatch, coordinator and official .122 mapped Dapr callback run
unchanged. Callback binds ephemeral 127.0.0.1 only and passes a fictional
CloudEvent over local HTTP, exercising actual callback parsing/RETRY/SUCCESS,
not real sidecar/broker forwarding. Immutable acknowledged publication and bytes,
verified binding, provider transport, DLQ original, operator authorization,
repair-intent store and gate are scripted fixture interfaces. Prior actual Phase B
proves native publication/Blob/DLQ/repair-intent storage, not repeated here.
Controlled exact UTC fixture clock exercises actual Table cutoff before/at due;
no real timer claim. No actual WAHA, receiver, source, queue, Blob or provider.

## Assertions

1. Two-operation fictional album, two targets. Partial target op0 accepted,
   op1 proven-before-submit refused; sibling both accepted. Actual stored
   cap2/7s initial/14s max, +7s due and exact ETag/index. Immediate local
   callback RETRY + actual target sweep0, no new claims or target mutations.
2. Dispose/recreate HTTP host/DI/repos and exact fictional authoritative
   publication. Configure cap5/1s/2s through actual runtime policy registration.
   Prior row retains cap2 and due; at one second before due callback RETRY,
   actual sweep examines0; no earlier receipt/ETag changed. At exact due sweep
   examines1, one additional scripted ordinary refusal, actual cap2 exhausted
   and ineligible. Actual stale old conditional target ETag rejected; completed
   sibling and prior partial receipt durable. Beyond cap callback RETRY, sweep0.
3. Exact repair preview/admission/coordinator with fictional approved grant
   and current actual target ETag/job/operation. Grant attempt3 (not fixed4),
   actual Table consumes one repair claim and records accepted fictional receipt.
   Repeated grant is status readback only, final callback SUCCESS and sweep0.
   Final exact physical rows: targets2, immutable manifest1, cursor1; six
   scripted transport and gate calls, earlier receipts/sibling ETag unchanged.

Offline `--self-test` uses real SDK synthetic no-network transport, actual
loopback HTTP and deterministic UTC cutoff; no Azure. Both offline and actual
builds use pinned public normal graph. Actual `--execute` requires literal TEST
account, nonce and new UAMI. Only exact isolated Table access; independent
physical SDK reads verify each phase, no original data.

## Bounded model (separate coordinated execution)

Exactly four nonce-owned resources: `im116r` Table, UAMI, Table Data Contributor
at nonce Table scope, one manual Consumption Job. Existing TEST storage/ACA,
1 vCPU/2 GiB, 1 replica, 600s outer cap, zero retries, 240s harness cap.
No new storage account/namespace/queue/app, secret, provider, or data-plane
access to original state. Maximum requested 600 vCPU-s/1200 GiB-s, small
Table operations; billed cost unknown. Fresh baseline, exact 4 absent IDs,
provider validation and Create-only What-if, role/readiness and zero prior
executions, one no-override start. Confirm unique terminal and sanitized
assertions, clean only four verified owned resources and independently verify
all absent/zero grants/original state unchanged. No retries or repeated Phase A/B.
