# Engineering guides and evidence

**Start here for current MVP:** [independent monitor and sender design](independent-roles.md). The old combined preparation/private deployment-config Blob and shared revision are retired rather than accepted; role-specific actual release gates remain. Use the older handoff guides only as historical evidence.

Start with the [task index](../README.md), [agent workflow](agent-guidance.md) and [project instructions](../../AGENTS.md). Check the [dated release and acceptance record](current-engineering-status.md), [owner decisions](../06_Decisions_and_Conversation_Context.md), [issue mapping](../backlog/ISSUE_INDEX.md) and [review process](../pr-approval-handoff.md) for the selected work.

Each task links to the rule, implementation and relevant checks in one guide. Use the adjacent notes for specific design details and evidence. Recorded versions, environments and approvals apply to their original work. Confirm [current issues](https://github.com/niobium-nz/intelliman/issues), native runs and installed state before an operation.

## Start here by work area

- [Build and composition](#build-and-compose-the-application)
- [Capture and routing](#capture-route-and-deliver-posts)
- [Delivery and recovery](#recover-interrupted-work)
- [Account and group operations](#operate-accounts-and-groups)
- [Infrastructure and releases](#prepare-infrastructure-and-releases)
- [Operational verification](#verify-operations)
- [Evidence and historical checkpoints](#structured-evidence)

<a id="complete-tracked-markdown-note-inventory"></a>

## Build and compose the application

| Task and current rule | Supporting notes and dated evidence |
| --- | --- |
| [Build the solution and check role startup](build-and-run.md) | [Project declarations](project-inventory.md), [Original scaffold verification](verification.md), [Combined source handoff](combined-independent-runtime-handoff.md), [Retry package checks](combined-retry-package-gate-903af6.md), [Draft coverage receipt](release-coverage-8ebb2d2.md) |
| [Update package versions and build profiles](dependency-baseline.md) | [Signed framework adoption](framework-signed-adoption.md), [First package integration](official-first-wave-integration.md), [Optional adapter integration](official-optional-adapter-integration.md), [AI preview release](ai-preview1-public-release-receipt.md), [WAHA release](waha-124-public-release-receipt.md), [Initial adapter release](official-first-wave-release.md), [First hosted verification](official-first-wave-hosted-ci.md) |
| [Compose local roles and inspect Azure exports](apphost.md) | [Azure inputs](deployment-inputs.md) |
| [Compare TEST and PROD under the common model](environment-parity-audit.md) | [Common hosting model](common-hosting-foundation.md), [Relay migration](relay-parity-migration.md) |
| [Locate bounded feasibility probes and original results](im-101-scope.md) | [F01 through F08](../evidence/core-poc.md) |

## Capture, route and deliver posts

| Task and current rule | Supporting notes and dated evidence |
| --- | --- |
| [Validate route aliases, next hops and revisions](routing-configuration.md) | [Draft validation](routing-draft-validation.md) |
| [Change Direct state, identity or media handling](direct-storage.md) | [Outbox](publication-outbox.md) |
| [Poll public Facebook Pages through one backend](page-polling.md) | [LurkAPI evaluation](lurkapi-compatibility.md), [Meta access evaluation](meta-ppca-evaluation.md), [Durable outage test](page-durable-capture-outage-proof.md) |
| [Capture authorized WhatsApp group posts on Edge](reader-capture.md) | [Reader history](source-history-reconciliation.md) |
| [Consume dispatch jobs and verify sender outcomes](direct-dispatch.md) | [Durable coordinator](durable-dispatch-coordinator.md) |
| [Route posts through the optional Preprocessor](preprocessor-worker.md) | [Rewrite model](versioned-rewrite.md), [Recovered runtime](preprocess-runtime-recovery.md) |

## Recover interrupted work

| Task and current rule | Supporting notes and dated evidence |
| --- | --- |
| [Persist a source publication before queue handoff](publication-outbox.md) | [Table and Blob adapters](publication-storage-adapters.md) |
| [Reconcile bounded Page and WhatsApp history](source-history-reconciliation.md) | [Retained text recovery](whatsapp-retained-history-candidate.md), [Staging preflight](whatsapp-history-staging-proof.md) |
| [Guard durable delivery per target and operation](durable-dispatch-coordinator.md) | [Original ledger design](target-delivery-ledger.md) |
| [Bound target retries and reconcile uncertain sends](target-retry-policy.md) | [TEST history controls](target-history-test-projection.md) |
| [Schedule cloud recovery and materialize missing targets](publication-recovery-runtime.md) | [Publication sweep](publication-recovery-scheduling.md), [Missing target detection](acknowledged-publication-recovery.md), [Target sweep](target-recovery-scheduling.md), [UTC cron receipt](im117-cron-2000-actual-receipt.md), [Initial runtime wiring](m2-runtime-handoff.md), [Reliability handoff](m2-handoff.md), [TEST state preparation](reliability-test-state-preparation.md) |
| [Inspect the Basic dead-letter queue and admit repairs](basic-dead-letter-repair.md) | [Initial inspection policy](dead-letter-inspection.md), [Repair storage proof](basic-repair-fixture-proof.md) |
| [Pause recovery, resume a job or authorize replay](operator-replay-runtime.md) | [Recovery scope](recovery-control-owned-custody.md), [Replay scope](replay-owned-custody.md), [Historical TEST initialization](recovery-gate-bootstrap.md), [Initial recovery model](operator-recovery-foundation.md), [Operator handoff](operator-runtime-handoff.md) |
| [Verify session incidents and email delivery](session-notice-test-projection.md) | [Verified reader identity](reader-notice-account-evidence.md), [Notice coverage](admin-session-notice-coverage-handoff.md) |
| [Read scoped status and use private recovery controls](private-dashboard-runtime.md) | [Owned status reads](dashboard-owned-scope.md), [Console bridge](test-dashboard-console.md), [Same-job resume proof](dashboard-status-resume-actual-proof.md), [Azure fixture proof](dashboard-azure-fixture-actual-proof.md), [Original read contract](operator-dashboard-foundation.md), [Frozen runner](dashboard-status-resume-runner.md), [Status extension](dashboard-status-resume-extension.md) |

## Operate accounts and groups

| Task and current rule | Supporting notes and dated evidence |
| --- | --- |
| [Link WhatsApp accounts and save verified group aliases](whatsapp-onboarding.md) | [Schema migration](onboarding-parity-migration.md), [Dedicated WAHA runtime](onboarding-waha-adapter.md), [Hosted integration](hosted-onboarding-integration.md), [Owner quickstart](prod-owner-quickstart.md), [Pause measurements](issue-173-pause-trace.md) |
| [Open and close a protected operator window](hosted-operator-access.md) | [Window and early close](onboarding-operator-window.md) |
| [Read an existing account from its original owner](legacy-owner-inventory.md) | [Existing-account UI](legacy-onboarding-ui.md), [Original catalog handoff](onboarding-legacy-handoff.md), [Original destination transfer](selection-transfer.md) |
| [Validate and prepare a private routing draft](routing-draft-validation.md) | [Owner quickstart](prod-owner-quickstart.md) |
| [Authorize group membership reads and changes](group-administration-operator.md) | [Initial policy](group-administration-policy.md), [Audit composition](group-admin-durable-composition-proof.md), [Recovered source](group-administration-recovery-handoff.md) |
| [Validate consent and deliver an existing invitation link](invitation-consent-table-projection.md) | [Disabled standby model](common-invitation-standby-model.md), [Admission model](private-invitation-admission.md), [Initial runtime](private-invitation-runtime-handoff.md), [Lost claim proof](invitation-uncertain-custody-proof.md) |

## Prepare infrastructure and releases

| Task and current rule | Supporting notes and dated evidence |
| --- | --- |
| [Check deployment inputs and environment access](deployment-inputs.md) | [TEST authority](../06_Decisions_and_Conversation_Context.md#17-standing-approval-for-isolated-test-operations-on-27-december-2026-nzdt) |
| [Publish a checked image and prepare its immutable pin](workflow-release-receipts.md) | [First release readiness](first-wave-ordinary-release-readiness.md) |
| [Export and check the Direct worker model](direct-worker.md) | [Reliability model](test-reliability-sender-projection.md), [Recovery control model](gated-test-dispatch-projection.md) |
| [Prepare the independent stopped Azure sender](prepared-sender-standby.md) | [Historical combined draft evidence only](routing-draft-validation.md) |
| [Stage an isolated stopped on-prem monitor](edge-pod.md) | [Historical durable source staging](edge-durable-staging.md) |
| [Qualify the independent rootless monitor host confinement boundary (design only)](monitor-host-confinement.md) | [Independent role design](independent-roles.md) |
| [Historical deployment-config transfer and independent native health evidence](edge-prepared-handoff.md) | [Independent stopped monitor](edge-pod.md) |
| [Promote and verify a stopped hosted operator](hosted-operator-promotion.md) | [Release receipts](workflow-release-receipts.md) |
| [Qualify read-only native workflow metadata](reviewed-test-promotion-native-smoke-plan.md) | [Read-only preview proposal](reviewed-test-preview-reconciliation.md), [Connector intent proposal](reviewed-test-promotion-intent-proposal.md) |
| [Prepare a stopped PROD pilot under separate authority](prod-self-service.md) | [Unbound standby record](../evidence/prod-unbound-standby-2026-12-23.md) |

## Verify operations

| Task and current rule | Supporting notes and dated evidence |
| --- | --- |
| [Run or inspect a bounded synthetic TEST fixture](native-test-fixture-workflow.md) | [Reusable fixture evidence](reusable-fixture-proof.md) |
| [Inspect operational health and compare inventory](operations-health-comparison.md) | [Inventory collector](operational-metadata-health.md), [Queue presence](operational-queue-presence.md) |
| [Assess retention readiness without deleting evidence](retention-inventory-review.md) | [Lifecycle policy](lifecycle-capacity.md) |
| [Measure capacity and interpret cost metadata](lifecycle-capacity.md) | [Operational inventory](operations-health-comparison.md) |

## Structured evidence

- [Original scope and later independent work](independent-work-plan.md), [historical acceptance map](independent-work-acceptance-map.md) and [automation review](operational-automation-review.md).
- [IM-117 cron observation](evidence/im117-cron-2000-actual.json) and [scope of the run](im117-cron-2000-actual-receipt.md).
- [Public Page discovery](../evidence/facebook-public-read.md), [pinned Page observation](../evidence/pinned-page-read-2026-12-23.md) and [TEST Edge federation evidence](../evidence/test-edge-federation-handoff-2026-12-22.md).
- [Notice fixture](../../scripts/direct/notice-hosted-fixture/README.md), [withdrawn foundation](../../scripts/direct/notice-fixture-foundation/README.md), [withdrawn overlay](../../scripts/direct/notice-hosted-reusable/README.md) and [preprocessing receipt](../../scripts/direct/preprocess-fixture/management/actual-test-receipt.md).

See [configuration examples](../examples/README.md), [diagrams](../diagrams/README.md), [backlog](../backlog/README.md) and [workflow definitions](../../.github/workflows) for related material.
