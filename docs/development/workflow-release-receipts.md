# Checked Server release receipts and automatic record preparation (#175)

The supported release operation is still the [Intelliman Server image workflow](../../.github/workflows/server-image.yml), with `ordinary` or `optional` compile profile. A public publication must be separately authorized and dispatched on the accepted main source; a successful build or this read-only preparation never gives publication authorization. No change to that workflow's native publication guard. Never put a route, private credential, account or recipient in workflow inputs.

## Normal operator path

1. Review the intended source and normal hosted verification. When the specific public image release is authorized, dispatch the existing image workflow choosing `publish` and the compile profile; the current main source and native owner/protection rules apply. A check-only run makes no public image and no deployment record.
2. The workflow checks all three roles and isolated Direct relay, computes the tested raw archive digest, transfers that archive, verifies it and its exact image ID again before pushing one unique tag, then independently pulls the public immutable digest anonymously. It records exact main source, original run/attempt, compile profile, tested archive identity (raw SHA256 plus GitHub artifact ID/digest), checked and pulled image IDs and public distribution digest in one `publication-receipt-<attempt>` artifact. This is an immutable same-run evidence receipt, not a selected runtime configuration.
3. [Prepare immutable Server release record](../../.github/workflows/prepare-server-release-record.yml) automatically runs after a successful same-repository main image workflow. The job has Actions/contents read only, no Azure OIDC/secrets or deployment path. It verifies the exact native original run, build/publish/readback/receipt steps, one bounded receipt artifact, its downloaded ZIP SHA256 and canonical schema. It verifies the currently checked-out Server inputs still match the published source and the public exact tag/digest/config image identity, without running a container. Successful check-only input yields an explicit no-publication result.
4. The automatic job retains the prepared existing five-field deployment pin **with the compile profile** as `server-release-record-<original run>-<original attempt>`. Use it as candidate evidence for the existing authorized preview/stopped installation path. It does not change `direct-release.json`, `catalog-release.json`, deploy a worker, open an account, or select/activate a route. No manual transcription of source, image digest or run ID is needed to prepare this record; the existing selected manifest/promotion steps remain until further #175 work.

## Reconcile failures rather than re-publish

If the source workflow fails before publication, there is no successful public receipt. If it fails after the push (for example receipt artifact transfer), the unique public tag may exist; reconcile that exact original run/tag and anonymous digest identity before any further authorized release. Do not repeat a public push merely to create evidence. A stale or incompatible source, missing/expired artifact, duplicate or changed receipt, unsupported provider response, differing public tag or image ID, or incomplete run reports **unconfirmed**; no environment operation occurs. Artifacts are intentionally bounded and expire after 30 days; durable source/image/acceptance records must remain pinned in the reviewed deployment history. Existing pre-receipt publications retain their separately verified historical records, including the [optional image first publication](official-optional-adapter-integration.md#corrected-terminal-hosted-verification-and-actual-optional-image); do not invent newer artifact evidence for them.

Fixture tests cover exact receipt creation/normalization, wrong repo/event/source/run/attempt/profile/custody, wrong tag/digest/image ID, malformed/extra fields, check-only outcomes, exact original native step/receipt artifact selection, expired/duplicate receipt and bounded ZIP shape/digest. Future actual authorized publication plus automatic readback is required before claiming live end-to-end receipt automation. No production activation or added provider charges are part of source verification.

## Apply an already-published compatible record without typing identifiers

Run **Pin checked Server release**, choose the compile profile and `preview`
(or explicitly choose `pin`). It checks up to 30 recent successful protected
main image runs, verifies the real original build/publication/readback jobs and
exact bounded receipt archive, and independently verifies the public tag,
manifest digest and config ID. It selects only the newest compatible receipt
matching the chosen profile whose runtime source still matches the current
main tree. A missing/expired/ambiguous receipt is unconfirmed, not a reason to
repeat publication. `ordinary` selects only `direct-release.json`; `optional`
selects only `catalog-release.json`. Existing exact value is a verified no-op;
older run/attempt or non-descendant source is refused.

Preview has only Actions/contents read permission. An explicit pin operation
repeats the selection independently and compares the exact preview record hash,
checks unchanged current main, creates a commit with precisely one changed pin
file, verifies the compare and full blob readback, and performs one normal
non-force branch update. A platform denial or uncertain response is never
bypassed or retried. The job uses only the repository's native `GITHUB_TOKEN`,
which does not cause ordinary push-triggered workflows; after verified main
readback it uses the [documented repository-dispatch exception](https://docs.github.com/en/actions/concepts/security/github_token#when-github_token-triggers-workflow-runs)
to request source verification for exactly that main SHA. This does not itself
prove the verification run passed, publish an image, perform Azure login or
deploy/activate any installation. Check the exact verification outcome before
using the separate authorized stopped-install workflow.

Actual checked-pin workflow [51782907555](https://github.com/niobium-nz/intelliman/actions/runs/51782907555)
successfully previewed and advanced only the optional release record to exact
main `d9487cf50d5ed662c114385e4cc102a213671d5d`; the
[repository-dispatch verification 51782972393](https://github.com/niobium-nz/intelliman/actions/runs/51782972393)
passed both complete profiles. No subsequent inventory workflow-run event was
observed for this token-created verification, unlike ordinary human/connector
pushes. GitHub documents the
[GITHUB_TOKEN recursion boundary and dispatch exception](https://docs.github.com/en/actions/concepts/security/github_token#when-github_token-triggers-workflow-runs).
Keep the exact metadata-only TEST inventory as a third job of the protected
checked-pin verification, after both real profiles succeeded and the same
main SHA remains current. Ordinary feature/main push inventories use their
original separate workflow. No added token, extra cloud role, mutable
publication, provider call, or deployment. Actual direct post-pin readback
requires a future eligible verified dispatch.
