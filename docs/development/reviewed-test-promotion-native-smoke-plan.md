# Proposed read-only native metadata smoke (IM-111 / #175)

This source proposal contains an offline proof and a main-only read-only
Actions workflow. While the source PR is unmerged it cannot run; its
reviewed main merge is a separately authorized smoke activation, not a
TEST intent trigger. It follows the independently reviewed
[stopped TEST connector-intent proposal](reviewed-test-promotion-intent-proposal.md).
The actual TEST operation is still unsubmitted. A successful metadata
smoke would establish one necessary access capability, not a permission
to dispatch or proof of current stopped/installed TEST.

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

## Exact future activation proposal (not enabled)

The separate source PR adds the narrowly scoped
[native transport](../../scripts/ci/native_intent_metadata_smoke.py) and
[workflow](../../.github/workflows/native-intent-metadata-smoke.yml). The
workflow is protected main **push-only**, restricted to changes to its
own workflow file; feature/PR CI runs offline fixtures only. That ordinary reviewed
source merge would run the fixed metadata check once on its original
first attempt. Normal unrelated main pushes cannot run it. No
`workflow_dispatch`, `workflow_run` promotion trigger, issue command,
action input, manual rerun as first attempt, schedule or actual TEST
operation is proposed. The workflow must verify the exact repository,
first-attempt GitHub-hosted runner, protected main event/ref, immutable
checkout SHA and current main before and after the smoke.

Set workflow permissions empty and grant only job-local
`contents: read`, `actions: read`, `pull-requests: read` to the
native GitHub token supplied only to the smoke step; no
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
contract. Independently verify authenticated HTTP status, bounded
complete bodies and unambiguous native page/Link metadata; no raw
API responses, comments, token, URL with secret, or artifact bytes
may appear in logs, retained files, workflow outputs or summaries.
The GraphQL operation is read-only, despite the HTTP transport method.
No general GraphQL caller or mutation, untrusted endpoint arguments,
arbitrary file download or redirects with authorization. The small
known receipt may use GitHub's documented artifact download redirect
only with the token confined to the GitHub API origin. Reject unknown,
incomplete or contradictory responses, including permission failures.
Verify exact expected historical PR identity, immutable parent/tree/
compare/same repository, review ledger and eligibility, complete thread
inventory, original native CI/job/receipt binding and hash. Reopen
authoritative metadata at completion; any changed finding or proof
must hold. Return only bounded redacted capability/result flags and the
fixed historical sample run ID. Leave the existing release pin and
all runtime resources untouched.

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
reads succeed, a machine-verifiable action-specific authorization
receipt, durable shared replay/ambiguous-attempt custody, and current
stopped/leaseless initial proof without parent cloud access remain
separate prerequisites before any executing TEST lane.
