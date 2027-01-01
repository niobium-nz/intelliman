# Reusable isolated native TEST fixture (#178)

<a id="rule-fixtures"></a>

<!-- rule:fixtures -->
Use only the selected protected TEST scenario and fictional inputs. Check the original source, workflow, attempt and owned resource before creating or reconciling state. Reopen exact results and verify conditional cleanup and final absence independently. Preserve foreign or uncertain state. Keep historical verifier runs, withdrawn notice designs, isolated fixtures and deployed application acceptance distinct.
<!-- /rule -->

**Implementation**  [native-test-fixture.yml](../../.github/workflows/native-test-fixture.yml), [edge_fixture.py](../../scripts/ci/edge_fixture.py), [azure_edge_fixture.py](../../scripts/ci/azure_edge_fixture.py)

**Checks**  [test_runtime_fixtures.py](../../scripts/ci/test_runtime_fixtures.py), [test_edge_fixture.py](../../scripts/ci/test_edge_fixture.py), [test_edge_fixture_process_loss.py](../../scripts/ci/test_edge_fixture_process_loss.py), [test_notice_fixture_lifecycle.py](../../scripts/ci/test_notice_fixture_lifecycle.py), [test_notice_reusable.py](../../scripts/ci/test_notice_reusable.py)

## Current application checks

