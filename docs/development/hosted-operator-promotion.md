# One-operation checked stopped hosted operator promotion (#175)

**Current design:** see the [independent monitor and sender design](independent-roles.md). The old combined deployment/route-version preparation recorded below is historical, not the ordinary independent monitor/sender release. Existing isolated sender/hosted operator account, image, resource-scope and lifecycle guards remain separately applicable; no private deployment Blob or shared startup prerequisite.

<a id="rule-promotion"></a>

<!-- rule:promotion -->
Qualify the exact protected main, pin, immutable digest, CI and publication receipt. Check every child operation against current scope before dispatch. Record the reviewed intent and original run ID privately. Preview, install and independently verify the exact stopped release, zero replicas and no outstanding lease. Reconcile ambiguity without retry. Linked-account checks, saved-link restoration, activation and PROD actions require separate scope.
<!-- /rule -->

**Implementation**  [promote-stopped-hosted-operator.yml](../../.github/workflows/promote-stopped-hosted-operator.yml), [install-hosted-operator.yml](../../.github/workflows/install-hosted-operator.yml), [hosted_operator_promotion.py](../../scripts/ci/hosted_operator_promotion.py)

**Checks**  [test_hosted_operator_install.py](../../scripts/ci/test_hosted_operator_install.py), [test_hosted_operator_promotion.py](../../scripts/ci/test_hosted_operator_promotion.py), [test_hosted_operator_policy.py](../../scripts/ci/test_hosted_operator_policy.py), [test_hosted_release.py](../../scripts/ci/test_hosted_release.py)

Use **Promote the checked stopped hosted operator** after the existing
[qualified public image publication under the owner’s standing approval](workflow-release-receipts.md) and checked catalog pin
have succeeded. It never publishes an image, changes the release pin,
configures an account/source/destination/route or activates a relay.
The protected current main source and exact compatible, already pinned
optional release are independently checked against the publication
receipt and anonymous immutable registry digest. A newer unpinned
candidate, expired receipt or changed current main fails closed.

The normal **Intelliman verification** already runs the ordinary and
optional Linux image checks with networking disabled. After both
succeed on the exact current main first attempt, CI now retains a
small checked-image receipt with both local image IDs and archive
SHA256s, plus the exact source, originating run and attempt. Feature
CI remains source-only; it cannot qualify a release. No tested image
archive or additional container registry/identity is uploaded by this
receipt. The first-attempt exact-main publication workflow independently
checks the completed native CI run, both named image-check/hash jobs,
receipt artifact origin, digest and decoded bytes before publication.
A failed, rerun, stale, missing, expired or ambiguous receipt cannot
authorize a publication. Publication remains a separate protected-main
dispatch under the standing owner approval, with its own checked archive
and anonymous registry pull comparison. Version-2 publication receipts link
the qualifying CI metadata to that separately tested release; historical
version-1 deployment pins remain supported. The withdrawn temporary
direct-main publication/auto-pin exception is no longer available.

For a normal release, use **Intelliman Server image** with
`operation=publish` and the intended adapter profile after exact
source/CI qualification under that standing approval (no additional owner
confirmation).
The existing **Prepare immutable Server release record** workflow runs
automatically after a successful publication, independently verifies the
native receipt and public digest, and retains the exact reviewed
record input. If a fresh explicit proposal is needed, use
**Prepare checked Server release pin**, with the exact source/run pair
when applicable; it checks current main compatibility, the bounded
eligible publication inventory, receipt custody and immutable registry
identity, and retains a single JSON proposal containing base, path,
profile, record and record digest. Both workflows are read-only.

The implementation agent submits only that exact validated release-record
file through the repository's [normal PR and independent-review process](../pr-approval-handoff.md).
There is no direct-main pin, automated approval, deployment, or extra
operator command. Review reconciles exact immutable origin, current
base and record digest, then required hosted checks and expected-head
squash merge qualify the pin. Verify actual merged main checks. Do not
choose a newer publication, retry a lost operation, or weaken branch
protection. The fulfillment agent handles this handoff; the operator
does not need to copy a record or run a local script.

Promotion independently qualifies the exact current pinned-source CI
and records qualification beside its immutable image and known child
runs. Historical first-attempt repository-dispatch CI receipts remain
readable; new reviewed pin merges receive ordinary main push CI.

