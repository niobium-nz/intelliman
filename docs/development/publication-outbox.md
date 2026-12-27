# IM-113 / #19: durable Direct publication foundation

<a id="rule-publication"></a>

<!-- rule:publication -->
Enable Relay:PublicationOutbox:Enabled only with active capture or polling. Preserve one source and post identity, the original job and immutable payload and media references. Use create-only storage and real ETags for claims and transitions. Validate persisted bytes before republication. Distinguish durable capture, queue acknowledgement and target delivery. Keep publication retries independent of per-target retries and refuse changed routes.
<!-- /rule -->

**Implementation**  [PublicationOutbox.cs](../../src/Intelliman.Core/Direct/PublicationOutbox.cs), [SourcePublication.cs](../../src/Intelliman.Core/Direct/SourcePublication.cs), [PublicationStorage.cs](../../src/Intelliman.Server/Direct/PublicationStorage.cs)

**Checks**  [PublicationOutboxTests.cs](../../tests/Intelliman.Core.Tests/PublicationOutboxTests.cs), [PublicationStorageTests.cs](../../tests/Intelliman.Server.Tests/PublicationStorageTests.cs), [DurableSourceTests.cs](../../tests/Intelliman.Server.Tests/DurableSourceTests.cs)

The [Edge composition](../../src/Intelliman.Server/Direct/DirectComposition.cs) registers Table intents and Blob payloads when capture or polling and the outbox are enabled. Check the [cloud recovery loop](publication-recovery-runtime.md) and [target coordinator](durable-dispatch-coordinator.md) separately. Queue acknowledgement cannot prove a WhatsApp send.

## Initial implementation record

