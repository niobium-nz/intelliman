# intelliman

Configurable intelligence capture, optional transformation and message dispatch for public Facebook Pages and ordinary WhatsApp groups.

For a change, use the [task index](docs/README.md), [agent instructions](AGENTS.md) and [project declarations](docs/development/project-inventory.md). The [three documentation mechanisms](docs/development/agent-guidance.md) explain how to find and check applicable decisions.

## Status

Start with the dated [current engineering status](docs/development/current-engineering-status.md) and [development document index](docs/development/README.md), then check the linked live issues and exact workflow evidence. The architecture and MVP roadmap below preserve the original accepted scope, not a claim that implementation or deployment is still at the scaffold stage.

The architecture and phased development plan are approved by the project owner as of 14 December 2026, including local WhatsApp authentication persistence on Podman Edge. The [IM-101 scaffold](docs/development/build-and-run.md) now provides the four C# project boundaries, independently configured host roles, tests and a local-only Aspire resource-model export.

**All eight bounded PoC checks passed.** The [decision record](docs/evidence/core-poc.md) covers the scaffold, sender persistence and ownership, independent queue consumers and both source integrations. In the [final TEST run](docs/evidence/core-poc.md#f05-live-queue-delivery), one queue command woke the paired Dispatcher from zero and the operator received one exact copy. The [IM-104 Go](docs/evidence/core-poc.md#release-owner-decision) authorizes the functional Direct MVP and its required Niobium packages. Production rollout, new live messages and membership changes need separate approval.

The owner confirmed Azure **West US 2 (`westus2`)** and resource prefix **`intelliman`** on 14 December 2026 (New Zealand). The first linked TEST account is Sender A and the second is Reader B. The operator linked Sender A independently in Azure and verified both controlled posts in the selected TEST group. Reader B was paused at that PoC checkpoint; current installed state requires separate evidence. GitHub Actions used OIDC to [provision and verify the two TEST queues and media storage](docs/evidence/core-poc.md#azure-test-services). The [inventory](docs/development/deployment-inputs.md) tracks outstanding runtime grants and application credentials. The local export takes explicit environment, prefix and location inputs; it does not deploy resources.

The [original published Linux AMD64 scaffold](docs/evidence/core-poc.md#published-server-image) established anonymous Docker Hub pull and isolated startup of all three roles on the same image. It had no active provider integrations. The current shared image and reviewed source pin are recorded in the [checked release receipts](docs/development/workflow-release-receipts.md); publication and pin selection are not installed-state acceptance.

The first production milestone is a small functional relay for original text and supported images. Reliability hardening, optional AI rewriting, group administration and operational improvements have separate later stages.

## Local development

Use .NET SDK `10.0.405` and Aspire CLI `17.0.1` on `PATH`; see the [tool bootstrap instructions](docs/development/build-and-run.md):

```sh
dotnet tool restore
dotnet restore Intelliman.slnx --locked-mode
dotnet build Intelliman.slnx --configuration Release --no-restore
dotnet run --project src/Intelliman.Server --launch-profile Edge
```

The original disabled-watchers local scaffold needed no Azure or provider credentials and used Niobium.Platform `5.0.94` for readiness (`/health`) and liveness (`/alive`). The current Server source pins `5.0.139`; integration startup requirements depend on the selected role and explicit configuration. See the build guide and current project/lock files rather than treating the original scaffold package/version or empty integration report as the current implementation.

See the [build guide](docs/development/build-and-run.md), [AppHost usage](docs/development/apphost.md), [dependency versions](docs/development/dependency-baseline.md) and [verification results](docs/development/verification.md).

## Review and completion

Follow the [PR approval handoff](docs/pr-approval-handoff.md) for exact branch/PR verification, separately assigned exhaustive independent code and security review, genuine eligible current-head formal approval and protected merge checks. Native automated review receipts are supplementary. GitHub Actions verifies the implemented source on feature pushes, pull requests to `main` and merged commits. The existing [automatic TEST inventory](.github/workflows/azure-test-feature.yml) runs protected-main code after qualified main or feature-push CI and is read-only, not a deployment; evaluate exact native workflow triggers, independent reviews and current stage evidence before any operational action. The [manual TEST workflow](docs/development/apphost.md#provision-test-poc-services) can provision the Basic queues and media storage for IM-103. The [Server image workflow](docs/development/deployment-inputs.md#public-docker-hub-image) checks all three roles and can publish the shared image to `docker.io/niobiumnz/intelliman` on explicit dispatch.

## Target deployment model

| Role | Deployment | Ownership |
| --- | --- | --- |
| Edge | Always-on Podman | Configurable WhatsApp and public Facebook Page watchers; optional local WAHA reader account and local authentication storage |
| Dispatcher | Azure Container App, minimum zero replicas | Its own WAHA sender account and authentication; receives Basic queue commands through Dapr and sends to configured groups |
| Preprocessor | Separate Azure Container App when enabled | Optional OpenAI transformation and publication to the dispatch queue; no WAHA account |

One versioned C# image supports the roles through configuration. The provider WAHA image is separate. A Facebook-only Edge requires no WAHA or WhatsApp credentials. Dispatcher does not depend on Edge for sending or authentication.

Application records use existing Niobium Azure Table abstractions, and images use Azure Blob. The Edge authentication exception permits provider-managed local files or a minimal local SQLite helper if needed, without adding shared SQLite support to Niobium. It does not add an offline message spool.

Service Bus uses Basic queues only. Dapr handles messaging, explicit queue scalers wake cloud consumers, and Aspire AppHost owns Azure infrastructure. TEST and PROD remain isolated and run in parallel. There is no post-ordering or loop-prevention requirement.

## Documentation

- [Architecture and requirements](docs/01_Architecture.md)
- [Detailed implementation design](docs/02_Implementation_Design.md)
- [Delivery stages and small production MVP](docs/03_Delivery_Plan.md)
- [Niobium reuse, conventions and evidence](docs/04_Niobium_Reuse_and_Evidence.md)
- [Feature development plan](docs/05_Feature_Development_Plan.md)
- [Approved decisions and conversation context](docs/06_Decisions_and_Conversation_Context.md)
- [Diagrams in Markdown and Mermaid](docs/diagrams/README.md)
- [Illustrative configuration](docs/examples/README.md)
- [Current GitHub issues](https://github.com/niobium-nz/intelliman/issues)
- [Bounded Facebook read evidence](docs/evidence/facebook-public-read.md)

The documentation distinguishes approved product decisions, externally documented platform behavior and untested implementation candidates. The PoC established bounded Azure WAHA credential persistence and runtime ownership; the Facebook watcher implements one backend selected through real Page-authored text/image tests. This does not establish the latest installed release or the full production pilot.

The [issue index](docs/backlog/ISSUE_INDEX.md) maps original planning keys to issues in this repository. Check the live issue for acceptance, follow-up work and changed dependencies.

See the [operational automation review](docs/development/operational-automation-review.md) for workflow-based platform operations and open maintainability work.

## Roadmap

| Stage | Work items | Outcome |
| --- | --- | --- |
| M0 | IM-101 through IM-104 | Bounded provider and hosting feasibility |
| M1 | IM-105 through IM-112 | Eight-item functional production MVP |
| M2 | IM-113 through IM-118 | Delivery reliability and recovery |
| M3 | IM-119 through IM-121 | Separately hosted optional AI preprocessing |
| M4 | IM-122 through IM-124 | Group queries and membership administration |
| M5 | IM-125 through IM-126 | Operator views and measured lifecycle/capacity work |

The original functional MVP design did not require an outbox, per-target delivery ledger, custom retry framework, recovery sweep or performance gate. Later implementation and separate acceptance of those capabilities do not change that MVP gate. Avoid claiming end-to-end recovery or duplicate elimination without the corresponding current evidence.

The [MVP issue index](docs/backlog/ISSUE_INDEX.md#m1---small-production-mvp) lists dependencies. The shared Dapr adapter ([IM-105 #11](https://github.com/niobium-nz/intelliman/issues/11)) and WAHA client ([IM-106 #12](https://github.com/niobium-nz/intelliman/issues/12)) come first.