The [owner's standing isolated TEST authorization](../06_Decisions_and_Conversation_Context.md#17-standing-approval-for-isolated-test-operations-on-27-december-2026-nzdt) covers the exact checked stopped TEST installation/verification below, including eligible newly qualified pinned successors, without repetitive owner approval. Preserve source/CI/release, native TEST identity and preview/no-send/no-new-QR/stopped readback gates; do not replay an uncertain operation or change real accounts, recipients, external routes, native Edge, paid providers or permissions. Actual PROD operation remains separate and is not authorized by the TEST grant.

Check every child against the intended scope. A stopped-only request cannot use an option that additionally contacts a linked account. For the difference between recorded stopped installation and full linked-account acceptance, see [the dated checkpoint](current-engineering-status.md).

The workflow exposes these operations.

- **preview-test** or **preview-prod**: existing protected read-only
  stopped operator planning.
- **test-install-and-verify**: TEST preview, exact stopped install, the
  autonomous existing linked-account group metadata check and a separate
  independent stopped/no-lease readback, one full no-send/no-new-QR
  saved-link pause/restore check only if **both** passed, then another
  independent exact release/stopped/no-lease readback. No human
  acceptance test.
- **promote-stopped-prod**: the same exact TEST acceptance, then stopped
  PROD preview, install and independent stopped readback through the
  existing separate PROD native GitHub reviews. These native approval
  gates remain mandatory and may require the authorized reviewer. No
  PROD window, provider operation or worker start.
- **inspect-origin**: read only the precise terminal originating
  promotion run's checkpoint and known child run metadata. Choose the
  original run ID only for reconciliation, not a routine installation.

## Existing authenticated native operator route

When the connected source/review tools lack a native workflow-dispatch call,
use the already authorized native GitHub CLI or browser route, not a new
executing repository trigger, copied token, credential export or generic
dispatch bridge. A connected designated operator host with an existing native
GitHub CLI authentication can avoid repeated interactive sign-in. Verify its
actual account/repository access and trusted installed executable with no
credential override, and reserve the host for the exact operation. Keep source,
CI/publication/image, prior conflict/lease observations and current head frozen
through admission. Do not infer operational authority from CLI authentication.

For an established stopped-only TEST update under the existing isolated TEST
grant, admit only the exact `preview-test` parent (empty `origin_run`), then
the existing **Install stopped hosted onboarding operator** with
`target_environment=test`, `operation=install`, current `expected_source`
and empty `failed_install_run`, then the independent **Open or reconcile
authenticated onboarding operator** `target_environment=test`,
`operation=inspect-stopped`, `window_minutes=30`, current `expected_source`
and empty `originating_run_id`. Each actual separate operation needs its
own current gates, one-use custody and native evidence. The stopped-only install
does not request the linked-group or saved-link window. Retain the exact
reviewed pending intent before a single dispatch invocation; capture the native
returned positive run ID and verify repository/workflow/source/attempt,
terminal successful job and redacted result, rather than guessing the latest
run. A denied or uncertain response stays unresolved. Do not repeat it or
switch authentication routes to bypass it; reconcile the actual native origin
and use its defined read-only recovery path. Reserve actual start, provider,
linked/account, recipient, Edge and PROD scope for their separate gates.

See [current engineering status](current-engineering-status.md#exact-source-image-and-native-proof)
for the actual 28 December NZDT stopped-only TEST preview, installation and
independent stopped readback. Sampled stopped/zero is not continuous proof
of no transient startup; it is not linked-account or PROD acceptance.

The protected first-attempt coordinator uses the GitHub REST
[workflow dispatch run ID response](https://docs.github.com/en/rest/actions/workflows?apiVersion=2026-03-10#create-a-workflow-dispatch-event)
instead of guessing the latest run. It uses repository-scoped
Actions permission only to dispatch the fixed existing install/window
workflows and requires each child to admit the exact parent source.
The parent has no Azure identity, deployment/registry credentials,
contents-write permission or arbitrary workflow/command input. Azure
mutations still run in the unchanged child identity and concurrency
boundaries. The exact child source, workflow, same repository, first
attempt, requested mode, successful named job and required steps must
all agree before the next child is dispatched. No ordinary interrupted
job, failed group proof, stale main, skipped gate or failed child can
advance to PROD. A known exact terminal non-success of either linked TEST
window leads solely to its independent read-only stopped inspection,
never a repeat or extra QA window. If the independent read also refuses,
the operation remains held. An unknown/lost dispatch or unexpected
origin is not permission to run another action. The normal child window
still closes its own lease in finally, including test failure; the
separate child verifies the actual stopped state rather than assuming
cleanup worked.

Each dispatch intent and exact returned child run ID is written to a
bounded aggregate checkpoint. A lost response without an exact run ID
is specifically unresolved and never resubmitted. Native review wait
or a child still pending when the parent reaches its deadline leaves
that same recorded child intact; inspect, do not start another parent
as a substitute for resolving an existing operation. In a known
terminal parent, inspection reopens the exact checked artifact and
independently reads each known child attempt. Schema 2 checkpoints record
terminal failing TEST windows and their exact separate stopped inspection;
the original schema 1 checkpoint sequence remains readable. A hard runner loss
without a retained checkpoint remains unconfirmed, not authorization
to repeat. Use the child's ordinary read-only inspection/expiry
reconciliation as appropriate. The older separate manual workflows
remain the emergency fallback.

The read-only inspection reports the historical boundary
`test-verified-prod-preview-failed-no-parent-install-intent` only when
the exact schema 2 originating failed promotion records all six verified
TEST stages and independently reopens their exact successful job
receipts, followed by an exact submitted read-only PROD preview that
actually terminated with failure. A successfully reopened but missing,
uncertain, older, cancelled, successful or otherwise nonmatching sequence
is reported as `not-established`; an unavailable whole artifact or invalid
child evidence still refuses inspection with the existing bounded STOP.
This classifies the original parent's evidence only.
It is not proof of current cloud state, absence of other later operations,
compatibility with a new source/image, or authority to resume. No new
dispatch is made; ordinary protected gates and explicit review of any
subsequent operation remain necessary. Do not repeat a successful TEST
window simply because this historical boundary requires review.

The source-only fictional tests cover exact dispatch response,
cross-repository/foreign source or job/step refusal, temporary read-only
polling, lost POST/bounded checkpoint, halted before PROD after group
failure, and read-only origin reconciliation. No actual child workflow
has been dispatched, published, installed, started or promoted by
this source branch. Actual independent TEST linked-account acceptance
and stopped PROD gate evidence remain required.

## Separate TEST stopped observation on 28 December 2026 NZDT

For [IM-111](https://github.com/niobium-nz/intelliman/issues/17) and
[hosted operator acceptance](https://github.com/niobium-nz/intelliman/issues/175),
the [saved-account group check](https://github.com/niobium-nz/intelliman/actions/runs/52178985344)
reported one account and nine eligible groups. The subsequent independent
[TEST stopped inspection](https://github.com/niobium-nz/intelliman/actions/runs/52183902477/job/161367571020)
on [the same main revision](https://github.com/niobium-nz/intelliman/commit/8ab42a63dc0f83d718e2096941b5b6b63583b66a)
reported native authentication verified, Stopped, zero replicas, no owned
window and no deadline. Both were first attempts. This observation applies
to that instant only. It does not demonstrate a pause and restore, an early
close during cancellation, a current install or stopped PROD composition.


#### Fixed TEST historical recovery receipt

The separately reviewed historical-only `reconcile-historical-stopped`
choice is not a generic old-release selector and is never a successful
installation. It is pinned to the original failed historical model and
the independently retained exact successful predecessor; the fresh
current checked catalog remains distinct. Only an actual eligible
protected first attempt with fresh complete stopped original evidence
and the exact existing predecessor tag trio can perform the one
selective receipt-only app tag Merge. There is no retry, template,
power, auth, ingress, storage, account or provider mutation. Exact
postread and unchanged unrelated tags are mandatory. The immutable
[reopening verifier](../../scripts/ci/poc_operator_historical_reopen.py)
maps this distinguished successful native operation only to the existing
`reconcile-stopped` recovery kind, never `install`. A recovery-only
old receipt may qualify the prior model of a later independently
eligible distinct current checked stopped upgrade; it cannot open the
old operator, promote or satisfy the actual TEST saved-link gate.

After explicit authorization, actual protected TEST first attempt
[53297001089](https://github.com/niobium-nz/intelliman/actions/runs/53297001089)
at merged source `0251b2b58000c9b257d8c0d3a3a91b3250d6eff2`
completed successfully. Its categorical result was
`reconciled-stopped-only`, one receipt written, 20 revisions and zero
observed replicas. It did not qualify an installation, promotion,
operator start, continuity, binding or authority. The old recovered
publication and the fresh current catalog are different immutable common
schema images; the old recovery is not an install of the fresh catalog.
No account/group or QR operation was performed.

Independent reopening of that actual successful public native receipt
exposed a downstream source-transport refusal: the exact immutable
`azure_activation.py` source (20,561 bytes) encoded above the generic
metadata string limit. Only the fixed original recovery-source file
routes now admit their separately bounded native base64 file content;
all other fields, routes and original ARM metadata retain the existing
strict limits. The original decoding, exact byte count and both
independently pinned Git blob/SHA256 digests remain mandatory. This is
receipt interpretation, not a new recovery or native provider read.

#### Ordinary TEST/common stopped upgrade revision list

The existing ordinary TEST `preview` and `install` paths must not use
the earlier flattened CLI page prefix as a complete inventory: the
known provider terminal-empty-after-full shape was independently
observed by the historical diagnostic and recovery. The
[private ordinary revision-list reader](../../scripts/ci/poc_operator_install_revision_pages.py)
uses the same fixed TEST/common onboarding app, original certificate-
validating HTTPS GET/body framing, unique native/client request identities,
page/byte/node/deadline bounds and exact unfiltered provider continuation
grammar. It admits an empty terminal page only after nonempty entirely
full prior pages, exact distinct cursors and an absent continuation
member. First/short/continuing/null/ambiguous empty pages refuse.

This is list acquisition, not stopped or installation admission. Unlike
the historical stopped reader, it preserves real transitional nonzero
replicas and separately scoped canonical siblings of malformed but
decoded complete original pages for the unchanged ordinary controller.
A failed chain delivers only incomplete observations once, never a
complete prefix, and never erases earlier positive ownership/replica
evidence. No extra retry/fallback, route, change to ordinary controller
lineage, auth, power or containment, PROD/legacy/other role, or
historical recovery source is introduced. The
[intercepted ordinary tests](../../scripts/ci/test_poc_operator_install_revision_pages.py)
are source-only; source merge and CI do not perform a new preview,
upgrade, account/group check or real WhatsApp operation.
