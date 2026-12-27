# Operational metadata change reporting

The [Inspect Intelliman operational metadata](../../.github/workflows/operations-health.yml)
GitHub workflow is the normal read-only entry point. Use the existing daily
TEST observation or choose TEST/PROD and optionally the explicit stopped-standby
expectation in **Run workflow**. PROD remains a native protected environment
operation. No new operator account, provider key or message-data permission
is needed. An existing authenticated GitHub operator route may submit the
same reviewed native workflow without asking the owner to sign in again.
Do not expose its credentials, invent a new trigger or retry uncertain dispatches.

## What is compared

The first job gathers the original redacted management observation. A separate
GitHub-only job authenticates the exact current repository, workflow, main
source, run/attempt, successful inventory steps and immutable aggregate artifact
origin, size, SHA256 and strict decoded schema. It reads the complete returned
main run inventory in up to 4 pages of 30 (120 runs), then repeats that bounded
inventory and requires identical ordering-relevant row identity, attempt,
source, environment, event, status and terminal time bounds. The current run
must be present with exact matching identity. A 60-second shared listing
budget prevents starting more page reads; an overdue response is not used.
Count, duplicate, partial, changed, malformed or over-bound inventory cannot
prove a complete ordering: all current findings remain new and no prior
receipt suppresses them. This is a bounded observed inventory, not an atomic
snapshot or proof that a deleted run never existed. It reopens at most 12
preceding reports, on the same environment and standby mode, from original
successful attempts and verifies each exact run identity before and after the
receipt reads. The original run-start timestamps and terminal
last-update bounds must establish nonoverlapping ordering; request creation
time alone is not execution order. Indeterminate, tied or overlapping groups
cannot establish an ordered comparison. Other-environment or definitely later requests cannot
suppress a finding. A same-environment mode change, rerun, failed, skipped,
cancelled, active, unknown or missing/expired/corrupt receipt is a boundary,
not permission to substitute an older healthy receipt. An earlier request
whose execution cannot be placed conservatively holds history. A current rerun
reports without prior suppression. No new receipt reopening starts after the
120-second history budget; an in-flight bounded native read chain can finish,
but an overdue receipt is not used. Each existing GitHub read has a 25-second
limit. A malformed historical response or invalid compressed/JSON receipt
is unavailable evidence, not failure of the already verified current report.
An invalid current receipt still refuses the comparison.

The schema-3 delta includes `previousRun` (the immediate verified predecessor,
if any), `historyDepth`, `historyOrigins`, `historyBoundary`, `historyBound`
and `historyListingBound`. These describe only the bounded authenticated suffix
of the complete observed run inventory, not all history or proof that older/deleted
runs never existed. The former schema-2 two-report fields remain present.
Only currently reported new finding codes or a newly observed/increasing
positive dead-letter count produce the existing native warning. Repeated
current codes remain visible under `persistentFindings`. A previously known
condition may also remain under `unconfirmedPriorFindings` across multiple
verified partial observations or verified absence of an optional queue; it
is resolved only by positive evidence of clearance within this same suffix.
For example, both dead-letter counts must be explicitly zero, not inferred
from a deleted/absent queue or an unknown count. Numeric increases and public
image changes use the immediate verified predecessor only, not a stale number
or image through an observation gap. A positive count following an unknown
count is a new actionable observation even when its finding identity persists.
An observed image change is neither failure nor authorization to deploy.

## Operator use and limits

Use the per-run redacted original receipt and delta artifacts, which expire
after 30 days. With no verified comparable prior, all current findings are
reported as new. Once the full native inventory exceeds the explicit 120-run
bound, the source deliberately stops repeat suppression until a separately
reviewed durable history approach is available; it never invents a prior
from a truncated creation-ordered page. The bounded previous observations can establish neither an
exhaustive incident ledger nor the success of any particular repair, and old
conditions beyond a disclosed boundary must not be interpreted as resolved.
The comparison and collector have separate existing least-privilege roles:
Azure workload identity for the original observation, read-only GitHub Actions
and source access for the comparison. There is no private reference traversal,
external notification destination, new permission, new schedule, automatic
restart, replay, cleanup, provider call or activation.

