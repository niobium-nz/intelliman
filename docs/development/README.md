# Development documents and evidence index

This map enumerates the tracked development notes and dated evidence. Read the governing [AGENTS](../../AGENTS.md), [accepted design and documentation index](../README.md), [owner decisions](../06_Decisions_and_Conversation_Context.md), [PR review process](../pr-approval-handoff.md), [original issue mapping](../backlog/ISSUE_INDEX.md) and [current engineering status](current-engineering-status.md) before changing a feature. A document may describe an earlier proposal, version, receipt or fixture; read the linked current issue and verify exact native source/run/installed-state evidence. Historical scope is not current approval.

## Start here by work area

| Area | Current reading |
| --- | --- |
| Source, build and review | [Build](build-and-run.md), [verification](verification.md), [dependency baseline](dependency-baseline.md), [current status](current-engineering-status.md), [PR process](../pr-approval-handoff.md) |
| Shared deployment and parity | [AppHost](apphost.md), [environment parity](environment-parity-audit.md), [common hosting](common-hosting-foundation.md), [deployment inputs](deployment-inputs.md) |
| Image publication and stopped operator | [Release receipts](workflow-release-receipts.md), [hosted promotion](hosted-operator-promotion.md), [reviewed TEST intent](reviewed-test-promotion-intent-proposal.md), [separate read-only preview proposal](reviewed-test-preview-reconciliation.md), [native qualification](reviewed-test-promotion-native-smoke-plan.md) |
| Edge custody and operator onboarding | [Edge deployment](edge-pod.md), [prepared handoff](edge-prepared-handoff.md), [WhatsApp onboarding](whatsapp-onboarding.md), [hosted access](hosted-operator-access.md), [owner quickstart](prod-owner-quickstart.md) |
| Feature progress and acceptance | [Independent plan](independent-work-plan.md), [historical acceptance map](independent-work-acceptance-map.md), [operational automation](operational-automation-review.md), [live issues](https://github.com/niobium-nz/intelliman/issues) |

## Complete tracked Markdown note inventory

The names below remain intact so existing links and historical evidence can be located. Check the dates, actual scope, explicit limits and subsequent evidence; a title is not a current acceptance statement.
- [acknowledged-publication-recovery](acknowledged-publication-recovery.md) — Acknowledged publication materialization recovery (#23)
- [admin-session-notice-coverage-handoff](admin-session-notice-coverage-handoff.md) — Group administration / session-notice test evidence
- [ai-preview1-public-release-receipt](ai-preview1-public-release-receipt.md) — IM-119 / #25: verified public reusable AI package preview
- [apphost](apphost.md) — AppHost scaffold and offline Azure model
- [basic-dead-letter-repair](basic-dead-letter-repair.md) — Basic Service Bus DLQ inspection and repair intent (IM-116 / #22)
- [basic-repair-fixture-proof](basic-repair-fixture-proof.md) — IM-116 / #22 isolated application/storage repair receipt
- [build-and-run](build-and-run.md) — Build and run the intelliman scaffold
- [combined-independent-runtime-handoff](combined-independent-runtime-handoff.md) — Scoped independent work, combined source custody
- [combined-retry-package-gate-903af6](combined-retry-package-gate-903af6.md) — Combined retry and final route regression package-only verification
- [common-hosting-foundation](common-hosting-foundation.md) — Common unbound private hosting foundation
- [common-invitation-standby-model](common-invitation-standby-model.md) — Common invitation standby model (#185, source only)
- [current-engineering-status](current-engineering-status.md) — Current engineering status (28 December 2026 NZDT)
- [dashboard-azure-fixture-actual-proof](dashboard-azure-fixture-actual-proof.md) — Corrected disposable dashboard TEST fixture: actual Azure acceptance
- [dashboard-owned-scope](dashboard-owned-scope.md) — Dashboard owned-scope projection
- [dashboard-status-resume-actual-proof](dashboard-status-resume-actual-proof.md) — Detailed dashboard status and paused same-job resume: actual isolated TEST acceptance
- [dashboard-status-resume-extension](dashboard-status-resume-extension.md) — Focused dashboard status and same-job resume evidence extension (source only)
- [dashboard-status-resume-runner](dashboard-status-resume-runner.md) — Detailed status and same-job resume native runner: exact frozen input
- [dead-letter-inspection](dead-letter-inspection.md) — Basic queue failure handling (#22 / IM-116)
- [dependency-baseline](dependency-baseline.md) — Scaffold dependency baseline
- [deployment-inputs](deployment-inputs.md) — intelliman deployment inputs
- [direct-dispatch](direct-dispatch.md) — Direct Dispatcher
- [direct-storage](direct-storage.md) — Direct routing and storage
- [direct-worker](direct-worker.md) — Direct worker model and release checks
- [durable-dispatch-coordinator](durable-dispatch-coordinator.md) — Durable dispatch coordinator (IM-114 / #20)
- [edge-durable-staging](edge-durable-staging.md) — Canonical durable source staging (TEST, IM-113/115/120)
- [edge-pod](edge-pod.md) — Stage the Direct Edge pod
- [edge-prepared-handoff](edge-prepared-handoff.md) — Native Edge prepared handoff (#176 / #174)
- [environment-parity-audit](environment-parity-audit.md) — QA / PROD environment parity audit (26 December 2026)
- [first-wave-ordinary-release-readiness](first-wave-ordinary-release-readiness.md) — First-wave ordinary release readiness (source-only)
- [framework-signed-adoption](framework-signed-adoption.md) — Signed shared-framework adoption (#180)
- [gated-test-dispatch-projection](gated-test-dispatch-projection.md) — Optional TEST Dispatcher recovery controls (#24 / #31)
- [group-admin-durable-composition-proof](group-admin-durable-composition-proof.md) — Group administration durable composition fixture (IM-122 / IM-123)
- [group-administration-operator](group-administration-operator.md) — IM-122/123: private group administration
- [group-administration-policy](group-administration-policy.md) — Scoped group administration (#29, IM-123): offline model
- [group-administration-recovery-handoff](group-administration-recovery-handoff.md) — 29 exact recovered source custody
- [hosted-onboarding-integration](hosted-onboarding-integration.md) — Hosted onboarding integration acceptance
- [hosted-operator-access](hosted-operator-access.md) — Hosted onboarding access contract
- [hosted-operator-promotion](hosted-operator-promotion.md) — One-operation checked stopped hosted operator promotion (#175)
- [im-101-scope](im-101-scope.md) — IM-101 scaffold scope and verification
- [im117-cron-2000-actual-receipt](im117-cron-2000-actual-receipt.md) — IM-117 actual isolated UTC cron + queue recovery receipt
- [independent-work-acceptance-map](independent-work-acceptance-map.md) — Independent acceptance map, 25 December 2026 UTC (05:21 hosted and release checkpoint)
- [independent-work-plan](independent-work-plan.md) — Independently actionable backlog while PROD account configuration is pending
- [invitation-consent-table-projection](invitation-consent-table-projection.md) — Optional invitation consent point-reader (#172, #184)
- [invitation-uncertain-custody-proof](invitation-uncertain-custody-proof.md) — Invitation lost-claim and terminal dedupe proof (#172)
- [issue-173-pause-trace](issue-173-pause-trace.md) — 173: TEST-only named pause phase measurement (WIP, no live release)
- [legacy-onboarding-ui](legacy-onboarding-ui.md) — Existing-account management in the private onboarding UI (#171)
- [legacy-owner-inventory](legacy-owner-inventory.md) — Legacy owner inventory checkpoint (#171)
- [lifecycle-capacity](lifecycle-capacity.md) — Intelliman lifecycle and capacity (IM-126)
- [lurkapi-compatibility](lurkapi-compatibility.md) — Evaluate LurkAPI for public Page capture
- [m2-handoff](m2-handoff.md) — Independent reliability and later-stage implementation handoff
- [m2-runtime-handoff](m2-runtime-handoff.md) — Reliability runtime integration — source-only staging
- [meta-ppca-evaluation](meta-ppca-evaluation.md) — Evaluate Meta Page Public Content Access without delivery
- [native-test-fixture-workflow](native-test-fixture-workflow.md) — Reusable isolated native TEST fixture (#178)
- [official-first-wave-hosted-ci](official-first-wave-hosted-ci.md) — Official first-wave hosted main CI acceptance
- [official-first-wave-integration](official-first-wave-integration.md) — Ordinary first-wave public-package Intelliman integration
- [official-first-wave-release](official-first-wave-release.md) — Public first-wave adapter release
- [official-optional-adapter-integration](official-optional-adapter-integration.md) — Verified signed optional adapter integration and public image release
- [onboarding-legacy-handoff](onboarding-legacy-handoff.md) — Existing WhatsApp joins in the onboarding console (#171)
- [onboarding-operator-window](onboarding-operator-window.md) — Operator access window
- [onboarding-parity-migration](onboarding-parity-migration.md) — Shared onboarding configuration migration (#183, work in progress)
- [onboarding-waha-adapter](onboarding-waha-adapter.md) — Dedicated WAHA onboarding runtime
- [operational-automation-review](operational-automation-review.md) — Operational automation review (#174–#178)
- [operational-metadata-health](operational-metadata-health.md) — Automated operational metadata inventory (#177)
- [operational-queue-presence](operational-queue-presence.md) — Operational queue-presence reporting
- [operations-health-comparison](operations-health-comparison.md) — Operational metadata change reporting
- [operator-dashboard-foundation](operator-dashboard-foundation.md) — Operator dashboard read contract (IM-125 / #31)
- [operator-recovery-foundation](operator-recovery-foundation.md) — Operator recovery and session notification foundation (#24)
- [operator-replay-runtime](operator-replay-runtime.md) — Audited deliberate replay and same-job resume (#24)
- [operator-runtime-handoff](operator-runtime-handoff.md) — Private reliability operator, notification and dashboard runtime
- [page-durable-capture-outage-proof](page-durable-capture-outage-proof.md) — Page durable capture outage proof (IM-113 / #19)
- [page-polling](page-polling.md) — Public Page polling
- [prepared-sender-standby](prepared-sender-standby.md) — Prepared sender standby (#174)
- [preprocess-runtime-recovery](preprocess-runtime-recovery.md) — IM-120 recovered working custody
- [preprocessor-worker](preprocessor-worker.md) — Optional preprocessing runtime (IM-120)
- [private-dashboard-runtime](private-dashboard-runtime.md) — Private status dashboard runtime (IM-125 / #31)
- [private-invitation-admission](private-invitation-admission.md) — Private invitation admission (#172), offline only
- [private-invitation-runtime-handoff](private-invitation-runtime-handoff.md) — 172 synthetic runtime checkpoint
- [prod-owner-quickstart](prod-owner-quickstart.md) — PROD: onboard an account and define your relay
- [prod-self-service](prod-self-service.md) — Owner-operated PROD pilot configuration (#17, #18)
- [publication-outbox](publication-outbox.md) — IM-113 / #19: durable Direct publication foundation
- [publication-recovery-runtime](publication-recovery-runtime.md) — Opt-in Dispatcher publication recovery (#23)
- [publication-recovery-scheduling](publication-recovery-scheduling.md) — Cloud publication recovery loop (#23) — isolated candidate
- [publication-storage-adapters](publication-storage-adapters.md) — IM-113 publication storage adapter evidence
- [reader-capture](reader-capture.md) — Optional WhatsApp reader
- [reader-notice-account-evidence](reader-notice-account-evidence.md) — Verified Reader metadata for incident notices (#24)
- [recovery-control-owned-custody](recovery-control-owned-custody.md) — Recovery control owning custody
- [recovery-gate-bootstrap](recovery-gate-bootstrap.md) — Historical TEST recovery admission gate initialization
- [relay-parity-migration](relay-parity-migration.md) — Shared relay and publication recovery admission (#182, first slice)
- [release-coverage-8ebb2d2](release-coverage-8ebb2d2.md) — Exact combined source-draft authored coverage receipt
- [reliability-test-state-preparation](reliability-test-state-preparation.md) — Isolated TEST reliability state preparation, 24 December 2026 UTC
- [replay-owned-custody](replay-owned-custody.md) — Replay owned-custody compatibility
- [retention-inventory-review](retention-inventory-review.md) — Retention inventory review (IM-126 / #32)
- [reusable-fixture-proof](reusable-fixture-proof.md) — Reusable isolated fixture proof (#178)
- [reviewed-test-preview-reconciliation](reviewed-test-preview-reconciliation.md) — Proposal: reviewed no-login stopped TEST preview and reconciliation (IM-111 / #175)
- [reviewed-test-promotion-intent-proposal](reviewed-test-promotion-intent-proposal.md) — Proposal: connector-reviewed stopped TEST promotion intent (IM-111 / #175)
- [reviewed-test-promotion-native-smoke-plan](reviewed-test-promotion-native-smoke-plan.md) — Read-only native metadata smoke and diagnostic (IM-111 / #175)
- [routing-configuration](routing-configuration.md) — Configure relay routes
- [routing-draft-validation](routing-draft-validation.md) — Operator logical routing draft validation (#174)
- [selection-transfer](selection-transfer.md) — Transfer the original TEST destination
- [session-notice-test-projection](session-notice-test-projection.md) — Optional TEST session notices (#24)
- [source-history-reconciliation](source-history-reconciliation.md) — IM-115 / #21: bounded source history reconciliation foundation
- [target-delivery-ledger](target-delivery-ledger.md) — Target delivery ledger: offline first slice (#20, IM-114)
- [target-history-test-projection](target-history-test-projection.md) — TEST target history: one generated runtime setting (#20)
- [target-recovery-scheduling](target-recovery-scheduling.md) — Durable target recovery (#23) — isolated candidate
- [target-retry-policy](target-retry-policy.md) — Durable ordinary target retry policy (#22 / IM-116)
- [test-dashboard-console](test-dashboard-console.md) — Private recovery dashboard console (#31, #183)
- [test-reliability-sender-projection](test-reliability-sender-projection.md) — TEST-only existing sender reliability deployment projection (#23)
- [verification](verification.md) — IM-101 scaffold verification
- [versioned-rewrite](versioned-rewrite.md) — Versioned rewrite core (#26 / IM-120, offline foundation)
- [waha-124-public-release-receipt](waha-124-public-release-receipt.md) — WAHA optional retained-history, Reader evidence and invitation adapter package release
- [whatsapp-history-staging-proof](whatsapp-history-staging-proof.md) — Typed WhatsApp retained-history staging preflight (#21)
- [whatsapp-onboarding](whatsapp-onboarding.md) — Private WhatsApp onboarding (#171)
- [whatsapp-retained-history-candidate](whatsapp-retained-history-candidate.md) — IM-115 / #21: explicit retained NOWEB text recovery candidate
- [workflow-release-receipts](workflow-release-receipts.md) — Checked Server release receipts and automatic record preparation (#175)

## Structured evidence

- [IM-117 actual cron receipt (JSON)](evidence/im117-cron-2000-actual.json)

Configuration examples, diagram sources and original issue templates are indexed separately in the [documentation root](../README.md), [examples](../examples/README.md), [diagrams](../diagrams/README.md) and [backlog](../backlog/README.md). Existing native workflow definitions live under [GitHub Actions](../../.github/workflows); inspect the exact workflow on trusted source before treating a trigger as applicable.
