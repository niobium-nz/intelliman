# Durable ordinary target retry policy (#22 / IM-116)

<a id="rule-retry"></a>

<!-- rule:retry -->
Both TEST and PROD can bind the durable Dispatcher policy. The TEST deployment flags apply only to the TEST projection. Persist each target's attempt limit and bounded exponential delay. The ordinary defaults are three attempts, 30 seconds initially and 300 seconds maximum. Retry a proven pre-submit failure only when due. Treat missing or conflicting provider evidence as unresolved. Require matching account and target proof for history reconciliation. Preserve exhaustion and uncertainty across restarts, redelivery and sweeps.
<!-- /rule -->

**Implementation**  [DurableDispatchRuntime.cs](../../src/Intelliman.Server/Direct/DurableDispatchRuntime.cs), [TargetRetryPolicy.cs](../../src/Intelliman.Core/Direct/TargetRetryPolicy.cs), [TargetDeliveryLedger.cs](../../src/Intelliman.Core/Direct/TargetDeliveryLedger.cs), [ScopedWahaTargetHistory.cs](../../src/Intelliman.Server/Direct/ScopedWahaTargetHistory.cs)

**Checks**  [DurableDispatchRuntimeTests.cs](../../tests/Intelliman.Server.Tests/DurableDispatchRuntimeTests.cs), [TargetDeliveryLedgerTests.cs](../../tests/Intelliman.Core.Tests/TargetDeliveryLedgerTests.cs), [DurableDispatchCoordinatorTests.cs](../../tests/Intelliman.Core.Tests/DurableDispatchCoordinatorTests.cs), [ScopedWahaHistoryTests.cs](../../tests/Intelliman.Server.Tests/ScopedWahaHistoryTests.cs), [test_target_retry_test_models.py](../../scripts/ci/test_target_retry_test_models.py)

The prior #20 ordinary coordinator had a persisted attempt count, a hardcoded
limit of three, and a fixed one-minute claim / five-minute uncertainty window.
However a proven pre-submit refusal immediately returned to Ready, and its
query projection was UnixEpoch. Rapid Dapr redelivery or an acknowledged/target
recovery sweep could therefore consume attempts without a persisted backoff.
This is separate from the publication outbox's already configurable policy.

## Configuration and immutable custody

The opt-in [durable Dispatcher](../../src/Intelliman.Server/Direct/DurableDispatchRuntime.cs) reads the following settings in either TEST or PROD. It requires publication recovery, enabled dispatch and a verified named sender with legacy catalog mode disabled.

- `Intelliman:Relay:DurableDispatch:MaximumAttemptsPerOperation` (1–10, default 3).
- `Intelliman:Relay:DurableDispatch:InitialRetryBackoffSeconds` (1–300, default 30).
- `Intelliman:Relay:DurableDispatch:MaximumRetryBackoffSeconds` (initial–300, default 300).

Invalid settings fail registration. Runtime support does not authorize a PROD change. Follow the separately approved production release process.
The supported private TEST deployment projection accepts these optional flags on
`reliability_test_models.py parameters` (with `--mode worker`), or the analogous
`preprocessor_test_models.py`, `gated_dispatch_test_models.py` and
`session_notice_test_models.py` `parameters` command (with `--enable-worker`):

```sh
--target-max-attempts 3 --target-initial-backoff-seconds 30 --target-max-backoff-seconds 300
```

Omission gives the same defaults. A subset can be supplied; missing values
use the defaults, and maximum delay must be at least initial delay. The
common offline projection refuses custom values for standby, invalid ranges
or inverted delays before writing output. Its typed ARM parameters enforce
individual ranges and the common consuming guard refuses an inverted pair.
Only the consuming durable Dispatcher receives the three environment entries;
standby emits none, and the ordinary smoke, Edge, Preprocessor, route snapshot,
credentials and supervisor remain unchanged. No separate variables or secrets
need to be maintained. Continue existing private model verification and explicit
TEST activation requirements in [the reliability projection runbook](test-reliability-sender-projection.md).

