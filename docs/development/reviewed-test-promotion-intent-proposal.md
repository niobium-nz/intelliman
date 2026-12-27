# Proposal: connector-reviewed stopped TEST promotion intent (IM-111 / #175)

> **Inactive proposal.** [Qualify read-only native workflow metadata](reviewed-test-promotion-native-smoke-plan.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

**Source-only rehearsal, not an enabled trigger or operational request.** The later [separate read-only preview and reconciliation proposal](reviewed-test-preview-reconciliation.md) is the preparatory no-login path; it does not enable this mutating-operation lane. On
27 December 2026 the approved stopped TEST upgrade was blocked by recurrent
interactive GitHub sign-in/session loss. The connected GitHub app supports
reviewed source PRs, native Actions evidence and existing-run reruns, but
does not expose a new workflow dispatch. The current [hosted promotion
workflow](../../.github/workflows/promote-stopped-hosted-operator.yml)
still admits only its existing first-attempt protected-main manual operation;
rerun, branch update, comment, label or existing automatic inventory is
not a substitute for that dispatch. No current request, GitHub Actions
workflow, pin, Azure identity, runtime or permission is changed here.

## Recommended route and explicit authority

Prefer an official connected GitHub operation that exposes the normal,
properly authorized first-attempt dispatch. That solves the access issue
with no second trigger. Reusing a read-only API, existing run's rerun, user
session token, independently scoped personal token, generic POST bridge,
credential store or ephemeral browser login is not a durable equivalent.

If the first-party capability remains absent, use an independently reviewed,
single-file intent PR via the existing connected GitHub source/review tools.
A future guarded post-CI lane **inside the same existing hosted operator
promotion workflow** would consume it after protected-main squash and
successful exact-main CI. Prefer a fixed lane over a general workflow
launcher, arbitrary issue-comment commands, persistent action switches or
automatic installation on each main push. Reuse the existing coordinator
and unchanged child workflows, OIDC environment controls and no-send
verification path rather than wire a new cloud/deployment identity.

This is separate from the retained historical public image publication
intent proposal [#244](https://github.com/niobium-nz/intelliman/pull/244).
Publication is covered by its existing standing approval, not deployment.
That draft was retired without merging after the existing native manual
publication succeeded; its reviewed source branch remains retained. The
owner subsequently granted [standing isolated TEST operations approval](../06_Decisions_and_Conversation_Context.md#17-standing-approval-for-isolated-test-operations-on-27-december-2026-nzdt).
Necessary isolated TEST upgrades, restarts/stops, configuration and
synthetic operations do not require repetitive owner approval, including
the exact scoped stopped TEST promotion below. Qualify the exact new
source and pinned image and bind the one specific immutable request to
the current standing grant, operation and verification bounds. This
does not authorize an arbitrary unqualified source or any PROD operation, relax
native or independent source PR gates, or turn general TEST approval
into a generic Actions dispatch bridge. A new active lane still needs
separate explicit activation authorization, exact independently reviewed
implementation and controlled integration within the authorized scope.

Before enabling the lane, separately establish a machine-verifiable
native operation-authority record for the actual current standing owner
grant. Bind its authenticated owner or specifically owner-authorized
independently verified attestor, durable owner decision reference,
bounded TEST-only operation scope, version/digest and current delegation/
revocation custody. The normal independent PR code/security approval
or mere collaborator/reviewer eligibility alone is not an operation
grant; a label or self-asserted request field cannot establish or
broaden standing authority. Refuse if the owner attestation or precise
attestor delegation cannot be verified; no new role, grant or token is
proposed. The
exact immutable intent PR must bind the actual current grant/version,
historical base, reviewed head, request hash, optional record/image
digest, fixed TEST operation and one-operation custody. Reverify
grant scope, authentic eligible owner-authority and delegation evidence,
current decision/revocation or contradictory evidence, and the exact request independently
at admission and immediately before operation. A successor source/image
can qualify under the unchanged standing grant only if the exact
intent, review, native CI/preview, replay and stop gates pass. No new
per-run owner decision is required for the in-scope isolated TEST
operation. If authority or scope cannot be proven, refuse, not a
free-text claim, credential workaround or widened permission.

No automatic PROD promotion, real linked-account change or QR
enrollment, real external message/membership/source/destination/route
change, native Edge installation or other native host operation, paid
provider call, permission, secret or credential is authorized by the
isolated TEST grant. The proposed lane permits only
`test-install-and-verify` with fixed TEST environment: preview, exact stopped
install, existing linked-account group metadata check, independent
stopped/no-lease inspection, no-send/no-new-QR saved-link pause/restore
check and a separate independent final stopped/no-lease inspection.
No simple open/reconcile/activate/early-close operation is exposed.

## Single-file request and local rehearsal

Reserve one fixed regular path, `scripts/ci/stopped-test-promotion-request.json`;
it does not exist in this non-operative PR. Use a small, canonical JSON
document (fictional values, request ID must actually be derived):

```json
{
  "catalogRecordSha256": "1111111111111111111111111111111111111111111111111111111111111111",
  "image": "docker.io/niobiumnz/intelliman@sha256:2222222222222222222222222222222222222222222222222222222222222222",
  "operation": "test-install-and-verify",
  "requestId": "3333333333333333333333333333333333333333333333333333333333333333",
  "schema": 1,
  "sourceBeforeIntent": "4444444444444444444444444444444444444444",
  "targetEnvironment": "test"
}
```

The request contains no workflow, arbitrary command, runner, account,
provider, private reference, origin-run, destination, input URL, token or
other environment selector. Profile is always the existing optional
catalog record. Require an exact regular, non-executable Git tree entry,
a bounded 2 KiB blob, strict canonical UTF-8 JSON with duplicate/extra-key
refusal and exact typed fixed operations. Derive the request identity with
the fixed repository/domain and unambiguous canonical versioned encoding
of all other fields. This provides identity, not cryptographic authorization.
An independent operation request PR may add or replace that one file
only; the sole parent of the new squash must equal the reviewed main
base, the sole tree delta must be that file, and its exact bytes must bind
the previously reviewed immutable optional record. The publication source
must be an ancestor with unchanged reviewed Server inputs. A retained
old file on an unrelated push is not a request. Confirm the proposed
merge tree matches the actual immutable squash tree. An intent-only
squash changes source SHA, not Server inputs or catalog pin.

This PR introduces the deliberately offline local rehearsal
[`stopped_test_promotion_intent.py`](../../scripts/ci/stopped_test_promotion_intent.py)
and native CI-discoverable disposable Git fixtures. Run against local
fixture commits only:

```sh
python3 -B -m unittest discover -s scripts/ci -p test_stopped_test_promotion_intent.py
```

The command itself accepts two exact Git object IDs (claimed merged
commit and reviewed head), checks local full-history shape and image
record bytes, and emits a classification with
`dispatchAuthorized=false`, `nativeEvidenceVerified=false` and
`installedStateVerified=false`. It reads local immutable objects with
replace refs and legacy grafts disabled, explicit submodule-diff
comparison and no Git transport or inherited credentials;
it does not modify the worktree or call GitHub, network services or a
workflow. It cannot establish protected-main state, native PR identity,
actual reviews or CI, current installed state, prior-attempt custody
or action authority. Do not pass these offline outputs into an executing
workflow as admission evidence. It is a small independently testable
contract for a future native verifier, not an executing implementation.
Any later native caller requires separate review and must independently
prove all remaining boundaries below.

## Future native trigger and fail-closed gates

1. Retain the existing manual first-attempt route unchanged. A new
   `workflow_run` completion lane for the exact **Intelliman verification**
   workflow would first use credential-free validation plus only GitHub
   read permissions (`contents: read`, `actions: read`, narrow PR read
   only where verified necessary). Admit only the original successful
   completed main **push** event, first attempt, exact repository ID and
   head repository, exact workflow path/ID and source, event-origin
   CI ID and current protected main SHA. Reopen the actual native
   first-attempt run/jobs/checked-image receipt artifact and compare
   artifact size, digest, bounded bytes, source, native run/attempt and
   check names with the existing `ci_checked_image_receipt.py` proof.
   Branch/PR/feature/fork, rerun, stale or incomplete origin never
   qualifies. Checkout the exact trusted main SHA with full history,
   no persisted credentials and no candidate artifacts as code. If the
   newest eligible release differs from the already pinned optional
   record, refuse, not auto-publish or auto-pin. Recheck actual current
   protected main, exact checkout/merge/run/ref and record, and existing
   release compatibility and immutable public digest/identity proof.
   Absence of the one-file delta is a no-op; a candidate shape without
   exact proven authority is a refusal.

2. Reopen the unique authenticated merged PR into main for that squash.
   Require same repository, exact merged commit, verified historical
   squash parent as approved base, exact reviewed head, merge base,
   and verified sole request path and tested tree. The live PR base
   can point at newer main after merge; do not pass it to the existing
   open-PR review checker as though it were the historical base.
   Reuse the exact review receipt and objection-ledger checks from
   [normal PR approval](../pr-approval-handoff.md) using the historical
   comparison. Independently enforce the eligible non-author reviewer,
   native formal approval bound to exact tested SHA/base/merge-base,
   actual source CI, native required gates, full persisted review and
   objection/thread inventory, all material previous objections
   reconciled, no late contradictory/dismissed approval, and the exact
   authorized operation scope. Verify native reviewer eligibility;
   missing native endpoint or incomplete/ambiguous metadata refuses.
   Independently resolve any current/uncertain older manual operation
   and prove stopped/leaseless initial custody before enabling a
   changed trigger. No inference from expired/deleted artifacts or
   a bounded recent-history page.

3. Only the admitted **same original** native event may enter the
   existing coordinator's protected job. Before using its existing
   Actions-write token for fixed child dispatch, use read-only native
   evidence and repeat all PR/approval/operation-authority, origin-CI,
   commit/intent bytes, record and current-main checks inside the common
   serialization boundary. Type-check every datum; no upstream output
   or reviewed manifest claim substitutes for its authenticated origin.
   Recheck the current main and request/CI provenance immediately
   before initial preview and all existing exact child-source checks.
   Do not invent a synthetic manual event. Add a separately audited
   native intent entrypoint if/when activated, without widening the
   existing manual event check in the current code. Explicitly bind
   the new parent and reconciled historic parent to its real
   `workflow_run` or `workflow_dispatch` event. Never relax
   `install-hosted-operator.yml` and `onboarding-operator-window.yml`'s
   actual child `workflow_dispatch` boundaries. Pass only the typed
   existing `test-install-and-verify` sequence into shared orchestration:
   no origin override and no PROD stage. The new active entrypoint
   itself must have no route to the existing PROD operation selection.
   Child gates, exact returned native run IDs, required jobs/steps,
   existing protected TEST permissions and independent stop checks remain
   mandatory. The parent does not acquire Azure, registry or provider
   credentials, contents-write permission, or elevated repo/settings
   access. Do not add a generic Actions-write credential/bridge.

4. Serialize actual intent and manual promotion execution using the
   **existing** operator-promotion concurrency group with
   `cancel-in-progress: false`; no-op/admission jobs must not enter
   or replace its pending queue. Native concurrency alone is neither
   a durable queue nor exactly-once protection. Before the first
   child, verify complete native history for manual and intent-lane
   attempts sharing the same TEST operator resource, including direct
   install/window workflows outside the parent and scheduled maintenance
   that can affect that operator. The parent concurrency group does
   not cover every direct child or external operation; their existing
   TEST-services native concurrency, exact stage admission and stopped
   readbacks still apply. Before every next mutating child, recheck
   independently observed custody and hold on an intervening or uncertain
   conflicting operation. For each prior
   plausible execution, independently distinguish verified success
   (exact source-compatible/pin/image and still-established stopped
   custody can be a no-op), exact proven no-dispatch/no-write terminal
   result, known resolved operations, or active/unconfirmed/uncertain.
   A successful old SHA alone is not current acceptance. A fresh intent
   ID, new squash SHA or new image does not clear an ambiguous earlier
   attempt concerning the same resource. Hold if source compatibility,
   old-mode custody, the relevant attempt inventory or stopped/lease
   state is unknown, including absent/expired/deleted artifacts or
   incomplete/contradictory native history. Exclude only the exact
   current native parent/run/attempt from the prior-run list. Do not
   issue a second request to recover a lost response. Use independently
   proven exact read-only child reconciliation; never a substitute run.

5. Before **any** child dispatch, write and independently reopen a
   bounded native immutable write-ahead admission artifact (original
   native run/attempt/event, exact receipt/record/intent digest, PR,
   historical comparison, review and owner-authority reference,
   origin CI, fixed operation, initial stopped custody). Its exact
   artifact ID, size, digest, bytes and origin must be verified, within
   bounded explicit retention; it is evidence of intent, not execution.
   Preserve durable evidence on each native attempt and exact known
   child ID and final stopped receipt, with retention/loss handling
   specified before activation. Current parent end-of-run checkpoint
   alone is inadequate if an executing runner disappears beforehand.
   A lost write-ahead or response, canceled/stopped runner or unknown
   post-dispatch state blocks further operations until independently
   reconciled. Native records with expired evidence cannot silently
   admit a fresh request; require a durable separately reviewed
   reconciliation of original run and stopped-state custody. No new
   database, secret or automatic contents mutation is authorized by
   this proposal. Final main/ref check and child POST are not atomic;
   child exact-source admission refuses a changed main, and an unknown
   outcome remains held.

6. After the exact parent and child sequence, verify each original
   first-attempt native stage, exact TEST installed digest/revision,
   existing linked-account no-send/no-QR group proof,
   independent final zero replicas/no lease and no route changes,
   including failure paths. A known failed TEST window can trigger
   solely its existing independent read-only stopped inspection,
   not a repeat window, provider request or PROD. Unknown closure is
   a blocker and actual proof remains separate from source CI.

## Activation acceptance, still pending

- Independently review this design and all source rehearsal changes.
  Prove exact ordinary/optional native CI; normal feature/PR checks
  must run only the fictional source fixtures. Neither this PR nor
  its merge may create a request, enable a trigger or send a native
  operation. The merge remains explicitly separate from activation.
- Before any new native mutation lane, run a narrow authenticated
  [**read-only native Actions-token metadata smoke**](reviewed-test-promotion-native-smoke-plan.md) against the exact
  required GitHub run, artifact, merged PR, review/thread and reviewer
  eligibility endpoints. Confirm the repository permissions
  actually support them, exact origin event fields and retention
  semantics, with no secrets, Docker Hub mutation, cloud login or
  dispatch. The fixed historical sample subsequently passed the exact
  scoped native qualification, as recorded in the linked smoke plan.
  This does not qualify a new operation or request. A missing permission
  or inaccessible historical ledger
  is a blocker, not fallback to extracting credentials, granting a
  new broad token, trusting a PR label or bypassing protected gates.
- Implement exact native historical merged-PR/review/CI admission
  and both-lane custody checks with realistic API fixtures,
  replay/ambiguous and native event discriminator cases. Test missing,
  stale or mixed request, fork/PR/non-main/rerun/changed-main event,
  wrong or altered reviewed tree, late objections and dismissed
  reviewer, missing exact source/CI artifact, duplicate or changed
  intent ID with possible prior manual/intent execution, expired or
  lost write-ahead checkpoint, pending cancellation and main advancing
  after final admission. Verify actual dry-run native entrance and
  child dispatch adapter using fictional transport only, proving no
  token use/no write on refusal/no-op. Preserve old manual receipts
  and exact child parent source/event checks.
- Only after separate activation authorization and exact independent
  review/green checked source, enable the guarded lane **without an
  actual request**; prove actual native ordinary protected-main
  non-request completion does nothing. Then, for an exact TEST
  operation within the independently verified current standing grant, the fulfillment agent submits a
  one-file request through the normal connected GitHub PR workflow,
  without asking the owner to log in or copy input into GitHub. Review,
  merge and verify the real supported native post-CI entrance and
  actual stopped TEST receipts. If an earlier manual attempt is
  in-flight or uncertain, halt without a duplicate.
- Current operation remains unsubmitted: the browser session was not
  authenticated when checked, and no current source promotion run was
  present in the native inventory. The authoritative current release
  record and workflow remain unchanged by this proposal. Native
  admission and actual TEST installation are **not yet implemented or
  verified by the request rehearsal**.
