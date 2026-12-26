# Retention inventory review (IM-126 / #32)

The existing [lifecycle and capacity runbook](lifecycle-capacity.md) has the
retention policy: keep unresolved work, immutable references and replay
evidence, never blanket-expire the media container or active source checkpoints,
and preserve independent session custody. This is the corresponding **offline,
non-destructive** review step. It does not add a scheduled cleanup service, set
a storage lifetime, or decide that any object may be deleted.

## Collect once when retention review is actually needed

Use one reviewed, bounded private snapshot of the exact environment, current
and retained release/routing revisions, relevant tables, queue/DLQ and object
versions; record its time, limits, evidence provenance and unresolved reads
privately. First stop producers and verify existing standby against the
runbook, including in-flight, scheduled and dead-letter work. A queue peek or
aggregate counter alone cannot reveal every reference. Do not pull messages,
contact providers, inspect sessions or assume a missing report is an empty
store merely to prepare this review. Use already authorized data/custody
exports; if unavailable or partial, mark the family unavailable. There is no
new cloud inventory collector.

Normalize the existing authoritative records into the following reference
families. Keep the actual evidence and raw mapping inside the private
environment, not the issue or a public repository.

| Family | Required review of existing records |
| --- | --- |
| broker | Each configured Basic queue including preprocess, dispatch and legacy where applicable. Active, in-flight, scheduled, DLQ, and any retained unsettled work/command references. Unknown custody is unresolved. |
| source | SourceObservations and FacebookPollProgress; keep all active source identity/checkpoint history independently of the object review. Include any referenced evidence from the source receipt. |
| publication | PublicationIntents, immutable payload digest/length and decoded command's media references. Ready, Publishing (including expired claims) and ActionRequired are unresolved. Acknowledged means broker custody, not proof of target delivery; correlate manifest and every expected target, including a missing/partial materialization. |
| preprocess | PreprocessInputs (including serialized IntentJson), original payload/command and media, RewriteResults keyed by job with immutable result digest/length. Follow both original and rewritten output; correlated downstream work incomplete means unresolved. |
| target | TargetDeliveries manifest PlanJson/PlanSha256 and all target StateJson/SnapshotSha256, operation and provider receipt custody. Ready, Claimed, Uncertain, incomplete/missing manifests or rows and exhausted unresolved operations stay unresolved even if the queue is empty. Complete still retains its evidence and references. |
| repair | DeadLetterRepairIntents, original immutable publication/target and receipt/repair references. Never discard the original because a repair preview or audit row exists. |
| replay | OperatorReplayExecutions and original publication/target referenced by request; original payload and media, evidence digest and immutable receipt archive. Ready, Claimed, Uncertain, ActionRequired or missing custody are unresolved; Complete still retains original evidence. |
| history | SourceHistoryCoverage/SourceHistoryWatermarks and retained history/evidence references, including unresolved gaps. Do not clear a watermark to reclaim capacity. |
| notice | SessionRecoveryNotices plus RecoveryControl session evidence. Ready, Claimed, Uncertain and Exhausted remain unresolved until disposition; HandedOff is provider acceptance, not recipient read confirmation. No email body/address or provider key in the review input. |
| evidence | Any retained review, rollback, recipient or operational evidence references, including group administration and invitations if used. Leave independent onboarding catalog and session mounts untouched; never inventory them as disposable media. |
| objects | All candidate-scope immutable Blob object versions and retained evidence objects from the snapshot, including /direct/v1/ media and /publication/v1/ payloads (also used by RewriteResults). Include each materialized version separately, exact retained bytes, and outgoing media/evidence edges discovered by validated payload/record reading. Only true leaf objects have an empty edge list. |