Delay doubles per ordinary failed operation attempt, capped by the frozen
maximum. The selected immutable policy is stored in a new target row, not
in a second store or current configuration lookup. Distinct target rows are
independently authoritative; a not-yet-created sibling may capture a newer
configured policy, but no send precedes materialization of the frozen fanout.
Changing settings never widens/shortens a previously frozen target's cap or
due time, including after restart. Each accepted operation preserves its
receipt and resets only the next operation's attempt counter/due time.

Existing serialized rows without a policy or due time retain their historic
cap 3 and existing index values. On the next actual ordinary claim, an
untouched version-zero legacy target may adopt the configured policy;
a legacy row with attempted/completed progress adopts default cap 3 and
default positive delay on that claim (no widening existing attempts). Existing
known-failure Ready legacy state may be immediately due once; it has no
historical refusal time from which a backoff can be reconstructed. Existing
uncertain/accepted/repair evidence remains as-is. New optional fields are
omitted in serialization when null; existing schema/index validation remains.
Do not run mixed-version writers against newly policy-bearing rows.

## Admission and recovery

A known **proven before-submit failure** on a current claim persists an exact
UTC RetryNotBefore = actual refusal time + frozen exponential delay while
ordinary attempts remain. The storage transition reconstructs the refusal time
from this absolute due and verifies it lies within the exact old owned claim;
conditional provider ETag and state transition remain mandatory. Exhausted Ready
rows persist no future automatic due; ActionRequired derives from the frozen
cap. A current Ready due in the future prevents even target-gate admission;
Dapr delivery, acknowledged-publication recovery and the target recovery sweep
all use the same coordinator. Query projection's RecoveryNotBefore derives
from authoritative Ready due and is written in the same conditional target row;
a mismatched persisted projection is rejected on read.

An unknown/expired claim is different: never retry before its fixed
reconciliation deadline, which is at least six minutes from claim acquisition
and is stronger than the bounded maximum configured five-minute refusal
backoff. Preserve current receipt evidence, bounded history reservation,
history deadline, route/binding verification and tentative duplicate policy.
An exact provider acceptance is completed by its conditional durable evidence
and never reopened by due/cap. No automatic attempt after exhaustion.

Native Basic has independent broker delivery limits. Dapr retry may exhaust
and preserve the original DLQ before the next application due; a native
delivery count is not proof of target attempt count or acceptance. A failed
handler still throws until all targets provider-accepted. Normal cloud recovery
scans persisted due work independently of broker redelivery. No native
redrive/forwarding, broker transaction or acknowledgment of unfinished work.

## Operator repair and compatibility

Dashboard/recovery status, replay eligibility, DLQ inspection/repair and pause
gate use the same persisted per-target attempt limit, not a separate configured
cap. The inspection-only old `MaximumAttempts` override is no longer an
authority or operator-maintained prerequisite. A Ready exhausted target may
receive one explicit exact, actor/reason/evidence-approved same-job repair
grant for the next attempt (e.g. cap 1 grants attempt 2; default cap 3 grants
attempt 4). A repair cannot bypass the exact owning binding/route, one-use
grant, pause/admission permit or ETag. It never resets or widens ordinary cap,
does not affect sibling receipts, and cannot automatically retry an unknown
result. Unknown exhausted work remains reconciliation/replay decision, not
blind same-job Ready repair. No second store or extra operator secret.

Source-only candidate: deterministic Core tests, actual SDK Table adapter
synthetic transport and actual Dapr handler synthetic Waha transport cover
due time, configuration bounds, policy change/restart, exact repair, progress
and query cutoff. Earlier actual Basic Phase A/B and ACA cron evidence remain
their exact prior runtime versions and are not a new live test of this
changed policy. A changed-policy actual TEST rollout remains separate.
