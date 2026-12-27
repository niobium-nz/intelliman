# intelliman documentation

Design version 0.4 | 14 December 2026, New Zealand | All eight PoC checks passed. The owner approved functional MVP development.

intelliman is a configurable C# application for capturing posts from ordinary WhatsApp groups and public Facebook Pages, then publishing original text and images into configured WhatsApp groups. Its repository is [niobium-nz/intelliman](https://github.com/niobium-nz/intelliman).

The owner accepted the architecture and smaller production MVP, with one clarification: the Podman Edge may retain WhatsApp authentication locally. WAHA's own persistent session files are the default. A minimal local SQLite authentication helper is permitted only if needed, without adding Niobium SQLite support. Ordinary application records remain in Azure Table, images remain in Blob, and the design does not restore local post journaling or offline media spooling.

The [scaffold verification](development/verification.md) covers the local host, package integration and tests. The [TEST closeout](06_Decisions_and_Conversation_Context.md#13-test-closeout-on-18-december-2026-utc) records the PoC deliveries. The [subsequent IM-106 client check](development/apphost.md#verify-the-published-waha-client-with-sender-a) and [Direct storage verification](development/direct-storage.md#verified-test-image) cover the published MVP components.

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

Direct mode uses one Service Bus Basic queue per isolated environment, `dispatchpostcommand`, through Dapr. The first production release forwards original text and images. Optional preprocessing is a separate Azure Container App and adds `preprocesspostcommand` only in its later release. AppHost owns Azure infrastructure definitions; the deployed application and WAHA own runtime behavior.

The MVP uses `ScrapeCreatorsPublic` for posts authored by configured public third-party Pages. [F07](evidence/core-poc.md#live-page-and-local-publication) verified the CheckpointNZ example through local publication. Each additional Page needs its own access and identity checks.

## Delivery and evidence boundaries

The plan contains six epics and 26 work items, identified as `IM-101` through `IM-126`. Four feasibility items precede eight production MVP items; six reliability, three AI, three administration and two operational items follow. The scaffold is tracked in [IM-101 (#7)](https://github.com/niobium-nz/intelliman/issues/7).

The MVP is functional forwarding with isolated TEST and PROD, normal authentication, configured target authorization and truthful callback outcomes. Outbox, per-target delivery records, custom retry, recovery scheduling, email, performance engineering and comprehensive outage guarantees remain later work. Post ordering and loop prevention are not requirements.

Follow the [review process](pr-approval-handoff.md) for changes. CI verifies the implemented scope. Record deployed TEST evidence and production authorization separately.
