# Native Edge prepared handoff (#176 / #174)

<a id="rule-edge-handoff"></a>

<!-- rule:edge-handoff -->
The private deployment-configuration Blob and combined preparation are retired (owner decision 29 December 2026 NZDT, #220 not planned). Preserve historical evidence; do not repeat, recover, materialize, reconcile or deploy it as the independent monitor's prerequisite. Native health evidence unrelated to the deployment-config transfer remains historical/independent within its own reviewed scope.
<!-- /rule -->

**Historical record.** The private deployment-config transfer and combined preparation instructions below are superseded and no longer an ordinary execution path. See the [independent monitor and sender design](independent-roles.md) and [independent monitor staging](edge-pod.md). The later native health sections are retained for their separate evidence; no new health/role acceptance is implied. Do not perform the old deployment Blob operations.


**Implementation**  [edge_handoff.py](../../scripts/ci/edge_handoff.py), [edge_handoff_store.py](../../scripts/ci/edge_handoff_store.py), [native_routing_stage_journal.py](../../scripts/ci/native_routing_stage_journal.py)

**Checks**  [test_edge_handoff.py](../../scripts/ci/test_edge_handoff.py), [test_edge_handoff_reconciliation.py](../../scripts/ci/test_edge_handoff_reconciliation.py), [test_edge_handoff_evidence.py](../../scripts/ci/test_edge_handoff_evidence.py), [test_native_routing_stage_settings.py](../../scripts/ci/test_native_routing_stage_settings.py), [test_native_routing_stage_journal.py](../../scripts/ci/test_native_routing_stage_journal.py), [test_native_health_transition_guard.py](../../scripts/ci/test_native_health_transition_guard.py)

The stopped routing planner already verifies the selected revision and both
private account catalogs. The next deployment phase derives one private
envelope for the Page poller and one for each selected reader account from
that exact verified plan. The same release digest and routing revision bind
every profile; identifiers are opaque and deterministic. Reader profile
custody includes only its existing local slot and account fingerprint plus
authorized source groups and logical destination aliases. The receiving raw
group addresses, sender credentials, provider keys, original messages and
session files never enter this projection.

- The protected deployment path prepares a canonical private payload from the
  existing verified revision. No source values or profile payload are sent
  through Actions inputs, public logs or artifacts. The public receipt shows
  only stage, revision, image and profile count.
- The same-stage private `routing-edge-handoffs` Blob container holds the canonical bundle at its opaque prepared revision and immutable image digest. The protected deployer publishes only via conditional creation; Edge reads only the projected handoff. The Bicep model gives the verified deployer container-scoped Blob Data Contributor and the existing Edge storage identity container-scoped Blob Data Reader. No additional storage account or public access. Existing wider grants, if any, are not changed. The protected workflow's independent trusted bundle digest is mandatory for native consumption. Do not grant Edge read
  access to the private sender catalog merely to avoid this projection.
- Native host admission must independently receive the selected opaque
  profile identity, exact digest, release and revision from that protected
  handoff, not trust a hash supplied by the file being validated. The
  `edge_handoff_store.verify` and `edge_handoff.reopen` contracts fixes the environment, release, scope and
  profile; verify the local reader's existing slot/fingerprint separately.
  The envelope's initial power is stopped. It describes intended runtime
  settings, and is not permission to start the process or link an account.
- One-time native setup needs an explicitly owned, environment-bound Linux
  execution path; no Mac development/SSH relay is part of the intended
  repeat procedure. Do not register a broad arbitrary Actions runner or copy
  the local issuer key/session volume as a shortcut. The exact host scope and
  workload identity need readback before the actual stage/restart workflow.

## Acceptance so far

Fictional tests use the real prepared-routing and projection implementations:
repeat determinism, separate Page and reader projection, direct and Queue
next-hop preservation, no recipient address/credentials in an Edge payload,
no private alias in the public receipt, exact environment/revision/release/
profile digest checks, rejection of reordered/noncanonical or tampered
records, and refusal of extra credential, destination or cross-stage settings.
This is source/contract work only. No native host, private store, provider,
account or messages were touched. The **Prepare private Edge handoff from a verified revision** workflow supports preview and private stage with the same opaque revision. It verifies the existing exact public release, reopens the selected private record and independently compares the exact conditional Blob publication; a lost response is resolved by one readback, not a repeat or replacement. No Blob body is logged. Five additional synthetic storage/custody tests cover accidental overwrite, lost-response reconciliation, wrong-stage/duplicate profiles and the immutable `If-None-Match: *` HTTP contract. Actual container/role installation and selected TEST Blob custody, then registered host no-account stopped staging/readback, remain the next acceptance steps.

## Read-only reconciliation after the catalog image changes

[IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) and
[#220](https://github.com/niobium-nz/intelliman/issues/220) track the
[halted preparation](https://github.com/niobium-nz/intelliman/actions/runs/51952360826).
The sender install was verified. The next journal row records only intent
to stage the private Edge handoff. The [first independent inspection](https://github.com/niobium-nz/intelliman/actions/runs/51958802211)
reported `StorageAccessDenied`. It did not establish the presence or absence
of that Blob. Keep the original journal intact. Do not repeat either write.

The Blob key includes the image digest. After a release change the active
catalog cannot identify that historical object. For a separately authorized
read, the existing [protected reconciliation workflow](https://github.com/niobium-nz/intelliman/blob/b1aa3e3d6d398678cb5ea672539c39d1e8a6c631/.github/workflows/reconcile-private-edge-handoff.yml)
takes the owning environment and the original run number. Its
[GitHub evidence check](../../scripts/ci/edge_handoff_evidence.py) runs
before Azure sign-in. It keeps the current release check, verifies the exact
failed first attempt on first-parent main, selects each aggregate artifact
by its unique authenticated ID, verifies its ZIP size and SHA-256 and reads
one bounded member. It checks the attempt again and passes a digest of the
validated record to the [read-only consumer](../../scripts/ci/edge_handoff_reconciliation.py).

Only first attempt `51952360826` has a historical image binding. It requires
the original reviewed plan and partial journal hashes, exact GitHub archive
identities, the catalog pin from [the original source](https://github.com/niobium-nz/intelliman/commit/576d3373a7d42fe43a1f737abdc878306c37c1b5)
and the authenticated [optional image publication](https://github.com/niobium-nz/intelliman/actions/runs/51934250843)
with matching Server inputs, successful jobs and exact checked receipt.
Historical Git content is read as data only. Every other preparation must
match the current catalog image. Missing, expired or inconsistent evidence
stops the workflow before Azure sign-in. The original plan's listed expiry
is 9 January 2027 at 13:12 UTC. A local copy cannot replace a missing artifact.

The consumer reopens the selected current private catalog and compares the
projection against the original intent before one fixed-path Blob GET. A
schema-two `ExactPresent` proves historical byte equality only. It sets
`historicalHandoffVerified` true while `privateHandoffVerified`,
`nativeStagingVerified` and `activated` stay false. All other observations
remain on hold. This does not prove present sender or queue state, historical
recipient continuity, installation eligibility or native custody for
[#215](https://github.com/niobium-nz/intelliman/issues/215). Those checks
and any future write need their own independent evidence and authorization.

### Distinct management-only foundation observation

The existing [foundation inventory](https://github.com/niobium-nz/intelliman/blob/b1aa3e3d6d398678cb5ea672539c39d1e8a6c631/.github/workflows/inspect-edge-handoff-foundation.yml)
can inspect the owning stage's existing storage account, two private
containers and the four intended direct role-assignment shapes using
filtered management reads. It does not GET the historical Blob, repeat a
failed handoff, create a grant or change an application. The only public
model result is `ExpectedModelVerified` or `Unconfirmed`; the receipt keeps
`readOnly=true`, `dataPlaneRead=false`, `roleChanges=false` and
`activated=false`. Individual assignments, network/security posture, raw
response details and identities remain private.

Use the [stable nested role-assignment response](https://learn.microsoft.com/en-us/rest/api/authorization/role-assignments/list-for-scope?view=rest-authorization-2022-04-01).
An expected direct grant must have the exact scoped principal, built-in role
and unconditional, nondelegated assignment. Explicit contrary condition,
condition-version or delegated-identity text cannot establish that match.
Malformed fields, competing nested/flattened or case-alias shapes and an
ambiguous continuation (including an empty string) remain unconfirmed.
Similarly, exact resource identifiers, relevant typed identity/storage
fields and the documented West US 2 name representations must agree.
The [fictional checks](../../scripts/ci/test_edge_handoff_foundation_inventory.py)
exercise the same fixed management requests and generic output in both
stages with no service access. The correction makes the observation more
truthful, not more authoritative.

There is no inference of effective data access, group/custom roles, network
reachability, token propagation, historical Blob existence or recipient
acceptance from this direct-model result. Use the separately governed
protected environment only after current read-only scope and source gates
are established; no permission change, new credential or alternative
retrieval path follows. The prior denied data-plane read, original journal
and #215 stopped native-stage requirement remain held.

## Private inactive settings candidate

For [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) and
[native Edge staging (#215)](https://github.com/niobium-nz/intelliman/issues/215),
the [inactive settings adapter](../../scripts/ci/native_routing_stage_settings.py)
reopens one authenticated private request and the exact immutable bundle
through the [single-profile plan](../../scripts/ci/native_routing_stage_request.py).
It accepts one Direct Page or reader profile. The selected configuration
contains the intended watcher and relay switches. Keep it outside any
running application, search path, service and mounted settings directory.

The trusted local controller must independently bind a fixed, empty, owner-only
inactive directory, the request, stage and current UTC time. It must supply a
fresh request-bound [health observation](../../scripts/ci/edge_control.py)
and the names of the existing watcher secrets. The fresh candidate path
requires zero observed pods, zero running, unknown or additional pods and
the native disk reserve. A stopped pod count cannot identify a prior pod.
A reader also needs the exact existing local volume name, saved slot,
account alias and fingerprint. This
comparison consumes metadata only. It cannot establish host enrollment, key
availability, permission, account continuity or actual mount ownership by
itself. Never derive the observation from the request or bundle. A future
host adapter must separately authenticate the request and private read,
serialize all owner activity, retain prior versions, and independently check
the exact stopped graph, image, identities, disk reserve and bindings.

A controller can supply bytes directly or call `materialize_from_store`
with a restricted, same-stage [Blob reader](../../scripts/ci/edge_handoff_store.py).
The controller must independently check the approved request ID, release
and authority to read. Under the same lock, the adapter checks that selection,
the empty slot and fresh health before a single GET of the revision and image
path. It reopens the exact expected bundle and profile, then rechecks freshness
and the local inventory before any intent. Missing, partial, stale or
unconfirmed responses leave the candidate on hold. This path cannot create
a Blob or establish the outcome of an earlier interrupted preparation.

The adapter locks the private directory, refuses existing entries and writes
one [durable intent](../../scripts/ci/native_routing_stage_journal.py) before
creating an isolated directory for that request. Only the exact selected
`appsettings.Production.json` bytes are stored there. Directories require
mode `0700` and files require owner-only mode `0600` with one link. The file
must stay private because it can contain source addresses and aliases. No
raw bundle, key material or reader session is copied.

Interrupted, expired or uncertain attempts keep their evidence. Do not clear
the directory, select a new slot or resubmit. An empty directory after
storage loss cannot establish that no attempt occurred. The controller must
independently exclude earlier submissions before a first attempt.
Separate read-only inspection can still compare the original bytes after
expiry. If a controller restarts without the private bundle, it can call
`inspect_from_store` under separate read authority. The controller must
authenticate the original request, verify recipient custody and supply the
independently approved request ID, original release, same-stage reader and
exclusive UTC deadline for this read. The old staging request grants no
access. Never substitute the current image for the original release.

Under the same lock the adapter checks the existing private intent, slot
and local settings before one fixed-path GET. It verifies the original bundle
and selected profile, compares the exact settings again and refuses a changed
slot or expired read deadline. Missing, partial or different data stays on
hold. The adapter creates no files or terminal record and never repeats
staging. Even an exact match leaves `nativeStagingVerified` and `activation`
false. It cannot resolve uncertain durability or supply the independent
stopped-pod proof. The
[file-backed tests](../../scripts/ci/test_native_routing_stage_settings.py)
exercise the real staging settings parser against fictional TEST and PROD
profiles without contacting an engine or provider. This code adds no hosted
command, installation, credential setup or account operation.

### Checking a retained candidate after completion

For a completed slot, use `inspect_retained` offline. The trusted controller
supplies the original authenticated request, private bundle, stage, current
UTC time, approved request ID and original release. Supply the exact canonical
terminal record from independent, authenticated custody. Never select that
record from the slot being checked. Under the directory lock the reader
validates the intent, historical stopped observation and exact local settings
against the selected profile, even after the request expires. Missing,
changed or additional entries leave the slot on hold. Interrupted-stage
readers still refuse completed slots.

A match records historical agreement only. The reader performs no storage
request, repair, staging or rollback. It cannot confirm what is mounted or
running now. Verify current host state separately before any operational
decision. Both `nativeStagingVerified` and `activation` remain false.

## Stopped Direct preparation and optional queue inventory

The combined protected stopped-route preparation binds the exact optional
queue observation in its schema-three reviewed plan and stopped sender receipt.
The dispatch queue must be Active and entirely empty, with all five counts
verified. A present optional preprocessor queue must satisfy the same empty
check. For a verified Direct-only revision, an unavailable optional queue point
read is not proof of absence: only a complete exact same-namespace collection
that includes the dispatch queue and omits the optional queue plus a complete
same-resource-group app inventory showing the existing stopped sender/operator
and no preprocessor can establish `VerifiedAbsent`. Both collection responses
must contain exactly `value` plus an absent or null `nextLink`; any extra/error
metadata, contradictory child name/type/identity or unsupported continuation
refuses. Explicit returned dispatch queue status/counts and sender/operator
power/provisioning/minimum replicas must not contradict their mandatory point
and replica reads; legitimate omission of optional collection fields is
accepted, malformed or conflicting supplied values are not. A foreign or
malformed successful point response (including an error member) is not an
unavailable point read and cannot use the absence path.
An inaccessible/incomplete list, foreign/duplicate resource identity, nonempty
queue, any queue route, or any change in the reviewed optional state blocks
preparation. These predicates are
identical for both environments and do not grant additional roles or create a
resource. No raw resource response, secret, selected group/alias or diagnostic
exception appears in the public receipt.

The existing protected plan's fixed failing substage and a finite stopped
sender admission reason identify where read-only checks failed, without exposing
private child stderr. Do not retry an uncertain deployment. The native protected
write job still repeats the whole exact plan, passes its approved optional
queue observation only into the fixed stopped-sender install child, requires
that state on the child's very first native admission before reading keys or
what-if, verifies the same state before any write and on terminal stopped
readback, and holds immediately on a mismatch once the exact stopped sender
model is observed (no eventual-consistency retry of that disagreement). The
older standalone install lane has no
immutable approved plan and retains the original present-and-empty optional
queue requirement; it cannot use the new verified-absence admission.
An actual separately reviewed command is still required; this preparation never
activates a route or starts a sender, provider or Edge worker.

### Resource-ID-only sender deployment preview

The checked sender plan uses ARM `ResourceIdOnly` rather than returning full
resource payloads containing private parameters. Microsoft documents that
[`Deploy` is the resource-ID-only result for an existing resource][what-if];
it does **not** prove property-level `Modify`. The protected read-only
[51944102419](https://github.com/niobium-nz/intelliman/actions/runs/51944102419)
passed the earlier native admission and refused at the what-if boundary,
with the write job skipped. Its private raw result was not retained. The
old validator's Modify/NoChange-only contract did not represent this
documented result format; the actual suppressed response is not inferred.

The read-only admission compares the full compiled unbound pinned-Bicep
contract for each existing owning scope: all six parameter declarations,
variables, metadata, app identity, volume, image/binding/secret references,
containers, executable settings and standby expressions. Only the compiler's
generated template hash and the worker script are omitted from the normalized
projection; the actual script must independently equal the checked public
bundle. The private parameters specify standby and both files' exact bytes
are rechecked before the resource-ID-only preview and possible write. The
ordinary credential-free hosted compiler check also verifies the complete
contract. No environment-specific runtime feature is added.

It accepts `Deploy` only for that one existing sender already independently
verified stopped with empty required queues. The [Azure CLI flattened
what-if result][what-if-cli] and [ARM change schema][what-if-rest] are
validated explicitly. Error/diagnostic/potential/unknown metadata, nested
response envelopes, nonempty property snapshots/deltas/extension identifiers,
malformed or foreign resource IDs, duplicate/unsupported/unknown changes
refuse. Other well-formed same-scope unchanged/ignored resources cannot
authorize a write. When supplied, the deployment ID must equal the same
explicit run-bound what-if and write name. Finite categories diagnose CLI,
response, analysis, scope or change refusal without copying native payloads,
private diagnostics, parameters or keys into public logs.

The actual current desired **and point-read ready revision** must independently
agree on the same private normalized idle runtime model, with stopped scope,
complete zero replica readback, exact active revision identity, valid immutable
image/route and stable existing keys. A different well-formed image or route is
a positive observed mismatch; the exact documented historical unbound standby
shapes are recognized as legacy observations, not active configurations.
When the current image and route already match, the complete selected desired
and actual ready model plus private selected binding must both independently
verify. Access failure, malformed/unknown state, ambiguous active revision,
or failed selected binding verification is never treated as a mismatch.
The historical original unbound standby is identified by successful
[inspection 51269412108](https://github.com/niobium-nz/intelliman/actions/runs/51269412108),
its exact public package artifact 17635731635, independently reopened
`intelliman-direct.json` SHA256
`84111fc79e6d63fc9caf50d6b42e59f292fb67ac0156cf18b2309ac465887682`,
exact public direct image and embedded checked supervisor SHA256
`52ff45f994b8940d61fd58b933e25bb81836666942ac2b392ab7da10598f427d`.
Reuse the complete verified historical no-recipient shape, including its
known mode, mount, exact environment and stable guard/operator reference
inventory. A current-generation predecessor must likewise have the known
checked public bundle and complete idle catalog shape including actual
reference inventory, without reading historical recipient values. An unknown
earlier bundle needs its own verified historical release evidence, never an
arbitrary script admitted because the image differs. An explicit conflict
between both views of provider-readonly ephemeralStorage is refused; omission
on either side alone is allowed.
The two generated runtime/dispatch `string(false)` ARM flags are accepted
only as the exact semantic false strings `False` or `false`: the historical
actual inspection and checked compiler expressions establish this
presentation distinction. Normalize only these two values in private
model comparison; reject true, padding, other spelling/type or any change
to the remaining literal configuration. This avoids labeling a correctly
stopped successor unverified merely because ARM chooses the capitalized
representation.
The stable [Get Revision response schema and sample][revision-schema] can
omit health/provisioning properties. The actual app Succeeded/latest-ready
identity, point-read actual active identity, template, explicit running state
and zero replicas remain mandatory. If health or provisioning is explicitly
supplied it must be a valid nonfailed value; explicit contradictory, malformed
or failed observations refuse, while documented omission alone does not
invent a health state or disqualify otherwise complete stopped evidence.

The opaque current fingerprint binds the exact current active revision, public
image, opaque routing revision and app ETag if supplied, not group/alias/secret
values. Within the same child, the privately normalized full runtime projection
also must remain unchanged before submission.

The schema-three immutable reviewed plan binds the exact what-if classification,
verified current-model state/fingerprint and optional queue state. The fixed
combined write child repeats native admission and what-if, refuses drift before
a PUT, and rereads the same verified current model and exact template/parameter
bytes before its sole possible Incremental deployment. `Deploy` or `Modify`
can allow replacement only with the positive different-model observation; a
`NoChange` response that disagrees with the independent model cannot trigger
a write. The older standalone lane has neither the immutable approved plan nor
the new Deploy write admission. A matched model performs no deployment.
Independent selected desired/active configuration and stopped readback establish
actual installation; a positive different-model write must also prove a
different ready immutable revision identity. A same-ID changed model is
contradictory, stops readback immediately and never authorizes a retry or
subsequent Edge stage. Resource-ID-only output alone never proves installation. No new image,
credentials, grants, provider call or runtime activation.

[what-if-cli]: https://learn.microsoft.com/en-us/cli/azure/deployment/group#az-deployment-group-what-if
[what-if-rest]: https://learn.microsoft.com/en-us/rest/api/resources/deployments/what-if?view=rest-resources-2025-04-01
[revision-schema]: https://learn.microsoft.com/en-us/rest/api/resource-manager/containerapps/container-apps-revisions/get-revision?view=rest-resource-manager-containerapps-2025-07-01

[what-if]: https://learn.microsoft.com/en-us/azure/azure-resource-manager/bicep/deploy-what-if#result-format

## Public repository: outbound-only native health path

The actual repository is public and has no registered runners. A persistent
shared-host Actions runner is not the desired native boundary; see [GitHub's
self-hosted runner guidance](https://docs.github.com/en/actions/reference/security/secure-use).
The ordinary workflow stays on a GitHub-hosted runner. There is no new
inbound listener, no runner registration, no Mac bridge in routine use, and
no change to repository visibility.

The existing protected TEST deployment identity creates one conditional,
15-minute, inspect-only private pointer in the handoff container. A local
timer under the existing dedicated TEST Edge user polls every five minutes,
exchanging only a storage-role assertion from the existing local issuer.
It reads at most one current request, rejects a different/expired scope, and
returns only aggregate rootless engine, free-disk/memory, and stopped/running/
unknown owned-pod metadata. This cannot start a workload, change a volume,
read session content, or call a Page/WhatsApp/model provider. The receipt is
created conditionally and independently reopened in `edge-control-receipts`;
the deployment identity has Reader there, the Edge identity Contributor only
at that container. No arbitrary command or new host credential is accepted.
An unavailable timer is explicitly unreported after expiry, not healthy zero.
The pending request is not overwritten until a verified receipt or expiry.

The one-time install uses a checked source-only package under the existing
Edge user, not a development checkout. The existing user-owned issuer,
Podman path and identity root stay in place. The host-specific EnvironmentFile
contains only the exact trusted runtime PATH and existing identity-root path,
never secrets or assertion values. Install the provided user service/timer
only after the exact private containers, existing-role grants, host capacity
and one non-provider readback are verified. This is not a generic CI runner:
it uses the existing storage identity and cannot execute a workflow script or
caller path. The timer performs approximately 8,640 small Azure Blob list-free
read attempts over a 30-day month at five-minute cadence, plus auth and
receipt reads when requested (ordinary Azure storage transactions, not paid
source polling). It runs as a low-priority oneshot. Actual host installation
and regular timing coordination remain pending; do not change other services.

The first native workflow is TEST-only and inspect-only. Separate protected
PROD orchestration, stage and rollback commands require exact native
acceptance and must not be silently enabled by the inspection service.

The **Native Edge staging** workflow now packages the narrowly allow-listed source-only TEST controller after both native no-account staging jobs succeed on protected main. The artifact includes exact source, per-file manifest, byte hash, and explicit no-install/no-activation receipt. At the one-time host installation, obtain that exact artifact from its authenticated run, compare the archive and per-file hashes before extracting only the reviewed regular files to the dedicated versioned Edge directory, and never copy the private issuer data or old checkout. No new native engine or binary is contained in this package; the existing owner-local runtime is independently inspected. The health-only entrypoint uses the existing Linux system Python and its installed `cryptography` RSA implementation; it is byte-equivalent to the legacy Node key public/signature backend and retains the existing issuer pin and assertion verification. The inventory uses Python standard-library Podman metadata, statvfs and Linux MemAvailable, not Node or a downloaded runtime. Only the selected TEST storage signer is required for the fixed health mailbox; no publisher or PROD signer is used. Native keys are never bundled or transferred through Actions artifacts.
### Native TEST health store custody

The dedicated TEST host has two distinct verified rootless graph roots. The system
Podman store contains the existing two storage identity identifiers; the pinned
isolated reader engine retains its own graph and saved-session volume. Use the
system engine explicitly for the two identifier reads, verify both independent
graph roots for every health receipt, sum the aggregate pod counts, and report
the minimum free-space readback (not a sum). Missing, duplicate or foreign graph
metadata is an unconfirmed observation, not zero. No names, volumes or saved
session files are read into the receipt. The exact tested source-only package
and user-local service run from the dedicated owner's home; no developer Mac
or Node runtime is needed.

First actual scoped storage exchange and private independent health receipt:
[51774263110](https://github.com/niobium-nz/intelliman/actions/runs/51774263110).
Both native graphs separately reported stopped before this source correction;
the original single-graph receipt covered the system store only. The periodic
controller must use the dual-graph package and its next actual verified receipt
before claiming complete automated native health.

After the exact dual-graph timer has been installed and one unattended receipt
has passed, the hosted **Inspect native TEST Edge health** workflow can also
run its daily scheduled challenge (20:41 UTC). The manual entry point remains
available; both use the same fixed TEST-only protected OIDC and the bounded
inspect/readback protocol. It does not start a relay, open an account, perform
provider requests or require a PROD approval. No receipt before expiry is
explicitly unreported, never a claim that the host is stopped or healthy.

For [#177](https://github.com/niobium-nz/intelliman/issues/177) the
[hosted requester](../../scripts/ci/azure_native_edge_health.py) normally
waits 30 seconds between reads. It shortens the last wait to check once per
second in the final five seconds. This adds at most five receipt reads with
a steady clock. The native timer and single publication stay unchanged.
The read must finish before the UTC expiry and within the original elapsed
time budget, including publication. A slow read can finish after expiry,
but its reply cannot establish timely health. A missed receipt cannot
distinguish a disconnected host from a response that arrived between checks.
The [clock tests](../../scripts/ci/test_native_health_workflow_context.py)
use a fictional mailbox and perform no cloud operations.

The source-only package now includes its fixed verifier/stager. After a future
trusted release archive has been obtained and its exact SHA256/source has
been independently verified, a host-bound controller can stage it into the
existing private owner version store without writing a custom extraction
script. The stager validates the exact manifest, refuses symlink, foreign or
partial targets, reads every owner-only file back, enforces disk reserve and
leaves the current symlink, timer, signer, provider and all native workloads
unchanged. An existing complete exact version is an idempotent readback, not
an overwrite. This is an inactive source-staging primitive, not authority to
switch a service version or run arbitrary workflow code. Protected artifact
delivery and exact stopped update/rollback admission still need independent
implementation/verification before they are normal hosted operations.

**Prepare checked native TEST health package** adds the protected artifact
delivery half. Select `preview` (no Azure sign-in) to derive the current exact
main's successful first-attempt Native Edge staging run and source artifact,
verify both native no-account jobs and package job, archive/manifest hashes,
and all allow-listed public source file bytes against that commit. Select
`stage` to rederive the identical artifact and digest and conditionally write
one immutable gzip package under the owning TEST handoff container's dedicated
native-health-packages prefix. An independent exact readback is mandatory;
an existing exact package is a no-op, a lost reply is not re-sent, and unknown
content is not replaced or deleted. No additional credential/role, private
session material or arbitrary source input enters Actions.

The checked controller candidate also supports the workflow's `stage-host`
choice: after that identical private package is independently verified, a fixed
15-minute source-stage request is written to its separate mailbox, and the
enrolled TEST health controller reads the exact content-addressed bytes using
the existing storage-only token. It admits only its own two verified stopped
graphs and the disk reserve; it calls the bounded inactive version stager and
returns a source/digest/file-count receipt which the workflow independently
reopens. No caller-controlled command, path, current symlink, service unit,
session, issuer or workload action is accepted. The low-priority local timer
does one additional small Blob metadata read each five-minute tick; no paid
provider call. An unavailable or older controller produces no verified stage
receipt before expiry; never infer a stage succeeded. First enroll and verify
the new controller on TEST before selecting `stage-host`; current service
switch/rollback and actual upgrade acceptance remain separate.

The local-only `change_current` primitive has a separate tested contract for
a future health-controller upgrade. It reopens both complete checked staged
archives and the currently installed unit bytes; a different or partial
version, foreign pointer, changed unit, insufficient disk or unrelated
rollback target is refused. It durably records one exact before/after intent,
then atomically changes only the existing owner-local health source symlink.
A lost reply may be reconciled from that exact journal and current link; an
interrupted intent with the old link still in place is not retried. Rollback
can only reverse the recorded transition, preserving both versions. It
does not start a process, change a unit or activate a relay.

This primitive is not yet a hosted command. A separately authenticated
upgrade handoff, exclusive health lifecycle admission and a recovery path
that still works if the new health controller cannot run must precede hosted
activation. Independent next-tick source and health readback are required
to claim the changed controller works. The inactive stage workflow remains
the only package operation exposed to the host mailbox.


### Exact historical-controller readback

A later protected workflow reconstructs the installed controller's manifest
from that controller's actual trusted main-ancestor source, not the
requester's newer package file list. The package declaration must be a
literal unique subset of the current reviewed source-only allowlist,
including the historical packaging file. It is parsed as data, never
imported or executed. Raw historical Git blobs are bounded and every file's
length and digest reconstructed; the actual owner-local manifest hash and
count must agree. Removed/unknown paths, dynamic declarations, an
unverified source or altered custody fail closed. Older schema-one
receipts are still health observations without installed-source proof.
This avoids silently treating a newer requester as the installed version or
invalidating a retained compatible older manifest after adding a new source
file. A host that cannot understand a future expanded package still needs a
separately checked bootstrap; the inactive stage operation does not broaden
its accepted package members or switch a running controller.

### Stable transition guardian contract (source-only)

A version update must not rely on the newly selected controller being able
to start. The new fictional/in-memory guardian contract binds an expiring
TEST-only request to the exact already verified prior and candidate archive
and manifest hashes. Its stable host boundary (not included in either of
the replaceable version directories) must verify its own enrollment and
hold exclusive health lifecycle custody while reopening both manifests and
independently observing both stopped native graphs, no additional pods, and
the disk floor. It writes immutable one-use switch intent before calling the
existing atomic transition, then independently reads the exact durable
transition evidence and current source. A previously recorded but
unconfirmed switch is never repeated.

A fresh, exact read-only candidate self-check identifies the verified
version, reports a known process exit and source, and proves no provider
contact or runtime mutation. Known candidate failure permits only a
reverse transition linked to that exact original switch, followed by an
independent prior-version self-check. Unknown or nonterminal checks,
expired request, foreign or incomplete archive/link, lost rollback response
without independent evidence, low capacity or unexpected pod state hold
without another change. Inspection writes nothing; the same exact terminal
evidence can be reopened without a second switch or rollback. Both versions
and all transition receipts remain retained.

A fixed local adapter now implements the owner-mode append-only transition
journal, independently reopens the existing atomic pointer-change journal,
and executes only the verified current version's fixed, bounded TEST
health self-check. The self-check exercises actual version manifest and
dual-graph metadata without assertion exchange, storage/mailbox request,
provider contact or account/relay operation. The wrapper validates the
exact exit/result, source, manifest and stopped evidence before recording a
pass. File-backed integration tests use actual staged source archives,
atomic current/rollback links and owner-only immutable receipts in an
isolated temporary sandbox; subprocess and health results remain fictional.

The stable source-only launcher now derives a single fixed owner-local
systemd pre-start drop-in from the enrolled guardian source hash. It
requires the independent stable archive and staged source, exact initial
version, owner-mode enrollment, byte-identical existing base service and
timer, exact sole drop-in, matching live systemd pre-start invocation and
an exclusive owner-local file lock. The stable TEST-only issuer sends its
existing storage assertion privately to the fixed guardian mailbox consumer;
that process obtains only the existing storage token. Both compatible
version packages are independently reopened, and only the separately
verified active source runs the narrow read-only self-check. No general
remote execution agent, provider access or credential copying is added.
A terminal pointer never suppresses ordinary health observation just
because the existing workload is deliberately running or low on disk.

These changes remain source-only. The actual one-time authenticated
enrollment (including the exact checked archive, initial compatible active
version, stable copy and fixed drop-in), source-bound hosted request
adapter, independent actual native candidate/recovery and next ordinary
hosted health receipt remain unverified. No existing unit/timer or host
has been changed. This expanded package has a new literal file list;
the old enrolled package cannot accept it through its narrower stage
protocol. A separately verified one-time bootstrap, including exact
stopped rollback of the old initial source, is required. Subsequent
compatible host transitions do not replace the guardian or its drop-in.

The separate guardian mailbox contract uses one fixed TEST pointer and
bounded exact per-request status/terminal receipts. Unlike inactive staging,
an expired request alone cannot authorize replacement: the immutable
terminal receipt must establish the exact new or restored version, or
independently prove the original request expired before any attempt and
the prior version still owns the current link. An unconfirmed switch,
failed/unknown candidate or unconfirmed restoration preserves that
original pointer. A successor must expect the terminal verified version.
The simulated conditional storage transport covers lost response, stale
pointer, held expiry, terminal collision and never-started expiry.
The stable launcher now binds this mailbox to the checked local enrollment,
exact archive and pointer readback. The protected hosted dispatcher and
actual guardian enrollment/health challenge remain to be verified rather
than permitting arbitrary host commands.

### Protected compatible guardian updates (source qualification)

The planned **Verify or update native TEST health controller** workflow
has four fixed options: inspect (read existing private pointer and bounded
status receipts only), preview (authenticate the exact current-main checked
source archive; issue a fresh metadata-only stopped native health challenge
and verify the currently enrolled source and its independently read private
archive), and update. Preview does not stage a package or request a link
change. Update first stages the exact checked candidate in private storage
and the inactive native source version through the existing stage operation,
then independently repeats the stopped cloud/native and exact active-source
checks. It requests only the expiring fixed guardian transition, waits for
its exact terminal receipt, and requires an independent ordinary selected
controller's subsequent verified health receipt with the same source/manifest
and unchanged cloud standby before reporting success. Rollback selects only
the exact prior retained version from the existing terminal, independently
verified successful ordinary switch: it reopens both archives and fresh
stopped observations, verifies the original local and private transition
receipts, and reverses that exact recorded link change. A manual rollback
whose target self-check fails is held, not silently reversed a second time.
A known ordinary update candidate failure may only restore the exact prior version within that transition;
the result reports restored rather than candidate updated. An uncertain or
expired update is inspected, never redispatched as a new attempt.

The two native/storage workflows serialize through their existing native
and TEST service concurrency groups; ordinary branch tests cannot acquire
or cancel those operational windows. No operator enters shell commands,
copies an assertion, selects an account or supplies an arbitrary source or
path. A stable one-time bootstrap emits an immutable source-specific initial
enrollment receipt only after independently verifying its exact active
initial version, then the ordinary health challenge proves the actual
active source; subsequent verified transition receipts carry the current
fingerprint. Unknown predecessor ownership suppresses any new request.
The fixture-only tests verify those source, current-main, stopped,
archive, terminal-receipt and read-only paths. The initial compatible
guardian bootstrap and new protected workflow's actual native
normal/failure/rollback/readback remain to be demonstrated on TEST after
source integration. No active account, relay, production resource or unit
has been changed by this branch.


### One-time incompatible historical controller bootstrap (source qualification)

The first enrolled native package predates embedding its own packaging
declaration, so the one-time bootstrap must reopen its exact original
checked archive plus the independently authenticated historical raw
packaging definition from the same immutable source. The definition is
parsed as literal data, never executed. Its path set must be a reviewed
subset of the expanded compatible package; every old installed owner-only
file and actual canonical manifest must match. This is a dedicated
bootstrap-only historical verification path, not a broader ordinary
inactive version acceptance.

The fixed one-time local entry point admits only the dedicated TEST
Linux operator's own existing health service/timer and exact compatible
archives, independently checked by the release operator. It stages the
new inactive and stable guardian copies, retains both archives, stops
only the existing health timer, waits for its exact service to be quiet,
records one intent, atomically changes only the owned current source
link, and observes the candidate's no-provider local self-check. Only a
known passed candidate creates the exact owner-private enrollment and
single fixed guardian drop-in, reloads the user service manager and
restarts the same timer. Known failure restores the exact old pointer and
baselines; any created exact enrollment/drop-in is retired to the
bootstrap journal, not deleted without evidence. A separate explicit
restore of a locally completed bootstrap is supported only after
independent stopped health and exact owned timer/service readback.
Unconfirmed process or pointer ownership holds; no second attempt is
authorized by expiry or a lost reply. Read-only inspection never changes
the link, unit, timer or journal. Both prior and new source remain retained.

The native entry point is for the one-time authorized setup, not an
operator's normal update procedure and not a general remote execution
agent. File-backed integration tests verify old/no-definition archive,
known local failure, intentional restoration, lost timer response and
unknown proof with fictional systemd/metadata. No actual native bootstrap
or guardian installation has taken place. Independently authenticated
release preparation, real one-time native enrollment and fresh ordinary
hosted health receipt are still required before the protected update and
rollback workflow can be accepted.

The separate **Prepare one-time native TEST health guardian enrollment**
workflow is source-only and needs no Azure identity. Its sole manual
parameter is the already independently identified historical installed
source commit. It selects both exact protected-main first-attempt
successful source-package runs and the original ZIP checksums, reads the
historical declaration and all prior/current package members directly
from those immutable Git commits, verifies the base service/timer bytes
are identical, and bundles only public source, the two exact compressed
archives, the fixed one-time toolkit and an exact aggregate proof/SHA256
inventory. The operator-side authorized one-time installation uses this
artifact; no raw local host config, issuer, credentials, messages or
session files are bundled. Ordinary updates and rollback use the hosted
guardian workflow, not this one-time tool.

The original c950 health source package's historical artifact is still
available from the successful source run
[51779152137](https://github.com/niobium-nz/intelliman/actions/runs/51779152137).
Its base service and timer Git blobs match the proposed compatible
guardian source exactly. This establishes a feasible original prior
archive/source path, not a current native health observation or a
completed enrollment.

### Actual pre-intent enrollment diagnosis (TEST)

[Protected bootstrap preparation 51858347166](https://github.com/niobium-nz/intelliman/actions/runs/51858347166) verified both exact source archives, original unit hashes and the one-time toolkit. The first native attempt refused **before its intent journal**. Independent inspection retained the original c9501a2e source, base timer active, service inactive, no guardian enrollment/drop-in, zero running dedicated containers and at least the required disk reserve. No switch or timer operation occurred. The dedicated read-only diagnosis separately proved the installed isolated Reader wrapper requires its existing owner-private `.run` runtime directory; the ambient systemd user runtime gave exit one. The exact wrapper succeeded with its own verified runtime, returning the expected isolated graph and zero owned running/unknown/additional pods. The native health inventory now gives only the isolated Reader wrapper that verified owner-only runtime while preserving ordinary system Podman's environment. A missing, foreign, non-private or symlink runtime is refused. This is source and read-only evidence, not completed native enrollment; the first attempt is preserved and a fresh exact checked source artifact and independently admitted stopped transition are required.

### Corrected native guardian enrollment and initial archive reconciliation

The corrected exact source [12aa2174](https://github.com/niobium-nz/intelliman/commit/12aa21740515810365b81246efd9478da0c4ec4b) and [protected preparation 51861867294](https://github.com/niobium-nz/intelliman/actions/runs/51861867294) passed source package verification. The first refused pre-intent staging was retained byte-for-byte; both graphs and original units passed actual local read-only admission. One corrected one-time enrollment completed with exact stable guardian/current version, base service/timer bytes unchanged, prior source retained, timer active/service inactive and zero running, unknown or additional pods. [Independent ordinary hosted health 51862247426](https://github.com/niobium-nz/intelliman/actions/runs/51862247426) verified all 26 public source files against the actual installed manifest, both graphs stopped and more than 12.5 GB free, no provider or relay mutation.

The first subsequent [compatible transition preview 51863428492](https://github.com/niobium-nz/intelliman/actions/runs/51863428492) refused before reporting a plan or any transition submission. The one-time enrollment intentionally stages local public archives only: its current active package may not yet have a private handoff copy. The corrected preview can reopen the original successful first-attempt protected source artifact and verify the exact independently attested, pointer-free initial enrollment fingerprint without writing a package. Only the explicit actual update path may conditionally reconcile that exact immutable initial package in the existing private handoff scope after stopped cloud/native proof, independently reopen the bytes/enrollment, and proceed to checked candidate staging. A missing package after an existing transition, mismatched artifact/attestation or uncertain pointer remains a refusal; no new package can be inferred from the current link. Fixed phase-only terminal diagnostics separate archive/health/standby/stage/transition/readback failures without exposing private data. Actual compatible update and rollback were then qualified by the separate protected receipts below.

### Verified ordinary hosted native TEST maintenance

The corrected protected [preview 51865897895](https://github.com/niobium-nz/intelliman/actions/runs/51865897895)
verified the pointer-free initial enrollment and exact initial and candidate
public archives, fresh native and cloud stopped custody, no staged package,
no transition, and no runtime activation. The current initial source was
`12aa21740515810365b81246efd9478da0c4ec4b` (package
`d2063b8fd26a5cd4ad69c82dce9d7903d077e6ff430c9b38236cc33262772d2f`).
The qualified candidate was `14b4200b2f3d1ab97030123907d382991810581d`
([exact source package 51865053167](https://github.com/niobium-nz/intelliman/actions/runs/51865053167)).

The actual protected [update 51866633073](https://github.com/niobium-nz/intelliman/actions/runs/51866633073)
reopened and conditionally reconciled the immutable initial private copy,
verified all 26 candidate files in an inactive archive, then returned
`candidate-verified`. Independent ordinary health verified the exact
candidate package `f9103432cb85d26f471bc4ab46966f782a01d375da71fb8438e1c680e961dfc6`
and stopped native/cloud state. The unit remained unchanged, with no
provider contact or runtime activation.

The actual protected [rollback 51869629021](https://github.com/niobium-nz/intelliman/actions/runs/51869629021)
bound the previous exact successful transition, reopened its retained
initial archive, independently checked all 26 files and returned
`explicit-rollback-verified`. Final separate ordinary health confirmed
the original exact 12aa2174 package/manifest, stopped native/cloud custody,
unchanged service unit, zero provider contact and no runtime activation.
The inactive verification recorded 12,626,366,464 bytes free. Previous
archives remain retained; no account, session, route, message, queue
worker or other workload was opened by these operations.

**Ordinary TEST controller maintenance now uses hosted workflows.** The
initial enrollment is a documented one-time bootstrap, not a recurring
operator task. Qualify an exact protected-main source in **Native Edge
staging** (source-package path, no new engine build unless required),
then select `preview` in [**Verify or update native TEST health controller**](../../.github/workflows/native-health-transition.yml).
Only a verified stopped preview admits one `update`; its terminal receipt
and independent health must agree. Use `inspect` for an interrupted or
uncertain request, never retry an unknown write. `rollback` restores only
the previous verified archive from the exact successful transition, with
its own independent stopped verification. No checkout, local issuer
transfer, workstation, remote shell, manual script or account action is
part of those ordinary hosted steps. The normal health timer is unchanged.
This is verified TEST controller maintenance, not a PROD host enrollment,
native relay-image upgrade or live provider/selected-account acceptance.
