# Read-only native metadata smoke and diagnostic (IM-111 / #175)

<a id="rule-metadata"></a>

<!-- rule:metadata -->
Keep the fixed historical metadata check read-only. Verify the exact original PR comparison, review, source and CI receipt. Keep connector intent and preview proposals non-operative. Distinguish native metadata availability from a returned workflow run ID, operation authorization and installed evidence. A new executing trigger requires explicit activation authority and independent review.
<!-- /rule -->

**Implementation**  [native_intent_metadata_smoke.py](../../scripts/ci/native_intent_metadata_smoke.py), [reviewed_test_preview_custody.py](../../scripts/ci/reviewed_test_preview_custody.py), [native-intent-metadata-qualification.yml](../../.github/workflows/native-intent-metadata-qualification.yml)

**Checks**  [test_native_intent_metadata_smoke.py](../../scripts/ci/test_native_intent_metadata_smoke.py), [test_reviewed_test_preview_custody.py](../../scripts/ci/test_reviewed_test_preview_custody.py), [test_stopped_test_promotion_intent.py](../../scripts/ci/test_stopped_test_promotion_intent.py)

The original source contains an offline proof and one main-only read-only
Actions workflow. Its independently reviewed main merge was a separately
authorized smoke activation, not a TEST intent trigger. The separate
diagnostic proposal below does not retry that run or grant operation authority. It follows the independently reviewed
[stopped TEST connector-intent proposal](reviewed-test-promotion-intent-proposal.md).
This record tracks the original smoke, diagnostics and [successful historical qualification](#actual-qualified-historical-metadata-result-28-december-2026-nzdt). The [subsequent TEST preview, stopped installation and independent readback](current-engineering-status.md) used the existing native workflow. The intent proposal remains inactive.

## Fixed public historical sample

Use only the existing independently reviewed source-only optional-pin
[#245](https://github.com/niobium-nz/intelliman/pull/245):
historical squash `d009a79bb43b528b512846b7a0885bf2fa5583a8` (parent
`a90dce704d15caabb4cd3ce6dd0078b3855a2c11`), reviewed head
`a6f1de6295820e211d5c1c32993e935f6117d791`, reviewed tree
`8979e1917c379ba75a60174b5e5ed565172f0456` and one exact catalog pin.
The eligible independent native review is
[6520015861](https://github.com/niobium-nz/intelliman/pull/245#pullrequestreview-6520015861).
The completed original exact first-attempt main CI run is
[52078149034](https://github.com/niobium-nz/intelliman/actions/runs/52078149034);
its existing small checked CI receipt artifact is ID `17963213548`, 791
bytes, digest
`sha256:ae96b75b9d6fe19c8940155183a8effa4353b6cd2ba842d057f6f5f7150463fe`.
Only that small public checked-image metadata receipt may be downloaded
(not the image archive, build reports, operational logs, provider
payloads or deployment artifacts).

The [pure metadata fixture validator](../../scripts/ci/intent_native_metadata_smoke.py)
uses only supplied response claims. That module has no native API client,
token or executing workflow entrypoint. It explicitly returns
`nativeTransportVerified=false`, `operationAuthorityVerified=false`,
`installedStateVerified=false` and `dispatchAuthorized=false`.
Its unit tests use clearly fictional API responses and a real in-memory
small ZIP. No review is fabricated or submitted. The historical public
IDs are fixed scope for a later read-only smoke; no caller may choose a
different arbitrary endpoint, repository, CI artifact or PR.

```sh
python3 -B -m unittest discover -s scripts/ci -p test_intent_native_metadata_smoke.py
```

The connected GitHub source tools have independently read the exact
historical PR, compare, immutable merged commit and original CI
run/jobs/artifact inventory, and the local pure subvalidators match
those observed metadata subsets. They have not thereby authenticated
the prospective runner's token. The connector's reviewer eligibility
tool independently confirms write eligibility; access to the raw
repository collaborator endpoint and a complete native GraphQL
review-thread response is a distinct native capability to verify.

## Original exact activation and unchanged transport

The original source PR #247 added the narrowly scoped
[native transport](../../scripts/ci/native_intent_metadata_smoke.py) and
[workflow](../../.github/workflows/native-intent-metadata-smoke.yml). The
workflow is protected main **push-only**, restricted to changes to its
own workflow file; feature/PR CI runs offline fixtures only. GitHub's
[path-filter diff behavior](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#git-diff-comparisons)
can schedule a run without a matching path on very large/unknown diffs;
the filter is not admission. The guarded source checks the original
unforced push before/after/ref, the exact reviewed activation base
`ba1cac866923aea576b1095b9f6ceb246f62d727`, the immutable single
squash parent and exact seven-file delta including addition (not
replacement) of this workflow. It verifies ordinary protected main
first attempt, the initial two-commit checkout and exact local head
before handing the token to the smoke step, then repeats the source
check in the smoke step. If the base moves, review a new exact scope
instead of relaxing the guard. That ordinary reviewed source merge admitted the fixed metadata check
once on its original first attempt. Unrelated pushes, old workflow edits and path-filter fallback
runs never enter the native metadata lane. No
`workflow_dispatch`, `workflow_run` promotion trigger, issue command,
action input, manual rerun as first attempt, schedule or actual TEST
operation is proposed. The workflow must verify the exact repository,
first-attempt GitHub-hosted runner, protected main event/ref, immutable
checkout SHA and current main before and after the smoke.

Set workflow permissions empty and grant only job-local
`contents: read`, `actions: read`, `pull-requests: read`. The
pinned checkout action necessarily uses its transient native read token
for source retrieval without persistence; the explicit
`SMOKE_READ_TOKEN` is supplied only to the admitted smoke step, not
the preceding credential-free local admission. No
`actions: write`, `contents: write`, OIDC, Azure, secrets, environment
deployment, registry, provider, private payload or repository setting
changes. Checkout the exact reviewed protected source with no persisted
credentials. No other authentication route, PAT or credential extraction.
GitHub's [workflow permission documentation](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#permissions)
documents the job token permission boundary; the
[collaborator permission endpoint](https://docs.github.com/en/rest/collaborators/collaborators#get-repository-permissions-for-a-user)
is a read operation and the
[GraphQL pull-request types](https://docs.github.com/en/graphql/reference/pulls)
expose review thread metadata. These documents describe interfaces,
not proof this repository's native token can actually read all required
responses. Check that in the real read-only smoke.

Use the fixed GET paths and single fixed GraphQL **query** in the local
contract. Use the standard HTTPS client with verified TLS rather than a
CLI that follows redirects, buffers errors or sends telemetry. Metadata
requests use only the exact `api.github.com` origin, never follow a
redirect, and bound actual response reads before JSON parsing. Verify
authenticated HTTP status and unambiguous single-page/Link metadata; no
raw API responses, comments, token, URL with secret, or artifact bytes
may appear in logs, retained files, workflow outputs or summaries.
The GraphQL operation is read-only, despite the HTTP transport method.
No general GraphQL caller or mutation, untrusted endpoint arguments,
arbitrary file download or redirects with authorization. The small
known receipt may use the documented
[artifact download redirect](https://docs.github.com/en/rest/actions/artifacts#download-an-artifact):
first exact API GET expecting 302 with just one Location, then one
HTTPS GET without Authorization to the documented
[artifact communication origins](https://docs.github.com/en/actions/reference/runners/github-hosted-runners#communication-requirements-for-github-hosted-runners)
(`results-receiver.actions.githubusercontent.com` or a strict storage
account label under `blob.core.windows.net`). Only standard HTTPS,
no userinfo, fragment, arbitrary origin or second redirect. Verify
the exact bounded size and archive/receipt digest; an unexpected
storage origin or redirect is a blocker, not authority to loosen it.
Reject unknown, incomplete or contradictory responses, including
permission failures. Verify exact expected historical PR identity,
immutable parent/tree/compare/same repository, review ledger and
eligibility, complete thread inventory, original native CI/job/receipt
binding and hash. Reopen authoritative metadata at completion; even
a changed otherwise-valid body of the same review ID must hold.
Return only bounded redacted capability/result flags and the fixed
historical sample run ID. Leave the existing release pin and all
runtime resources untouched.

No actual native job or token usage is authorized merely by offline
rehearsal or by opening the source PR. The guarded runner is the only
actual caller: injected fictional transport tests explicitly report
`nativeTransportVerified=false`. Before executing, independently review the exact
source transport and workflow, ensure all existing native CI and PR
gates, and obtain applicable explicit activation authorization for
this one read-only check. If the exact native token cannot read any
required endpoint or historical evidence is unavailable/expired, report
the precise redacted capability blocker and stop. Do not obtain another
credential or broaden permissions to make a green result. Even if all
reads succeed, the [current standing isolated TEST grant](../06_Decisions_and_Conversation_Context.md#17-standing-approval-for-isolated-test-operations-on-27-december-2026-nzdt)
must be independently authenticated with its exact authority/version/
delegation/revocation and bound to the one immutable reviewed intent.
No repeat owner decision is required for in-scope TEST work. Durable
shared replay/ambiguous-attempt custody, and current stopped/leaseless
initial proof without parent cloud access remain separate prerequisites
before any executing TEST lane; the native metadata smoke is not that
operation, and source review alone cannot grant operation authority.

## Actual original STOP and proposed narrow diagnostic

[#247](https://github.com/niobium-nz/intelliman/pull/247) merged the exact
reviewed tree at `2aaa2781b1ce77d84ede3df8a89691d3bfa475dd`. Its single
original first-attempt [native smoke 52094723647](https://github.com/niobium-nz/intelliman/actions/runs/52094723647)
**failed closed**. The local immutable source guard passed; GitHub's job
reported only Actions, Contents and PullRequests read permissions. The
native evidence step returned the fixed `historical-evidence` refusal,
with no dispatch authorized. It did not report a specific HTTP failure;
the original wrapper did not identify which historical proof check
failed. This is not a demonstrated token/metadata capability, an
accepted receipt, or a TEST deployment failure. Do not rerun it.

Fresh connected source-tool readback still confirms the exact public
#245 PR/merge/compare and original CI/job/artifact metadata against pure
subvalidators; the distinct connector tools report reviewer Write and
zero review threads. The same 791-byte receipt metadata remains exact
and unexpired and its bytes were previously independently checked. This
is not the prospective native job token's raw response. The native
proof could differ in the review ledger, caller-specific permission or
GraphQL response, CI metadata, or archive/inner receipt proof. Do not
infer which from the generic refusal or relax any requirement.

The **separate diagnostic-only source proposal** adds
[one different workflow path](../../.github/workflows/native-intent-metadata-diagnostic.yml),
reusing the same fixed endpoints, token permissions, bounded verified
HTTPS transport, same historical sample and full proof. It is not a
rerun of 52094723647. Admission uses the separate fixed original base
`2aaa2781b1ce77d84ede3df8a89691d3bfa475dd`, the one direct immutable
squash and exact five-file delta including addition of the diagnostic
workflow, while the original workflow stays byte-identical. Both
workflow paths have distinct exact native ref/event/parent checks and
only original first attempts. An unrelated source push, original
workflow edit, rerun, mixed delta or changing main refuses before use
of the explicit native token. No new operation or endpoint is accepted.
The proposed diagnostic does not add cloud credentials, new permissions,
workflow dispatch, external/provider requests or TEST/PROD operations.
It must be independently reviewed, checked and separately authorized
for the exact one-time diagnostic source merge before any actual run.

The diagnostics distinguish historical and completion phases with fixed
redacted stages: historical PR provenance, formal review ledger, current
reviewer eligibility, GraphQL envelope shape, reported GraphQL errors
(including only fixed recognized `FORBIDDEN` or `NOT_FOUND` categories),
GraphQL exact repository/PR identity, complete thread inventory, CI
metadata, archive SHA/size, inner checked receipt, aggregate shape, and
changed review proof at completion. No messages/scopes/headers/URLs,
identifiers from unexpected responses or payload bodies are printed.
An error or unconfirmed stage still stops with **no dispatch authorized**.
The original exact review, typed GraphQL error-free response, thread,
CI and archive/receipt validation all remain mandatory; the diagnostic
adds only bounded classification, not recovery or fallback. It cannot
prove an executing TEST operation or grant, even if every check passes.
No receipt release, provider action, actual TEST trigger or further
native retry is authorized by this proposal.

## Actual diagnostic result and narrow version correction

[#249](https://github.com/niobium-nz/intelliman/pull/249) merged at
`e9040df682ffe43ac480602c1db452d5a9cdab53` with exact reviewed tree
`aaa81d9fac1a40b26f17acd987945cd1e7440085`. Its separate first-attempt
[diagnostic 52101635406](https://github.com/niobium-nz/intelliman/actions/runs/52101635406)
passed the token-free exact source guard and reported only Actions,
Contents and PullRequests read permissions. The native historical proof
failed closed with **`historical-pr`**. No archive was requested after
this refusal; no dispatch, operation authority or native acceptance was
established. The original smoke remains unchanged; neither run is to be
rerun. This is a historical metadata proof failure, not a TEST failure.

The cause is a concrete documented incompatible REST-version contract.
GitHub's [2026-03-10 breaking changes](https://docs.github.com/en/rest/about-the-rest-api/breaking-changes#version-2026-03-10)
remove `merge_commit_sha` from REST pull-request objects, including
`GET /repos/{owner}/{repo}/pulls/{pull_number}`. The native transport
explicitly used that version while `check_pr()` necessarily verifies
that exact field against the fixed historical merged commit. The
current connected default API read still contains the expected field;
GitHub [documents](https://docs.github.com/en/rest/about-the-rest-api/api-versions)
that requests without an explicit version default to `2022-11-28` and
previous versions remain supported for at least 24 months after a new
version release. The documented removal is sufficient to explain the
actual observed refusal; raw native payloads were deliberately not logged.
Do not infer additional native proof success from this diagnosis.

The correction confines explicit `2022-11-28` to the **one fixed REST
GET pull request** for #245 (initial and completion reads). All other
API/GraphQL traffic continues to use `2026-03-10`; the one credential-free
artifact storage hop never receives an API version or credential. The
required exact REST `merge_commit_sha`, immutable commit/compare proof,
and separate GraphQL `mergeCommit.oid` predicate remain unchanged.
There is no alternate endpoint, permissive missing-field fallback,
write, credential expansion or request-supplied version. If the field is
absent or wrong even under the explicit version, or the version is
unavailable, stop; do not retry at a different version. Fictional HTTP
fixtures reproduce the documented newer-version omission and exact
`historical-pr` refusal, verify the corrected fixed endpoint/version
selection and refusal on missing/wrong/changed merge proof. This pin is
not a perpetual compatibility assumption: before the older API retires,
review an evidence-preserving migration (e.g. a verified replacement
PR-to-commit association plus independent GraphQL merge proof), not
removal of the existing predicate.

A distinct, held one-shot [qualification workflow](../../.github/workflows/native-intent-metadata-qualification.yml)
is proposed on the exact reviewed new protected-main parent
`e9040df682ffe43ac480602c1db452d5a9cdab53`, single immutable squash
and exact four-path delta with its own new workflow addition. Both
previous workflow files stay byte-identical; their original native
attempts remain terminal failures and cannot be reused. The new flow
has the same exact fixed #245 sample, only the original first-attempt
unforced main push/ref, credential-free source check, unchanged read
permissions, fixed bounded HTTPS and redacted refusal codes. No generic
trigger, new provider/TEST/PROD operation or actual dispatch is enabled.
The source proposal and ordinary CI do not execute the qualification;
that exact source merge requires independent CODE and SECURITY reviews,
current terminal native checks, genuine independent formal approval and
separately coordinated one-time qualification scope. Inspect its actual
native result and stop if any further capability fails; no broader
permissions or blind retry. A result would establish only the specified
historical metadata feasibility, not grant operation authority or
prove current installed TEST state.

## Actual qualified historical metadata result (28 December 2026 NZDT)

The independently reviewed [#250](https://github.com/niobium-nz/intelliman/pull/250)
merged normally at `f272a054b5807afaafc93510043e8ce53cb91b1d`, exact
tree `a447434dd18208999daa408ce950fb7a1132d077`, after native source
checks and genuine independent formal approval
[6521142771](https://github.com/niobium-nz/intelliman/pull/250#pullrequestreview-6521142771).
The separately authorized original first-attempt native read-only
[qualification 52105843660](https://github.com/niobium-nz/intelliman/actions/runs/52105843660)
completed successfully. The token-free exact parent/ref/tree/path admission
passed; the job reported Contents, Actions and PullRequests read only.
The admitted historical #245 metadata, review, eligibility, original CI,
bounded receipt ZIP and completion reread passed. The safe result was:

```json
{"classification":"historical-public-native-metadata-smoke-only","dispatchAuthorized":false,"fixtureShapeVerified":false,"historicalCiRun":52078149034,"historicalMetadataVerified":true,"historicalPr":245,"installedStateVerified":false,"nativeTransportVerified":true,"operationAuthorityVerified":false,"schema":1}
```

This is actual native feasibility evidence, not only a fictional fixture.
It is not a grant of operation authority, a populated intent, a dispatch,
or installed-state proof. The two original STOP runs remain unchanged.
The separate first-attempt main
[ordinary/optional verification 52105843971](https://github.com/niobium-nz/intelliman/actions/runs/52105843971)
also completed successfully. Do not reuse this fixed historical one-shot
workflow as a general tool or rerun it on a different sample. A future
execution lane still requires a reviewed, exact historical proof for the
new operation, standing grant/delegation and revocation evidence, exact
qualified immutable record, current stopped/no-lease admission, shared
replay/ambiguity custody, separately authorized activation and unchanged
preview-first native operation gates.
