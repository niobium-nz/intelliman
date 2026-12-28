# intelliman: Delivery Plan and Production MVP

**Current owner decision (29 December 2026 NZDT):** [independent monitor and sender design](development/independent-roles.md) supersedes any shared deployment-configuration or shared routing-version prerequisite below. The on-prem message monitor publishes neutral source messages into Service Bus; the Azure WhatsApp sender owns receiving groups, account and release. Existing media references remain; the queue-count alert is deferred. Historical v1/v2 and later durable contracts remain explicitly separate. No new deployment acceptance is implied.

Version 0.4 | 14 December 2026, New Zealand | Smaller functional MVP after the mandatory PoC

## 1. Delivery decision

The first release target is original text and image forwarding after the bounded PoC. Check [IM-111](https://github.com/niobium-nz/intelliman/issues/17) for deployment evidence and [IM-112](https://github.com/niobium-nz/intelliman/issues/18) for pilot acceptance. This historical plan grants no release authority. See [current engineering status](development/current-engineering-status.md) and the [operational guides](development/README.md) for implementation and verification.

The Dispatcher owns its WAHA sending account and persisted session. An optional WhatsApp watcher owns a different Edge session; a Facebook-only Edge needs neither WAHA nor WhatsApp credentials. One C# application image supports configuration-selected roles. The vendor WAHA container is a separate image.

Preprocessing is a separately hosted cloud role. Its deployment independence is proved during the PoC with a pass-through harness, while the production MVP uses Direct mode and does not provision a preprocessor. OpenAI, advanced reliability, administration and richer operations follow independently where dependencies permit.

### Diagram F: Delivery stages and release dependencies

```mermaid
flowchart TD
    P["M0: Core PoC, 4 items"] --> G{"Feasibility accepted?"}
    G -->|Yes| M["M1: Production MVP, 8 items"]
    G -->|Specific blocker| E["Resolve access or hosting choice"]
    E --> P
    M --> LIVE["Original text and images live in PROD"]
    LIVE --> R["M2: Reliability, 6 items"]
    LIVE --> A["M3: AI, 3 items"]
    LIVE --> D["M4: Administration, 3 items"]
    LIVE --> O["M5: Operations, 2 items"]
    R -.->|Specific durable handoff| A
    R -.->|Relevant operational dependencies| O
```

The six milestones contain **26 executable work items** and six tracking epics. Stable IM identifiers are planning keys, not GitHub issue numbers. The companion feature plan supplies issue bodies, dependencies and acceptance criteria. The documentation PR and trackers are authorized; record actual GitHub mappings from creation receipts. Implementation and deployment remain planned.

## 2. Explicit release boundary

| Capability | Production MVP | Deferred work |
| --- | --- | --- |
| Sources | Configurable read-only WhatsApp group capture and authorized Facebook Page polling; text and supported images | History reconciliation, missed-interval detection, extra post types |
| Destinations | Configured ordinary WhatsApp groups; original text/image fanout | Per-target ledger, partial-success reconciliation, duplicate suppression |
| Application state | Existing Niobium Azure Table and Blob adapters; simple source progress/observed IDs | Outbox, durable delivery state machines, repair scans |
| Transport | Dapr, one Basic dispatch queue per environment, queue activation from zero | Custom retries, quarantine, DLQ processing, recovery scans |
| Sender authentication | Azure-owned WAHA, protected QR/status endpoint, valid-session cold resume | Automated session notifications and recovery workflows |
| Edge reader authentication | Independent local WAHA authentication on a persistent Podman volume; minimal authentication-only helper if necessary | No generic local database or offline capture feature |
| Hosting | Podman Edge; independent Azure Dispatcher; same C# build; minimum single-owner WAHA lifecycle | HA, load/capacity tuning, automated lifecycle drills |
| Preprocessing | Direct mode; separate-role feasibility is a PoC gate | Separate Preprocessor ACA, OpenAI rewriting, versioned output |
| Environments | Parallel isolated TEST/PROD, Aspire AppHost IaC, scoped CI and release process | Broader operational automation |
| Administration | Operator manually maintains additional owner administrator accounts | Member queries, join approvals, removals and audited administration |
| Operations | Basic logs, pairing/status and documented stop/rollback | Dashboard, email, replay, scheduled recovery, backup automation |

Ordinary application records remain in Azure Table and images in Blob. R29 permits the optional Edge reader to persist WAHA vendor authentication files on a local Podman volume. A minimal application-owned SQLite auth helper is allowed only if needed; it does not introduce a Niobium SQLite extension, a local message/progress store or an offline spool. No post-ordering or loop-prevention feature is planned. Input validation, endpoint authorization, configured destination restrictions and truthful completion outcomes remain part of the implemented functions; they do not imply a comprehensive error-handling or reliability subsystem.

## 3. M0: Mandatory core PoC

| Work item | Deliverable |
| --- | --- |
| IM-101 | Confirm deployment inputs and scaffold Intelliman.Contracts/Core/Server/AppHost in niobium-nz/intelliman, using the Intelliman configuration root and verified dependency versions. |
| IM-102 | Prove the Azure-owned sender: QR, normal sends, persisted authentication, zero-to-one restart and single-owner WAHA lifecycle. |
| IM-103 | Prove Basic/Dapr activation, separately hosted cloud roles, source normalization and a Facebook-only Edge. |
| IM-104 | Review evidence, resolve blockers and freeze the functional MVP baseline. |

Use actual accounts, the intended Facebook Page, real Service Bus Basic and the proposed Azure storage layout. Pin the tested WAHA image, engine, Dapr/runtime and package versions. Fixtures can test code but cannot prove provider access or hosting compatibility.

| Check | Required evidence |
| --- | --- |
| F01 | Isolated Niobium scaffold/configuration and Basic-only infrastructure. Disabled roles require no unrelated credentials; TEST/PROD bindings remain separate. |
| F02 | An operator pairs the Azure sender through the protected QR endpoint; its account sends original text and an image/caption to the approved TEST group. |
| F03 | After zero replicas, the sender resumes with still-valid persisted credentials without scanning again. Record credential writes and verify the exact durable/ephemeral WAHA storage layout. |
| F04 | One owner controls the WAHA runtime/session through replacement, including C# failure while WAHA might survive. A one-replica setting alone is insufficient evidence. No HA or soak test is required. |
| F05 | One DispatchPostCommand in an ordinary Dapr CloudEvent wakes Dispatcher from zero, restores its still-valid sender and reaches the approved TEST WhatsApp group without a preliminary HTTP wake or manual replay. Verify actual callback timeout/lock-renewal settings and ensure normal initialization does not exhaust broker deliveries. |
| F06 | Pass-through Preprocessor and Dispatcher run in separate ACA resources. The Dispatcher consumes a supplied command while Edge is stopped, with no Edge sending RPC or shared authentication. |
| F07 | A configured public third-party Page, using CheckpointNZ as the example, returns Page-authored text/images through the PoC-selected public-data or Graph backend. Its Edge profile runs without WAHA; credentials, Page-author filtering, pagination and image access are verified, preferring no personal Facebook login. |
| F08 | A real read-only WhatsApp member uses its independent local authentication volume and captures original text/image posts into the source-neutral contract without source administrator privileges. No local post spool is introduced. |

NOWEB is the default. A specific failure may justify a bounded WEBJS comparison inside IM-102; record the chosen engine and repeat affected checks. The selective persistent-auth mount remains a candidate until F03 proves its writes and filesystem compatibility. F04 establishes basic deployability, not deferred high availability.

**Facebook activation gate:** scope is confirmed as public third-party Pages, Page-authored posts only, with CheckpointNZ as an example and additional Pages configurable. Select one backend for MVP: evaluate the observed ScrapeCreators public-data API candidate, or use Meta Graph with approved PPCA and a validated app/system-user token. Record provider identity mapping, credentials, author filtering, pagination and image access. Prefer no personal Facebook login; following a Page is not API authorization. PPCA approval is required for the Graph route only. Missing access through the selected route is a named blocker. IM-104 must either retain that blocker or record an explicitly authorized narrower source pilot. A fixture, public page appearance or WhatsApp substitution cannot silently satisfy Facebook support. The recorded one-request ScrapeCreators sample is preliminary evidence, not an F07 pass or a tested relay.

IM-104 records PASS, FAIL and NOT EXECUTED separately. Sender cold resume, ownership or Basic activation failures block the proposed hosting baseline. Do not call the PoC passed merely because a different topology worked.

## 4. M1: Small production MVP

| Work item | Functional implementation |
| --- | --- |
| IM-105 | Add the smallest shared Dapr queue adapter: typed publish, queue mapping and ordinary inbound callback outcomes. |
| IM-106 | Add the smallest shared WAHA client: QR/status, incoming text/image contracts and outgoing text/image operations. |
| IM-107 | Compose source-neutral contracts, existing Table/Blob services and configuration-selected host roles. |
| IM-108 | Enable live text/image capture and verify the Edge reader retains still-valid local authentication across container recreation. |
| IM-109 | Enable authorized Facebook Page polling, normalized posts and basic repeated-poll progress. |
| IM-110 | Implement Azure-owned WhatsApp dispatch and configured destination fanout. |
| IM-111 | Provision/deploy the Basic topology through Aspire and establish Niobium TEST/PROD delivery. |
| IM-112 | Verify functional behavior and release the first production pilot. |

Reuse Intelliman.Contracts/Core/Server boundaries and Niobium domains, repositories and file services. Extend shared provider packages only for operations consumed by this slice; a generic channel framework is not a prerequisite. Package publication/restore evidence must match what the application actually consumes. The conventions audit explains these decisions and their repository sources. [Conventions](04_Niobium_Reuse_and_Evidence.md)

Provision `dispatchpostcommand` for `DispatchPostCommand` in each isolated environment. Images travel by Blob reference. Direct mode has no preprocessing, failure or recovery queue. Basic does not supply broker duplicate detection or multi-send transactions; configuration fanout is a logical job rather than an atomic WhatsApp transaction. [Architecture](01_Architecture.md)

**IM-112 release gate:** normal WhatsApp-to-WhatsApp and approved Facebook-to-WhatsApp paths work in TEST, including Facebook-only configuration, original text/images, configured destinations and sender cold resume. The Edge reader also retains its own still-valid authentication across container recreation. The exact intended application image/configuration is reviewed and promoted through the documented workflow. TEST remains available alongside PROD.

Start production with an agreed source route and destination set, observe real text/image delivery, and record a simple stop/rollback procedure that preserves credentials and stored content. A live production post must be explicitly in the release scope; it is not a read-only deployment check. Unresolved Facebook access follows the recorded IM-104 activation decision.

## 5. Later releases and dependencies

| Milestone | Work items and deliverables |
| --- | --- |
| M2-reliability: six items | IM-113 cloud persistence/outboxes; IM-114 per-target delivery and uncertain-send recovery; IM-115 source-history reconciliation/gap reporting; IM-116 bounded retries and explicit Basic DLQ handling; IM-117 cloud-owned scheduled recovery; IM-118 recovery status and durable session notifications. |
| M3-openai: three items | IM-119 shared AI suitability corrections; IM-120 separately hosted preprocessor and versioned rewrite output; IM-121 TEST acceptance and optional AI production release. |
| M4-administration: three items | IM-122 shared WAHA group-query/admin operations; IM-123 authorized queries and audited membership commands; IM-124 administration acceptance and release. |
| M5-operations: two items | IM-125 operator dashboard; IM-126 measured capacity and lifecycle operations. |

IM-120 depends on the durable handoff from IM-113. IM-123 uses the MVP's authenticated operator host plus its own scoped audit/command work; advanced retry integration is conditional. Administration does not depend on OpenAI or the entire reliability stage. Dashboard/capacity items follow their specific data and reliability dependencies, rather than one final all-features release gate.

IM-117 uses the cloud app's KEDA cron window plus a startup/periodic timer to scan its own pending work. Cron activates capacity; it does not invoke the scan. This feature follows the state/recovery logic and has no dependency on Edge-published commands. Session notification work must distinguish observable warnings from an unsupported claim of a known WhatsApp expiry timestamp. [Architecture](01_Architecture.md)

## 6. Retire the oversized acceptance gate

The previous P01-P22 catalogue is superseded by F01-F08 and each scoped feature's acceptance. It is not an implicit MVP checklist.

| Earlier cases | Revised assignment |
| --- | --- |
| P01-P03, P05-P06, P22 | Functional pairing, capture, activation and isolation retained; authentication ownership corrected to independent Azure sender. |
| P07-P11, P15-P16, P19 | Delivery/crash/history/retry/frozen-routing cases move to M2; rewrite-specific variants also belong to M3. |
| P04; P12-P13 | Administration belongs to M4; AI validation/output persistence belongs to M3. |
| P14 | Local outage capture/drain retired with the local spool. No offline capture guarantee replaces it; the local authentication exception does not restore a post spool. |
| P17-P18 | Edge-generated sweeps and broker forwarding retired. Cloud cron and explicit Basic failure handling belong to M2. |
| P20-P21 | Automated notifications/restore move later. Manual pairing and minimum runtime ownership remain functional requirements. |

## 7. Quality gates and acknowledged limits

Follow the documented Niobium feature-branch, TEST deployment, exact-commit review and protected-main-to-PROD process. Retain 90% combined and 80% per-module authored line coverage for implemented scope, independent formal approval, terminal CI evidence and reviewed workflow bootstrap. Existing applications' reliability inventories do not become relay MVP requirements. [Conventions](04_Niobium_Reuse_and_Evidence.md)

The MVP has no delivery fault-injection matrix, recovery drill, performance target, email, outbox, delivery ledger or custom retry release gate. The bounded session-lifecycle proof in F04 remains necessary to establish the requested hosting arrangement. Built-in Dapr/broker/SDK redelivery may still occur. Partial fanout can duplicate messages; failure between Table, Blob and queue writes can strand work; an Edge/Azure outage can lose posts that were never committed. There is no claim of end-to-end at-least-once recovery until the relevant later work is implemented and verified.

These are explicit release limitations accepted by the reduced scope, not abandoned requirements. Track recoverability through M2, keep access/hosting blockers visible, and close each issue only with evidence for the function it actually delivers.

## 8. Repository tracking and authentication clarification

All 26 work items and six epic issues are tracked in niobium-nz/intelliman. Use existing enhancement/documentation labels and linked epic checklists/dependencies; retain logical phases for later automation without inventing native milestone or sub-issue objects. Framework and AI implementation repositories remain separate and their PRs are linked to the intelliman tracker. The [backlog guide](backlog/CREATION_GUIDE.md) defines the machine catalogue and actual GitHub mapping procedure.

R27 governs ordinary Azure Table/Blob application state. R29 allows persistent local Edge WhatsApp authentication, defaulting to vendor files on a local volume and permitting a minimal local SQLite helper only when needed. This clarification is contained within the existing MVP items and does not add shared SQLite framework work.
