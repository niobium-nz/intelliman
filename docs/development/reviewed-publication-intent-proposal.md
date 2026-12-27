# Proposal: reviewed native public-image intent (#175)

**Design only, not implemented or enabled.** The connected GitHub app can
read Actions evidence and create reviewed source PRs, but exposes no
`workflow_dispatch` operation. On 27 December 2026 the qualified public
optional Server image was blocked at authentication, not at build or PR
review. The existing workflow remains the only current publication
path. This proposal changes no workflow, permission, credential, pin,
release, account, route or runtime. Implementation and activation of a
new native trigger require separate review of the design and exact code.

## Scope and simpler alternative

The owner approved routine new Intelliman Server image publication to the
existing public `docker.io/niobiumnz/intelliman` repository without
per-publication confirmation. The existing [checked release
procedure](workflow-release-receipts.md) still requires exact native
CI, archive/receipt and anonymous pull proof. The existing publication
and deployment permission boundaries remain distinct.

The simpler solution is an existing official, properly authorized
GitHub Actions dispatch capability or the current manual
[Intelliman Server image workflow](../../.github/workflows/server-image.yml)
with `operation=publish` and the required adapter profile. That needs
no code change. A first-party connector extension exposing only the
normal Actions dispatch operation would also avoid maintaining a second
trigger; assess its exact repository/action permissions when available.
Do not introduce a separately managed PAT, extract credentials from a
session, create an Actions-write bridge or route around a denial.

If dispatch remains unavailable, use one **reviewed source request** and
a native post-CI lane in the same existing Server image publication
workflow. Prefer this over automatically publishing every successful
main build: an explicit request and its approval provide a narrow
auditable reason and avoid publication on unrelated updates.

## Proposed request and trust boundary

Reserve one fixed, bounded canonical file
`scripts/ci/public-image-release-request.json`. It does not exist yet.
Illustrative schema (fictional SHA and derived request ID):

```json
{
  "schema": 1,
  "sourceBeforeIntent": "1111111111111111111111111111111111111111",
  "profile": "optional",
  "requestId": "2222222222222222222222222222222222222222222222222222222222222222"
}
```

- Require the exact Git tree path and mode `100644` (regular,
  non-executable file), and a bounded regular non-symlink checkout
  file. Strictly parse canonical UTF-8 JSON with exact keys,
  duplicate-key refusal, fixed small size, bounded lower-hex IDs and a literal
  `ordinary` or `optional` profile; derive and verify `requestId` from
  an unambiguous versioned encoding of repository, pre-intent commit and
  profile. No registry URL, workflow command, credentials, actor,
  environment, account, route, arbitrary ref/path or runner argument.
- Make a dedicated feature PR that adds/replaces **only** that file.
  The request's source is the exact current accepted parent main.
  Require the documented independent exhaustive code/security review,
  eligible non-author formal approval, CI, and expected-head squash
  merge; changing base means refreshing the request and re-reviewing.
  This is a review of the source request, not a repeated owner registry
  permission prompt. An old request is not a permanent switch.
- Admission independently checks the exact new squash commit has one
  parent (the stated reviewed base), the sole file delta is the
  changed request, and Server inputs match that parent. Reject a
  missing/unchanged request or a mixed source/intent commit, even if
  native verification passed. The implementation PR enabling this lane
  must not contain a request, and cannot itself trigger publication.
  Before enabling a changed publication workflow or accepting the first
  intent, independently resolve any concurrent, pending, submitted or
  uncertain publication using the previous workflow version; it may
  not share the new concurrency group. Hold activation if exact
  earlier custody is incomplete. Do not infer absence from bounded,
  expired, truncated or deleted native history.
- Use native GitHub READ metadata to prove a unique same-repository
  merged PR into main for that squash commit. Reopen the exact PR
  comparison, verified base/merge-base, native review records and
  receipt, reviewer eligibility and reconciled objections/threads.
  Bind formal approval to the reviewed head; independently establish
  that the squash commit tree is the tested reviewed tree. Recover the
  historical comparison from the exact squash parent, approved review
  receipt base and verified merge base; do not substitute the PR's
  live base after merge or re-use an open-PR checker that assumes an
  unchanged live base. Reconcile late contradictory or dismissed
  review decisions and material prior objections; unknown provenance
  is a refusal. Reuse the existing strict review-receipt policies;
  do not treat a reviewer assignment, comment or protected ref alone
  as independent approval. Missing or contradictory metadata holds
  the request. The current
  native main rule is not a substitute for these application review
  gates. Any narrow read-only PR metadata permission needed by this job
  must be reviewed explicitly; no new mutation, identity or repository
  setting is proposed.

## Proposed native execution

1. Retain the current manual `workflow_dispatch` inputs and behavior.
   Add a separately guarded `workflow_run` lane for completion of
   **Intelliman verification** on main. Before loading source, require
   same repository ID/name and head repository, original native push
   event, head branch main, completed successful first attempt, exact
   origin CI ID, protected main ref and matching selected source SHA.
   Reopen the original run/jobs/artifact evidence rather than trust the
   incoming payload. Protected current main, workflow checkout source,
   trigger source and checked CI source must all be the same exact
   commit. No feature/fork refs, PR-origin artifacts, caches, or
   untrusted scripts. If current main changed, hold and requalify; no
   old request retry.
