# intelliman documentation

Design version 0.4 | 14 December 2026, New Zealand | Scaffold implemented; provider features and mandatory PoC remain to be completed

intelliman is a configurable C# application for capturing posts from ordinary WhatsApp groups and public Facebook Pages, then publishing original text and images into configured WhatsApp groups. Its repository is [niobium-nz/intelliman](https://github.com/niobium-nz/intelliman).

The owner accepted the architecture and smaller production MVP, with one clarification: the Podman Edge may retain WhatsApp authentication locally. WAHA's own persistent session files are the default. A minimal local SQLite authentication helper is permitted only if needed, without adding Niobium SQLite support. Ordinary application records remain in Azure Table, images remain in Blob, and the design does not restore local post journaling or offline media spooling.

Acceptance is a design decision. The [scaffold verification](development/verification.md) separately records the implemented local host, package integration and test evidence. The accepted design does not establish an Azure hosting PoC, trusted CI harness or production deployment. A bounded public Facebook Page discovery read is recorded separately and is not the application PoC.

## Core PoC

The [eight bounded checks](evidence/core-poc.md) include [queue delivery from zero](evidence/core-poc.md#f05-live-queue-delivery), sender ownership and the CheckpointNZ source trial. [IM-104](https://github.com/niobium-nz/intelliman/issues/10) awaits the release owner's decision.

## Implemented scaffold

- [Build and run](development/build-and-run.md): project boundaries, role profiles, local endpoints and tests.
- [AppHost](development/apphost.md): independent local processes and local-only Basic/Storage resource export.
- [Dependency baseline](development/dependency-baseline.md): published Niobium/tooling versions and verified build corrections.
- [Verification](development/verification.md): test/coverage results and execution limits.
- [Deployment inputs](development/deployment-inputs.md) records the verified TEST login, confirmed choices and outstanding runtime access.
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
| [GitHub issues](https://github.com/niobium-nz/intelliman/issues) | Search by planning key. The [original issue index](backlog/ISSUE_INDEX.md) uses earlier issue numbers. |
| [Configuration examples](examples/README.md) | Illustrative role, provider, storage and scaling settings; not a runnable release. |
| [Facebook discovery evidence](evidence/facebook-public-read.md) | Sanitized observation from the bounded CheckpointNZ public-provider read and the untested capabilities. |

## Accepted deployment shape

One versioned `Intelliman.Server` image supports configuration-selected Edge, Preprocessor and Dispatcher roles under the `Intelliman` options root. `Intelliman.Contracts`, `Intelliman.Core` and `Intelliman.AppHost` follow the documented Niobium ownership conventions. WAHA is a separate vendor image.

The always-on Podman Edge enables only the configured source watchers. A Facebook-only Edge needs no WAHA or WhatsApp account. A WhatsApp Edge owns its reader account and local authentication volume. The Azure Dispatcher owns a different sending session, invokes its own local WAHA container and may scale to zero. Its persistent authentication and exclusive runtime ownership remain mandatory PoC gates; the Edge-local exception does not validate Azure Files or remove those gates.

Direct mode uses one Service Bus Basic queue per isolated environment, `dispatchpostcommand`, through Dapr. The first production release forwards original text and images. Optional preprocessing is a separate Azure Container App and adds `preprocesspostcommand` only in its later release. AppHost owns Azure infrastructure definitions; the deployed application and WAHA own runtime behavior.

Facebook source scope is public third-party Pages and their own published posts, with CheckpointNZ as the example. The PoC selects one backend for MVP: the observed ScrapeCreators public-data candidate or approved Meta Graph access. Meta Page Public Content Access approval applies to the Graph route. A discovery response does not prove ongoing polling, image retrieval or the complete relay.

## Delivery and evidence boundaries

The plan contains six epics and 26 work items, identified as `IM-101` through `IM-126`. Four feasibility items precede eight production MVP items; six reliability, three AI, three administration and two operational items follow. The scaffold is tracked in [IM-101 (#7)](https://github.com/niobium-nz/intelliman/issues/7).

The MVP is functional forwarding with isolated TEST and PROD, normal authentication, configured target authorization and truthful callback outcomes. Outbox, per-target delivery records, custom retry, recovery scheduling, email, performance engineering and comprehensive outage guarantees remain later work. Post ordering and loop prevention are not requirements.

Adopt the inspected Niobium architecture, naming, test, review and delivery conventions for the implemented scope. Initial workflow installation and activation are implementation tasks: a documentation change cannot certify CI that does not yet exist. Test results and release claims must identify the actual code, packages, configuration and deployed environment they verify.