Follow references across jobs; a content-addressed image can be shared by
many jobs. Match the actual object/version, never only the basename, a
caption, or an approximate timestamp. If there are several versions and the
reference does not prove a single version, retain all matching possible
versions or report unknown. Conditional Table ETags and actual retained Blob
version/identity evidence matter; use the existing validated payload/ledger
contracts and checksum verifications instead of guessing from JSON. Do not
mark a feature as disabled because its current switch is off if historic
references or retained rows may still exist. When scope crosses an inventory
boundary, record the dependency or mark coverage unavailable. Keep the
original object, evidence, receipt and reference proof together.

## Offline summary

The normalized input is a private JSON file with these fields:

- `stopped`: true only when verified against the runbook; false or null otherwise.
- `coverage`: all eleven family names above, each `complete`, `unavailable`
  (including incomplete, unknown, inconsistent or unauthorized), or
  `not_enabled` for optional state only when its absence from this retained
  scope is verified.
- `roots`: each retained custody/evidence row or command represented by
  `{"family":"publication","state":"retained","refs":[...]}`. Use
  `unresolved` for pending, active, unknown, exhausted or otherwise
  unresolved work. For any incomplete reference resolution use `refs:null`.
  An empty reference list means verified no object references, not absent data.
- `objects`: each exact immutable object version as
  `{"ref":"<opaque 64 lowercase hex characters>","kind":"media","bytes":42,"refs":[]}`;
  kinds are media, payload and evidence. Use a locally consistent opaque
  token for each exact reference/version, e.g. a privately keyed digest of
  its canonical identity, preserving the reversible mapping separately if
  needed. Do not include raw source/group/account/recipient names, addresses,
  URLs, credentials, message bodies, or raw blob names. Include distinct
  versions separately; use the same token for the same exact object wherever
  referenced. Outgoing references from payloads/evidence must also be listed,
  or null if unknown.

Run from the repository root:

```sh
python3 -B scripts/ci/check_retention_inventory.py < private-inventory.json
```

This produces aggregate object counts and bytes, reported known referenced
objects, unresolved root count, held conditions, and an optional
**review-only** count/bytes of objects unreferenced in the supplied snapshot.
A stored parent protects its children even if that parent itself has no known
root. Missing referenced objects, incomplete scope, unknown edges, unresolved
work or unverified standby suppress unreferenced review; nothing is considered
deletable. The tool refuses malformed input without echoing values and output
never contains object identities. It reads at most 8 MiB; if the reviewed
snapshot cannot fit, mark the review incomplete rather than partitioning
without proof that cross-partition references are included. No SDK, network,
storage enumeration, deletion, automatic expiry or provider action is present.

The tool validates the *shape and consistency* of supplied observations, not
their real-world truth, authorization, completeness, or time immutability.
Retain the private snapshot and independent completeness/readback evidence.
Before a separately selected cleanup, the existing runbook still requires
review of the exact retention horizon, archived custody/recovery and fresh
reference proof while stopped. No horizon, deletion eligibility or cost claim
is inferred; after any separately approved deletion a new independent
inventory is required. No routine review needs to be run just to create work.

## Source-only evidence

Baseline aa5bedf85c04eeb285576c5fc532a91aa7f93e93 (tree
d60c1fb5331c7fed4c254db93e2335b70b074fb4). Existing operational receipt
validation is unchanged. The new unittest uses fictional references only:
shared media, retained publication/rewrite payload, active/uncertain/exhausted
work, terminal replay/repair/notice evidence, unknown scope, missing references,
optional state, stopped state, malformed input, and aggregate-only CLI output.
No live data, Azure, provider calls, or changes to cleanup/retention settings
were made. This establishes a documented and fixture-verified dry-run
procedure, not a completed real retention cleanup nor final #32 release
acceptance; #18 and selected candidate upgrade/lifecycle proof remain separate.


## Hosted metadata readiness (#177)

