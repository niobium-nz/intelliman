# IM-116 Phase B: isolated canonical Dapr / actual custody fixture

Source-only candidate. No deployment or real provider result is claimed. The
harness is pinned at 6790804c05070c7da7fae2ada3feb44755dbdaf0, product baseline
8ebb2d22b2b6440baece3669dac267427ef6a693, framework
91c778f1e0bcf6a176ed6393b822bcc1b9cdd2b4. Product code is not modified. The
ordinary production decoder refuses a nonce topic, so the fixture instead uses
a disposable separate Basic namespace with the canonical fixture-local queue.
No rewriting of the Dapr body, no product decoder widening, and no current
dispatch/preprocess queue read/write occurs.

## Evidence boundaries

- Actual Azure Table SDK + product conditional repository stores, actual
  versioned immutable Blob payload store and exact byte/hash readback, actual
  standalone Dapr publication and native Basic DLQ non-destructive inspector.
- The first outbox failure is deliberately injected before the Dapr call; the
  pending intent and bytes are actual durable storage. The reconstructed outbox
  must retain the same intent and payload before actual broker publish/ack.
- The provider result and permission adapter are scripted fixture-only, not
  WAHA, real provider acceptance, #24's actual role/permit integration or
  the deployed HTTP endpoint. Transient ordinary delivery, malformed DLQ,
  three-attempt exhaustion, one approved additional attempt on the same job,
  parallel grant/claim conflict, and repeated grant refusal are checked.
- The original two DLQ messages must remain byte-identical after the bounded
  repair. The completed source and repaired source bytes must be retained,
  with exactly two publication rows, two targets/manifests each, one repair
  row and two Blob objects. No ordinary messages remain; independent management
  readback also requires active=0, scheduled=0, transfer=0, DLQ=2.

## One-shot scope and bounds (not authorizing any action)

The existing TEST environment and TEST storage account are referenced only.
Create exactly 15 fixture-owned resources with a **fresh randomly generated
16-lowercase-hex nonce**: globally unique im116b namespace, canonical queue,
three nonce Tables and one private container, two user-assigned identities,
six role assignments, and a manual Consumption job. Publisher only sends to
the fixture queue. Worker receives from that queue, has Table Data Contributor
only on three fixture Tables and Blob Data Contributor only on the fixture
container. No other roles, identity grants, account keys, secrets, providers,
apps, storage account or current namespace changes.

Before any future authorized actual run, independently check exact current
subscription/resource group, original stopped apps and queue counters/grants,
global namespace name availability and quotas; all 15 IDs absent, no conflicting
inherited grant, compiled exact source hashes and current immutable SDK image
evidence. Normalize only unchanged existing ARM Ignore rows. What-if must be
the exact 15 Create operations with no other writes, including exact role IDs,
scope and principal expressions. One incremental management submission only.
Verify all IDs, physical names, queue properties, private container, identity
and six exact role readbacks with propagation before the one manual start.
Never override an execution, start again, or proceed on ambiguous admission.

The job is 1 vCPU / 2 GiB, 900s timeout, 0 retry, one replica. Bootstrap checks
SDK x64 10.0.405, exact public Git commit, 70 exact raw package SHA256s, sole
flat local feed with new global/cache root, source build and provider-free
self-test, pinned Dapr archive and binary, before acquiring MI token or touching
fixture resources. Bootstrap refuses execution after 650 seconds, live harness
budget 240 seconds. Job build/publish output contains no token or account
details. No app image is published. Only sanitized assertions, resource counts,
terminal status, exact original fixture DLQ receipt hashes and role scope
summaries should be recorded. The fixture namespace and storage are exclusively
synthetic; no production or existing queue data is involved.

After terminal reconciliation and exact ownership evidence, clean up only the
15 new IDs: job, six fixture roles, two fixture identities, queue, namespace,
three Tables, one container. Do not delete originals; do not perform broad
broker settlement, redrive, purge or role deletion. Independently verify all
15 absence, no residual fixture roles, original app revisions/zero state, queue
management counters and original grants unchanged. If failure or uncertain
execution, reconcile before any deletion; no retry. Retain documented synthetic
evidence before deleting the nonce-owned rows/blobs/queue.

## Cost and limits

Basic public price sheet charges tagged operations; Standard (not Basic) has
a base charge. This is a fresh Basic namespace, not a second permanent worker.
Official service limits list Basic maximum 256 KiB/message and up to 1,000
namespaces per subscription/region; actual capacity and naming must be checked
before deployment. Maximum requested active compute 900 vCPU-sec and 1,800
GiB-sec, not a billed figure. Actual consumption, grant/namespace provisioning
latency, free allowances and region prices are unverified. Storage/broker
operations, ingress/egress or logs may be chargeable. No numeric price promise.
Sources: https://azure.microsoft.com/en-us/pricing/details/service-bus/ and
https://learn.microsoft.com/en-us/azure/azure-resource-manager/management/azure-subscription-service-limits.

## Offline verification

`bash -n job-start.sh job-restore.sh`
`bicep build job.bicep --outfile job.compiled.json`
`python3 verify-job.py job.compiled.json`

The same job-restore helper is usable with separate exact app/framework copies
and pre-populated raw flat package feed, no provider/token/network required.
The static check is not a substitute for live What-if or exact post-deployment
readback. Phase B actual acceptance remains pending until that one isolated
authorized execution.