For [#178](https://github.com/niobium-nz/intelliman/issues/178) and
[environment parity #185](https://github.com/niobium-nz/intelliman/issues/185),
the [ordinary and optional CI jobs](../../.github/workflows/verify.yml)
exercise the current Server assembly with fictional TEST and PROD settings.
The [verification script](../../scripts/ci/verify.sh) enables the real timer
for the first test pass. The two service instances run concurrently. Local
unit and coverage runs accelerate that delay by default.

- [Hosted notices](../../tests/Intelliman.Server.Tests/SessionNoticeHostedTests.cs)
  lose the response after committing a monitor and its new notice. The
  same hosted service waits one minute, observes the same incident and
  delivers the original notice once to an in-memory handoff.
- [Notice storage](../../tests/Intelliman.Server.Tests/SessionNoticeStorageTests.cs)
  checks the Table SDK's exact partition filter, cutoff, page size and
  key-only projection. Foreign partitions, unexpected rows, malformed
  identifiers and excess rows must fail before a claim or write.
- [Basic repair](../../tests/Intelliman.Server.Tests/BasicRepairFixtureTests.cs)
  runs the current Service Bus evidence adapter against a fictional
  inspector. A changed reference blocks admission. A cancelled submission
  and lost Table commit response leave the grant consumed and delivery
  uncertain. Reopening the stores returns the same result without another
  submission or a change to the original dead letter.
- [Queue and recovery overlap](../../tests/Intelliman.Server.Tests/DurableDispatchRuntimeTests.cs)
  holds the first fictional sender reply while a second scope handles
  the same job. Both arrival orders run in each environment profile.
  The second scope can finish the other destination without taking the
  first claim. Queue replay on a fresh host and a stale recovery page
  must leave both receipts unchanged and make no further submissions.
  This checks application claims for [#23](https://github.com/niobium-nz/intelliman/issues/23)
  and [#32](https://github.com/niobium-nz/intelliman/issues/32).
  Confirm deployed replica and WhatsApp session ownership separately.
- [Outbox recovery](../../tests/Intelliman.Server.Tests/PublicationRecoveryCompositionTests.cs)
  reopens a captured post after Edge disconnects. The Dispatcher rejects
  a changed route revision or corrupt media.
- [Delayed retry](../../tests/Intelliman.Server.Tests/DurableDispatchRuntimeTests.cs)
  restores missing media and checks that the handler waits for the
  persisted retry deadline before submitting to the fictional sender.
- [Dashboard access](../../tests/Intelliman.Server.Tests/DashboardEndpointTests.cs)
  checks that unauthorized and foreign requests cause no storage reads
  and that the status response omits the private fixture body.
- [Replay](../../tests/Intelliman.Server.Tests/ReplayOperatorEndpointTests.cs)
  repeats admission and execution of the same request. It checks for
  one audit record, one fictional send and the original receipt.
- [Group administration](../../tests/Intelliman.Server.Tests/GroupAdminDurableCompositionTests.cs)
  reopens a partial result on a fresh host without repeating the
  membership operation.
- [Scripted preprocessing](../../tests/Intelliman.Server.Tests/PreprocessorRuntimeTests.cs)
  exercises a failed and a cancelled broker handoff. Both recover the
  frozen output without another rewrite.
- [Independent original-content relay and legacy compatibility](../../tests/Intelliman.Server.Tests/DirectDispatchTests.cs)
  retain the current [independent monitor/sender design](independent-roles.md)
  regressions in the same fresh receipt. The two cold-sender cases publish a
  fictional Facebook album and WhatsApp text/photo with the sender absent,
  dispose of both monitors, then consume the simulated backlog in reverse
  order. They check exact recipient, Unicode content, image bytes/captions
  and that an omitted Page route yields retry without a Facebook send or
  blocking WhatsApp. The third case checks the existing neutral and retained
  legacy queue grammar on the actual pinned application receiver with
  fictional requests, including unknown publisher/component/topic rejection
  and preservation of the previous legacy behavior. Neither simulated broker
  retention nor fictional provider acceptance establishes actual #17/#18
  installed separation or a real receiving-device result.

The [receipt check](../../scripts/ci/check_runtime_fixtures.py) requires all
24 passing cases in each build's fresh Server TRX, including the real-clock marker
and duration. Each verification artifact keeps `runtime-fixtures.md` with the
TRX digest alongside the existing source revision and report. A missing,
duplicate, skipped or accelerated result cannot qualify this check.

Both jobs also build the [standalone reader checks](../../scripts/direct/local/ReaderReadbackChecks.cs)
separately after coverage. These 13 cases use fictional Page responses,
Table observations and versioned Blob reads. The same receipt checker
requires the exact reader methods and passing results in a fresh, separate
TRX. The job keeps only the aggregate and TRX digest in `reader-fixtures.md`
beside the revision and removes the temporary reader report on exit. These
cases do not count toward the 24 runtime cases or authored coverage.

These checks use in-process transports. Installed worker identities, grants,
normal application events and provider outcomes still need separate evidence.
The ordinary notice store supports scoped queries, additions and conditional
updates. It has no contract for deleting a synthetic partition. Keep native
notice checks read-only and report missing observations as unavailable.
Do not point historical empty-table harnesses at normal QA data or add
resources or permissions for this exercise. See the
[parity audit](environment-parity-audit.md#withdrawn-178-approach).

## Isolated Edge handoff evidence

**Run or inspect isolated native TEST fixture** is a purpose-named hosted
workflow. Its first scenario, `edge-handoff-storage`, uses the existing
dedicated private handoff Blob container and exact protected TEST identity,
not any original media, queue, saved account or runtime. It creates only
`test-fixtures/<workflow run>-1.json` containing a completely fictional
prepared Page + reader revision and synthetic logical routing references.
No real account, contact/group, provider, model, QR, or WhatsApp action.

For a normal run the path must be absent. The fixture attempts one
create-only Blob write and reopens the exact bytes under the ordinary
private projection contract. A known create conflict or an invalid creation
ETag blocks cleanup. An accepted creation must keep the same ETag through
both readbacks. A replacement with identical bytes is still a different
version. If a response is lost, the existing cleanup path can only use
freshly verified, exact synthetic data at the unique run path. No uncertain
write is repeated.

The fixture checks the full bounded HTTP body against its declared length
for both data and missing-object responses. Only an explicit
`BlobNotFound` can establish absence. A partial read, ambiguous framing or
an error closing an observed create response keeps the run on hold. The
fixture cannot treat a rejected creation as an unknown response and delete
another version. These transport checks are local to this scenario.

### Interpreting the Edge fixture receipt

For a completed observation, open the observing run and download
`edge-fixture-<observer run>-1` within 30 days. Check the GitHub artifact
digest and run association first. The only file, `edge-fixture-result.json`,
must match the JSON in the step summary. The workflow can preserve an
inconclusive observation even when the job fails. A missing receipt leaves
the outcome unknown.

The schema 1 receipt keeps the original fixture's `run` and `source`.
`observerRun` and `observerSource` identify the workflow that made the
observation. Both attempts must be 1. A writer observes its own run.
An inspection or reconciliation always has a different run ID, even if
both runs used the same commit. The digest in a writer receipt identifies
the fictional manifest. No application image was run.

For offline verification, use the checked observer source and obtain the
two run IDs, commit hashes and operation independently from GitHub. Confirm
the same repository and protected main workflow, the TEST scenario, first
attempts and terminal outcomes. From `scripts/ci`, the following check uses
the exact file bytes and requires no cloud credentials.

```python
from pathlib import Path
from azure_edge_fixture import Observation

expected = Observation(operation, original_run_id, original_sha, observer_run_id, observer_sha)
result = expected.verify(Path("edge-fixture-result.json").read_bytes())
```

Supply the IDs as decimal strings. The verifier checks provenance and the
shape of the observation. Check the job conclusion and the fields below
separately. A receipt never authorizes a deletion or a retry.

The writer reports `conditionalCreate`, `exactFixtureReadback`,
`conditionalDelete` and `finalAbsent` separately. The normal and planned
interruption writer modes require accepted creation and deletion, exact readback and independent
final absence to pass. An inconclusive response can leave a redacted
observation even when the job fails. Preserve it and inspect the original
run before doing anything else.

| Conditional delete | Evidence |
| --- | --- |
| `Accepted` | The service accepted the one version-bound DELETE with HTTP 202. The final GET must independently establish absence. |
| `AlreadyAbsent` | The cleanup check found no Blob. No DELETE was sent. |
| `NotFound` or `PreconditionFailed` | The service returned 404 or 412. A subsequent absence cannot establish who removed the Blob. |
| `Unconfirmed` | The response was lost. The fixture does not repeat the request. |
| `NotRequested` | The operation was a read-only inspection. |

The same workflow has **inspect** and **reconcile** for an interrupted
originating run. Enter the exact terminal run ID (the output workflow link).
The controller derives its original source from authenticated GitHub run
metadata, proves repository/workflow/attempt/branch and compatible fixture
source, and independently verifies the expected synthetic body. Inspect
does not delete. Reconcile can conditionally delete only the exact verified
fixture. An already absent object is a successful no-op. Only an accepted
delete with independently observed absence sets `reconciled` to true.
Normal operation needs no
manual file, credentials, host or development checkout. No other resource,
provider or payload is affected.

### Hosted storage results on 28 December 2026 UTC

For [#178](https://github.com/niobium-nz/intelliman/issues/178), all four
first attempts used the [same protected main workflow](https://github.com/niobium-nz/intelliman/blob/0fc1b85a0fb610c34a55683a38a9dfefb4bb022c/.github/workflows/native-test-fixture.yml).
Each writer started with a different absent TEST Blob path. Both reported
`conditionalCreate=Accepted`, `exactFixtureReadback=true`,
`conditionalDelete=Accepted` and `finalAbsent=true`.

| Writer operation | Writer run | Read-only inspection of that run |
| --- | --- | --- |
| `run` | [52262284720](https://github.com/niobium-nz/intelliman/actions/runs/52262284720) | [52262631422](https://github.com/niobium-nz/intelliman/actions/runs/52262631422) |
| `interrupt-after-readback` | [52262853014](https://github.com/niobium-nz/intelliman/actions/runs/52262853014) | [52262991414](https://github.com/niobium-nz/intelliman/actions/runs/52262991414) |

Each inspection identified the writer in its row and reported
`finalAbsent=true`, `conditionalDelete=NotRequested` and `reconciled=false`.
The writer receipts establish that storage accepted the version-bound
deletions. The independent reads confirm subsequent absence.

The second writer reported `plannedInterruptionAfterReadback=true`.
Its cleanup ran after a controlled exception. Abrupt runner loss, the
state of unrelated QA data and other fixture scenarios remain unverified
by these runs. Neither an application runtime nor a messaging provider
was involved.

### Offline process loss

The [CI regression](../../scripts/ci/test_edge_fixture_process_loss.py)
uses a private temporary directory and fictional storage. A writer process
exits immediately after verified readback, after deletion is accepted but
before checking absence, or after syncing its receipt before signaling
upload. In the last case the file can be valid even though the writer
published no result.

Separate processes inspect, reconcile and inspect again. The test requires
one creation and one version-bound deletion across the entire sequence.
It checks that read-only inspection preserves the object, cleanup leaves
unrelated data unchanged and the final inspection confirms absence.
These tests exercise local process loss. Actual runner cancellation and
the deployed QA baseline still need independent evidence.

### Own hosted process-loss scenario

The separate `abrupt-after-readback` mode uses the unchanged existing
fixture body, unique run path, accepted-create version and storage cleanup
contract. The [boundary adapter](../../scripts/ci/native_edge_fixture_loss.py)
requires the first post-create read to confirm the exact synthetic body and
same ETag after an affirmative 201. An unknown response, conflict, lost
read, changed create/readback version or failed marker does not intentionally
interrupt cleanup. No original writer is repeated, and the ordinary and planned
interruption modes are unchanged.

The protected TEST fixture controller persists and reopens a fixed partial
marker, signals the existing artifact upload, and exits only its own
fixture process with code 86 before its cleanup `finally`. It does not
signal the runner, other processes or a workload. The marker has
`phase=verified-readback`, `conditionalCreate=Accepted`,
`exactFixtureReadback=true`, `terminalResult=false` and
`cleanupRequested=false`; it contains no ETag, private data, `finalAbsent`
or deletion result. It is not a successful writer receipt or cleanup
authority. A missing marker or unexpected terminal result remains
unconfirmed even if a later inspection finds the object or its absence.

For separately qualified current native TEST evidence, verify the exact
first-attempt origin, terminal fixture-step failure at this fixed exit,
observed partial artifact digest and marker. A separate `inspect` of the
original run must verify the exact retained fictional object without
mutation. The existing `reconcile` operation may issue one conditional
deletion of the currently verified exact synthetic body using its current
ETag; an independent final `inspect` must verify absence. A version change
after the reconciliation read is refused by the existing conditional
delete. The partial marker deliberately contains no original version
identifier or commitment, so matching the retained body does not establish
that the object is still the same version created before loss. Do not claim
original-version continuity or infer it from a successful reconciliation.
That stronger evidence remains open. Preserve data that cannot be verified
as the exact fictional body and never repeat the writer. Historical origin
compatibility remains
unchanged for the earlier writer modes; the new mode also binds its exact
boundary adapter. The [fictional subprocess regression](../../scripts/ci/test_native_edge_fixture_loss.py)
exercises this exact new boundary and separate inspection, deletion and
absence sequence without cloud access.

The actual first-attempt sequence on protected source
[`9341bc69`](https://github.com/niobium-nz/intelliman/commit/9341bc69b79c2827bdbd77094df18c244b3deca4)
qualified this controlled own-process loss and the existing scoped cleanup:

| Operation | Native run | Exact observation |
| --- | --- | --- |
| `abrupt-after-readback` | [52334812756](https://github.com/niobium-nz/intelliman/actions/runs/52334812756) | Expected fixture-step exit 86, native failure, accepted create and partial readback marker. |
| `inspect` | [52335767061](https://github.com/niobium-nz/intelliman/actions/runs/52335767061) | Exact retained fictional body, no deletion, absence false. |
| `reconcile` | [52336470358](https://github.com/niobium-nz/intelliman/actions/runs/52336470358) | Current exact body, accepted conditional current-version deletion, subsequent absence true. |
| `inspect` | [52337328041](https://github.com/niobium-nz/intelliman/actions/runs/52337328041) | Separate read-only observation: retained false, deletion not requested, absence true. |

The sole redacted artifacts, their native ZIP digests, exact receipt schema
and native log observations were independently verified. See the
[acceptance ledger](https://github.com/niobium-nz/intelliman/issues/178#issuecomment-8157008139).
A deliberate exit of the own process is not actual GitHub runner
cancellation. Original-version continuity, representative deployed QA,
unrelated data baseline and other fixture scenarios remain distinct
acceptance requirements. No new identity, permissions, provider, saved
account, application runtime or real messages were involved.

### Native cancellation boundary (actual isolated scope qualified)

The distinct `cancel-after-readback` mode prepares a genuine native
cancellation exercise, not another self-exit or planned exception. It
uses the same protected-main, first-attempt TEST fixture job, unique
synthetic Blob path, existing identity, conditional storage transport,
8-minute job timeout and non-cancelling fixture concurrency group.
It adds no workflow identity, permissions, runtime, provider or trigger.
The ordinary writer and existing inspect/reconcile modes skip all four
new steps, retaining their original behavior and receipt contracts.

The [bounded boundary helper](../../scripts/ci/native_edge_fixture_cancel.py)
uses the same accepted-201 and first exact same-version readback adapter.
It persists and reopens the partial marker, then creates a private local
digest latch and waits inside the original conditional cleanup scope.
The marker adds `nativeCancellationPending=true`, `boundaryReadyUtc`
and `boundaryExpiresUtc` (exact UTC seconds, 180 seconds apart) to the
nonterminal receipt. It contains neither a storage version nor a deletion
or final absence result. The bounded foreground readiness step waits at
most 90 seconds, validates the latch and exact receipt with at least
30 seconds remaining, then the existing pinned artifact action uploads only
the redacted marker. The final foreground step independently reopens the
same marker and holds only until its fixed deadline. The writer is a
[managed background step](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idstepsbackground),
not a detached shell process. The workflow uses the documented implicit
wait-all behavior. Prior native job
[161862796396](https://github.com/niobium-nz/intelliman/actions/runs/52334812756/job/161862796396)
reported runner 2.338.2; that version's
[StepsRunner](https://github.com/actions/runner/blob/v2.338.2/src/Runner.Worker/StepsRunner.cs)
and [background coordinator](https://github.com/actions/runner/blob/v2.338.2/src/Runner.Worker/BackgroundStepCoordinator.cs)
support the managed step and job cancellation token. Future actual
qualification must independently establish the exact runner/workflow
support and native state; a local test cannot do so.

Neither writer nor foreground requests cancellation. A separately scoped
native exercise must independently identify the just-dispatched exact
first-attempt protected TEST writer, its unique source/run/job, expected
actor and exclusive fixture lane. Before the marker expires, verify the
completed artifact's native association, exact ZIP digest and sole
canonical nonterminal receipt, the successful readiness and upload steps,
and both the exact background writer and the foreground cancellation
window in progress. A title, stale marker, queued step or ambiguous run
does not qualify. Use only the existing authorized normal native
[cancellation operation](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-cancellation)
for that single exact run; no forced cancellation, repeat, unrelated
workflow or new permission. A native cancellation request is not proof
of terminal cancellation or cleanup. Verify the actual cancelled run and
job, exact step state, original marker and terminal chronology. If the
boundary expires or any native evidence is unconfirmed, do not cancel or
repeat the writer.

The writer's existing signal handler propagates native interruption through
its existing conditional cleanup scope. If no signal arrives before the
monotonic deadline, the writer fails and attempts the same conditional
cleanup. The foreground likewise times out and fails. A native runner may
interrupt even this cleanup, so the pre-cancellation marker is not proof
of a deletion or of absence. Separately inspect the exact terminal origin
using the existing read-only contract. If the current exact body is
retained, a separately scoped reconciliation can conditionally delete
only that current version, then a separate final read-only inspection
must establish absence. If already absent, record only that observation;
do not infer a successful deletion or original-version continuity. An
unconfirmed body, deletion or terminal state never authorizes a repeat.

The [fictional cancellation regression](../../scripts/ci/test_native_edge_fixture_cancel.py)
exercises the marker, timeout, original cleanup, and signalling of only a
private test child with an offline file-backed store. It does not cancel
a native runner. The actual first-attempt isolated TEST sequence on
[`23574345`](https://github.com/niobium-nz/intelliman/commit/23574345cc4bba78c7d07f1a434edb352f4edf63)
used the reviewed [#292](https://github.com/niobium-nz/intelliman/pull/292)
boundary and passed independent live, terminal and absence verification.

| Operation | Native run | Exact observation |
| --- | --- | --- |
| `cancel-after-readback` | [52357112731](https://github.com/niobium-nz/intelliman/actions/runs/52357112731) | Accepted creation and exact version-bound first readback; one immutable partial marker, ready 18:22:26Z and expiry 18:25:26Z on 28 December UTC. |
| Normal native cancellation | Same sole job 161939349210 | One HTTP 202 at 18:24:24Z after exact live proof and 61 seconds remaining. Actual run/job both cancelled at 18:24:29Z; writer, foreground window and native wait-all cancelled, readiness/upload and post-job steps succeeded. |
| Separate `inspect` | [52358049761](https://github.com/niobium-nz/intelliman/actions/runs/52358049761) | Success; exact original fixture absent, `retainedFixtureVerified=false`, `conditionalDelete=NotRequested`, `reconciled=false`, `finalAbsent=true`. |

Native runner 2.338.2, the immutable origin ZIP (artifact 18074879971,
557 bytes) and separate absence ZIP (artifact 18077465554, 422 bytes)
were independently reopened and matched their native digests and exact
canonical log lines. See the [acceptance ledger](https://github.com/niobium-nz/intelliman/issues/178#issuecomment-8160229559).
This establishes genuine native cancellation after verified synthetic custody
and subsequent separate absence, not who removed the object, an accepted
origin DELETE, or original-version continuity. No reconciliation/delete
was necessary or requested after cancellation. Unrelated data,
representative deployed QA, messaging-provider/application-runtime
acceptance and the overall tracker remain distinct open requirements.
The supported offline sequence below uses this demonstrated native shape;
it does not generalize unobserved retained/reconcile cancellation paths.

### Reusable offline verification of a complete receipt sequence

The [sequence verifier](../../scripts/ci/edge_fixture_sequence.py) replaces
the repeated individual artifact and receipt checks for the same-source
storage scenario. It makes no GitHub, Azure, provider or filesystem write
request, acquires no credential, and grants no authority to delete or run
anything. Use a reviewed checkout of the identical fixture-body/receipt
contract; independently verify the native reviewed commit/tree and source
compatibility before checking a historical sequence. A different or
unconfirmed contract remains separate evidence.

First separately obtain authenticated native metadata for each distinct
observing run, its **latest** attempt, complete job and artifact lists and
the original bounded native log observations. Confirm the actual trusted
repository/actor, exact source pin and native workflow. Keep only the
fixed redacted receipt line and the count of exact process-exit-86 lines
from its job log, not raw logs, tokens, storage values or provider data.
Reopen each exact original artifact before its expiry. Supply one private
local JSON document of at most 256 KiB:

- Top-level `schema=1`, exact `source` and `tree` (full 40-character hashes),
  independently acquired `sourceCommit` (native Git commit with `sha` and
  `tree.sha`), expected numeric `repositoryId` and `expectedActorId`,
  `sequence` and `observations`.
- `sequence` is `normal` (run, inspect), `planned-interruption`
  (interrupt-after-readback, inspect), `own-process-loss`
  (abrupt-after-readback, inspect, reconcile, inspect), or the demonstrated
  `native-cancellation` (cancel-after-readback, inspect), exactly in
  that chronological order. Each observation has exactly `run` (native run
  metadata), `jobs` (complete native job response), `artifacts` (complete
  native artifact response), `archiveBase64` (the exact native ZIP bytes),
  `nativeLogReceipt` (one exact canonical ASCII JSON line without its
  timestamp or trailing newline) and `exit86Count` (exact occurrence count).
  Supply all canonical identity, status, timestamp, job/step and artifact
  association fields from the native responses; unrelated native metadata
  is ignored, not returned. Do not manufacture metadata or infer a missing
  observation from the title, actor, archive bytes or another run.
- Only the fourth mode requires one additional top-level
  `nativeCancellation` object with exactly `live` and `request`. The
  original three modes still accept only their original schema and emit
  the same aggregate. The `live` object has exactly `run`, `jobs`,
  `artifacts` (complete independently acquired live native metadata)
  and `remainingSecondsFloor` (the directly observed integer floor of
  seconds remaining at the live boundary check). This number bounds the
  check time within a second relative to the exact marker expiry; do not
  manufacture a more precise acquisition timestamp from it. Retain the
  same artifact ID, association, timestamps, size and digest as the
  subsequently verified terminal evidence. Both exact writer and hold
  must be live, readiness/upload complete and native wait-all/post steps
  pending at that observation. The demonstrated native step-name/number
  envelope (including pinned checkout/login, native wait-all and post
  steps) must match both terminal jobs and the live prefix; a changed
  runner/workflow step shape is separate evidence. The supplied origin
  terminal jobs include every step's `started_at` and `completed_at`
  fields; the matching live step times must be exact for completed and
  active steps. The known concurrent writer is bounded separately from
  readiness, upload, hold and native wait-all; the surrounding setup and
  post steps must retain their chronology. All four cancel-only steps
  must be skipped on the subsequent ordinary read-only inspection
  (the demonstrated skipped background row has a null start time).
  Its exact observation and artifact preservation must also be ordered.
- The `request` object contains only `run`, `job`, `artifact`,
  `source`, `repositoryId`, `actorId`, `workflowId`, `runAttempt=1`
  (the exact current admission guard's independently observed identity,
  not claimed server response fields), `httpStatus=202` (integer), `accepted=true`,
  `force=false`, `requestCount=1`, `startedUtc`, `completedUtc`
  (the actual independently retained ordinary request times normalized
  to UTC Z with up to six fractional digits), and
  `remainingSecondsFloor` from the immediate live admission guard.
  No credential, shell, token or raw provider response. Capture these
  facts independently during the one authorized action; do not derive
  an HTTP 202 or single request from the native conclusion alone. Both
  live and invocation evidence must leave at least 60 seconds before
  expiry; the later guard cannot report more remaining time than the
  earlier live sample. The exact request, terminal cancelled steps and separate
  later inspection must be ordered. GitHub step timestamps have
  second-level precision: a cancelled step may complete in the same
  reported UTC second as a fractional-second invocation. This is not
  proof of subsecond ordering, causal deletion, or authentication of a
  locally supplied receipt.

```sh
python3 -B scripts/ci/edge_fixture_sequence.py /private/local/fixture-sequence.json
```

The verifier requires first attempts on the exact same source, one completed
fixture job and one associated unexpired artifact per run, distinct
run/job/artifact IDs and non-overlapping job/run times in order, including
the preceding native terminal run's update time no later than the next
run's start. A later metadata update that cannot establish this order is
conservatively unconfirmed. The ZIP is bounded to 4096 bytes and must match
the native artifact's complete byte size and SHA-256. Check the demonstrated
single indexed, 2048-byte-bounded receipt member, ordinary central-directory
end record at exact EOF and no prefix or comment; refuse other archive
shapes. This is a bounded structural check and comparison to the independently
acquired native whole-byte digest, not a claim that every internal ZIP
encoding detail is canonical. The receipt must match the exact native log line. It verifies the existing strict `Observation` and the
stronger operation-specific result requirements (accepted rather than
uncertain deletion for the first three modes; exact genuine native
cancellation receipt shape and distinct read-only absence for the fourth).
The fourth mode requires both native run and job cancelled, the original
nonterminal marker, cancelled writer/window/wait-all before expiry, a
matching live snapshot and one supplied ordinary HTTP 202 receipt. It
never infers an accepted deletion from the later absence. Incomplete,
stale, mismatched, malformed or ambiguous data yields a fixed refusal,
not a partial positive output. Earlier expired but already verified
receipts remain historical evidence; do not rerun a fixture to replace an
expired artifact.

The output is a redacted sequence aggregate of exact source/run/job/artifact
identities and digests, with `suppliedNativeReceiptChainVerified=true` only
for a complete matching chain. It always leaves
`nativeAcquisitionIndependentlyVerified=false`: reading a local document
does not authenticate its acquisition, verify current main, or observe
current storage. A caller must independently verify those native inputs
and the reviewed source, as in the actual sequence above. The result
explicitly leaves current state, original-version continuity, true runner
cancellation independently verified, deployed QA, unrelated baseline,
provider/runtime and overall tracker acceptance false. Only the fourth
mode adds `receiptShowsNativeRunnerCancellation=true` and the redacted
`nativeCancellationEvidence` fields; these describe consistency of the
supplied chain, not independent native acquisition or authority. It also
sets `receiptShowsConditionalCurrentVersionDeleteAccepted=false`,
while the separate final absence remains true. The original
[fictional tests](../../scripts/ci/test_edge_fixture_sequence.py) and
[new cancellation-chain tests](../../scripts/ci/test_edge_fixture_cancellation_sequence.py)
check their supported sequences and refusal boundaries; actual native
evidence remains independently obtained and verified. A local verifier
cannot authorize or initiate a native cancellation.

### Scenario inventory and acceptance distinctions

| Scenario family | Existing reusable scope | Remaining distinction |
| --- | --- | --- |
| Isolated Edge handoff storage | Normal, planned interruption and controlled own-process loss with independently verified conditional cleanup/absence; one genuine native cancellation and subsequent separate read-only absence as above. | Origin deletion causation in the cancellation case, original-version continuity, unrelated and representative QA baseline. |
| Current application outbox, retry, replay, dashboard, notices, group administration and scripted preprocessing | Ordinary/optional source verification and the runtime/reader fixture receipts described above. | In-process fictional transport is not actual deployed runtime, provider or baseline evidence. |
| Historical group administration and replay | [Pinned historical Table verification](../../.github/workflows/verify-historical-table-fixtures.yml), offline reproduction. | The historical native receipt is distinct from a new QA or provider run. |
| Historical target retry | [Pinned historical retry verification](../../.github/workflows/verify-historical-target-retry-fixture.yml), offline provider only. | No actual target or new runtime qualification. |
| Historical scripted preprocessing | [Pinned historical preprocessing verification](../../.github/workflows/verify-preprocessor-fixture.yml), offline source/model. | No actual paid provider, mixed deployed product or new native scope. |
| Historical notices | [Historical fixture evidence](reusable-fixture-proof.md) and the current in-process tests. | The withdrawn native notice foundation is not a permitted new fixture; the ordinary notice store has no synthetic-partition deletion contract. |

Keep these scopes separated. The sequence verifier applies only to the
existing Edge handoff storage receipt protocol. It is not a general
historical model verifier, new scenario runner, new workflow permission,
or approval for an external operation.

### Earlier storage results

Fictional regressions check the exact path and body, lost-create/delete
readback and cleanup, untouched foreign/preexisting records, exact terminal
fixture reconciliation and interruption handling. Actual hosted
[normal fixture 51766059915](https://github.com/niobium-nz/intelliman/actions/runs/51766059915)
reported exact synthetic two-profile readback and final absence. The old
`createdReopenedAndDeleted` field could not distinguish accepted deletion
from an already absent fixture or a lost reply. It has been retired.
The `interrupt-after-readback` mode
deliberately enters the same cleanup after a checked create and readback:
[51784250949](https://github.com/niobium-nz/intelliman/actions/runs/51784250949)
passed, with separate read-only terminal-run
[inspection 51784387550](https://github.com/niobium-nz/intelliman/actions/runs/51784387550)
also confirming absence. This is a controlled exception, not proof of an
uncontrolled runner kill. The earlier real queue/storage/AI synthetic
acceptance receipts remain distinct (not replaced by this no-provider
handoff fixture).


## Retained hosted session-notice fixture preview

The following sections preserve historical diagnostics. The separate
notice-fixture foundation was withdrawn. These procedures do not qualify
the current application or authorize another resource or permission.

**Verify isolated Intelliman fixture proof** now has an optional
`preview_native` flag on the manual `notice-hosted` scenario. Its ordinary
push/manual offline behavior is unchanged. The same workflow first reopens
the historically reviewed public fixture source, exact SDK and raw package
hashes, reruns its offline proof, compiles and verifies the exact four-create
model, and retains the model/hash receipt. Only first-attempt protected main
manual runs with the new flag use the existing TEST OIDC identity. The next
job reopens the same-run artifact, checks source, historical pin, package
count and compiled model bytes, reruns the exact model verifier, derives a
run-specific nonce without operator input, and runs Azure provider validation
and a full read-only what-if. Success allows exactly one new isolated Table,
one UAMI, one role scoped to that precise Table and one manual Consumption Job,
with no other changes. A different grant scope, existing target, missing
create, different source or nonfinal result is not an acceptance.

The preview does not submit any deployment, create a role, start a job or
contact a provider; it cannot replace the previously retained actual
[hosted notice receipt](../../scripts/direct/notice-hosted-fixture/actual-test-receipt.md).
The actual four-resource create/one-execution/verified-cleanup lifecycle and
closed-run reconciliation are a separate follow-on, not silently enabled by
the preview flag.


### Full native lifecycle and protected workflow (source qualification)

The new pure lifecycle verifier and in-memory regression driver are deliberately
independent of the protected preview workflow's actual ARM identity. They bind
the four exact create IDs from the independently checked what-if, Table-only
role and UAMI client/principal/tenant, immutable image and original startup
script, fixed manual one-execution limits and no other environment, registry,
secret, storage, queue, provider or runtime. The execution must independently
match list and point readback, exact template, one fresh start, terminal state
and at least a real minute of elapsed time for a successful assertion result.
Azure's [2025-07-01 job execution list](https://learn.microsoft.com/en-us/rest/api/resource-manager/containerapps/jobs-executions/list?view=rest-resource-manager-containerapps-2025-07-01)
and [point read](https://learn.microsoft.com/en-us/rest/api/resource-manager/containerapps/job-execution/job-execution?view=rest-resource-manager-containerapps-2025-07-01)
may omit the redundant ID in example JSON; the protected adapter must instead
derive each exact point path from the single verified originating job/name.
If the service provides an ID it must also match.

The fictional lifecycle tests cover immutable private intent-before-write,
lost deployment/start responses (no restart), created-before-start
interruption, incomplete/foreign create refusal, exact one terminal point
readback, old/fast/unknown execution refusal, dependency-ordered verified
cleanup, missing response and read-only reconciliation. A terminated original
workflow can recover a lost complete-creation receipt only after independent
readback of exact deployment outputs and all four resources. Partial or
unverified creation, active job, or unknown deletion remains explicitly
unconfirmed; a routine inspection cannot mutate anything. A later cleanup
attempt never blindly repeats an unknown delete; verified actual absence lets
reconciliation proceed to the next exact owned resource.

The concrete protected adapter now accepts only exact same-source run or
interrupt-after-readback, and a separate original-run inspect or reconcile.
On protected main, select the notice-hosted scenario and desired native_operation.
No local checkout, script command, development machine or copied credential
is involved. Preview submits only provider validation and what-if; run repeats
that admission, verifies the original stopped TEST fleet, empty queues and
ownership metadata, and journals exact immutable intent in the existing private
TEST handoff container. It submits the exact four-resource incremental
deployment once, verifies each resource and the new identity's single Table
grant, waits for role propagation, and starts the verified job once without
overrides. Success requires independent list/point terminal metadata, the
immutable fixture's real physical assertion exit, dependency-ordered exact
cleanup, absence and unchanged initial standby metadata. The controlled
interruption instead creates and verifies the four resources, never starts
the job, and enters the same cleanup.

For a terminal originating run, enter its exact workflow run ID for inspect
(read-only) or reconcile. Authenticated GitHub metadata must prove its original
protected main dispatch and unchanged lifecycle source. The original artifact
and private journal establish identity; the controller cannot use a different
run, delete a foreign resource or blindly repeat a start/delete. Retain the
private journal and ARM deployment history, even after all four fixture
resources are independently absent. These repository changes and fictional
wire/driver tests are source qualification only: the new protected Azure
lifecycle has not yet been run or accepted. The earlier actual historical
notice proof remains distinct. Do not treat fictional success as actual native
execution or alter unrelated identities, resources or runtime to shortcut it.

## Historical preprocessing custody reproduction

**Verify isolated historical preprocessing fixture** is a separate
source-only workflow for retained #26 evidence. It runs only on changes
to that fixed workflow/helper or by a manual dispatch with no operator
inputs. It reopens the exact public application, Niobium framework,
Niobium.AI, native model and historical management verifier commits and
trees from the existing [actual isolated preprocessing receipt](../../scripts/direct/preprocess-fixture/management/actual-test-receipt.md).
The raw SHA256 source inventories (156/140/44 files) and 236 exact public
package archives are verified before the original pinned local flat-feed
restore helper runs. Network access is disabled for the nonroot build
and actual fictional Host/typed-callback self-test, using the original
isolated fake transport only. The real native harness is compiled but
never executed. The pinned Bicep 0.49.2 compiler must reproduce the
historical exact compiled ARM hash, and the historical 25-create model
and synthetic management readback verifier run in the same no-network
boundary.

The aggregate receipt distinguishes historical product composition,
static exact native model, and real-mode compilation from actual Azure
execution. It contains only public source/model hashes and no private
identity, payload/session, account, provider key, or operational data.
The original retained real Basic/Dapr/Table/Blob scripted-model result
remains distinct; this new workflow does not create any namespace,
Table, container, identity, grant, job, queue or provider call. A new
actual 25-resource native lifecycle needs a separately scoped exact
owned-resource admission and cleanup contract rather than silently
submitting the old management scripts.

## Historical group-admin and replay custody verification

The source-only **Verify isolated historical group-admin and replay
fixtures** workflow reconstructs, without Azure deployment, the
original exact public group-admin fixture (source `135ec4c7`, tree
`008b3eaa`) and corrected replay custody fixture (source `2462494b`, tree
`b656bab9`). The original actual scoped native receipts are
[group-admin](https://github.com/niobium-nz/intelliman/blob/e6a05872698eea1be8ba19513f24fe580bd3e772/docs/development/group-admin-native-actual-proof.md)
and [replay custody](https://github.com/niobium-nz/intelliman/blob/1bf5c875585baa56412a43c533e0be58ac43b202/docs/development/replay-native-custody-actual-proof.md).
Those previous actual Table runs and exact cleanup are separately
recorded, not newly repeated by this workflow.

Both scenarios check the exact pinned historical Git objects, 138
original public raw packages, four unchanged lockfiles, repository
signature for WAHA 5.0.122, original fail-closed public NuGet audit and
the exact standard .NET SDK and Bicep binary. Only public package and
audit metadata acquisition requires networking. Actual build, fictional
test execution and static model verification run as the nonroot runner
in separate loopback-only network namespaces with no GitHub/Azure/
provider credentials or actual-native fixture mode. The original
`job-start.sh` and actual-native test entrypoints are never executed.
The scenarios verify the exact four-/six-resource compiled historical
models and 1/2 scoped child Table grants respectively. A missing raw
package, stale signature, new audit refusal or model drift fails the
current verification rather than being treated as historical pass or
silently changing the original pins. Retained proof contains only the
public static model and aggregate fictional result, not an Azure
deployment or real provider/recipient operation.

The corresponding **Verify isolated historical target retry-policy
custody** workflow reopens the exact diagnostic source `fc0ca13f` and
static model `bec638bc`, associated with the
[previously successful actual isolated retry-policy receipt](https://github.com/niobium-nz/intelliman/blob/0855bbaf938b3bcd0a0a972ad5060fc14d7ddb2e/scripts/direct/target-retry-fixture/actual-test-diagnostic-receipt.md).
An independent public current signature/audit pass checks all 89 raw
locked packages and three consumed signed Niobium adapters before the
unmodified original historical offline helper runs. The original helper
retains its historical offline-cache/audit settings; it is not used as
the new audit authority. Actual builds and the exact three fictional
deferred/restarted/one-use-repair markers are reproduced with networking
disabled as a nonroot process; the actual-native harness is compiled
only, not executed. The four-create static model, one Table child grant
and exact historical zero-retry manual-job definition are checked
locally; no real broker, Dapr, Azure, provider or external message is
used, and this does not stand in for actual DLQ or recipient evidence.

### Exact protected preview refusal and diagnostic boundary

[Protected preview 51857755143](https://github.com/niobium-nz/intelliman/actions/runs/51857755143) passed the pinned offline fixture and native TEST group/storage checks but refused the exact four-create preview. No resource create, job start, role assignment or real provider action was requested. The original generic refusal could not establish the exact cause. The next preview records a fixed verification phase (scope, storage, consumption profile, provider validation/what-if, or exact four-create comparison), fixed Azure error-code categories where available, and bounded structural counts only. The same provider-validation/what-if code is now used by the eventual native run; the exact four-create and one table-scoped-grant criteria are unchanged. Do not proceed with a native run until a new exact protected preview passes. Missing or ambiguous evidence does not authorize writes.

The [corrected protected diagnostic preview 51860638685](https://github.com/niobium-nz/intelliman/actions/runs/51860638685) identified ARM provider validation, code `InvalidTemplateDeployment`, before what-if. It did not create or start anything. When the exact original CLI Provider validation refuses, the next version may perform one additional **diagnostic-only** ARM [Validate request](https://learn.microsoft.com/en-us/rest/api/resources/deployments/validate?view=rest-resources-2025-04-01) using the same immutable model, TEST scope/nonce and Provider validation level. The response is bounded, only structured error-code categories and fixed target/message classifications are emitted; raw response/identity/values are not. A 200 or 202 diagnostic cannot override the original refusal, initiate what-if, authorize a deployment or advance the fixture. This is a read-only means to distinguish ARM nested validation errors without operator-local diagnostics.

### Withdrawn separate notice-fixture foundation proposal

The proposed extra storage account and identity were withdrawn before any creation or grant. Its [model](../../scripts/direct/notice-fixture-foundation/README.md) and [reusable scenario](../../scripts/direct/notice-hosted-reusable/README.md) remain as historical source/fictional contract evidence. The two workflows now offer offline proof only, with no Azure login or native action. Do not execute the old design.

[#178](https://github.com/niobium-nz/intelliman/issues/178) must instead use representative QA deployment roles/configuration and actual normal permissions for any claimed acceptance. An isolated synthetic harness may exercise model and failure paths offline, but cannot qualify the real runtime. See the [parity audit](environment-parity-audit.md).