The **Inspect stopped retention readiness** workflow now reports a bounded prerequisite observation for the selected existing environment. It checks the exact cloud app/queue inventory and only probes storage when that cloud fleet is verified stopped. It reads at most one key-only row per known durable table, and at most four pages (1,024 objects) of immutable media-container Blob version metadata. These are ordinary bounded Azure storage metadata reads, not source/provider/model calls or reads of message bodies, credential/session stores, or payload contents. Missing access, unknown table history, nonempty records with unresolved references, unexpected queues, partial pages and duplicate/unknown object versions remain unavailable rather than implying zero. No raw storage key, blob name, group/account ID or object/version reference is output; only aggregate counts and hold reasons.

Use this readiness result to distinguish the scope that can actually be examined from references still requiring authoritative private traversal. The collector intentionally does **not** claim a complete retention graph: cloud standby alone does not establish all native Edge custody; nonempty Table records and payload/evidence objects require exact outgoing reference traversal under the existing review boundary. The existing offline validator therefore suppresses all unreferenced-review suggestions until the missing custody/coverage is actually proved. No stop, delete, purge, lifecycle configuration, retention horizon or credential export is performed. Details: [Table entity queries](https://learn.microsoft.com/rest/api/storageservices/query-entities), [Blob listing with versions and snapshots](https://learn.microsoft.com/rest/api/storageservices/list-blobs), [Entra storage authorization](https://learn.microsoft.com/rest/api/storageservices/authorize-with-azure-active-directory).


### Optional durable reference metadata readback

The same **Inspect stopped retention readiness** workflow has a
`reference-metadata` review choice in addition to the default readiness
check. It is an on-demand stopped metadata review, not a periodic
provider poll. It reads only explicitly selected primitive Table
metadata from PublicationIntents and RewriteResults: the current
schema, source/job custody keys, immutable payload SHA256 and length,
and bounded publication transition state/timing fields. The existing
source/other family key-only presence checks stay unchanged.
IntentJson, PlanJson, StateJson, message bodies, captions, credentials,
session stores and provider content are not requested or decoded.

Two bounded independent metadata snapshots use exact opaque continuation
keys and compare projected rows and all Blob version metadata; an
independent control-plane observation also rechecks the same stopped
fleet and empty configured queue inventory. Each valid durable payload
address is matched privately to every possible version in the owning
media container; an absent object, invalid transition metadata,
conflicting length or multiple versions stays unresolved. Shared
references are counted once by opaque version identity. Drift, partial
pagination, cloud restart, unexpected queue or unavailable read prevents
a mixed-snapshot reference claim. Only aggregate counts (known *possible*
address versions, missing addresses, invalid metadata, conflicting
lengths and held reasons) are returned. No raw key, object path, provider
ID or message is emitted.

These observations cannot independently prove actual payload bytes,
outgoing attachment/evidence references, every frozen downstream
target or retained native/evidence custody. Therefore nonempty
unresolved families are still held and review-only unreferenced
suggestions remain suppressed. No deletion, purge, lifetime change,
account or runtime action is authorized. The new mode reduces manual
gathering of safe metadata without replacing the exact authoritative
private graph proof required before any separately selected cleanup.
The fictional source/transport checks and repeat-readback regressions
do not imply an actual cloud retention inspection.

### Actual stopped TEST metadata observation

[Protected reference-metadata 51860588675](https://github.com/niobium-nz/intelliman/actions/runs/51860588675) independently verified stable stopped cloud/empty broker and stable metadata readback. All listed reference families and blob metadata were unavailable, native custody was unverified, eight roots unresolved; therefore no unreferenced report was produced and zero deletions authorized, zero payload bodies read. These are unknown/unavailable observations, not evidence of zero stored data. The next metadata-only receipt includes bounded response-status and known storage-service-code counts per fixed table-presence/table-projection/blob-list operation, preserving the same GET-only projection, never reading denied response bodies or exposing keys, blob names or credentials. Do not broaden storage roles or change retention based on missing evidence.

### Authority-local metadata boundary (TEST source contract)

The deployment identity's actual stopped TEST metadata inspection returned
storage authorization refusals, not an empty inventory. Do not grant that
identity the ability to read payloads merely to make a report pass. The
source-only role-local collector `owner_retention_metadata.py` partitions all
twelve known Table names once under the two reviewed owning workload scopes:

- Edge storage: source observations, Facebook cursor, history coverage and
  watermark, session notices. Only key-presence checks.
- Dispatcher: received/preprocess input, target/repair/replay/control
  presence; primitive PublicationIntents and RewriteResults projections,
  plus immutable media-container Blob listing. The address-to-version join
  stays in one private role context. Neither context outputs object names,
  continuation keys, tokens, raw reference values or user data.

These are the existing intended TEST resource grants, not evidence that
optional grants are presently installed. No provider request, identity
acquisition, new grant, live-job launch or payload/deletion operation is
implemented by the collector. A future protected binding must independently
authenticate the actual workload identity, admit only the existing
TEST stopped cloud fleet, empty exact queue inventory and fresh native
stopped custody, and independently reconfirm that stable custody after
the bounded read. The stable custody digest is private, supplied by the
authenticated controller and never emitted. This is not a transaction
or a substitute for actual live and historical custody proof. An unavailable or changed observation does not establish reference
coverage. Partial bounded metadata may protect individually observed
possible versions, but all unreferenced suggestions remain suppressed; even fully readable role aggregates cannot be
unioned to infer a whole retention graph. Tests exercise fictional
authorization and unavailable metadata, exact calls, native drift and
redaction. The existing hosted deployment-identity workflow remains
unchanged; actual authority-local execution requires a verified separate
binding and its own stopped TEST readback.

### Split authority-local candidate and qualification (source-only)

The former role-local source contract remains available unchanged; neither
that contract nor the new split contract has a deployed TEST/PROD owner
binding. A storage token cannot independently verify the cloud ARM state.
Do not pass the initial cloud report back as a simulated recheck. Instead
`owner_retention_split.py` separates a bounded role-local candidate from
protected-controller qualification.

**Owner-local candidate.** One exact TEST role, source SHA, run
identifier and first-attempt scope derive a separate role-bound nonce. The owner receives no generic
data operation: two bounded independent metadata snapshots use only its
reviewed table/key presence, primitive projection and media-list scope.
The stable private version map never leaves that owner. The canonical
candidate is at most 16 KiB, has an explicit unqualified status, and contains
only per-family presence/projected-row counts, aggregate observed complete
blob inventory and possible reference counts where both exact snapshots,
both primitive projections and the blob listing agree and are complete.
Local drift or partial/denied metadata suppresses the affected reference
claim; missing access is not an empty inventory. An overall 60-second Edge
or 120-second dispatcher budget, exact role request-count cap and existing
per-page bounds apply. The future transport must enforce a deadline on
individual reads too; pure contract checks do not cancel a blocked socket.
No payload body, key, object name, reference digest, continuation cursor,
session data, provider or mutation operation leaves the owner.

**Protected qualification.** The future trusted controller's authenticator
must independently establish the actual existing owner identity, exact
execution/request, aggregate output provenance, and separately authenticated
before/after cloud and native observations. Only the typed
`AuthenticatedCandidate` and two distinct `AuthenticatedCustody` witnesses
are accepted from that port. The contract checks their association, role,
phase, independent receipt IDs, exact bounded stopped five-app/empty known queue
aggregate schema, fresh observations bracketing local collection, and unchanged
cloud and native custody/controller identity. Samples must fall within six
minutes of collection at each boundary and the whole bracket cannot exceed
15 minutes; post observations must be no more than two minutes old when
qualified. The native witness explicitly requires a new
`native-owner-stopped-v1` proof of the canonical stopped owned state across
both graph owners and verified controller source/manifest. This digest is
separate from the raw receipt identities. Today's aggregate health report
does not establish such a digest: do not derive one from pod counts,
timestamp or changing free disk/RAM, or fill the typed witness with synthetic
values to qualify a real check. Validate/verifiably sample the exact private
custody state with the existing owner and independently prove freshness,
stopped state and reserve. These remain future integration work.

Unverified/mismatched/stale provenance, custody drift or local drift holds
the candidate and suppresses its inventory/reference metrics. A verified
partial observation is labelled accordingly; only bounded possible-reference
counts are returned, never a complete retention graph. No public output
contains private proof digests. All outcomes have zero deletions authorized
and no unreferenced suggestions.

Use a fixed native Edge owner handler with existing local issuer and private
handoff/receipt container authority, after its checked controller transition;
do not export keys. A separately reviewed exact no-send/no-worker managed
job with the existing dispatcher identity could produce the dispatcher
candidate; never extend the deployment principal's data roles merely to
obtain a report. No actual Azure/host binding, agent, job, role or deployment
is implemented here. The fictional tests do not certify real identity or
custody evidence.

### Native Edge candidate binding (source-only)

The isolated `native_retention_mailbox.py` and
`scripts/direct/edge/native_retention_host.py` define a future fixed native
TEST observation hook. The ordinary health issuer, stable guardian, package
allowlist, timer and service behavior are unchanged. **No current signer mode,
timer dispatch, workflow or host installation invokes this hook.** It can
only consume the existing storage-only token in memory after the checked
owner controller has acquired the existing native lifecycle lock and has a
bounded amount of its service window left. The protected controller still
must verify stopped exact ARM/queue state and the installed source before
dispatch. No new identity, publisher assertion, copied signer, key, credential
or Azure data grant is required.

The exact private pointer `control/retention-edge-current.json` in the
existing handoff container accepts only first-attempt TEST Edge owner
observation, role/source/run/nonce, expected checked controller identity,
private cloud pre-observation receipt identity/time, and a fixed expiry.
The fixed transport rejects every other container/path and any receipt replacement. The Edge identity reads that one conditional pointer; immutable
before/after/final receipt blobs under the exact nonce in
`edge-control-receipts/retention-edge/` bind the original request and
independently observed evidence. The deployment identity has only existing
receipt read authority there. No arbitrary command, table, shell, path,
token output, or operation can be selected by the request. Starting a
metadata sample first requires exact durable before-receipt readback;
an incomplete or uncertain sample is held, not repeated by the next tick.
Lost conditional receipt response is read back, not retried. An expired or
foreign pointer cannot qualify an observation. Held receipts contain no
candidate. The returned hook status is a fixed string, not raw receipt or
runtime logs.

**Native custody projection.** Two exact owner-local graph views use only
selected Podman metadata: rootless engine/expected graph root, private
canonical root identity (path, owner, device and inode), full owned pod IDs,
name/status/container member IDs, and independently listed full container
IDs, pod membership, stopped state, restart count and start/exit times.
Unowned, unexpected, running, unknown, truncated, duplicate or mismatched
pod/container metadata is a refusal, not a cleanup opportunity. Both graph
roots must be distinct and independently above the existing 12.5 GB free reserve before and after inventory,
and the exact executing controller/source manifest is independently reopened
before and after each view. Timestamp and remaining disk space are checked
per sample, but excluded from the stable private digest; pod identity,
container identity/lifetime and controller identity are included. The
native phase receipts have independent sample identities, not a digest
derived from today's aggregate health counts or a reused receipt hash.
This remains sampled state evidence, not proof that unsynchronized external
activity could never occur between reads. Coordinate exclusive TEST native
work and preserve the existing guardian lock.

The Edge sampler requests only `$top=1` key-presence GET on the five exact
owner-partition tables. System timestamp/ETag, if returned by the storage
service, are discarded; no application properties, provider, message body,
session, blob listing, table projection or mutation is requested. Denied
response bodies are never read. Two scoped snapshots retain the existing
60-second owner limit and fixed 10-query ceiling; an offered remaining
service window is additionally bounded to at most 90 seconds with bounded
storage connections. Graph/controller and capacity checks are separately
performed before and after both local reads. The future wrapper must
supply actual remaining systemd deadline and verify vendor CLI field/graph
shape on both existing engines before integration; source tests are
fictional and no actual host was contacted.

The private final candidate must still be independently authenticated from
these existing authorized receipt containers and qualified with the separate
fresh controller cloud/native before/after contract. In particular, the
protected controller must verify original immutable request provenance,
its actual cloud pre-observation, installed source and both exact native
phase receipts, plus current fresh cloud recheck. Neither mailbox contents
nor a locally generated digest alone authenticate a cloud observation.
No complete retention graph, unreferenced suggestion or deletion
authorization is ever inferred. The actual controller/package integration,
role-grant presence and protected observed acceptance are separate future
gates.

### Protected native owner controller (source-only)

The new manual **Inspect native TEST Edge owner retention metadata**
workflow is first-attempt protected-main only, TEST OIDC on GitHub-hosted
runner, serialized with both the native transition/health and TEST services
lanes. There is no scheduled trigger, PROD, selectable command, role,
destination, resource, or host path. The workflow is intentionally refused
**before Azure sign-in** while the current native package remains
unintegrated. A separate reviewed native package change must include the
retention source dependencies and import the fixed
`tick_native as tick_native_retention` hook in `edge_control_host.py`.
The fixed `main` invocation must pass the existing storage-only `token`,
actual held native lifecycle `lock` and bounded service
`remaining_seconds`. The static source gate does not claim this invocation
ran; the actual native receipt and operational acceptance must establish it.
No package allowlist, issuer, stable guardian, timer or service change is
made here.

Once that separately checked package is installed, the controller verifies
the exact scoped protected login, stopped five-app/empty known queue state
and existing private handoff/receipt container management settings and
direct role-pair metadata. The fixed native Edge storage principal must be
the direct request Reader and receipt Contributor; the same distinct
deployment counterpart is request Contributor and receipt Reader. Unexpected
direct grants and a known inherited Blob writer/owner for that counterpart
refuse. This corroborates the existing private ACL trust boundary and
protected OIDC/storage authority; it is not a new cryptographic signature or
proof against tenant administrators or every possible inherited custom
authority. No additional permission, membership or key is granted or
requested, nor is access-token content decoded.

An independently requested and re-opened fresh ordinary native health receipt identifies
the currently selected controller and verifies stopped capacity and the
exact manifest rebuilt from public immutable ancestor source files; it
does **not** supply the new native custody digest. A legacy health-only
receipt or unintegrated historical controller is a refusal. The protected
controller then renews its exact cloud pre-observation, binds it into the
fixed conditional native-retention request and awaits that request's private
before/after/final receipts. It independently reopens them and the pointer,
recomputes all immutable evidence identities, verifies actual origin/run/
source/nonce/request, rebuilds the selected manifest again for the native
phase evidence, and rechecks the same stopped cloud/queue and management
authority after the candidate. The split qualifier receives the actual
canonical stopped native custody digest and independent phase evidence IDs
from the owner module, never a substitute created from health counts.
Sample timing and existing qualification limits apply; late, stale,
missing, partial or drifting evidence is held or labelled partial. A
bounded wait never reissues an uncertain request or changes normal native
operations.

Only the final bounded split aggregate is printed to Actions. Private
proof IDs, raw role/identity values, controller manifests, graph paths,
object/row keys, tokens, private receipt and payload content are never
published. All outcomes are metadata review only, no unreferenced
suggestions or deletions. Fictional tests exercise exact controlled origin,
manifest/capability preflight, private role-pair validation, actual typed
receipt reconstruction, stale/foreign/tampered/held evidence and cloud/ACL
drift; they do not prove actual Azure role visibility or host integration.
Actual installation of the future hook and its independently verified
native state is a separate gate; do not run this source against today's host
merely to simulate success.
