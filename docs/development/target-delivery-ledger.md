# Target delivery ledger: offline first slice (#20, IM-114)

> **Historical record.** [Guard durable delivery per target and operation](durable-dispatch-coordinator.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

Status: contracts, deterministic transitions and offline conditional storage; no producer/Dispatcher registration,
Azure Table creation, runtime/history read, route, or live provider send is changed. The
current Direct flow still has its documented at-least-once and partial fanout limitations.

The immutable job-level manifest is admitted first (create-if-absent, compare on a conflict).
Bind it to the same logical job identity supplied by the #19 publication intent and frozen
payload. Freeze the whole resolved, ordered destination list after checking the routing
revision and allowed sender. Persist only logical aliases, content hashes and operation
descriptors; keep the private address and original bytes in the existing approved payload/
media stores. Each caller-supplied binding digest must cover the independently verified
account identity and exact group address, not the display name alone. Do not create a new
target row when a legacy account or group changes under the same job key: compare the
manifest first. This is essential even though the target row key is account + group alias.

One Niobium-annotated Table entity per target holds a schema, immutable snapshot and bounded
state. The initial manifest row uses a fixed non-digest row key in the same job partition.
The actual adapter must strictly decode, validate and re-derive the manifest and state,
cap the serialized values by Azure Table property limits, and compare the provider ETag
on every update; version alone is not sufficient. The implemented conditional Table adapter is described below.
Use the current release's private payload pointer, verify the exact bytes and independently
re-resolve the frozen binding before attempting an unfinished operation. Never store raw
provider credentials, phone/group addresses or content in the ledger's history or logs.

A text-only target has one operation; an album has one operation per ordered image with
the caption on the first only. Scope includes 32 targets and 16 operations per target
as conservative admission limits for this slice; not real throughput targets.
Only one claim for the next operation may win CAS. Persist it before provider submission;
claim token and version must still match at acknowledgement. A proven pre-submit refusal
persists a bounded absolute retry due time using the target's frozen ordinary retry policy
(default 3 attempts and exponential 30–300 seconds; see [target retry policy](target-retry-policy.md)).
An expired claim or ambiguous send becomes uncertain, with a fixed
deadline (one-minute claim and five-minute reconciliation window in this fixture). A
restart does not move that deadline. Once expired, a new claimed attempt is eligible;
a late acknowledgement on an old claim cannot suppress it. A timeout or interrupted
CAS may mean the send occurred; duplicates remain possible. Use a fresh unique opaque
claim per attempt, an independently monitored UTC clock and bounded provider timeouts
shorter than the claim budget. Never let two workers own the same actual WhatsApp session.
Retain completed-operation evidence; completed targets or earlier operations in an album
are skipped on retry. No cross-source ordering, transaction or exactly-once promise.

History is a separate bounded read interface, not a new WAHA call. It supplies a start,
deadline and maximum 50 entries for the exact frozen target and next operation. Exact
verification requires a previously saved, engine-verified provider identity; a content/
time match alone cannot establish delivery, nor can an unknown result invent its own ID.
Absence or inconclusive history is recorded but cannot renew suppression. A direct
acknowledgement requires a provider-verified identity; a SHA-256-looking string alone is
not proof. This relies on a future adapter to validate source/target/identity evidence.
The existing shared sender API needs separate investigation of text and image receipt
identity, private history capabilities and bounded matching; no selected-engine claims.

Before integrating: retain the implemented immutable job and conditional target store,
and add caller-side ambiguous-write reconciliation against the exact saved state;
wire into an opt-in dispatch handler with the #19 frozen payload and tested owner guard;
validate the actual engine and history APIs in separately scoped TEST with no production
routes. Enforce lookback/read counts and at most a bounded number of history requests per
attempt, persist storage evidence, prevent overlapping in-flight submits at claim expiry,
and prove stale-claim and lost-CAS behavior in two contenders and restart. Until then this
is provider-free model evidence, not deployed acceptance. Keep retention of unresolved
jobs, referenced image versions and completed target evidence; no cleanup policy is
introduced.

## Offline conditional storage slice

`TableTargetDeliveryStore` uses the pinned Niobium.Database.StorageTable 5.0.0
repository with two typed entities in the same `TargetDeliveries` table.
The immutable manifest is one create-only point row and compacts common operations
once (32 targets × 16 image operations) to stay under the Table 64 KiB UTF-16
property limit. Each serialized property has an explicit 60 KiB UTF-16 ceiling.
The target rows are created independently and can be reconstructed from the
manifest after interruption; no cross-row transaction or broker transaction is
assumed. The model rejects malformed bounds, missing manifest, changed snapshot,
and unsupported state jumps. Actual readback obtains an ETag, and each replacement
checks the expected old value before a conditional full replacement. A concurrent
412 returns false; an ambiguous transport outcome escapes and requires point read,
not a retry or unconditional upsert.

The manifest also freezes the exact canonical Web-serialized dispatch payload
SHA-256 and length (1 MiB maximum, as used by #19). Validate the existing outbox
bytes and re-derive the same plan, including original order, before a worker can
submit any operation. This does not validate private destination authority or
prove a provider response. The SDK transport fixtures use the real pinned
repository with a synthetic HTTPS transport, two competing creates/updates,
lost writes and maximum fanout readback. No Table provisioning, DI registration,
sender or history adapter is enabled; the runtime handler must enforce actual
time and provider evidence independently.