The following design notes and test evidence start at
[`1721674ec112879a8f51e3a08a3b4cd37e3eb3d4`](https://github.com/niobium-nz/intelliman/commit/1721674ec112879a8f51e3a08a3b4cd37e3eb3d4).
The existing Direct flow and runtime release remain unchanged. Issue #18 remains
the dependency for live rollout. Later retry scheduling, target reconciliation,
operator repair and retention policy must not be folded into an unbounded replay.

## Current gaps

These failure modes apply to the original Direct path with the durable outbox disabled.

The [reader](../../src/Intelliman.Core/Direct/ReaderFlow.cs) and
[Page poller](../../src/Intelliman.Core/Direct/PagePoller.cs) check an existing
SourceObservation, download/write images, resolve a route, publish the Direct
command through Dapr and only then record SourceObservation. Page progression is
a further independent write. A lost publication response or a failed observation
write can cause a duplicate on the next source read. A failed image, absent
observation or advance-only checkpoint is not proof of durable capture.
The earlier MVP intentionally has no outbox; this change must not turn its
local auth store into a data journal.

## State and payload

- New `PublicationIntents` Table: `Source` partition and `Post` row are the same
  stable source alias/provider discriminator and hash of opaque provider post ID
  as SourceObservation. One row represents one initially selected route. Existing
  routing permits one route per source; it can fan out to several destinations.
  Never create a second intent on a later revision merely because configuration
  changed. Older SourceObservation rows remain recognized as historical
  captured/skipped outcomes; never re-import them automatically.
- Version 1 Table record holds the schema version, stable existing job ID,
  SHA-256/length of the normalized command bytes, capture timestamp, state,
  monotonic logical version, attempt count, claim ID/expiry and acknowledged
  timestamp. Actual Table ETag is separate I/O metadata. No provider credentials,
  raw group addresses or temporary signed media URLs in the intent.
- Freeze the original versioned DispatchPostCommand, including ordered media
  references, caption bytes (as represented by original UTF-8 JSON), logical
  destinations and routing revision. Serialize with existing Web JSON settings.
  Persist that envelope in the matching environment's private Blob storage at
  a content-addressed path, proposed `/publication/v1/<sha256>`. Keep it separate
  from image paths. Table stores the pointer to avoid the single-property size
  limit. First slice caps envelope at 1 MiB; exceeding the bound is explicit
  failure, never truncate or mark observed. The signed/opaque provider IDs and
  actual post contents are private; no payloads, keys or raw identifiers in logs.
- First capture validates/stores media, then envelope, then conditional Table
  create. Existing same-key intent wins and remains immutable as to payload and
  routing. A false/unknown result is reconciled by a point read; never overwrite
  a winner. Only acknowledged persisted intent is eligible for later recovery.
  If Azure is unavailable, the flow must not tell the provider or operator that
  an uncommitted event is captured durably. Existing content-addressed media is
  reused; orphan pre-commit object cleanup is a later controlled retention task.
- `Ready -> Publishing -> Acknowledged`. A Publishing row includes a fresh
  claim ID and expiry; after expiry another claim may retry the same frozen
  job. Claims and acknowledgments use actual conditional storage ETags.
  Before publication, read back and verify the matching claim, envelope digest,
  length and command identity, and image references. Do not deliberately start
  work with an expired lease. Acknowledge only after publish success; this is
  **broker handoff evidence**, not WhatsApp delivery. Never replace a claim or
  acknowledge using an ETag read from a different writer's row.
- Stable command/job identity is not Service Bus Basic duplicate detection.
  Lost publish response, worker crash after response, expired lease while a
  request is in flight, or a failed acknowledgement update may cause the same
  command to be published again. The first slice demonstrates this explicitly,
  preserving identical semantic command identity, original route and payload.
  Dispatcher target reconciliation belongs to separate work.

## Commit and recovery boundaries

| Failure/ambiguity | Evidence and next action |
| --- | --- |
| Source fetch/media write/verification fails | No intent, no durable acknowledgement; retry only from the source when possible. |
| Media succeeds, envelope fails | No intent; possible unreferenced media object. |
| Envelope succeeds, Table create fails before known acceptance | Possible unreferenced objects. Query exact stable Table key on subsequent attempt; no unconditional replacement. |
| Conditional create committed but response lost | Point read finds the frozen intent; do not rebuild or republish a changed selection. |
| Intent committed, process restarts | Pending intent and payload recoverable without original provider availability, subject to private storage access. |
| Conditional claim loses | No queue operation. |
| Payload or photo missing/corrupt | Never publish; retain intent and diagnose storage. |
| Publisher fails or response unknown | Keep Publishing claim/evidence; after expiry recover same command. A duplicate is possible. |
| Publisher succeeds, conditional acknowledge fails | Same retry ambiguity; stale claim cannot overwrite newer claim or acknowledged evidence. |
| Acknowledged durable row | No further publication from this intent. |
| Page checkpoint failure | Re-scan source and recognize existing durable intents and legacy observations; don't generate a new one for the same source ID. |

A Table, Blob and Service Bus distributed transaction does not exist here.
Do not claim zero loss if both Azure and original source history are
unavailable. Do not claim exactly-once WhatsApp delivery.

## Adapter reuse and rollout integration

The [Niobium data access guide](https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/docs/domain-data-access.md)
documents conditional `IRepository<TEntity>` create/update, mapped string
ETags and readback semantics. The installed 5.0.0 Table assembly contains
AddEntityAsync, UpdateEntityAsync and UpsertEntityAsync; that observation alone
does not prove behavior. `SaveAsync(force: true)` in the current observation
domain is explicitly not a conditional transition. Reuse the existing Table
repository with ETag mapping and no unconditional force-save. Read back the
unique matching claim and version before trusting the returned ETag; documented
adapter write metadata can be lost during conversion. The new narrow outbox
storage ports are application-specific semantics, not a replacement generic
repository framework. The future adapter maps ETag to/from PublicationIntent,
reusing IFileService for envelope/media; verify bounded reads, content address,
conditional conflict behavior and provider-level acceptance before enabling it.
No new shared package is claimed necessary or released by this slice.

Next implement exact environment-scoped Table provisioning and publisher/worker
data grants for the new private pointer access; prove the real Niobium adapter
create-only/ETag stale conflict/read-after-write and Blob readback in a local
fixture and later isolated TEST. Wire capture only behind an explicit
default-off feature switch. In that mode source knownness includes committed
intents as well as historical observation/skips; Page progress advances only
after every eligible event is known/committed. Do not call the current
publication-and-observation path as well as the new path. Recovery scanning
must be an explicit cloud-owned workload/activation following the accepted
design, not a persistent Edge database; use bounded due-work scans/leases,
record retry policy and respect the current approved routing revision.
Do not republish an old intent under a changed route/destination; hold and
reconcile the incompatible revision. Distinguish a recoverable pending state
from a permanently incompatible/corrupt state in operator workflow. Disable
the new path without deleting or discarding pending intents and preserve the
legacy default behavior during rollout. The initial isolated slice did not implement
these integration steps.

## First offline evidence

Built the exact pinned Contracts/Core source and tests using .NET SDK
10.0.405 and existing locked dependencies. Four synthetic failure-injection
fixtures cover media/Blob/create failure, restart/ambiguous queue response,
acknowledgment failure, stale claim rejection and missing/corrupt payload.
Tests use only fictional content and in-memory implementations. Existing
Core Direct and host-profile regressions run alongside them. No Azure, Dapr
network, Facebook, WhatsApp or actual message processing occurs.

## Staged source integration

The two source flows now support the new path behind
`Intelliman:Relay:PublicationOutbox:Enabled` (default false). It is a staging
switch, **not present in any active deployment configuration**. Existing
legacy capture and published catalog image remain on main. The switch registers
the private Table repository and Blob adapter; it uses the same media container
without creating it. [Actual package adapter fixtures](publication-storage-adapters.md)
prove conditional SDK requests without Azure or real provider traffic.

Both source flows recognize persisted intents and legacy observations.
A successful source callback now represents durable capture, not necessarily
broker acknowledgment, when the switch is on. The immediate publish attempt
can leave a pending intent; Page polling reports pending separately from
acknowledged publications and advances its completed poll only after every
eligible post is known or durable. A failed payload or Table capture is not
acknowledged. The current routing revision, source, route ID and ordered
destination aliases must match the frozen command before another publication.
The condition is checked again by the eventual recovery worker; a changed
revision never rewrites a captured destination. The staged fixtures exercise
Reader and Page capture with failed Table write, lost publish response,
recreated application, read-only knownness, and recovery of the same job.

Do not enable this setting for actual source traffic before the cloud-owned
recovery and per-target evidence are available, or switch an already enabled
source back to its legacy capture while unresolved intents exist. Stop source
capture for rollback while retaining the stored intents.

## Bounded retries and durable recovery scan (#22 / #23)

The staged publication policy now has configurable attempt limit (default 5),
initial backoff (30 seconds) and maximum backoff (600 seconds). An ambiguous
queue outcome remains a claimed intent until both lease and due time permit
the next exact frozen command. Exhaustion writes ActionRequired with stable
evidence, not Acknowledged. Corrupt payload evidence or an incompatible current
route writes a distinct ActionRequired reason; no request is deliberately
made. An ordinary storage/transport failure retains its conditional claim.
The state is evaluated by actual point-read ETag; a stale claimant cannot
overwrite terminal evidence.

The recovery scan uses one fixed active-state query and reads only source/post
keys, then checks each row's current due time/claim and exact route before
publication. It persists a conditional cursor row in the same Table, independent of
Edge lifecycle. A provider page with zero rows and a continuation is not
exhaustion; the generic repository currently loses that continuation so this
narrow query uses the existing authorized Table client factory. All point
updates use the repository and actual ETag. A lost cursor write or restart may
rescan a page but cannot reset acknowledged evidence. Each wake is bounded and
a persistent failing row does not prevent processing other keys.

Synthetic tests exercise capped ambiguity retries, corrupt and route-changed
state, restart from an empty-page continuation, cursor conflicts and resumed
publication with matching persisted identity, and actual pinned Azure SDK
conditional create/replace and empty continuation through a fake transport.
No actual Azure operations. Wiring cloud startup/periodic execution and its
cron rule, exact Dapr admitted publisher pairs, TEST Table/role provisioning,
per-target delivery and independent hosted acceptance remain before activation.
#18 is still the live release dependency.
