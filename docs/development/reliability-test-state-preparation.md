# Isolated TEST reliability state preparation, 24 December 2026 UTC

> **Historical record.** [Schedule cloud recovery and materialize missing targets](publication-recovery-runtime.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

## Actual outcome

The owner-authorized independent M2/M5 work has prepared the state-only
resources in the existing TEST storage and Basic Service Bus topology.
No new identities, application revisions, scale rules, accounts or routes
were installed by these deployments. Existing app and queue state was
independently re-read after every deployment.

| Exact deployment name | Terminal verification (UTC) | Created resources |
| --- | --- | --- |
| intelliman-test-m2-publications-e8f8f73 | 16:36:09 | PublicationIntents, TargetDeliveries; 4 scoped grants |
| intelliman-test-m2-control-e8f8f73 | 16:38:01 | RecoveryControl; 1 scoped grant |
| intelliman-test-m2-replay-e8f8f73 | 16:39:09 | OperatorReplayExecutions; 1 scoped grant |
| intelliman-test-m2-notices-e8f8f73 | 16:40:20 | SessionRecoveryNotices; 2 scoped grants |
| intelliman-test-m2-dashboard-e8f8f73 | 16:41:34 | 2 scoped read grants on existing source tables |
| intelliman-test-m2-history-1ff0a0e6 | 16:43:05 | SourceHistoryCoverage, SourceHistoryWatermarks; 2 scoped grants |

**Seven new tables and twelve exact resource-scoped grants** were
independently read back with matching role, principal, resource and
unconditional binding. The original role assignments remained unchanged.
All five TEST apps stayed Stopped with zero replicas; initial and final
ready/latest revision identities matched. The dispatch and preprocessing
queues were empty; active, scheduled, dead-letter, transfer and transfer
dead-letter counters all zero.

No gate or audit actor was initialized, no Table data or queue operation
occurred, no provider or paid Page calls, no actual data, no membership
or notification, no new identity or PROD change. These are management-plane
preparation receipts, not data-plane workload or released-image acceptance.

## Exact scope and custody

Each stage used pinned Bicep 0.49.2, exact independent source,
Provider validation and incremental What-if with exactly its Create set.
Read-only Ignore rows were checked against existing TEST resource inventory;
no Modify/Delete, uncertain diagnostics or out-of-scope changes were
accepted. Each of the six actual HTTP submissions returned 201 once;
independent terminal readbacks reported Succeeded. The initial local
pre-request parse and certificate-path faults never sent an ARM request,
as confirmed by absent deployment/resources before the single actual
submission. Normal TLS chain/hostname verification stayed enabled.

Source at [e8f8f73](https://github.com/niobium-nz/intelliman/tree/e8f8f732287988877624f669feeb2b9c09c61224/src/Intelliman.AppHost)
(first five) and [1ff0a0e](https://github.com/niobium-nz/intelliman/blob/1ff0a0e6ae7062904897d082c07f80427a4cddf0/src/Intelliman.AppHost/HistoryRecoveryTestState.bicep)
(history). Compiled template SHA-256:

- PublicationRecoveryTestState: `710101fb9244e2e602adb368779a40d5fb10e000edb7c999cb4359a685a5a6eb`
- RecoveryControlTestState: `bfbc1c8eaed7a92764ef3702c0aadfad8d283bd077f95fec4acf3853f339653d`
- ReplayTestState: `22a4270af33dd7099f03a7e25cdea8723d686261ceb0e323b1ff36c9583bb95e`
- SessionNoticeTestState: `cfc6953623ebb73691c2ec068493155760176e7a1f56c143097352a9301cf772`
- DashboardTestAccess: `88361a78851490eea2c5c4ca33a54edf497f61ad6dfeef47a322d4c4d410b5aa`
- HistoryRecoveryTestState: `20fdb11ada2256efd90e0dea1f10d9d6bf56d40205108ebdc41072a559ea941f`

The old Direct management inventory originally required only the six
MVP grants and mistakenly classified these authorized state preparations
as unexpected workload access. The check now distinguishes the original
six required grants from the twelve exact optional TEST ones. It requires
no extra configuration setting, accepts optional grants only at the precise
existing table/queue resources on their already-owned roles, and does not
permit a namespace, subscription or cross-environment exception. Missing
original grants, unknown identities, wrong roles, conditional or duplicate
assignments remain actionable. Forty-four targeted Direct access tests and
all 679 offline Python CI fixtures passed. No Azure permission was changed
by the inventory-check correction.

The combined reliability source remains in a draft branch pending shared
package pins, actual Basic/retained-source/recovery TEST evidence and
appropriate released-image acceptance. The dedicated dead-letter operator
identity/receiver grant, preprocessor and group/invitation operations are
not included in this state preparation. None of the remaining issues is
closed on the basis of these infrastructure receipts alone.