For current readiness, pair the native **TEST** aggregate with the existing
[stopped retention readiness](retention-inventory-review.md#hosted-metadata-readiness-177)
`review=readiness` result when needed; do not open private reference metadata
or wake producers just to obtain a report. [Cost data readiness](lifecycle-capacity.md#cost-data-readiness-177)
is a separate existing read-only, on-demand query for seven complete usage
days older than 48 hours; billing lag, unavailable readings and provider credit
coverage remain distinct from zero. Neither this comparison nor readiness
extends actual storage or billing authority. Existing bounded private repair
admission remains separate and never follows an aggregate finding automatically.

The 26 December UTC original TEST observations [52027129636](https://github.com/niobium-nz/intelliman/actions/runs/52027129636)
and [51869593788](https://github.com/niobium-nz/intelliman/actions/runs/51869593788),
and original historical PROD observations [51953383013](https://github.com/niobium-nz/intelliman/actions/runs/51953383013)
and [51939049232](https://github.com/niobium-nz/intelliman/actions/runs/51939049232),
have reopened bounded aggregate receipts verified against native job and artifact
custody, actual ZIP size and digest, and the strict redacted schema. Both TEST receipts
had no current finding; both PROD receipts contained one current finding.
These are historical receipt compatibility evidence, not a new cloud observation,
current installed state, a new PROD authorization or proof of a completed issue.
The revised historical comparison subsequently passed the actual protected native TEST [52177511059](https://github.com/niobium-nz/intelliman/actions/runs/52177511059), including both original aggregate and schema-3 delta with two preceding comparable receipts, zero current/new/persistent/resolved/unconfirmed findings and no new attention. Five known apps were stopped with zero sampled replicas and both queues empty. This qualifies the current reporting path, not private retention, repair or notification acceptance. [Current evidence index](current-engineering-status.md).

## Opt-in TEST worker topology

For #26/#185 choose `target_environment=test` and `verify_role_topology=true` on the same existing manual workflow. The extra first-attempt protected-main job uses the existing TEST environment and management identity, not new credentials or assignments. Leave the flag at its default `false` for the daily and ordinary manual observation. The flag is not admitted with PROD; the ordinary aggregate and schema-3 delta remain unchanged. The TEST operation itself requires no renewed owner permission under the standing decision.

The extra receipt `worker-topology-<run>-<attempt>` (`worker-topology.json`, 30 days) binds the run, original attempt and source, current public catalog digest, projects the exact known managed environment/Basic broker/queue configuration, two role UAMIs and intended direct queue assignments, and distinguishes product Dispatcher, Preprocessor and the historical F06 dispatcher probe. Each role reports known presence, public immutable image, native identity/environment binding, current desired/active projected revision equivalence, sampled stopped/zero state, Dapr component and consumer/scaler shape. The receipt explicitly distinguishes legacy image/probe, other public product role image and selected catalog pin. Separate `configuredProductShapeObserved` and `stoppedProductPreparationObserved` flags describe the selected **projected pair** only; they are not acceptance, prove no data-plane authority, and do not make a legacy probe or shared identity disappear. A shared sampled legacy dispatcher identity is disclosed separately. Missing, refused, unknown or different metadata cannot qualify the selected shape. A false shape flag alone does not establish resource absence or a particular repair.

All reads use bounded fixed ARM management paths, no continuation or redirect traversal, with at most one request per fixed path/principal and a shared 90-second window for starting reads. Only selected fixed role/identity/queue configuration is processed and no account/group, private profile, route, secret value, queue message or storage content is emitted. The result intentionally always reports `representativeRuntimeAcceptance=false`, `effectiveDataPlaneAuthorityProven=false`, `providerCall=false`, `runtimeStarted=false`, and `resourceMutation=false`. It cannot establish continuous or atomic state. Verify the original exact native job, artifact origin, size/digest and current protected source before accepting the management observation; actual runtime/queue/provider and equivalent PROD qualification remain distinct. See [worker role evidence](preprocessor-worker.md#actual-test-role-topology-versus-the-legacy-f06-fixture-26185).
