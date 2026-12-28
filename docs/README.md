# Find the decision for an intelliman change

**Current MVP:** [Independent on-prem monitor and Azure WhatsApp sender](development/independent-roles.md). The Service Bus queue is their message boundary. The obsolete shared deployment configuration and private deployment Blob are historical, not an ordinary setup path.

Start with [agent instructions](../AGENTS.md) and [automatic guidance](development/agent-guidance.md).
Run `python3 scripts/doc_context.py --task "recover a partial dispatch"` or pass intended file paths. Each task links to its current rule and a first check.

## Choose a task

<!-- tasks -->
| Task | Rule | First check |
| --- | --- | --- |
| [Configure the independent on-prem monitor and Azure WhatsApp sender](development/independent-roles.md#rule-independent-roles) | `independent-roles` | [IndependentQueueContractTests.cs](../tests/Intelliman.Core.Tests/IndependentQueueContractTests.cs) |
| [Choose roles and queue boundaries](01_Architecture.md#rule-design) | `design` | [AppHostModelTests.cs](../tests/Intelliman.AppHost.Tests/AppHostModelTests.cs) |
| [Separate reader and sender accounts](06_Decisions_and_Conversation_Context.md#rule-accounts) | `accounts` | [HostProfileTests.cs](../tests/Intelliman.Core.Tests/HostProfileTests.cs) |
| [Choose framework or application ownership](04_Niobium_Reuse_and_Evidence.md#rule-ownership) | `ownership` | [DirectTests.cs](../tests/Intelliman.Core.Tests/DirectTests.cs) |
| [Check requirements and release acceptance](backlog/README.md#rule-planning) | `planning` | [test_design_records.py](../scripts/ci/test_design_records.py) |
| [Review a change and verify completion](pr-approval-handoff.md#rule-review) | `review` | [test_check_reviews.py](../scripts/ci/test_check_reviews.py) |
| [Build the solution and check role startup](development/build-and-run.md#rule-build) | `build` | [HostProfileTests.cs](../tests/Intelliman.Core.Tests/HostProfileTests.cs) |
| [Update package versions and build profiles](development/dependency-baseline.md#rule-dependencies) | `dependencies` | [verify.sh](../scripts/ci/verify.sh) |
| [Compose local roles and inspect Azure exports](development/apphost.md#rule-apphost) | `apphost` | [AppHostOptionsTests.cs](../tests/Intelliman.AppHost.Tests/AppHostOptionsTests.cs) |
| [Validate route aliases, next hops and revisions](development/routing-configuration.md#rule-routing) | `routing` | [RelaySettingsTests.cs](../tests/Intelliman.Server.Tests/RelaySettingsTests.cs) |
| [Change Direct state, identity or media handling](development/direct-storage.md#rule-storage) | `storage` | [DirectTests.cs](../tests/Intelliman.Core.Tests/DirectTests.cs) |
| [Poll public Facebook Pages through one backend](development/page-polling.md#rule-page) | `page` | [PagePollingTests.cs](../tests/Intelliman.Server.Tests/PagePollingTests.cs) |
| [Capture authorized WhatsApp group posts on Edge](development/reader-capture.md#rule-reader) | `reader` | [ReaderCaptureTests.cs](../tests/Intelliman.Server.Tests/ReaderCaptureTests.cs) |
| [Consume dispatch jobs and verify sender outcomes](development/direct-dispatch.md#rule-dispatch) | `dispatch` | [DirectDispatchTests.cs](../tests/Intelliman.Server.Tests/DirectDispatchTests.cs) |
| [Persist a source publication before queue handoff](development/publication-outbox.md#rule-publication) | `publication` | [PublicationOutboxTests.cs](../tests/Intelliman.Core.Tests/PublicationOutboxTests.cs) |
| [Reconcile bounded Page and WhatsApp history](development/source-history-reconciliation.md#rule-source-history) | `source-history` | [HistoryReconciliationTests.cs](../tests/Intelliman.Core.Tests/HistoryReconciliationTests.cs) |
| [Guard durable delivery per target and operation](development/durable-dispatch-coordinator.md#rule-ledger) | `ledger` | [DurableDispatchCoordinatorTests.cs](../tests/Intelliman.Core.Tests/DurableDispatchCoordinatorTests.cs) |
| [Bound target retries and reconcile uncertain sends](development/target-retry-policy.md#rule-retry) | `retry` | [TargetDeliveryLedgerTests.cs](../tests/Intelliman.Core.Tests/TargetDeliveryLedgerTests.cs) |
| [Schedule cloud recovery and materialize missing targets](development/publication-recovery-runtime.md#rule-recovery) | `recovery` | [PublicationRecoveryCompositionTests.cs](../tests/Intelliman.Server.Tests/PublicationRecoveryCompositionTests.cs) |
| [Inspect the Basic dead-letter queue and admit repairs](development/basic-dead-letter-repair.md#rule-dlq) | `dlq` | [DeadLetterInspectionTests.cs](../tests/Intelliman.Core.Tests/DeadLetterInspectionTests.cs) |
| [Pause recovery, resume a job or authorize replay](development/operator-replay-runtime.md#rule-replay) | `replay` | [OperatorRecoveryTests.cs](../tests/Intelliman.Core.Tests/OperatorRecoveryTests.cs) |
| [Verify session incidents and email delivery](development/session-notice-test-projection.md#rule-notices) | `notices` | [SessionNotificationsTests.cs](../tests/Intelliman.Core.Tests/SessionNotificationsTests.cs) |
| [Read scoped status and use private recovery controls](development/private-dashboard-runtime.md#rule-dashboard) | `dashboard` | [OperatorDashboardTests.cs](../tests/Intelliman.Core.Tests/OperatorDashboardTests.cs) |
| [Route posts through the optional Preprocessor](development/preprocessor-worker.md#rule-preprocess) | `preprocess` | [VersionedRewriteTests.cs](../tests/Intelliman.Core.Tests/VersionedRewriteTests.cs) |
| [Authorize group membership reads and changes](development/group-administration-operator.md#rule-groups) | `groups` | [GroupAdministrationTests.cs](../tests/Intelliman.Core.Tests/GroupAdministrationTests.cs) |
| [Validate consent and deliver an existing invitation link](development/invitation-consent-table-projection.md#rule-invitations) | `invitations` | [InvitationAdmissionTests.cs](../tests/Intelliman.Core.Tests/InvitationAdmissionTests.cs) |
| [Link WhatsApp accounts and save verified group aliases](development/whatsapp-onboarding.md#rule-onboarding) | `onboarding` | [WhatsAppOnboardingTests.cs](../tests/Intelliman.Server.Tests/WhatsAppOnboardingTests.cs) |
| [Open and close a protected operator window](development/hosted-operator-access.md#rule-access) | `access` | [HostedOperatorAccessTests.cs](../tests/Intelliman.Server.Tests/HostedOperatorAccessTests.cs) |
| [Read an existing account from its original owner](development/legacy-owner-inventory.md#rule-legacy) | `legacy` | [LegacySenderCatalogScopeTests.cs](../tests/Intelliman.Server.Tests/LegacySenderCatalogScopeTests.cs) |
| [Historical combined routing draft validation](development/routing-draft-validation.md#rule-draft) | `draft` | [RoutingDraftValidatorTests.cs](../tests/Intelliman.Server.Tests/RoutingDraftValidatorTests.cs) |
| [Prepare the independent stopped Azure sender](development/prepared-sender-standby.md#rule-standby) | `standby` | [test_prepared_sender_standby.py](../scripts/ci/test_prepared_sender_standby.py) |
| [Stage an isolated stopped Edge pod](development/edge-pod.md#rule-edge) | `edge` | [test_edge_staging.py](../scripts/ci/test_edge_staging.py) |
| [Historical retired deployment-config transfer and native health evidence](development/edge-prepared-handoff.md#rule-edge-handoff) | `edge-handoff` | [test_edge_handoff.py](../scripts/ci/test_edge_handoff.py) |
| [Export and check the Direct worker model](development/direct-worker.md#rule-worker) | `worker` | [test_direct_model.py](../scripts/ci/test_direct_model.py) |
| [Check deployment inputs and environment access](development/deployment-inputs.md#rule-deploy) | `deploy` | [test_azure_feature.py](../scripts/ci/test_azure_feature.py) |
| [Prepare a stopped PROD pilot under separate authority](development/prod-self-service.md#rule-prod) | `prod` | [test_prod_package.py](../scripts/ci/test_prod_package.py) |
| [Promote and verify a stopped hosted operator](development/hosted-operator-promotion.md#rule-promotion) | `promotion` | [test_hosted_operator_install.py](../scripts/ci/test_hosted_operator_install.py) |
| [Qualify read-only native workflow metadata](development/reviewed-test-promotion-native-smoke-plan.md#rule-metadata) | `metadata` | [test_native_intent_metadata_smoke.py](../scripts/ci/test_native_intent_metadata_smoke.py) |
| [Publish a checked image and prepare its immutable pin](development/workflow-release-receipts.md#rule-release) | `release` | [test_ci_checked_image_receipt.py](../scripts/ci/test_ci_checked_image_receipt.py) |
| [Run or inspect a bounded synthetic TEST fixture](development/native-test-fixture-workflow.md#rule-fixtures) | `fixtures` | [test_edge_fixture.py](../scripts/ci/test_edge_fixture.py) |
| [Inspect operational health and compare inventory](development/operations-health-comparison.md#rule-health) | `health` | [test_operations_health.py](../scripts/ci/test_operations_health.py) |
| [Assess retention readiness without deleting evidence](development/retention-inventory-review.md#rule-retention) | `retention` | [test_retention_inventory.py](../scripts/ci/test_retention_inventory.py) |
| [Measure capacity and interpret cost metadata](development/lifecycle-capacity.md#rule-capacity) | `capacity` | [test_cost_metadata.py](../scripts/ci/test_cost_metadata.py) |
| [Compare TEST and PROD under the common model](development/environment-parity-audit.md#rule-parity) | `parity` | [test_common_hosting_foundation.py](../scripts/ci/test_common_hosting_foundation.py) |
| [Locate bounded feasibility probes and original results](development/im-101-scope.md#rule-poc) | `poc` | [TransportProbeTests.cs](../tests/Intelliman.Server.Tests/TransportProbeTests.cs) |
| [Update guidance and automatic reminders](development/agent-guidance.md#rule-documentation) | `documentation` | [test_documentation.py](../scripts/ci/test_documentation.py) |
<!-- /tasks -->

## Which record applies?

| Question | Source |
| --- | --- |
| Which roles, storage and accounts are allowed? | [Owner decisions](06_Decisions_and_Conversation_Context.md) and [architecture boundaries](01_Architecture.md) |
| What runs in this checkout? | [Work areas](development/README.md), [project and package declarations](development/project-inventory.md) and the corresponding source and tests |
| Has the work been accepted? | [Planning keys](backlog/ISSUE_INDEX.md), [dated engineering status](development/current-engineering-status.md) and [live issues](https://github.com/niobium-nz/intelliman/issues) |
| What can I deploy or operate? | [Review and completion](pr-approval-handoff.md) and the applicable [runbook](development/README.md). Verify the exact environment, authority and receipt. |
| Where is the original plan? | [Design documents](#design-and-implementation-documents), [backlog and original bodies](backlog/README.md), [diagram sources](diagrams/README.md) and [illustrative examples](examples/README.md) |

The December 2026 design sets the functional MVP boundary. Source now includes optional workflows beyond that boundary. A clean source build, a bounded proof and an installed environment answer different questions.

## Current implementation and document map

- [Current engineering status](development/current-engineering-status.md): dated exact-source checkpoint, accepted/open trackers, image and native metadata evidence, and remaining operational gates.
- [Complete development document index](development/README.md): governing guidance, active runbooks and an inventory of evidence/handoff documents.
- [Current review process](pr-approval-handoff.md) and [owner decisions](06_Decisions_and_Conversation_Context.md): current source and operational authority. Historical planning documents are not current deployment or approval instructions.

## Core PoC

The [eight bounded checks](evidence/core-poc.md) include [queue delivery from zero](evidence/core-poc.md#f05-live-queue-delivery), sender ownership and the CheckpointNZ source trial. The [IM-104 Go](evidence/core-poc.md#release-owner-decision) covers development and the required Niobium packages. Production, new live messages and membership changes need separate decisions.

## Environment parity

- [QA/PROD configuration and runtime parity audit (26 December 2026)](development/environment-parity-audit.md): exact findings, unresolved implementation gaps and acceptance standard.
- [Reviewed TEST promotion intent proposal](development/reviewed-test-promotion-intent-proposal.md): non-operative connector-access design and offline source-shape rehearsal.

## Original scaffold and implementation entry points

- [Build and run](development/build-and-run.md): project boundaries, role profiles, local endpoints and tests.
- [Private WhatsApp onboarding](development/whatsapp-onboarding.md): account links and separately verified receiving-group aliases, without activating a route.
- [AppHost](development/apphost.md): independent local processes and local-only Basic/Storage resource export.
- [Dependency baseline](development/dependency-baseline.md): published Niobium/tooling versions and verified build corrections.
- [Verification](development/verification.md): test/coverage results and execution limits.
- [Deployment inputs](development/deployment-inputs.md) records the verified TEST login, confirmed choices and outstanding runtime access.
- [Edge deployment](development/edge-pod.md) explains how to stage a stopped Podman pod for Pages, the reader or both.
- [IM-101 scope](development/im-101-scope.md): acceptance boundary and ownership of later work.

## Design and implementation documents

| Document | Purpose |
| --- | --- |
| [01: Architecture](01_Architecture.md) | Accepted requirements, independent roles, account ownership, storage boundaries, Basic queues and release scope. |
| [02: Detailed implementation design](02_Implementation_Design.md) | Contracts, role composition, source adapters, dispatch, Edge and Azure authentication, Dapr and AppHost boundaries. |
| [03: Delivery plan](03_Delivery_Plan.md) | Four PoC items, the eight-item production MVP, release gates and later increments. |
| [04: Niobium reuse, conventions and evidence](04_Niobium_Reuse_and_Evidence.md) | Commit-pinned repository conventions, shared functionality, required extensions and evidence limits. |
| [05: Feature development plan](05_Feature_Development_Plan.md) | Issue-ready implementation work, dependencies, acceptance and requirement traceability. |
| [06: Decisions and conversation context](06_Decisions_and_Conversation_Context.md) | Accepted decisions and scope clarifications that explain the current design. |
| [GitHub issues](https://github.com/niobium-nz/intelliman/issues) | The [issue index](backlog/ISSUE_INDEX.md) maps planning keys to issues and their dependencies. |
| [Configuration examples](examples/README.md) | Illustrative role, provider, storage and scaling settings; not a runnable release. |
| [Facebook discovery evidence](evidence/facebook-public-read.md) | Sanitized observation from the bounded CheckpointNZ public-provider read and the untested capabilities. |

## Accepted deployment shape

One versioned `Intelliman.Server` image supports configuration-selected Edge, Preprocessor and Dispatcher roles under the `Intelliman` options root. `Intelliman.Contracts`, `Intelliman.Core` and `Intelliman.AppHost` follow the documented Niobium ownership conventions. WAHA is a separate vendor image.

The always-on Podman Edge enables only the configured source watchers. A Facebook-only Edge needs no WAHA or WhatsApp account. A WhatsApp Edge owns its reader account and local authentication volume. The Azure Dispatcher owns a separate sending session and WAHA runtime. The [TEST sender](evidence/core-poc.md#f05-live-queue-delivery) recovered that session after scaling from zero.

Direct mode uses one Service Bus Basic queue per isolated environment, `dispatchpostcommand`, through Dapr. The first production release forwards original text and images. The [optional preprocessing role](development/preprocessor-worker.md) uses `preprocesspostcommand` in a separate Azure Container App when enabled. AppHost owns Azure infrastructure definitions; the deployed application and WAHA own runtime behavior.

The original MVP qualified `ScrapeCreatorsPublic` for Page-authored posts. The [current poller](development/page-polling.md) also supports `LurkApiPublic`. Select one provider per watcher. [F07](evidence/core-poc.md#live-page-and-local-publication) verified the CheckpointNZ example through local publication. Each additional Page needs its own access and identity checks.

## Delivery and evidence boundaries

The original plan contains six epics and 26 work items, identified as `IM-101` through `IM-126`. Four feasibility items precede eight production MVP items; six reliability, three AI, three administration and two operational items follow. The scaffold is tracked in [IM-101 (#7)](https://github.com/niobium-nz/intelliman/issues/7).

The MVP is functional forwarding with isolated TEST and PROD, normal authentication, configured target authorization and truthful callback outcomes. Outbox, per-target delivery records, custom retry, recovery scheduling, email, performance engineering and comprehensive outage guarantees remain later work. Post ordering and loop prevention are not requirements.

Follow the [review process](pr-approval-handoff.md) for changes. CI verifies the implemented scope. Record deployed TEST evidence and production authorization separately.
