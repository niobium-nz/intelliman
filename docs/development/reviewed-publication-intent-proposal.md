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

- Strictly parse canonical UTF-8 JSON with exact keys, duplicate-key
  refusal, fixed small size, bounded lower-hex IDs and a literal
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
- Use native GitHub READ metadata to prove a unique same-repository
  merged PR into main for that squash commit. Reopen the exact PR
  comparison, verified base/merge-base, native review records and
  receipt, reviewer eligibility and reconciled objections/threads.
  Bind formal approval to the reviewed head; independently establish
  that the squash commit tree is the tested reviewed tree. Reuse the
  existing strict review-receipt policies; do not treat a reviewer
  assignment, comment or protected ref alone as independent approval.
  Missing or contradictory metadata holds the request. The current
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
3. Serialize both manual and intent lanes with the same publication
   concurrency group and `cancel-in-progress: false`. GitHub's
   concurrency is not a durable queue or a registry transaction; a
   cancelled/superseded pending event is not publication evidence.
   Before admission and again before the registry write, independently
   query complete bounded native publication/receipt/run metadata for
   matching sources/profiles and any earlier attempt for the request.
   A matching qualified publication means no additional push; an
   active/ambiguous attempt, uncertain source comparison, incomplete
   history/receipt or unknown publish outcome means hold, not fallback
   to an older run. Verify exact native event type, unique eligible
   first attempt and current main again.
4. Before any registry credential use, retain and independently verify
   a small canonical intent/custody receipt for the exact request or
   manual run, source, profile, native run/attempt, checked archive/hash
   and image ID. Preserve original run evidence; this is a bounded
   write-ahead record, not a claim of successful registry write. If
   the job is interrupted after an ambiguous step, reconcile its exact
   original unique public tag and native receipt, never re-run the
   publish job or presume absence. Partial/unavailable evidence remains
   held. The current first-attempt/no-rerun rules must continue to apply.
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
   source-request native event. Scope updates to existing readers
   including `ci_checked_image_receipt.py`, `release_receipt.py`,
   `checked_release_pin.py`, `check_release.sh`, `hosted_release.py`
   and **Prepare immutable Server release record**. Validate actual
   event/run, canonical receipt, archive/digest and original request
   provenance, not just a successful workflow or tag name.
7. The automatic follow-up remains read-only: independently reopen
   native receipt and public immutable image identity, then generate
   a candidate existing five-field release-pin record. Keep the normal
   separate independently reviewed release-record PR and application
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
  unresolved objections, incomplete thread comparison. No build or push
  from any refused request.
- Idempotence/failure tests: complete inventory with existing matching
  digest; simultaneous manual/intent runs, duplicate completion,
  request already known, incomplete inventory, pre-push failure, lost
  intent receipt, push success followed by missing readback/receipt,
  digest/image mismatch or ambiguous submission. Refusal/no-op must
  not contact the registry write endpoint or deploy; no re-publish of
  an uncertain attempt.
- Exercise ordinary/optional profiles, dependency and archive identity
  checks, versioned new receipt round-trip and strict historical manual
  receipt compatibility across all consumers. Verify actual runner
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