2. A credential-free admission job validates the request, exact merged
   PR and native CI above, then emits only bounded typed source,
   profile, request hash, PR and original run IDs. Normal main pushes
   without the exclusive request delta do not publish, even when the old
   request remains in the tree. Both lanes use the exact current
   first-attempt native verification and checked-image metadata bytes;
   actual role/isolated Direct relay image and archive checks still run
   independently in the publication build. No credentials in that job.
3. Serialize the *actual publish jobs* of both manual and intent
   lanes with the same publication concurrency group and
   `cancel-in-progress: false`; manual check-only work and
   intent-admission no-ops must not occupy or replace that group.
   GitHub's concurrency is not a durable queue or a registry transaction;
   a cancelled/superseded pending event is not publication evidence.
   Before admission and again inside that group immediately before the
   write, independently query complete bounded native publication,
   receipt and attempt metadata across both lanes, excluding the
   current exact native run/attempt itself. Queries must cover the
   eligible source lineage and previous attempts for the applicable
   build-input compatibility scope; a truncated/incomplete page is
   unconfirmed, not evidence of absence. A matching publication means
   an ancestor whose **reviewed Server build-input comparison matches**
   the candidate source, with independently proven same compile profile,
   exact native attempt, verified immutable digest/config and qualifying
   receipt. It does not mean equal source SHA or equal request ID.
   An intent-only squash changes the commit SHA without changing the
   Server inputs. A matching qualified compatible-ancestor publication
   is a verified no-op, including an earlier manual publication. An
   active/ambiguous or unresolved earlier possible publication with the
   same or unconfirmed profile on compatible/unconfirmed source custody
   must hold, including a fresh reviewed intent ID or distinct source SHA;
   never bypass it via a new request, event or fallback. A proven
   incompatible source/profile or an exact independently demonstrated
   no-write terminal result is different from an unavailable or
   ambiguous prior result. Verify exact native event type, unique
   eligible first attempt and current main again.
4. Inside the isolated publisher's own pre-push admission, before any
   registry credential use, independently repeat the native merged-PR
   and historical formal approval/objection ledger checks, exact
   request bytes/hash/source/profile/base/head/tree against immutable
   Git/PR state, current-main and origin-CI job/receipt/attempt
   qualification, and exact publisher/build job, native archive
   origin/size/hash and checked image identity. The earlier unprivileged
   job outputs are claims, not sufficient proof. Never load code,
   references or archive paths supplied by an untrusted workflow
   result. Retain and independently verify a small canonical native
   intent/custody artifact for the exact request or manual run, source,
   profile, native run/attempt, checked archive/hash and image ID.
   Bind original run/repository/source and artifact ID, bounded size,
   SHA256 and canonical bytes. Keep a bounded explicit native retention
   period (for example the existing 30-day receipt window); expiration
   is not proof of no write. Preserve original run evidence; this is
   a bounded write-ahead record, not a claim of successful registry
   write. If the job is interrupted after an ambiguous step, reconcile its exact
   original unique public tag and native receipt, never re-run the
   publish job or presume absence. Partial/unavailable evidence remains
   held. The current first-attempt/no-rerun rules must continue to apply.
   The final main check and registry push cannot be atomic. If main
   advances between them, preserve and reconcile the exact original
   source/tag result, treat it as historic or hold as needed, and do not
   claim it qualifies the new main, republish, delete or promote it.
5. The already-scoped public Docker Hub token remains confined to the
   existing publication job's push step. No new token, no
   `actions: write`, `contents: write`, OIDC, Azure, runtime or provider
   access. Reuse the checked local image and unique tag
   `poc-<source>-<run>-1`, verify existing public target identity,
   publish once, anonymously pull by immutable digest and compare
   exact installed image ID. Do not repurpose mutable/latest tags,
   upload unrelated files, broaden registry scope or auto-deploy.
6. Extend the immutable publication receipt with a versioned, actual
   native trigger discriminator and intent proof (exact intent file
   digest, original verified main CI, merged PR/comparison, request
   identity and publication run/attempt). Never label an intent-triggered
   run `workflow_dispatch` or fabricate an existing schema. Historic
   manual schema-1/2 receipts remain valid under their original manual
   event checks; new semantics explicitly qualify only the supported
   source-request native event. Scope updates to image-publication
   readers including `ci_checked_image_receipt.py`, `release_receipt.py`,
   `checked_release_pin.py`, `check_release.sh` and **Prepare immutable
   Server release record**. Preserve `hosted_release.py`'s separate
   installed-operator provenance and its exact native
   `install-hosted-operator.yml` `workflow_dispatch` check; this proposal
   must not broaden installation, operator-window or environment events.
   Validate actual publication event/run, canonical receipt,
   archive/digest and original request provenance, not just a successful
   workflow or tag name.
