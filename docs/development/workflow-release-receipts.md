# Checked Server release receipts and automatic record preparation (#175)

<a id="rule-release"></a>

<!-- rule:release -->
Use the standing approval for ordinary or optional Server images in docker.io/niobiumnz/intelliman. Check for an equivalent publication before dispatch. Require exact protected main, successful first-attempt CI, checked image receipt and the existing immutable-tag workflow. Verify digest, profile, run and attempt. Reconcile an uncertain push without repeating it. Submit the prepared pin through independent PR review. Keep registry changes, deployment and activation separate.
<!-- /rule -->

**Implementation**  [server-image.yml](../../.github/workflows/server-image.yml), [release_receipt.py](../../scripts/ci/release_receipt.py), [prepare-server-release-record.yml](../../.github/workflows/prepare-server-release-record.yml), [pin-checked-server-release.yml](../../.github/workflows/pin-checked-server-release.yml)

**Checks**  [test_ci_checked_image_receipt.py](../../scripts/ci/test_ci_checked_image_receipt.py), [test_release_receipt.py](../../scripts/ci/test_release_receipt.py), [test_checked_release_pin.py](../../scripts/ci/test_checked_release_pin.py), [test_release_freshness.py](../../scripts/ci/test_release_freshness.py)

The supported release operation is still the [Intelliman Server image workflow](../../.github/workflows/server-image.yml), with `ordinary` or `optional` compile profile. The [27 December owner decision](../06_Decisions_and_Conversation_Context.md#16-standing-approval-for-public-docker-hub-images-on-27-december-2026-nzdt) provides standing approval for routine new images in the existing public `docker.io/niobiumnz/intelliman` repository through this workflow. Do not request another owner approval for this bounded publication. A successful build is evidence, not by itself a publication decision or permission to widen scope. The native publication guard now requires protected main; the temporary direct-main exception has been withdrawn. Never put a route, private credential, account or recipient in workflow inputs.

## Normal operator path

1. Review the intended source and its exact successful first-attempt main verification, including the retained checked CI image receipt. Inspect the existing bounded publication inventory for a suitable matching checked release and any outstanding or ambiguous attempt before dispatching. Under the standing owner decision, when a new image is needed, dispatch the existing workflow once choosing `publish` and the desired compile profile; recheck current main and obey native protection/access rules. Neither changing main between qualification and dispatch nor a stale receipt authorizes publication of the old or newly moved source. Requalify exact current main instead. A check-only run makes no public image and no deployment record.
2. The workflow checks all three roles and isolated Direct relay, computes the tested raw archive digest, transfers that archive, verifies it and its exact image ID again before pushing one unique tag, then independently pulls the public immutable digest anonymously. The publish job itself is first-attempt only; immediately before login/push, it independently verifies the current protected main SHA, exact original native build/attempt and artifact custody, tag/profile, image ID and prior source qualification. A failed/single-job rerun cannot reuse successful earlier build outputs to repeat an uncertain registry write. The recheck and public push are separate systems, not an atomic branch lock; a stopped/ambiguous publication is reconciled by its exact original run and tag, not retried. It records exact main source, original run/attempt, compile profile, tested archive identity (raw SHA256 plus GitHub artifact ID/digest), checked and pulled image IDs and public distribution digest in one `publication-receipt-<attempt>` artifact. This is an immutable same-run evidence receipt, not a selected runtime configuration.
3. [Prepare immutable Server release record](../../.github/workflows/prepare-server-release-record.yml) automatically runs after a successful same-repository main image workflow. The job has Actions/contents read only, no Azure OIDC/secrets or deployment path. It verifies the exact native original run, build/publish/readback/receipt steps, one bounded receipt artifact, its downloaded ZIP SHA256 and canonical schema. It verifies the currently checked-out Server inputs still match the published source and the public exact tag/digest/config image identity, without running a container. Successful check-only input yields an explicit no-publication result.
4. The automatic job retains the prepared existing five-field deployment pin **with the compile profile** as `server-release-record-<original run>-<original attempt>`. Use it as candidate evidence for the existing authorized preview/stopped installation path. It does not change `direct-release.json`, `catalog-release.json`, deploy a worker, open an account, or select/activate a route. No manual transcription of source, image digest or run ID is needed. The implementation agent prepares the exact release-record PR described below, with no operator script.

The standing approval is for the existing image publication only: no registry
credential/access setting, release pin, TEST/PROD deployment, account, route,
provider call, membership operation or activation is authorized by publication.
Keep ordinary release-record review and all native environment gates unchanged.

## Reconcile failures rather than re-publish

If the source workflow fails before publication, there is no successful public receipt. If it fails after the push (for example receipt artifact transfer), the unique public tag may exist; reconcile that exact original run/tag and anonymous digest identity before any further authorized release. Do not repeat a public push merely to create evidence. A stale or incompatible source, missing/expired artifact, duplicate or changed receipt, unsupported provider response, differing public tag or image ID, or incomplete run reports **unconfirmed**; no environment operation occurs. Artifacts are intentionally bounded and expire after 30 days; durable source/image/acceptance records must remain pinned in the reviewed deployment history. Existing pre-receipt publications retain their separately verified historical records, including the [optional image first publication](official-optional-adapter-integration.md#corrected-terminal-hosted-verification-and-actual-optional-image); do not invent newer artifact evidence for them.

Fixture tests cover exact receipt creation/normalization, wrong repo/event/source/run/attempt/profile/custody, wrong tag/digest/image ID, malformed/extra fields, check-only outcomes, exact original native step/receipt artifact selection, expired/duplicate receipt and bounded ZIP shape/digest. That source verification alone required future actual authorized publication plus automatic readback before claiming live end-to-end receipt automation. No production activation or added provider charges are part of source verification.

## Prepare and review an already-published compatible record

The automatic artifact is the normal preparation path. If an independently
fresh proposal is needed, use **Prepare checked Server release pin** with a
compile profile and optionally the exact originating run/source pair.
It checks up to 30 recent successful main image runs, verifies the original
native build/publication/readback jobs and exact bounded receipt archive,
and independently verifies the public tag, manifest digest and image
config ID. It selects only the newest compatible receipt for the profile
whose runtime source matches current main and refuses an origin mismatch,
downgrade or stale base. An exact existing value is a verified no-op.
Missing or expired evidence is unconfirmed, not a reason to republish.

The proposal is a read-only job with Actions/contents read permission. It
retains a bounded artifact with exact base, target record path, profile,
normalized record and digest. `ordinary` proposes only
`scripts/ci/direct-release.json`; `optional` proposes only
`scripts/ci/catalog-release.json` when the workflow's `target` is `legacy`
(the default, unchanged existing five-field schema). The implementation agent submits the
exact changed record through the [normal PR and independent review](../pr-approval-handoff.md).
An actual independent reviewer checks the origin, record digest, exact
base and single-file change, with all required hosted checks green before
the expected-head squash merge. Verify resulting ordinary main push CI;
the existing ordinary push-triggered TEST inventory provides metadata-only
readback. The operator does not run scripts, transcribe IDs, or select
the record. No direct-main update, automatic PR approval, repository
settings change, Azure mutation or deployment.

### Independent on-prem message monitor records

After the independent queue contract is available in the successfully
qualified protected Server source, the same read-only workflow can prepare
a proposal for `target=monitor-test` or `target=monitor-prod`. This is a
role and environment selection, separate from the existing `ordinary` or
`optional` build profiles. Both role stages can use compatible checked
images, but selecting or changing a legacy sender/catalog record never
selects or changes a monitor's record.

Each target is restricted to its own record
(`scripts/ci/monitor-release-test.json` or
`scripts/ci/monitor-release-prod.json`). The first proposal requires genuine
absence in the exact protected Git tree, selected Git index and working
checkout; an unreadable, ambiguous, symlinked, non-regular, dirty, untracked,
staged-only, conflicted or malformed local record
is not first-record authority. An existing monitor record must match the
exact tracked bytes and the same role, environment and queue contract. The
same first-attempt checked publication, compatible Server source, verified
receipt and independently read public distribution digest/config image ID
remain mandatory. A different selection must be newer by the existing
same-record source lineage (original Git commit objects without replacement
refs) and run ordering checks. The historical
`legacy` path and its proposal schema are unchanged.

The monitor proposal uses schema 2, sets `role=monitor`,
`environment=TEST` or `PROD`, and `queueContract=SourcePublicationV3` in
the normalized release record, and retains its exact reviewed path and
digest. It separately reports `currentRecordPresent`, and either the prior
normalized record digest or null for proven absence. A first record is
always a change; identical existing content is a no-op. The proposal has
`activation=false` and `repositoryMutation=false`. It does not create a
record in Git, install a monitor, select actual sender settings, prove
provider access or qualify native role operation. A normal independently
reviewed single-role release-record PR plus its exact native CI is still
required before the monitor stager can use a real record. No sender,
other-environment or generic legacy fallback is permitted. The separate
sender-only release and installation evidence remains its own procedure.
No actual monitor record is added by this source change.

## When stopped preparation refuses the pin

The ordinary and catalog preparation paths compare the pinned source to the selected
commit before checking the publication. A refusal appears in the workflow annotations. A **changed** result means the pinned source
is an ancestor but its reviewed Server build inputs differ. The agent checks for a
matching qualified publication first. If none exists, the standing image publication
approval covers a new compatible candidate; its exact record must still be accepted
through the independent PR process before preparation can resume. Never edit a digest to silence the check or repeat an uncertain install.

**Cannot verify** means the comparison itself is unavailable (for example, missing
history or a source outside the selected lineage). Reconcile the source and full
checkout first; this is not evidence the publisher needs to rebuild. AppHost-only
and documentation changes may pass this comparison, but the publication receipt,
digest and every later environment gate still apply. No account, route, activation,
or deployment is authorized by the comparison.

The checked-pin selector also distinguishes an unverified comparison from a
bounded list where all candidate sources have changed Server inputs. It stops
immediately on an unverified comparison instead of silently trying an older
candidate. A source-compatible workflow run is not proof it published a valid
receipt for the requested profile; unrelated receipt or registry failures remain
generic refusals. The separate promotion orchestrator retains its generic stop
and checkpoint-reconciliation instructions on failure.

## Historical receipts (retired direct-pin process)

Under the former temporary process, actual checked-pin workflow
[51782907555](https://github.com/niobium-nz/intelliman/actions/runs/51782907555)
advanced only the optional release record to exact main
`d9487cf50d5ed662c114385e4cc102a213671d5d`. Its
[repository-dispatch verification 51782972393](https://github.com/niobium-nz/intelliman/actions/runs/51782972393)
passed both complete profiles. No subsequent inventory event was observed
at that time for token-created verification, consistent with GitHub's
[GITHUB_TOKEN recursion boundary](https://docs.github.com/en/actions/concepts/security/github_token#when-github_token-triggers-workflow-runs).
The older direct pin, dedicated repository-dispatch CI trigger and
direct post-pin inventory lane are retired under the restored review
process. Historical checked receipts remain readable, not a route for
new direct-main updates or competing CI events.

## Actual reviewed optional publication and pin (27 December 2026 NZDT)

The existing manually dispatched, first-attempt protected-main optional
[publication run 52076110587](https://github.com/niobium-nz/intelliman/actions/runs/52076110587)
published exact source `43919e2e68582725e3c5e3e7f5d0ddb8638ed6af`, immutable
`docker.io/niobiumnz/intelliman@sha256:46e52bf2922a65ebfca747cacd18e3a2a20b288dd76ad5467c42873b3e89154e`.
Native automatic record preparation supplied the candidate; [#245](https://github.com/niobium-nz/intelliman/pull/245)
independently verified actual publication/candidate/CI receipts and selected
only the optional catalog pin through the protected reviewed source process.
The exact source pin merged at `d009a79bb43b528b512846b7a0885bf2fa5583a8`.
The subsequent fixed historical native metadata qualification
[52105843660](https://github.com/niobium-nz/intelliman/actions/runs/52105843660)
also verified that historical source/review/CI receipt. This proves the
described publication-and-record mechanism for that exact candidate, not
that it is installed on either TEST or PROD. Before any stopped upgrade,
requalify current source compatibility, current native operation receipts
and authority; do not duplicate a suitable existing publication.


### Independent Azure WhatsApp sender records

The same read-only proposal can select `sender-test` or `sender-prod`.
Both require the optional build profile and exact paired originating run and
source. The selected newest eligible checked publication must match that
origin, be a first attempt, and match the current protected Server inputs.
Its exact original source and current source must declare the same single
unconditional independent-publication label. Other same-document ContainerLabel
items must have one distinct fixed literal selector; wildcard, ambiguous list,
property/item/metadata expression and implicit operations are unconfirmed
([MSBuild item syntax](https://learn.microsoft.com/en-us/visualstudio/msbuild/item-element-msbuild)).
That is a source declaration,
not proof of evaluated image configuration, actual running capability or
installed state. The existing authenticated release receipt and immutable
public manifest/config digest checks remain required.

The only respective record paths are `scripts/ci/sender-release-test.json`
and `scripts/ci/sender-release-prod.json`, with `role="sender"`, exact
environment, `queueContract="SourcePublicationV3"` and original five release
fields. Neither record is introduced by this verification source; no
historical catalog, Direct or monitor pin is changed or a fallback. The
same fixed-path exact Git HEAD/index/held-file custody and original history
checks apply, with canonical bytes required for a present sender record.
A future ordinary proposal is a public record artifact only; a reviewed
exact single-role record PR remains separate. No private account, recipient,
queue or Azure operation is performed. The sender-only supplied-model
check ties its chosen public image digest to the actual compiled parameter
shape; it does not acquire or authenticate a protected pin, secret values,
actual state or sender authority. Actual independent stopped preview and
installation remain separate qualified operations.
