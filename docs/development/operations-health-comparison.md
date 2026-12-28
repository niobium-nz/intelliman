# Operational metadata change reporting

<a id="rule-health"></a>

<!-- rule:health -->
Use the read-only metadata workflow for scheduled TEST and protected on-demand observations. Check the environment, standby expectation and comparable historical receipt before reporting changes. Distinguish an absent optional queue, unavailable counters and verified zero. Keep output to redacted counts, release identifiers and findings. Never inspect private messages, wake runtimes, repair drift or add alerts as part of inventory.
<!-- /rule -->

**Implementation**  [operations-health.yml](../../.github/workflows/operations-health.yml), [operations_health.py](../../scripts/ci/operations_health.py), [operations_health_history.py](../../scripts/ci/operations_health_history.py)

**Checks**  [test_operations_health.py](../../scripts/ci/test_operations_health.py), [test_operations_health_delta.py](../../scripts/ci/test_operations_health_delta.py), [test_operations_health_history.py](../../scripts/ci/test_operations_health_history.py)

## Scheduled observations and manual overrides

For [#177](https://github.com/niobium-nz/intelliman/issues/177), check the
[operational metadata workflow](../../.github/workflows/operations-health.yml)
first. GitHub schedules it daily at **20:23 UTC** on TEST. The schedule
leaves both optional checks off. Read the inventory result and the
comparison summary even when the jobs succeed. An `attention` result
can accompany a successful run.

For an authorized on-demand observation, select **Actions → Inspect
Intelliman operational metadata → Run workflow** on protected `main`.
Verify the intended commit and use the existing environment controls.

| Input | Default | When to override |
| --- | --- | --- |
| `target_environment` | `test` | Select `prod` only for a separately authorized protected PROD observation. There is no scheduled PROD read. |
| `expect_standby` | `false` | Set to `true` if the known apps should be stopped and queues empty. This checks the expectation without stopping apps or draining queues. A change of mode breaks history comparison. |
| `verify_role_topology` | `false` | Set to `true` only for a TEST management check of the Preprocessor and Dispatcher. Leave it off for PROD. |

## Emergency CLI fallback for TEST

If the Actions form is unavailable and an authorized TEST observation
cannot wait, use the existing authenticated GitHub CLI to request the
same workflow **once**. First check for an existing request and record
the reviewed protected main commit and intended inputs privately.
This example uses all three defaults.

```sh
gh api --method POST repos/niobium-nz/intelliman/actions/workflows/operations-health.yml/dispatches --input - <<'JSON'
{
  "ref": "main",
  "inputs": {
    "target_environment": "test",
    "expect_standby": "false",
    "verify_role_topology": "false"
  },
  "return_run_details": true
}
JSON
```

Record the returned `workflow_run_id` and `html_url` privately. Check
that exact run's repository, workflow, event, source commit, environment
and attempt before using its result. If the response is missing or
ambiguous, keep the request on hold and inspect the existing run history.
Never retry an uncertain dispatch or identify it by recency alone.
Keep credentials private. This fallback grants no access to message
data and authorizes no repair, restart or new trigger.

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

## Oldest queued message

The [comparison job](../../scripts/ci/operations_health_delta.py) adds a row
for each queue to the Actions summary for IM-111 [#177](https://github.com/niobium-nz/intelliman/issues/177).
It uses only the authenticated current observation. A present queue with a
known status, zero total and five explicit zero detail counts shows **No
messages observed**. This describes one sample. Stored recovery work and
delivery outcomes require separate evidence.

A nonzero count leaves age **Unavailable** because the management counters
carry no enqueue times. Incomplete metadata, unconfirmed presence and
zero counts that conflict with a finding have separate explanations. A
verified absent optional queue shows **Not applicable**. The comparison
never estimates age from earlier observations or reads messages. Receipt
formats and notification rules stay unchanged.

## Active revision image comparison

For IM-111 [#177](https://github.com/niobium-nz/intelliman/issues/177), the
daily TEST and protected on-demand reports compare two management observations
within the same sample. `observedPublicImageDigests` lists the public Intelliman
images configured in the app template. `activeRevisionImageDigest` identifies
the public image in its single active revision. The existing revision list
supplies this evidence without another request.

The collector first checks the app list. A row with an error or a
resource type that conflicts with `Microsoft.App/containerApps` makes
the inventory unconfirmed even if its ID matches. The fixed app, revision
and queue resource rows use the same structural check for interpreted
keys (`id`, `name`, `type`, `error`, `properties`); noncanonical spellings,
including competing aliases, are unconfirmed. In the app list the entire
app inventory becomes unknown before revision lookups. Prior replica
warnings remain unconfirmed and retention storage scans stay blocked.
A genuinely absent type field is allowed when the scoped ID and name match,
and case variants of a valid type value remain compatible. Unrelated
metadata is not interpreted by this structural-key check.

Within a scoped app, noncanonical spellings of the interpreted
`runningStatus` and `provisioningState` fields leave only the affected
value unknown and cannot establish a stopped fleet. The same check applies
to `template.scale.maxReplicas`, the interpreted revision mode at
`configuration.activeRevisionsMode`, and the desired container image
projection. A conflicting template, containers or image key leaves the
configured digest set unconfirmed (an empty digest list), not a positive
image change. Unaffected power, provisioning, replica and limit values
remain independently reportable. A missing optional image-comparison field
alone retains its historical meaning.

For the single-active-revision image comparison, the latest and latest-ready
revision names, both interpreted templates' containers and their selected
name/image fields must have no competing key spelling. Ambiguous image
comparison input leaves the comparison unconfirmed; it cannot manufacture
or clear drift. This does not invalidate independently known replica limits
or stopped-app state merely because image comparison is unavailable. In the
field-level ambiguity cases the existing metadata-unconfirmed finding
identifies the affected app; unrelated metadata is still ignored.

For a listed app, an empty or structurally ambiguous revision list leaves
the active revision count, replica count and active image unknown. A
noncanonical spelling of either interpreted revision count field (`active`
or `replicas`) also makes their complete-list counts unavailable. The app can
still independently report `Stopped`. The collector records
`app.<role>.metadata-unconfirmed`, keeps earlier replica warnings unconfirmed
and blocks the [retention storage scan](retention-inventory-review.md)
until the stopped fleet is verified. A valid revision can explicitly report
zero replicas.

Queue point observations likewise treat ambiguous structural rows as unknown;
the existing scope-checked legacy point adapter may genuinely omit identity
fields but any supplied identity and type must agree and an error is not
accepted. For an otherwise scoped queue, aliases of interpreted `status`,
`messageCount`, `countDetails` or its five known counters leave the affected
fields unknown, retaining independently observed unaffected values and
positive findings. The optional-absence collection cannot use an ambiguous
dispatch counter as agreement. Unknown queue counts cannot attest an empty
broker or clear prior conditions that depend on them. This does not erase
separate stopped-app evidence or change the existing retention read scope.

Comparison requires a provisioned, stable app in single-revision mode.
The sole active revision must be both latest and latest ready, with no
replicas on inactive revisions. Each template must have one public Intelliman
digest on the same named container. Private image references, container names
and revision names stay out of the report.

A difference produces `app.<role>.revision-image-drift` under the existing
comparison rules. A null or historically omitted digest leaves the comparison
unconfirmed. A later positive match can clear the finding within the verified
history. Check the approved release separately. This compares two templates
sampled at different times and cannot prove which code is running or authorize
a restart or deployment. The separate gate callers keep their existing format.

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

[Protected TEST run 52177511059](https://github.com/niobium-nz/intelliman/actions/runs/52177511059) verified the aggregate and schema-3 comparison against two earlier receipts. The history ended at an incomparable observation. The onboarding image changed. Five apps were stopped with zero observed replicas, both queues were empty and the comparison reported no findings. Private retention, repair and notification still need separate evidence.

## Opt-in TEST worker topology

For IM-120 [#26](https://github.com/niobium-nz/intelliman/issues/26) and [#185](https://github.com/niobium-nz/intelliman/issues/185), use the [operational metadata workflow](../../.github/workflows/operations-health.yml) on protected main. Choose `target_environment=test` and `verify_role_topology=true`. The additional job runs only on the first manual attempt with the existing TEST identity. Scheduled observations and ordinary manual runs keep this option off. Selecting the option with PROD skips the observation.

The artifact `worker-topology-<run>-<attempt>` retains `worker-topology.json` for 30 days. Verify the original run, job, source, artifact size and digest before using the result.

| Field | Interpretation |
| --- | --- |
| `configuredProductShapeObserved` | Both product roles match the catalog digest, independent identities, projected queue and Dapr settings, consumer flags and recovery scaling. A stopped app can still have consumer settings. |
| `stoppedProductPreparationObserved` | Both product roles match the standby projection with no scale rules, stopped power and zero sampled replicas. |
| `bothDispatchersBoundToExpectedIdentity` | Both the legacy probe and product sender report the expected Dispatcher identity. False means at least one binding differs. They might still share some other identity. Null means incomplete evidence. |
| `directExpectedQueueAssignments` | Both projections require four unconditional assignments. Dispatcher receives from and republishes to `dispatchpostcommand` for [recovery](publication-recovery-runtime.md). Preprocessor receives from `preprocesspostcommand` and sends to `dispatchpostcommand`. Effective access and absence of broader grants require separate verification. |

Both workers use the Direct host pipeline, including when a route uses preprocessing. The projection checks the public role switches in both templates. The selected TEST models enable repair, session notices or [paired target history](target-history-test-projection.md) only with recovery control on a consuming Dispatcher. The inventory checks both the server and supervisor history switches. This comparison does not inspect the accompanying private actors, routes, storage configuration, provider settings, mounted state or supervisor script semantics. It does not certify that a process will start.

The collector starts at most one GET per fixed management path and principal within 90 seconds. It discards late responses and does not follow continuations or redirects. An unavailable or mismatched required observation prevents a positive pair result. The samples may be taken at different times. The public projection excludes private settings, secret values, queue messages and storage contents. It cannot verify runtime behavior, provider access, actual delivery or PROD equivalence. See the [worker evidence](preprocessor-worker.md#test-worker-topology).

### Interpreting assignment observations

In [TEST inventory 52190971135](https://github.com/niobium-nz/intelliman/actions/runs/52190971135)
the two legacy probes and the older sender were present. All four queue
assignments were unconfirmed. The [notice inventory](https://github.com/niobium-nz/intelliman/actions/runs/52190941620)
also returned `Unconfirmed`. Neither result identifies a missing grant or
the cause of the incomplete observation.

The [shared management reader](../../scripts/ci/edge_handoff_foundation_inventory.py)
uses the [documented role assignment filter](https://learn.microsoft.com/en-us/azure/role-based-access-control/role-assignments-list-rest)
with one validated, quoted principal ID. The same encoding applies to
queue, table and Edge storage assignment requests. A rejected query
remains unconfirmed. Never broaden the query to recover a result. Check
the returned principal, exact scope and role separately before counting
a direct assignment.