7. The automatic follow-up remains read-only: independently reopen
   native receipt and public immutable image identity, then generate
   a candidate existing five-field release-pin record. Candidate choice
   and any *new pin* still require the exact unexpired original
   publication receipt ZIP, digest and independent review; artifacts
   currently expire after 30 days. To prevent an already-reviewed
   intent-lane pin becoming dependent on an expiring artifact, that
   separate pin PR must also retain a fixed, bounded canonical durable
   provenance companion in Git (for example, an exact record under
   `scripts/ci/release-provenance/` addressed by source and publication
   run/attempt). It records the actual publication event, immutable
   source request identity/file hash, exact merged request PR,
   reviewed base/head/tree and native approval ID, original CI ID
   and attempt, verified original publication receipt/archive hashes,
   publication attempt and checked/anonymous-pulled image identities
   bound to the five-field pin. Review those exact two files only for
   the new lane and cross-check the live original receipt before its
   expiry; no auto-generated commit or main write. Historical manual
   pin/receipt formats and their existing one-record review and durable
   verification remain unchanged. Later deployment verification of an
   accepted intent-lane pin must compare the persisted proof against
   the immutable source request, authenticated merged PR/review and
   originating native run metadata, exact checked publisher/anonymous
   pull result, pin and public digest, without pretending the expired
   artifact can still be fetched. Missing or mismatched required durable
   proof or native provenance refuses deployment; failure to preserve
   proof is not permission to widen event admission or repeat a push.
   Keep normal separate release-record review and application
   configuration/deployment gates. Do not deploy, pin, select a route,
   start any worker or trigger optional functionality automatically.

## Required independent verification before enabling

- Unit tests with realistic native API fixtures and actual parser/diff
  paths: valid intent and manual paths, wrong profile/schema/value type,
  extra/duplicate keys, wrong/dynamic path or repository, malformed
  hex/size/ID, stale base, unchanged/reused intent, mixed commit delta,
  non-squash or mismatched reviewed/proposed/merged tree.
- Native provenance tests: feature/fork/PR-triggered CI, wrong workflow,
  event/branch/repo/head/run/attempt, rerun or expired/missing/forged
  receipt, changed current main after source selection, partial/contradictory
  PR metadata, non-author eligibility/old-head/dismissed review and
  unresolved objections, incomplete thread comparison, late dismissed
  approval or contradiction between admission and pre-push, post-merge
  moving live PR base vs true historical squash-parent comparison,
  forged outputs from a previous job. No pub credential use or push
  from any refused request.
- Idempotence/failure tests: fresh intent ID and new squash SHA whose
  build inputs/profile have an exact compatible-ancestor manual or
  intent publication (no-op); new ID/SHA with unresolved predecessor
  in compatible/unconfirmed scope (held), current native run correctly
  excluded, independently proven no-write vs possibly submitted or
  unreadable result, truncated/incomplete/expired/deleted history,
  old-workflow concurrent/unresolved publication refusing activation,
  check/no-op not
  shadowing actual publisher concurrency; simultaneous manual/intent
  runs, duplicate completion, request already known, pre-push failure,
  lost/expired/mismatched native intent artifact/digest, main moving
  between final check and push, push
  success followed by missing readback/receipt, digest/image mismatch
  or ambiguous submission. Refusal/no-op must
  not contact the registry write endpoint or deploy; no re-publish of
  an uncertain attempt.
- Exercise ordinary/optional profiles, dependency and archive identity
  checks, versioned new receipt round-trip and strict historical manual
  receipt compatibility across all image-publication consumers; fresh
  candidate creation vs 30-day receipt expiry, legacy durable pin
  verification after artifact expiry, accepted new-lane pin with exact
  persisted companion after expiry, mismatch/missing companion or
  unavailable native proof refusing deployment. Verify installed-operator
  provenance still rejects non-dispatch events. Before enabling,
  run an authenticated read-only native Actions-token/API smoke of
  the exact required metadata endpoints and scoped permission set
  (including PR/review/thread data and artifact metadata). No registry
  secret, login/push, cloud or deployment involved. A missing capability
  stops the design; no wider token workaround. Verify actual runner
  permissions and job outputs; no credential in logs/artifacts, no
  extra access to secrets, no release/pin/environment mutation and no
  change to the manual route.
- Externally network-disabled/fictional registry transport for offline
  and hosted regression; exact independent exhaustive code and security
  review, current ordinary/optional native checks and merged-main CI.
  Verify that the implementation/docs-only merge and an ordinary
  non-request commit produce zero writes. After a separately enabled
  reviewed mechanism is authorized, one separately reviewed genuine
  request on exact qualified main can verify public tag/digest and
  receipt; keep installed TEST/PROD untouched. Source fixture or public
  receipt success is not deployment acceptance.

This proposal is a future trigger design only. Until intentionally
implemented, reviewed and enabled, use the existing approved
workflow-dispatch path; if authenticated dispatch is unavailable,
report that blocker instead of editing current workflows to simulate
it or using an unverified alternate credential.
