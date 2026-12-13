# intelliman: Feature Development Plan

Version 0.4 | 14 December 2026, New Zealand | Small functional Production MVP and created GitHub development backlog

## 1. Release outcome and supersession

The first production release is a functional Direct relay with independently configured source watchers and an Azure-owned WhatsApp sender. It contains eight implementation/release work items after four bounded feasibility items. Reliability, performance, custom retry, outbox, history recovery and advanced operator work are later increments. This revision replaces the earlier 20-item MVP and its reliability-heavy release gate.

The active plan contains six tracking epics and 26 work items, IM-101..126. All are planned and all acceptance checkboxes are unchecked. All 32 trackers are created in niobium-nz/intelliman and verified against their actual GitHub bodies. See the [issue index](backlog/ISSUE_INDEX.md) and [documentation PR #1](https://github.com/niobium-nz/intelliman/pull/1). Feature implementation, authenticated Meta Graph access, the application/hosting PoC and production deployment remain outstanding. A bounded ScrapeCreators public-Page discovery read is recorded separately below and does not complete F07. IM identifiers are planning keys, not GitHub issue numbers.

Earlier planning definitions are retired or renamed through the explicit historical map in docs/backlog/. Their absence from the active backlog does not mean they were completed. The requirements remain traceable through R01..R29, with deferral or changed implementation recorded explicitly.

## 2. The eight-item production boundary

| Included in the functional MVP | Later work |
| --- | --- |
| Configurable WhatsAppGroup and approved FacebookPage source adapters | Historical reconciliation and source-gap reporting |
| Original text/caption and supported images, including image collections | AI rewriting in its own Preprocessor ACA |
| Direct routing through one Basic queue per environment | Cloud outbox, target evidence and application retry orchestration |
| Azure Dispatcher owns its WAHA sender and auth; Edge reader auth is independent | Duplicate reduction and uncertain-send reconciliation |
| Same C# image, role-specific configuration, Table/Blob reuse | Cloud cron recovery, DLQ repair and incident email |
| Protected QR/status on each WhatsApp-owning host; ordinary input/target authorization | Pause/resume/replay and advanced dashboard |
| Aspire IaC, scoped Podman setup and parallel isolated TEST/PROD | Capacity work, performance tests and lifecycle automation |
| Existing Niobium conventions and tests for implemented behavior | Full outage/backup/recovery acceptance programme |

MVP success means the normal forwarding path works in the selected production pilot. It does not promise an end-to-end delivery SLO, exactly-once behavior, capture during an Azure/Internet outage, automatic repair of Table/Blob/queue write gaps, or partial-fanout recovery. Inherited broker/SDK behavior still exists. A failure must not be falsely reported as success simply because custom error handling is deferred.

Ordinary application records stay in Azure Table and media in Blob. A durable local post journal, the Edge sending gateway and Edge-published cloud sweep commands are removed. R29 permits the optional Edge reader to persist vendor WhatsApp authentication files on a local Podman volume, with a minimal local authentication-only SQLite helper if necessary. This exception requires no Niobium SQLite extension and creates no offline post spool. WAHA's provider-owned authentication files and internal databases are a separate concern; the Azure persistence/ownership arrangement must pass the limited feasibility gate.

### Diagram G: Functional MVP deployment

```mermaid
flowchart TD
    FB["Public Pages: Page-authored posts"] --> EDGE
    SOURCE["Watched WhatsApp group"] --> READER
    subgraph LOCAL["On-premises Edge"]
        READER["Optional WAHA: reader account"] --> EDGE["C# Edge and Dapr"]
        LOCALAUTH[("Persistent local reader auth")] --- READER
    end
    EDGE --> Q["dispatchpostcommand queue: Basic"]
    EDGE --> STORE[("Azure Table and Blob")]
    subgraph CLOUD["Azure Dispatcher ACA, min 0"]
        DISPATCH["C# Dispatcher and Dapr"] --> SENDER["WAHA: own sender account"]
        AUTH[("PoC-approved sender auth storage")] --- SENDER
    end
    Q --> DISPATCH
    DISPATCH --> STORE
    SENDER --> TARGET["Configured destination groups"]
```

A Facebook-only Edge omits READER and every WhatsApp watcher setting. Dispatcher communicates locally with its own WAHA, never with Edge. Direct MVP does not deploy the future Preprocessor; when introduced, it is a separate ACA, with PreprocessPostCommand/preprocesspostcommand input and DispatchPostCommand/dispatchpostcommand output. TEST and PROD use the same command names in separate namespaces/resources.

Facebook source configuration is PublicThirdPartyPage with PageAuthoredOnly content. The example is https://www.facebook.com/CheckpointNZ/; other public Pages must be configurable. Resolve the selected backend's actual Page identity rather than inventing a numeric ID. The user does not administer these Pages and prefers no Facebook-user login or following requirement.

The PoC selects one backend. ScrapeCreators is the first public-data candidate: an observed bounded read returned three records for CheckpointNZ with common author metadata, text, image references and a cursor, without supplying a Facebook-user login or Page-admin token. It used one provider credit and does require the provider's service access. This does not prove image downloads, pagination, complete albums or the relay. See the [discovery summary](evidence/facebook-public-read.md) and [provider documentation](https://docs.scrapecreators.com/v1/facebook/profile/posts/). Approved Meta Graph PPCA with an appropriate app/system-user token is the alternative; its review/business-verification requirements apply only if that backend is selected. IM-109 implements one backend behind a small shared Niobium reader boundary, not both. The detailed access decision is in 02_Implementation_Design.md section 3.

## 3. Milestones and dependencies

| Milestone | Work items | Gate / release outcome |
| --- | --- | --- |
| M0 - Core feasibility and inputs | IM-101..IM-104 | IM-104: Prove F01-F08 hosting/access and select one Facebook backend: ScrapeCreators public-data candidate or approved Meta Graph. Discovery reads alone do not complete the PoC. |
| M1 - Small production MVP | IM-105..IM-112 | IM-112: Release original-content forwarding with independent watcher/sender accounts and eight implementation items. Implement only the selected Facebook backend; Meta PPCA gates only the Meta route. |
| M2 - Reliability and recovery after MVP | IM-113..IM-118 | Each item releases after its own evidence: Add cloud handoffs, target evidence, source reconciliation, failure handling, cloud scheduling and operator recovery. |
| M3 - Optional OpenAI preprocessing | IM-119..IM-121 | IM-121: Release optional rewriting in a separate queue-activated Preprocessor ACA. |
| M4 - Group administration | IM-122..IM-124 | IM-124: Release scoped member/pending-request reads and audited approval/removal through the authorized Azure sender. |
| M5 - Operational improvements | IM-125..IM-126 | Each item releases after its own evidence: Improve operator usability and measured lifecycle/capacity operations independently after the MVP. |

The dependency graph is explicit and acyclic. No MVP issue depends on later work. AI depends on the particular cloud-handoff slice it consumes, not the whole reliability milestone. Administration is independent of AI and does not require the entire recovery/email stack. Conditional dependencies apply only when the named extension is selected. A No-Go feasibility decision does not unlock implementation merely because its decision record exists.

## 4. Bounded PoC and MVP acceptance

F01..F08 are the new feasibility catalogue, coordinated with the delivery plan. They cover necessary access/hosting/functionality, not a reduced name for the previous reliability suite. The sender persistence and whole-runtime ownership precondition is necessary for the requested scale-to-zero hosting arrangement. maxReplicas=1 and Single revision alone do not prove it. A selective authentication mount is only a candidate; the whole WAHA sessions directory is not prescribed on Azure Files.

| ID | Proof | Required evidence | Limit |
| --- | --- | --- | --- |
| F01 | Isolated scaffold and Basic-only resource configuration | Build the Niobium-aligned scaffold and inspect isolated TEST settings, typed queue naming and Basic-compatible resource declarations. | Not a full production infrastructure or reliability acceptance suite. |
| F02 | Azure-owned sender pairing and original-content send | Authenticate the actual Azure sender through protected QR and post controlled original text and an image/caption to an approved TEST group. | No edge account/session may be required. |
| F03 | Sender persistence across scale-to-zero | Stop and restart the complete sender deployment; verify still-valid auth reuse, required credential writes and the selective storage layout. | No whole-session-directory network mount assumed; revoked auth can require pairing. |
| F04 | Minimum WAHA runtime and session ownership | Prove the ownership/supervision precondition during app replacement and C# failure while WAHA may survive; QR/readiness remains usable. | Necessary hosting feasibility; not HA, throughput, delivery retry or recovery engineering. |
| F05 | Basic queue activation through Dapr | Publish one normal Dapr CloudEvent containing DispatchPostCommand to actual Basic while Dispatcher is at zero with valid stored auth; queue activation alone sends it to the TEST group without operator HTTP wake or manual replay. Record startup wait, callback timeout and lock-renewal behavior; normal startup must not exhaust deliveries. | No topics, sessions, broker deduplication, broker transactions or forwarding. |
| F06 | Separate cloud roles and edge-independent dispatch | Run a pass-through preprocessor and dispatcher in separate ACA resources; dispatch a supplied command while Edge is stopped. | PoC harness only; Direct MVP need not provision Preprocessor or call OpenAI. |
| F07 | Public Page-authored source and Facebook-only edge | Choose one backend: ScrapeCreators public-data candidate or approved Meta Graph. Prove identity, Page-authored posts, paging and image retrieval, then publish with no edge WAHA or Facebook-user login assumption. | The bounded CheckpointNZ discovery read is not F07 completion. PPCA gates Meta Graph only; selected-backend failures remain named blockers. Do not implement both backends for MVP. |
| F08 | Read-only WhatsApp source capture | A read-only ordinary-group member uses independent local Edge authentication, captures real text/image posts and produces the normalized queue contract; retain its vendor auth files on a local volume. | Authentication persistence is permitted. This does not add a local post journal, offline spool, history catch-up or outage-completeness claim. |

The Facebook ownership and content decisions are settled: public third-party Pages, only their own published posts, no Page administration rights. Selected-backend access, paging, authorship and image retrieval remain feasibility gates; the observed public discovery read is not the complete F07 proof. A functioning public-data backend does not wait for Meta PPCA approval. If the selected backend remains blocked and the owner expressly chooses a narrower pilot, record that scope and keep Facebook activation blocked. This catalogue retains IM-109 as a required dependency of the requested two-source MVP. A subsequently authorized narrower release requires an explicit issue/dependency revision; it does not mark the blocked adapter complete.

IM-112 applies the standard Niobium CI and in-scope functional checks, then records actual production pilot evidence. It does not require the previous 19-of-22 reliability gate. The pilot demonstrates original text/images, selected source-to-destination routing, independent sender authentication, ordinary scale activation and TEST/PROD isolation. It does not add load testing, crash-consistent handoffs, exhaustive outage tests or retry orchestration.

## 5. Niobium ownership and delivery conventions

Intelliman.Contracts owns stable wire/storage representation and private identity/path construction; Intelliman.Core, Intelliman.Server and Intelliman.AppHost follow the corresponding documented boundaries. Configuration uses the Intelliman root. Core owns rich domains and coordinating flows. Host owns transport entry points, authorization and composition. Shared provider adapters own backend protocol/SDK mechanics. Reuse IRepository/GenericDomain and IFileService with the existing Table/Blob packages; business Table properties use EntityKey attributes rather than leaking PartitionKey/RowKey into domain language. See 04_Niobium_Reuse_and_Evidence.md, sections 2-4.

The initial shared extensions are bounded: normal typed Dapr publication/callback handling, selected WAHA session/text/image operations, and the smallest reusable Facebook Page protocol surface used by its watcher. Package names remain proposals until the appropriate existing extension point and real published versions are checked. Avoid a generic channel framework or local persistence framework ahead of need.

| Repository alias | Target | Ownership |
| --- | --- | --- |
| intelliman | niobium-nz/intelliman | All 32 trackers; application domains/flows, watchers, role composition, operator routes and AppHost |
| framework | niobium-nz/Niobium | Shared Dapr, WAHA and Facebook implementation; PRs linked to intelliman trackers |
| ai | niobium-nz/Niobium.AI | AI suitability implementation; PRs linked to intelliman trackers |

Use purpose-based GitHub setting names with environment-scoped values, TEST-only dependencies in TEST and PROD-only dependencies in PROD, separate grants/resources/session files and the documented Azure naming pattern. AppHost adapts the ownership convention to ACA; it does not copy Functions-only infrastructure or scripts. Queue names are lowercase CLR contract names, and explicit alternative destinations are deliberate routes.

Use feature/<description> branches, TEST verification/deployment for feature pushes, current-commit terminal CI evidence, native review plus genuine independent formal approval, protected main and subsequent PROD verification. The documented 90% combined authored and 80% per application-module coverage convention applies to implemented code. Deferred features are not missing MVP acceptance. A live message or membership mutation is distinct from a read-only production smoke test and must be explicit in the release scope. These are recorded conventions for future execution; no workflow or approval has been run by this planning task.

## 6. Ready, done and issue creation

Ready means the actual repository, inputs, applicable access, dependency outcomes and bounded acceptance scope are known. Done means the scoped behavior and evidence exist, with published consuming package versions where needed and the required Niobium review/release checks. A feature verified in TEST is not automatically a production release. P0 means required for its own gate; P1 and P2 are later priorities. S/M/L are initial relative sizes, not calendar estimates. No assignee or deadline is invented.

The issue package contains complete titles/bodies, JSON, CSV and a resumable creation guide. JSON is a planning format, not a native bulk-import request; CSV is a review aid. All 32 issues have been created in niobium-nz/intelliman using the existing enhancement/documentation labels, six epic checklists and body-linked dependencies. Actual issue numbers/URLs are recorded in the issue index, catalogue and inventory. Consult those records before creating any additional tracker. Logical phases remain metadata; native milestone/sub-issue identifiers are not invented.

## 7. Requirement traceability

Coverage records planned implementation, not completion. R27 keeps ordinary application records in Table and media in Blob; R29 permits only local Edge authentication. Reliability and notifications remain later work.

| Requirement | Response | Tracking issues |
| --- | --- | --- |
| R01: Ordinary WhatsApp groups | WAHA integration with actual existing groups | [IM-102 (#9)](https://github.com/niobium-nz/intelliman/issues/9), [IM-106 (#13)](https://github.com/niobium-nz/intelliman/issues/13), [IM-108 (#15)](https://github.com/niobium-nz/intelliman/issues/15), [IM-110 (#17)](https://github.com/niobium-nz/intelliman/issues/17), [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-122 (#29)](https://github.com/niobium-nz/intelliman/issues/29), [IM-124 (#31)](https://github.com/niobium-nz/intelliman/issues/31) |
| R02: Reading account may be an ordinary member | Read visible source posts without source administration rights | [IM-103 (#10)](https://github.com/niobium-nz/intelliman/issues/10), [IM-108 (#15)](https://github.com/niobium-nz/intelliman/issues/15), [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-115 (#22)](https://github.com/niobium-nz/intelliman/issues/22) |
| R03: Text and images | Preserve text/caption and images; a Facebook post can contain an image collection | [IM-102 (#9)](https://github.com/niobium-nz/intelliman/issues/9), [IM-103 (#10)](https://github.com/niobium-nz/intelliman/issues/10), [IM-106 (#13)](https://github.com/niobium-nz/intelliman/issues/13), [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14), [IM-108 (#15)](https://github.com/niobium-nz/intelliman/issues/15), [IM-109 (#16)](https://github.com/niobium-nz/intelliman/issues/16), [IM-110 (#17)](https://github.com/niobium-nz/intelliman/issues/17), [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-115 (#22)](https://github.com/niobium-nz/intelliman/issues/22) |
| R04: Member list, join approval, member removal | Later administration release with actual account permissions | [IM-122 (#29)](https://github.com/niobium-nz/intelliman/issues/29), [IM-123 (#30)](https://github.com/niobium-nz/intelliman/issues/30), [IM-124 (#31)](https://github.com/niobium-nz/intelliman/issues/31) |
| R05: NOWEB preferred; WEBJS fallback | Prove NOWEB; fallback only for a demonstrated blocker | [IM-102 (#9)](https://github.com/niobium-nz/intelliman/issues/9), [IM-104 (#11)](https://github.com/niobium-nz/intelliman/issues/11), [IM-106 (#13)](https://github.com/niobium-nz/intelliman/issues/13), [IM-108 (#15)](https://github.com/niobium-nz/intelliman/issues/15), [IM-110 (#17)](https://github.com/niobium-nz/intelliman/issues/17), [IM-115 (#22)](https://github.com/niobium-nz/intelliman/issues/22), [IM-122 (#29)](https://github.com/niobium-nz/intelliman/issues/29), [IM-126 (#33)](https://github.com/niobium-nz/intelliman/issues/33) |
| R06: Same build; configurable roles | One C# image with Edge, Preprocessor and Dispatcher profiles | [IM-101 (#8)](https://github.com/niobium-nz/intelliman/issues/8), [IM-103 (#10)](https://github.com/niobium-nz/intelliman/issues/10), [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14), [IM-111 (#18)](https://github.com/niobium-nz/intelliman/issues/18), [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-120 (#27)](https://github.com/niobium-nz/intelliman/issues/27), [IM-121 (#28)](https://github.com/niobium-nz/intelliman/issues/28) |
| R07: Always-on Podman Edge | Watch providers and publish to Azure; no cloud sending gateway | [IM-103 (#10)](https://github.com/niobium-nz/intelliman/issues/10), [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14), [IM-108 (#15)](https://github.com/niobium-nz/intelliman/issues/15), [IM-109 (#16)](https://github.com/niobium-nz/intelliman/issues/16), [IM-115 (#22)](https://github.com/niobium-nz/intelliman/issues/22) |
| R08: Cloud may scale to zero | Independent queue scalers; Dispatcher persists its own WAHA authentication | [IM-102 (#9)](https://github.com/niobium-nz/intelliman/issues/9), [IM-103 (#10)](https://github.com/niobium-nz/intelliman/issues/10), [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14), [IM-110 (#17)](https://github.com/niobium-nz/intelliman/issues/17), [IM-111 (#18)](https://github.com/niobium-nz/intelliman/issues/18), [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-117 (#24)](https://github.com/niobium-nz/intelliman/issues/24), [IM-118 (#25)](https://github.com/niobium-nz/intelliman/issues/25), [IM-126 (#33)](https://github.com/niobium-nz/intelliman/issues/33) |
| R09: Service Bus queues and consumption billing | Basic; no topics, sessions, broker transactions, deduplication or native forwarding | [IM-103 (#10)](https://github.com/niobium-nz/intelliman/issues/10), [IM-105 (#12)](https://github.com/niobium-nz/intelliman/issues/12), [IM-111 (#18)](https://github.com/niobium-nz/intelliman/issues/18), [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-116 (#23)](https://github.com/niobium-nz/intelliman/issues/23), [IM-120 (#27)](https://github.com/niobium-nz/intelliman/issues/27) |
| R10: Prefer Dapr | Actual queues through a bounded shared Niobium adapter | [IM-103 (#10)](https://github.com/niobium-nz/intelliman/issues/10), [IM-105 (#12)](https://github.com/niobium-nz/intelliman/issues/12), [IM-108 (#15)](https://github.com/niobium-nz/intelliman/issues/15), [IM-109 (#16)](https://github.com/niobium-nz/intelliman/issues/16), [IM-110 (#17)](https://github.com/niobium-nz/intelliman/issues/17), [IM-111 (#18)](https://github.com/niobium-nz/intelliman/issues/18), [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-113 (#20)](https://github.com/niobium-nz/intelliman/issues/20), [IM-116 (#23)](https://github.com/niobium-nz/intelliman/issues/23), [IM-117 (#24)](https://github.com/niobium-nz/intelliman/issues/24), [IM-120 (#27)](https://github.com/niobium-nz/intelliman/issues/27) |
| R11: One job can target multiple groups | One command contains destinations; MVP has no target checkpoints | [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14), [IM-110 (#17)](https://github.com/niobium-nz/intelliman/issues/17), [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-114 (#21)](https://github.com/niobium-nz/intelliman/issues/21) |
| R12: At least once and duplicate reduction | Later hardening outcome; no end-to-end MVP guarantee | [IM-113 (#20)](https://github.com/niobium-nz/intelliman/issues/20), [IM-114 (#21)](https://github.com/niobium-nz/intelliman/issues/21), [IM-115 (#22)](https://github.com/niobium-nz/intelliman/issues/22), [IM-116 (#23)](https://github.com/niobium-nz/intelliman/issues/23), [IM-117 (#24)](https://github.com/niobium-nz/intelliman/issues/24), [IM-118 (#25)](https://github.com/niobium-nz/intelliman/issues/25), [IM-126 (#33)](https://github.com/niobium-nz/intelliman/issues/33) |
| R13: No ordering requirement | No FIFO/session/source-order barrier | [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14), [IM-110 (#17)](https://github.com/niobium-nz/intelliman/issues/17), [IM-114 (#21)](https://github.com/niobium-nz/intelliman/issues/21) |
| R14: No loop prevention | No loop detection or route-cycle feature | [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14), [IM-110 (#17)](https://github.com/niobium-nz/intelliman/issues/17), [IM-114 (#21)](https://github.com/niobium-nz/intelliman/issues/21) |
| R15: Optional OpenAI | Separate Preprocessor ACA and queue in a later release | [IM-119 (#26)](https://github.com/niobium-nz/intelliman/issues/26), [IM-120 (#27)](https://github.com/niobium-nz/intelliman/issues/27), [IM-121 (#28)](https://github.com/niobium-nz/intelliman/issues/28) |
| R16: QR endpoint and persistent authentication | Each WhatsApp-owning host serves its own protected QR/status surface | [IM-102 (#9)](https://github.com/niobium-nz/intelliman/issues/9), [IM-106 (#13)](https://github.com/niobium-nz/intelliman/issues/13), [IM-108 (#15)](https://github.com/niobium-nz/intelliman/issues/15), [IM-110 (#17)](https://github.com/niobium-nz/intelliman/issues/17), [IM-111 (#18)](https://github.com/niobium-nz/intelliman/issues/18), [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-118 (#25)](https://github.com/niobium-nz/intelliman/issues/25), [IM-123 (#30)](https://github.com/niobium-nz/intelliman/issues/30), [IM-125 (#32)](https://github.com/niobium-nz/intelliman/issues/32) |
| R17: Session-related email | Later maintenance/authentication alerts; no invented expiry timestamp | [IM-118 (#25)](https://github.com/niobium-nz/intelliman/issues/25), [IM-125 (#32)](https://github.com/niobium-nz/intelliman/issues/32) |
| R18: Multiple owner-controlled administrators | Manual assignment/check; automated inventory later | [IM-101 (#8)](https://github.com/niobium-nz/intelliman/issues/8), [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-123 (#30)](https://github.com/niobium-nz/intelliman/issues/30), [IM-124 (#31)](https://github.com/niobium-nz/intelliman/issues/31) |
| R19: TEST and PROD in parallel | Separate resources, accounts, grants and storage; same versioned build | [IM-101 (#8)](https://github.com/niobium-nz/intelliman/issues/8), [IM-102 (#9)](https://github.com/niobium-nz/intelliman/issues/9), [IM-103 (#10)](https://github.com/niobium-nz/intelliman/issues/10), [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14), [IM-111 (#18)](https://github.com/niobium-nz/intelliman/issues/18), [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-118 (#25)](https://github.com/niobium-nz/intelliman/issues/25), [IM-121 (#28)](https://github.com/niobium-nz/intelliman/issues/28), [IM-123 (#30)](https://github.com/niobium-nz/intelliman/issues/30), [IM-124 (#31)](https://github.com/niobium-nz/intelliman/issues/31), [IM-125 (#32)](https://github.com/niobium-nz/intelliman/issues/32), [IM-126 (#33)](https://github.com/niobium-nz/intelliman/issues/33) |
| R20: Aspire AppHost owns Azure IaC | Basic, storage, ACA, Dapr, identities and scalers in AppHost | [IM-101 (#8)](https://github.com/niobium-nz/intelliman/issues/8), [IM-103 (#10)](https://github.com/niobium-nz/intelliman/issues/10), [IM-111 (#18)](https://github.com/niobium-nz/intelliman/issues/18), [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-126 (#33)](https://github.com/niobium-nz/intelliman/issues/33) |
| R21: Reuse and extend Niobium | Follow reviewed documentation and consume real shared packages | [IM-101 (#8)](https://github.com/niobium-nz/intelliman/issues/8), [IM-105 (#12)](https://github.com/niobium-nz/intelliman/issues/12), [IM-106 (#13)](https://github.com/niobium-nz/intelliman/issues/13), [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14), [IM-109 (#16)](https://github.com/niobium-nz/intelliman/issues/16), [IM-111 (#18)](https://github.com/niobium-nz/intelliman/issues/18), [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-113 (#20)](https://github.com/niobium-nz/intelliman/issues/20), [IM-119 (#26)](https://github.com/niobium-nz/intelliman/issues/26), [IM-120 (#27)](https://github.com/niobium-nz/intelliman/issues/27), [IM-122 (#29)](https://github.com/niobium-nz/intelliman/issues/29), [IM-126 (#33)](https://github.com/niobium-nz/intelliman/issues/33) |
| R22: Outage recoverability; relaxed delay | Later cloud-state/source-history recovery; no offline Edge capture guarantee | [IM-113 (#20)](https://github.com/niobium-nz/intelliman/issues/20), [IM-114 (#21)](https://github.com/niobium-nz/intelliman/issues/21), [IM-115 (#22)](https://github.com/niobium-nz/intelliman/issues/22), [IM-116 (#23)](https://github.com/niobium-nz/intelliman/issues/23), [IM-117 (#24)](https://github.com/niobium-nz/intelliman/issues/24), [IM-118 (#25)](https://github.com/niobium-nz/intelliman/issues/25), [IM-126 (#33)](https://github.com/niobium-nz/intelliman/issues/33) |
| R23: Small production MVP after PoC | Functional forwarding; reliability/performance/custom retry deferred | [IM-101 (#8)](https://github.com/niobium-nz/intelliman/issues/8), [IM-104 (#11)](https://github.com/niobium-nz/intelliman/issues/11), [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19) |
| R24: Issue-ready plan | New versioned issues and mapping from the superseded backlog | [IM-101 (#8)](https://github.com/niobium-nz/intelliman/issues/8), [IM-104 (#11)](https://github.com/niobium-nz/intelliman/issues/11) |
| R25: Facebook Page source | Configurable third-party public Pages; Page-authored posts only; selected backend access is a gate | [IM-101 (#8)](https://github.com/niobium-nz/intelliman/issues/8), [IM-103 (#10)](https://github.com/niobium-nz/intelliman/issues/10), [IM-104 (#11)](https://github.com/niobium-nz/intelliman/issues/11), [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14), [IM-109 (#16)](https://github.com/niobium-nz/intelliman/issues/16), [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-115 (#22)](https://github.com/niobium-nz/intelliman/issues/22), [IM-125 (#32)](https://github.com/niobium-nz/intelliman/issues/32) |
| R26: Independent hosting and account ownership | Separate cloud roles and independent reader/sender WAHA sessions | [IM-101 (#8)](https://github.com/niobium-nz/intelliman/issues/8), [IM-102 (#9)](https://github.com/niobium-nz/intelliman/issues/9), [IM-103 (#10)](https://github.com/niobium-nz/intelliman/issues/10), [IM-104 (#11)](https://github.com/niobium-nz/intelliman/issues/11), [IM-106 (#13)](https://github.com/niobium-nz/intelliman/issues/13), [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14), [IM-108 (#15)](https://github.com/niobium-nz/intelliman/issues/15), [IM-110 (#17)](https://github.com/niobium-nz/intelliman/issues/17), [IM-111 (#18)](https://github.com/niobium-nz/intelliman/issues/18), [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-117 (#24)](https://github.com/niobium-nz/intelliman/issues/24), [IM-118 (#25)](https://github.com/niobium-nz/intelliman/issues/25), [IM-119 (#26)](https://github.com/niobium-nz/intelliman/issues/26), [IM-120 (#27)](https://github.com/niobium-nz/intelliman/issues/27), [IM-121 (#28)](https://github.com/niobium-nz/intelliman/issues/28), [IM-122 (#29)](https://github.com/niobium-nz/intelliman/issues/29), [IM-123 (#30)](https://github.com/niobium-nz/intelliman/issues/30), [IM-124 (#31)](https://github.com/niobium-nz/intelliman/issues/31), [IM-125 (#32)](https://github.com/niobium-nz/intelliman/issues/32), [IM-126 (#33)](https://github.com/niobium-nz/intelliman/issues/33) |
| R27: Azure Table application state, with a narrow Edge authentication exception | Ordinary post/progress/delivery records remain in Table and photos in Blob; no local application journal | [IM-101 (#8)](https://github.com/niobium-nz/intelliman/issues/8), [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14), [IM-109 (#16)](https://github.com/niobium-nz/intelliman/issues/16), [IM-111 (#18)](https://github.com/niobium-nz/intelliman/issues/18), [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-113 (#20)](https://github.com/niobium-nz/intelliman/issues/20), [IM-114 (#21)](https://github.com/niobium-nz/intelliman/issues/21), [IM-115 (#22)](https://github.com/niobium-nz/intelliman/issues/22), [IM-120 (#27)](https://github.com/niobium-nz/intelliman/issues/27), [IM-126 (#33)](https://github.com/niobium-nz/intelliman/issues/33) |
| R28: Cloud owns recovery scheduling | Cron plus in-process due-work scanning; no Edge sweep commands | [IM-117 (#24)](https://github.com/niobium-nz/intelliman/issues/24), [IM-118 (#25)](https://github.com/niobium-nz/intelliman/issues/25) |
| R29: Podman Edge persists WhatsApp authentication locally | Default to WAHA vendor files on a persistent local volume; minimal application-owned SQLite auth helper only if needed, without new Niobium SQLite support | [IM-101 (#8)](https://github.com/niobium-nz/intelliman/issues/8), [IM-103 (#10)](https://github.com/niobium-nz/intelliman/issues/10), [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14), [IM-108 (#15)](https://github.com/niobium-nz/intelliman/issues/15), [IM-111 (#18)](https://github.com/niobium-nz/intelliman/issues/18), [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-126 (#33)](https://github.com/niobium-nz/intelliman/issues/33) |

## 8. Active issue inventory

All trackers are in niobium-nz/intelliman. The implementation column identifies where code may be changed.

### M0 - Core feasibility and inputs

| Key | Outcome | Implementation repositories / size | Required dependencies |
| --- | --- | --- | --- |
| [IM-101 (#8)](https://github.com/niobium-nz/intelliman/issues/8) | Confirm deployment inputs and scaffold the intelliman solution | niobium-nz/intelliman / M | None |
| [IM-102 (#9)](https://github.com/niobium-nz/intelliman/issues/9) | Prove Azure-owned WAHA authentication and scale-to-zero persistence | niobium-nz/intelliman / M | [IM-101 (#8)](https://github.com/niobium-nz/intelliman/issues/8) |
| [IM-103 (#10)](https://github.com/niobium-nz/intelliman/issues/10) | Prove Basic queues, independent cloud roles and Facebook-only capture | niobium-nz/intelliman / M | [IM-101 (#8)](https://github.com/niobium-nz/intelliman/issues/8) |
| [IM-104 (#11)](https://github.com/niobium-nz/intelliman/issues/11) | Accept the core PoC and freeze the functional MVP baseline | niobium-nz/intelliman / M | [IM-102 (#9)](https://github.com/niobium-nz/intelliman/issues/9), [IM-103 (#10)](https://github.com/niobium-nz/intelliman/issues/10) |

### M1 - Small production MVP

| Key | Outcome | Implementation repositories / size | Required dependencies |
| --- | --- | --- | --- |
| [IM-105 (#12)](https://github.com/niobium-nz/intelliman/issues/12) | Add the minimum shared Dapr queue adapter | niobium-nz/Niobium / M | [IM-104 (#11)](https://github.com/niobium-nz/intelliman/issues/11) |
| [IM-106 (#13)](https://github.com/niobium-nz/intelliman/issues/13) | Add the minimum shared WAHA session and posting client | niobium-nz/Niobium / M | [IM-104 (#11)](https://github.com/niobium-nz/intelliman/issues/11) |
| [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14) | Compose source-neutral contracts, Table/Blob storage and host profiles | niobium-nz/intelliman / M | [IM-104 (#11)](https://github.com/niobium-nz/intelliman/issues/11), [IM-105 (#12)](https://github.com/niobium-nz/intelliman/issues/12), [IM-106 (#13)](https://github.com/niobium-nz/intelliman/issues/13) |
| [IM-108 (#15)](https://github.com/niobium-nz/intelliman/issues/15) | Capture live WhatsApp text and images on the optional edge watcher | niobium-nz/intelliman / M | [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14) |
| [IM-109 (#16)](https://github.com/niobium-nz/intelliman/issues/16) | Poll Page-authored posts from configured public Facebook Pages | niobium-nz/intelliman, niobium-nz/Niobium / M | [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14) |
| [IM-110 (#17)](https://github.com/niobium-nz/intelliman/issues/17) | Post original content using the Azure-owned WhatsApp sender | niobium-nz/intelliman / M | [IM-105 (#12)](https://github.com/niobium-nz/intelliman/issues/12), [IM-106 (#13)](https://github.com/niobium-nz/intelliman/issues/13), [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14) |
| [IM-111 (#18)](https://github.com/niobium-nz/intelliman/issues/18) | Deploy the small Basic-tier topology with Niobium TEST/PROD conventions | niobium-nz/intelliman / M | [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14) |
| [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19) | Verify the functional MVP and release the first production pilot | niobium-nz/intelliman / M | [IM-108 (#15)](https://github.com/niobium-nz/intelliman/issues/15), [IM-109 (#16)](https://github.com/niobium-nz/intelliman/issues/16), [IM-110 (#17)](https://github.com/niobium-nz/intelliman/issues/17), [IM-111 (#18)](https://github.com/niobium-nz/intelliman/issues/18) |

### M2 - Reliability and recovery after MVP

| Key | Outcome | Implementation repositories / size | Required dependencies |
| --- | --- | --- | --- |
| [IM-113 (#20)](https://github.com/niobium-nz/intelliman/issues/20) | Add cloud persistence and outboxes for reliable handoffs | niobium-nz/intelliman / M | [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19) |
| [IM-114 (#21)](https://github.com/niobium-nz/intelliman/issues/21) | Add per-target delivery records and bounded uncertain-send recovery | niobium-nz/intelliman / M | [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-113 (#20)](https://github.com/niobium-nz/intelliman/issues/20) |
| [IM-115 (#22)](https://github.com/niobium-nz/intelliman/issues/22) | Add source history reconciliation and outage-gap reporting | niobium-nz/intelliman / M | [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-113 (#20)](https://github.com/niobium-nz/intelliman/issues/20) |
| [IM-116 (#23)](https://github.com/niobium-nz/intelliman/issues/23) | Add bounded retries and explicit Basic-tier dead-letter handling | niobium-nz/intelliman / M | [IM-113 (#20)](https://github.com/niobium-nz/intelliman/issues/20), [IM-114 (#21)](https://github.com/niobium-nz/intelliman/issues/21) |
| [IM-117 (#24)](https://github.com/niobium-nz/intelliman/issues/24) | Schedule cloud-owned recovery independently of the edge | niobium-nz/intelliman / M | [IM-113 (#20)](https://github.com/niobium-nz/intelliman/issues/20), [IM-114 (#21)](https://github.com/niobium-nz/intelliman/issues/21), [IM-116 (#23)](https://github.com/niobium-nz/intelliman/issues/23) |
| [IM-118 (#25)](https://github.com/niobium-nz/intelliman/issues/25) | Add basic operator recovery status and durable session notifications | niobium-nz/intelliman / M | [IM-114 (#21)](https://github.com/niobium-nz/intelliman/issues/21), [IM-116 (#23)](https://github.com/niobium-nz/intelliman/issues/23), [IM-117 (#24)](https://github.com/niobium-nz/intelliman/issues/24) |

### M3 - Optional OpenAI preprocessing

| Key | Outcome | Implementation repositories / size | Required dependencies |
| --- | --- | --- | --- |
| [IM-119 (#26)](https://github.com/niobium-nz/intelliman/issues/26) | Prepare the shared Niobium AI adapter for controlled rewriting | niobium-nz/Niobium.AI / M | [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19) |
| [IM-120 (#27)](https://github.com/niobium-nz/intelliman/issues/27) | Add the separately hosted preprocessor and versioned rewrite output | niobium-nz/intelliman / M | [IM-113 (#20)](https://github.com/niobium-nz/intelliman/issues/20), [IM-119 (#26)](https://github.com/niobium-nz/intelliman/issues/26) |
| [IM-121 (#28)](https://github.com/niobium-nz/intelliman/issues/28) | Verify and release optional AI preprocessing | niobium-nz/intelliman / M | [IM-120 (#27)](https://github.com/niobium-nz/intelliman/issues/27) |

### M4 - Group administration

| Key | Outcome | Implementation repositories / size | Required dependencies |
| --- | --- | --- | --- |
| [IM-122 (#29)](https://github.com/niobium-nz/intelliman/issues/29) | Extend the shared WAHA client for group queries and administration | niobium-nz/Niobium / M | [IM-106 (#13)](https://github.com/niobium-nz/intelliman/issues/13), [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19) |
| [IM-123 (#30)](https://github.com/niobium-nz/intelliman/issues/30) | Add authorized group queries and audited membership commands | niobium-nz/intelliman / M | [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-122 (#29)](https://github.com/niobium-nz/intelliman/issues/29) |
| [IM-124 (#31)](https://github.com/niobium-nz/intelliman/issues/31) | Verify and release group administration | niobium-nz/intelliman / M | [IM-123 (#30)](https://github.com/niobium-nz/intelliman/issues/30) |

### M5 - Operational improvements

| Key | Outcome | Implementation repositories / size | Required dependencies |
| --- | --- | --- | --- |
| [IM-125 (#32)](https://github.com/niobium-nz/intelliman/issues/32) | Add an operator dashboard for source, delivery and session inspection | niobium-nz/intelliman / M | [IM-118 (#25)](https://github.com/niobium-nz/intelliman/issues/25) |
| [IM-126 (#33)](https://github.com/niobium-nz/intelliman/issues/33) | Measure capacity and establish lifecycle operations for the deployed relay | niobium-nz/intelliman / M | [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19) |

## 9. Tracking epics

### [IM-E10] M0 - Core feasibility and inputs

GitHub tracking: [IM-E10 (#2)](https://github.com/niobium-nz/intelliman/issues/2)

#### Outcome

Prove F01-F08 hosting/access and select one Facebook backend: ScrapeCreators public-data candidate or approved Meta Graph. Discovery reads alone do not complete the PoC.

#### Tracking and implementation ownership

Track this epic and all its children in niobium-nz/intelliman. Implementation may occur in niobium-nz/intelliman; link those PRs here. Shared work does not require a new issue in another repository.

#### Child work

- [ ] [IM-101](https://github.com/niobium-nz/intelliman/issues/8): Confirm deployment inputs and scaffold the intelliman solution
- [ ] [IM-102](https://github.com/niobium-nz/intelliman/issues/9): Prove Azure-owned WAHA authentication and scale-to-zero persistence
- [ ] [IM-103](https://github.com/niobium-nz/intelliman/issues/10): Prove Basic queues, independent cloud roles and Facebook-only capture
- [ ] [IM-104](https://github.com/niobium-nz/intelliman/issues/11): Accept the core PoC and freeze the functional MVP baseline

#### Completion gate

Record actual child evidence and the scoped outcome in IM-104. A No-Go does not authorize MVP implementation or release.

#### Tracking conventions

This is a normal epic tracking issue. Use its checklist and linked dependency bodies; logical phase metadata does not assert a native GitHub milestone or sub-issue relationship. The checklist links to the actual GitHub child issues; the repository issue index records all planning-key mappings. Feature implementation remains planned until its evidence is attached.

### [IM-E11] M1 - Small production MVP

GitHub tracking: [IM-E11 (#3)](https://github.com/niobium-nz/intelliman/issues/3)

#### Outcome

Release original-content forwarding with independent watcher/sender accounts and eight implementation items. Implement only the selected Facebook backend; Meta PPCA gates only the Meta route.

#### Tracking and implementation ownership

Track this epic and all its children in niobium-nz/intelliman. Implementation may occur in niobium-nz/Niobium, niobium-nz/intelliman; link those PRs here. Shared work does not require a new issue in another repository.

#### Child work

- [ ] [IM-105](https://github.com/niobium-nz/intelliman/issues/12): Add the minimum shared Dapr queue adapter
- [ ] [IM-106](https://github.com/niobium-nz/intelliman/issues/13): Add the minimum shared WAHA session and posting client
- [ ] [IM-107](https://github.com/niobium-nz/intelliman/issues/14): Compose source-neutral contracts, Table/Blob storage and host profiles
- [ ] [IM-108](https://github.com/niobium-nz/intelliman/issues/15): Capture live WhatsApp text and images on the optional edge watcher
- [ ] [IM-109](https://github.com/niobium-nz/intelliman/issues/16): Poll Page-authored posts from configured public Facebook Pages
- [ ] [IM-110](https://github.com/niobium-nz/intelliman/issues/17): Post original content using the Azure-owned WhatsApp sender
- [ ] [IM-111](https://github.com/niobium-nz/intelliman/issues/18): Deploy the small Basic-tier topology with Niobium TEST/PROD conventions
- [ ] [IM-112](https://github.com/niobium-nz/intelliman/issues/19): Verify the functional MVP and release the first production pilot

#### Completion gate

Record actual child evidence and the scoped outcome in IM-112.

#### Tracking conventions

This is a normal epic tracking issue. Use its checklist and linked dependency bodies; logical phase metadata does not assert a native GitHub milestone or sub-issue relationship. The checklist links to the actual GitHub child issues; the repository issue index records all planning-key mappings. Feature implementation remains planned until its evidence is attached.

### [IM-E12] M2 - Reliability and recovery after MVP

GitHub tracking: [IM-E12 (#4)](https://github.com/niobium-nz/intelliman/issues/4)

#### Outcome

Add cloud handoffs, target evidence, source reconciliation, failure handling, cloud scheduling and operator recovery.

#### Tracking and implementation ownership

Track this epic and all its children in niobium-nz/intelliman. Implementation may occur in niobium-nz/intelliman; link those PRs here. Shared work does not require a new issue in another repository.

#### Child work

- [ ] [IM-113](https://github.com/niobium-nz/intelliman/issues/20): Add cloud persistence and outboxes for reliable handoffs
- [ ] [IM-114](https://github.com/niobium-nz/intelliman/issues/21): Add per-target delivery records and bounded uncertain-send recovery
- [ ] [IM-115](https://github.com/niobium-nz/intelliman/issues/22): Add source history reconciliation and outage-gap reporting
- [ ] [IM-116](https://github.com/niobium-nz/intelliman/issues/23): Add bounded retries and explicit Basic-tier dead-letter handling
- [ ] [IM-117](https://github.com/niobium-nz/intelliman/issues/24): Schedule cloud-owned recovery independently of the edge
- [ ] [IM-118](https://github.com/niobium-nz/intelliman/issues/25): Add basic operator recovery status and durable session notifications

#### Completion gate

Each child may release after its own dependencies/evidence; close the epic after all selected child outcomes are recorded.

#### Tracking conventions

This is a normal epic tracking issue. Use its checklist and linked dependency bodies; logical phase metadata does not assert a native GitHub milestone or sub-issue relationship. The checklist links to the actual GitHub child issues; the repository issue index records all planning-key mappings. Feature implementation remains planned until its evidence is attached.

### [IM-E13] M3 - Optional OpenAI preprocessing

GitHub tracking: [IM-E13 (#5)](https://github.com/niobium-nz/intelliman/issues/5)

#### Outcome

Release optional rewriting in a separate queue-activated Preprocessor ACA.

#### Tracking and implementation ownership

Track this epic and all its children in niobium-nz/intelliman. Implementation may occur in niobium-nz/Niobium.AI, niobium-nz/intelliman; link those PRs here. Shared work does not require a new issue in another repository.

#### Child work

- [ ] [IM-119](https://github.com/niobium-nz/intelliman/issues/26): Prepare the shared Niobium AI adapter for controlled rewriting
- [ ] [IM-120](https://github.com/niobium-nz/intelliman/issues/27): Add the separately hosted preprocessor and versioned rewrite output
- [ ] [IM-121](https://github.com/niobium-nz/intelliman/issues/28): Verify and release optional AI preprocessing

#### Completion gate

Record actual child evidence and the scoped outcome in IM-121.

#### Tracking conventions

This is a normal epic tracking issue. Use its checklist and linked dependency bodies; logical phase metadata does not assert a native GitHub milestone or sub-issue relationship. The checklist links to the actual GitHub child issues; the repository issue index records all planning-key mappings. Feature implementation remains planned until its evidence is attached.

### [IM-E14] M4 - Group administration

GitHub tracking: [IM-E14 (#6)](https://github.com/niobium-nz/intelliman/issues/6)

#### Outcome

Release scoped member/pending-request reads and audited approval/removal through the authorized Azure sender.

#### Tracking and implementation ownership

Track this epic and all its children in niobium-nz/intelliman. Implementation may occur in niobium-nz/Niobium, niobium-nz/intelliman; link those PRs here. Shared work does not require a new issue in another repository.

#### Child work

- [ ] [IM-122](https://github.com/niobium-nz/intelliman/issues/29): Extend the shared WAHA client for group queries and administration
- [ ] [IM-123](https://github.com/niobium-nz/intelliman/issues/30): Add authorized group queries and audited membership commands
- [ ] [IM-124](https://github.com/niobium-nz/intelliman/issues/31): Verify and release group administration

#### Completion gate

Record actual child evidence and the scoped outcome in IM-124.

#### Tracking conventions

This is a normal epic tracking issue. Use its checklist and linked dependency bodies; logical phase metadata does not assert a native GitHub milestone or sub-issue relationship. The checklist links to the actual GitHub child issues; the repository issue index records all planning-key mappings. Feature implementation remains planned until its evidence is attached.

### [IM-E15] M5 - Operational improvements

GitHub tracking: [IM-E15 (#7)](https://github.com/niobium-nz/intelliman/issues/7)

#### Outcome

Improve operator usability and measured lifecycle/capacity operations independently after the MVP.

#### Tracking and implementation ownership

Track this epic and all its children in niobium-nz/intelliman. Implementation may occur in niobium-nz/intelliman; link those PRs here. Shared work does not require a new issue in another repository.

#### Child work

- [ ] [IM-125](https://github.com/niobium-nz/intelliman/issues/32): Add an operator dashboard for source, delivery and session inspection
- [ ] [IM-126](https://github.com/niobium-nz/intelliman/issues/33): Measure capacity and establish lifecycle operations for the deployed relay

#### Completion gate

Each child may release after its own dependencies/evidence; close the epic after all selected child outcomes are recorded.

#### Tracking conventions

This is a normal epic tracking issue. Use its checklist and linked dependency bodies; logical phase metadata does not assert a native GitHub milestone or sub-issue relationship. The checklist links to the actual GitHub child issues; the repository issue index records all planning-key mappings. Feature implementation remains planned until its evidence is attached.

## 10. Complete work-item definitions

### [IM-101] Confirm deployment inputs and scaffold the intelliman solution

GitHub tracking: [IM-101 (#8)](https://github.com/niobium-nz/intelliman/issues/8)

| Field | Value |
| --- | --- |
| Planning key | IM-101 |
| Logical milestone / epic | M0-core-poc / [IM-E10](https://github.com/niobium-nz/intelliman/issues/2) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/intelliman |
| Kind / priority / relative size | enabler / P0 / M |
| Required dependencies | None |
| Requirements | R06, R18, R19, R20, R21, R23, R24, R25, R26, R27, R29 |
| Feasibility references | F01 |

#### Outcome

Establish a bounded functional release and the actual accounts, resources and repository conventions needed to implement it.

#### Scope

- Confirm source and destination configuration, Basic-tier namespace, Azure region/resources, operator identity and separate TEST/PROD values.
- Scaffold the C# solution and AppHost using Niobium conventions; confirm separate TEST/PROD bindings and the local Edge authentication persistence choice.

#### Acceptance criteria

- [ ] The solution in niobium-nz/intelliman uses Intelliman.Contracts/Core/Server/AppHost, the Intelliman configuration root, verified reusable packages and documented target versions.
- [ ] Facebook scope is PublicThirdPartyPage/PageAuthoredOnly; https://www.facebook.com/CheckpointNZ/ is the example. Feasibility selects one backend with working credentials, preferring no Facebook-user login; ownership/content decisions are settled.
- [ ] The first release explicitly excludes application outbox, per-target delivery ledger, custom retry/reconciliation, scheduled sweeps, performance work and advanced operational controls.
- [ ] The same application build supports configuration-selected hosts; WhatsApp watcher credentials are not globally mandatory.
- [ ] The scaffold restores/builds and the normal Niobium CI and functional-test expectations are documented without inventing an implementation or deployment result.
- [ ] The initial source/destination account inventory includes the manually assigned owner-controlled administrators and keeps their assignment outside automated MVP behavior.

#### Verification and evidence

- Review the inputs against the latest user decisions and source repository documentation.
- Run the established scaffold build/checks and record unresolved access prerequisites.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No production deployment or account mutation.
- No new generic local database/file framework or Niobium SQLite extension; a minimal Edge-local authentication helper is considered only if necessary.

#### Design references

- [01_Architecture.md#2-requirements-and-release-boundaries](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#2-requirements-and-release-boundaries)
- [04_Niobium_Reuse_and_Evidence.md#2-architectural-and-coding-conventions-to-adopt](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/04_Niobium_Reuse_and_Evidence.md#2-architectural-and-coding-conventions-to-adopt)
- [04_Niobium_Reuse_and_Evidence.md#5-configuration-environments-and-infrastructure](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/04_Niobium_Reuse_and_Evidence.md#5-configuration-environments-and-infrastructure)
- [04_Niobium_Reuse_and_Evidence.md#6-development-test-review-and-release-conventions](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/04_Niobium_Reuse_and_Evidence.md#6-development-test-review-and-release-conventions)
- [02_Implementation_Design.md#1-solution-and-deployment-boundaries](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#1-solution-and-deployment-boundaries)
- [02_Implementation_Design.md#6-basic-queues-dapr-and-aspire-provisioning](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#6-basic-queues-dapr-and-aspire-provisioning)
- [02_Implementation_Design.md#9-verification-boundaries-and-implementation-status](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#9-verification-boundaries-and-implementation-status)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-102] Prove Azure-owned WAHA authentication and scale-to-zero persistence

GitHub tracking: [IM-102 (#9)](https://github.com/niobium-nz/intelliman/issues/9)

| Field | Value |
| --- | --- |
| Planning key | IM-102 |
| Logical milestone / epic | M0-core-poc / [IM-E10](https://github.com/niobium-nz/intelliman/issues/2) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/intelliman |
| Kind / priority / relative size | experiment / P0 / M |
| Required dependencies | [IM-101](https://github.com/niobium-nz/intelliman/issues/8) |
| Requirements | R01, R03, R05, R08, R16, R19, R26 |
| Feasibility references | F02, F03, F04 |

#### Outcome

Verify that the sending account can live with the Azure dispatcher and reconnect from durable storage after the entire deployment has stopped.

#### Scope

- Deploy a bounded TEST dispatcher harness with WAHA NOWEB and evaluate the selective authentication-storage candidate from the implementation design. Do not assume the whole sessions directory can use Azure Files.
- Exercise the protected QR flow, session restart and real text/image sending; evaluate WEBJS only for a recorded NOWEB blocker.

#### Acceptance criteria

- [ ] The Azure sending account authenticates through the operator endpoint and can send a controlled text and image/caption to an approved TEST group.
- [ ] A zero-replica restart reuses still-valid credentials without another QR scan. Distinguish normal initialization/ownership handoff from authentication-required or failed state, and record the bounded startup-wait budget, actual Dapr callback timeout and Service Bus lock-renewal behavior.
- [ ] Azure session files are separate from every edge session and from PROD; the sender works without an edge WhatsApp account.
- [ ] The PoC records the actual storage layout, WAHA build and credential-update behavior; WAHA metadata/history SQLite is not blindly placed on a network share.
- [ ] The minimum runtime/session ownership guard is demonstrated during replacement and when C# fails while WAHA survives. maxReplicas=1 and Single revision are not treated as a mutex; QR/readiness cannot deadlock on ownership.
- [ ] Any authentication, storage or cold-start blocker is recorded for IM-104 rather than described as a successful proof.

#### Verification and evidence

- Retain sanitized pairing, cold-start and real-send evidence.
- Inspect storage paths and complete WAHA process/session lifetime during the hosting proof; record a blocker if the selective mount or supervision cannot meet the stated precondition.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No full HA, delivery-reconciliation implementation or long soak test. Supported alternative storage needs an explicit recorded decision if the candidate fails.
- No promise that a revoked session resumes automatically.

#### Design references

- [01_Architecture.md#4-sender-authentication-at-zero-replicas](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#4-sender-authentication-at-zero-replicas)
- [02_Implementation_Design.md#5-azure-waha-session-bootstrap-and-persistence-poc](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#5-azure-waha-session-bootstrap-and-persistence-poc)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-103] Prove Basic queues, independent cloud roles and Facebook-only capture

GitHub tracking: [IM-103 (#10)](https://github.com/niobium-nz/intelliman/issues/10)

| Field | Value |
| --- | --- |
| Planning key | IM-103 |
| Logical milestone / epic | M0-core-poc / [IM-E10](https://github.com/niobium-nz/intelliman/issues/2) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/intelliman |
| Kind / priority / relative size | experiment / P0 / M |
| Required dependencies | [IM-101](https://github.com/niobium-nz/intelliman/issues/8) |
| Requirements | R02, R03, R06, R07, R08, R09, R10, R19, R20, R25, R26, R29 |
| Feasibility references | F01, F05, F06, F07, F08 |

#### Outcome

Validate the transport and source-access assumptions before application development, including the absence of a dispatcher dependency on the edge.

#### Scope

- Use real Service Bus Basic queues through Dapr and queue-driven ACA activation.
- Use an isolated pass-through preprocessor in a separate ACA; test real Facebook access with no edge WAHA, plus live read-only WhatsApp capture in a separate source configuration.

#### Acceptance criteria

- [ ] Publish one DispatchPostCommand through Dapr to an actual Basic queue while Dispatcher is at zero with valid stored credentials. Queue activation alone delivers it to the approved TEST group without prior operator HTTP wake or manual replay; normal startup does not exhaust broker deliveries. Record runtime versions, callback timeout/lock-renewal settings and timings.
- [ ] Preprocessor and dispatcher are separate ACA resources with separate role configuration and scaling settings.
- [ ] The cloud dispatcher can consume a supplied dispatch message while the edge is stopped; no Azure-to-edge delivery RPC exists.
- [ ] Select one Facebook backend: ScrapeCreators public-data candidate first, or approved Meta Graph. Prove Page-authored posts, identity, pagination and actual image retrieval; record selected-backend blockers.
- [ ] A Facebook-only Edge starts without WAHA. A separately enabled read-only WhatsApp watcher uses its own persistent local auth volume and normalizes actual text/images into the same queue contract.
- [ ] The documented topology uses no topics, broker duplicate detection, sessions or broker forwarding features.

#### Verification and evidence

- Capture zero-to-active queue processing and separate resource configuration.
- Record selected backend/credentials and real paging/media results. The observed three-post CheckpointNZ public read is supporting discovery, not completed F07; see evidence/facebook-public-read.md and implementation section 3.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No complete preprocessor, AI call, retry system, throughput test or ad-hoc direct HTML/browser-cookie collector. The selected public-data provider API remains in scope.
- No assumption that a Facebook Group is supported by the Page API.

#### Design references

- [01_Architecture.md#3-deployment-and-provider-ownership](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#3-deployment-and-provider-ownership)
- [01_Architecture.md#5-service-bus-basic-and-dapr](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#5-service-bus-basic-and-dapr)
- [01_Architecture.md#6-configurable-source-watchers](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#6-configurable-source-watchers)
- [02_Implementation_Design.md#1-solution-and-deployment-boundaries](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#1-solution-and-deployment-boundaries)
- [02_Implementation_Design.md#3-mvp-source-capture-and-routing](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#3-mvp-source-capture-and-routing)
- [02_Implementation_Design.md#6-basic-queues-dapr-and-aspire-provisioning](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#6-basic-queues-dapr-and-aspire-provisioning)
- [02_Implementation_Design.md#9-verification-boundaries-and-implementation-status](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#9-verification-boundaries-and-implementation-status)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-104] Accept the core PoC and freeze the functional MVP baseline

GitHub tracking: [IM-104 (#11)](https://github.com/niobium-nz/intelliman/issues/11)

| Field | Value |
| --- | --- |
| Planning key | IM-104 |
| Logical milestone / epic | M0-core-poc / [IM-E10](https://github.com/niobium-nz/intelliman/issues/2) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/intelliman |
| Kind / priority / relative size | release-gate / P0 / M |
| Required dependencies | [IM-102](https://github.com/niobium-nz/intelliman/issues/9), [IM-103](https://github.com/niobium-nz/intelliman/issues/10) |
| Requirements | R05, R23, R24, R25, R26 |
| Feasibility references | F01, F02, F03, F04, F05, F06, F07, F08 |

#### Outcome

Make one explicit feasibility decision before building the reduced production release.

#### Scope

- Review the real account, storage, transport and Page-access evidence.
- Record the chosen engine, source activation prerequisites and small release boundary.

#### Acceptance criteria

- [ ] The decision records Go, an explicitly authorized narrower Go, or No-Go with passed/failed/unexecuted checks and tested versions. No-Go does not unlock MVP implementation or release.
- [ ] The selected sender engine and durable storage layout have actual cold-start/session evidence.
- [ ] Facebook support remains an explicit requirement; a blocked Page is not marked implemented or silently replaced with WhatsApp or browser scraping.
- [ ] One Facebook backend is selected for MVP. Unresolved selected-backend access blocks activation; Meta PPCA approval is a gate only when Meta Graph is selected, not when the public-data provider passes feasibility.
- [ ] Known MVP limitations include manual intervention and possible loss/duplication at failure boundaries; the later reliability milestone remains tracked.
- [ ] MVP implementation is not gated by the later outbox, history, retry, cron, email, performance, AI or administration backlog.

#### Verification and evidence

- Review the evidence and decision with the defined release owner.
- Verify that IM-105..112 contain only the accepted functional scope.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No production-readiness certification for unbuilt reliability features.
- No automatic fallback-engine or source-scope substitution.

#### Design references

- [01_Architecture.md#9-small-mvp-and-later-increments](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#9-small-mvp-and-later-increments)
- [02_Implementation_Design.md#9-verification-boundaries-and-implementation-status](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#9-verification-boundaries-and-implementation-status)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-105] Add the minimum shared Dapr queue adapter

GitHub tracking: [IM-105 (#12)](https://github.com/niobium-nz/intelliman/issues/12)

| Field | Value |
| --- | --- |
| Planning key | IM-105 |
| Logical milestone / epic | M1-production-mvp / [IM-E11](https://github.com/niobium-nz/intelliman/issues/3) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/Niobium |
| Kind / priority / relative size | enabler / P0 / M |
| Required dependencies | [IM-104](https://github.com/niobium-nz/intelliman/issues/11) |
| Requirements | R09, R10, R21 |
| Feasibility references | F05 |

#### Outcome

Expose reusable queue publication and consumption integration without coupling the relay application to the Service Bus SDK.

#### Scope

- Implement or enhance the appropriate Niobium messaging integration for Dapr publication and subscription callbacks.
- Keep the first implementation limited to the normal message contract and successful processing path.

#### Acceptance criteria

- [ ] Application-facing publication uses Dapr and configurable component/queue names; no Service Bus SDK dependency is introduced into relay business code.
- [ ] The adapter publishes and consumes the normal Dapr CloudEvents contract against the verified Basic queue component; DispatchPostCommand maps to dispatchpostcommand.
- [ ] Successful handler completion follows documented Dapr acknowledgement behavior; thrown failures are not converted into a fabricated success.
- [ ] The adapter documents inherited transport/runtime retry behavior without adding application retry orchestration.
- [ ] Existing Niobium package, API, test and release conventions are followed, and the relay pins a consumable package version.

#### Verification and evidence

- Run focused contract tests and one TEST Basic/Dapr publish-consume check.
- Confirm the package dependency graph and application boundary.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No outbox, duplicate-prevention ledger, quarantine workflow, custom retry/backoff engine or dead-letter processor.
- No direct Service Bus application adapter as a shortcut.

#### Design references

- [01_Architecture.md#5-service-bus-basic-and-dapr](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#5-service-bus-basic-and-dapr)
- [04_Niobium_Reuse_and_Evidence.md#4-minimum-shared-extensions-for-the-selected-feature-slice](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/04_Niobium_Reuse_and_Evidence.md#4-minimum-shared-extensions-for-the-selected-feature-slice)
- [02_Implementation_Design.md#4-mvp-dispatch-and-callback-semantics](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#4-mvp-dispatch-and-callback-semantics)
- [02_Implementation_Design.md#6-basic-queues-dapr-and-aspire-provisioning](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#6-basic-queues-dapr-and-aspire-provisioning)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-106] Add the minimum shared WAHA session and posting client

GitHub tracking: [IM-106 (#13)](https://github.com/niobium-nz/intelliman/issues/13)

| Field | Value |
| --- | --- |
| Planning key | IM-106 |
| Logical milestone / epic | M1-production-mvp / [IM-E11](https://github.com/niobium-nz/intelliman/issues/3) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/Niobium |
| Kind / priority / relative size | enabler / P0 / M |
| Required dependencies | [IM-104](https://github.com/niobium-nz/intelliman/issues/11) |
| Requirements | R01, R03, R05, R16, R21, R26 |
| Feasibility references | F02, F08 |

#### Outcome

Provide the small reusable WAHA surface required for watcher authentication and original-content posting.

#### Scope

- Add typed status/QR/session lifecycle, text/image send and watcher event/media contracts for the selected engine.
- Keep account/session settings scoped to the host that owns them.

#### Acceptance criteria

- [ ] The client uses the WAHA build and operation contracts selected by IM-104.
- [ ] It can obtain QR/status and send a controlled text and image/caption through the normal supported API.
- [ ] Reader and sender configurations are independent instances and do not exchange authentication files.
- [ ] Credentials and QR data are kept out of standard logs, and the HTTP client follows the established Niobium registration conventions.
- [ ] Required functional tests pass and a consumable package version is published and pinned.

#### Verification and evidence

- Exercise typed fixtures and the approved TEST account operations.
- Inspect dependency injection and sanitized logging for the scoped clients.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No history lookup, uncertain-send reconciliation, acknowledgement ledger or administration API.
- No full engine abstraction implementing an unselected fallback.
- No Niobium SQLite repository/provider extension for the narrow Edge authentication exception.

#### Design references

- [01_Architecture.md#4-sender-authentication-at-zero-replicas](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#4-sender-authentication-at-zero-replicas)
- [04_Niobium_Reuse_and_Evidence.md#4-minimum-shared-extensions-for-the-selected-feature-slice](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/04_Niobium_Reuse_and_Evidence.md#4-minimum-shared-extensions-for-the-selected-feature-slice)
- [02_Implementation_Design.md#4-mvp-dispatch-and-callback-semantics](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#4-mvp-dispatch-and-callback-semantics)
- [02_Implementation_Design.md#5-azure-waha-session-bootstrap-and-persistence-poc](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#5-azure-waha-session-bootstrap-and-persistence-poc)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-107] Compose source-neutral contracts, Table/Blob storage and host profiles

GitHub tracking: [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14)

| Field | Value |
| --- | --- |
| Planning key | IM-107 |
| Logical milestone / epic | M1-production-mvp / [IM-E11](https://github.com/niobium-nz/intelliman/issues/3) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/intelliman |
| Kind / priority / relative size | feature / P0 / M |
| Required dependencies | [IM-104](https://github.com/niobium-nz/intelliman/issues/11), [IM-105](https://github.com/niobium-nz/intelliman/issues/12), [IM-106](https://github.com/niobium-nz/intelliman/issues/13) |
| Requirements | R03, R06, R07, R08, R11, R13, R14, R19, R21, R25, R26, R27, R29 |
| Feasibility references | F01, F06, F07, F08 |

#### Outcome

Give independent watchers and cloud roles one small shared post representation and reuse the existing Niobium Azure storage capabilities.

#### Scope

- Define DispatchPostCommand with provider source identity, original text, media references and configured destinations, following the Niobium domain/contract conventions.
- Compose one Intelliman application image with configuration-selected Edge and Dispatcher profiles; reserve a separate Preprocessor deployment for its later feature.

#### Acceptance criteria

- [ ] A normalized post carries provider/source/post identity, original text/caption and supported image Blob references without embedded account credentials.
- [ ] Routing can map either WhatsApp or Facebook sources to configured WhatsApp destinations without sharing source and sender authentication.
- [ ] Ordinary application state uses existing Niobium Table/Blob adapters and model-owned identities/EntityKey properties. Local Edge authentication is the narrow R29 exception; it is not a post store or spool.
- [ ] Only enabled source/role settings are validated and started; Facebook-only Edge accepts absent WhatsApp configuration.
- [ ] The first-release storage model supports ordinary source progress/configuration needs without introducing outbox or per-target delivery state.
- [ ] The same image digest runs the selected profiles with environment-specific settings and passes the normal in-scope Niobium tests.

#### Verification and evidence

- Test source/role configuration combinations and serialization/storage integration.
- Build the image and inspect its package references.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No offline capture guarantee, delivery idempotency, immutable result workflow or distributed transaction.
- No requirement to deploy an unused preprocessor in Direct mode.

#### Design references

- [01_Architecture.md#6-configurable-source-watchers](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#6-configurable-source-watchers)
- [01_Architecture.md#7-data-storage-and-outage-tradeoff](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#7-data-storage-and-outage-tradeoff)
- [04_Niobium_Reuse_and_Evidence.md#2-architectural-and-coding-conventions-to-adopt](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/04_Niobium_Reuse_and_Evidence.md#2-architectural-and-coding-conventions-to-adopt)
- [04_Niobium_Reuse_and_Evidence.md#3-reuse-existing-functionality-first](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/04_Niobium_Reuse_and_Evidence.md#3-reuse-existing-functionality-first)
- [02_Implementation_Design.md#1-solution-and-deployment-boundaries](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#1-solution-and-deployment-boundaries)
- [02_Implementation_Design.md#2-contracts-and-application-state](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#2-contracts-and-application-state)
- [02_Implementation_Design.md#3-mvp-source-capture-and-routing](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#3-mvp-source-capture-and-routing)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-108] Capture live WhatsApp text and images on the optional edge watcher

GitHub tracking: [IM-108 (#15)](https://github.com/niobium-nz/intelliman/issues/15)

| Field | Value |
| --- | --- |
| Planning key | IM-108 |
| Logical milestone / epic | M1-production-mvp / [IM-E11](https://github.com/niobium-nz/intelliman/issues/3) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/intelliman |
| Kind / priority / relative size | feature / P0 / M |
| Required dependencies | [IM-107](https://github.com/niobium-nz/intelliman/issues/14) |
| Requirements | R01, R02, R03, R05, R07, R10, R16, R26, R29 |
| Feasibility references | F08 |

#### Outcome

Deliver the original WhatsApp source path while allowing other installations to omit this watcher completely.

#### Scope

- Connect the enabled watcher to its local WAHA reader and configured source groups; default to vendor session files on a persistent Podman volume.
- Normalize live text/image events, upload supported images to Blob and publish a Direct dispatch message through Dapr.

#### Acceptance criteria

- [ ] A reader that is only a member of an approved source group captures real text and image/caption posts without source posting or administrator permission.
- [ ] The published event preserves source identity and original supported content, and its image reference resolves to the uploaded Blob.
- [ ] Configured sources and destination mappings determine the normal emitted dispatch job.
- [ ] Disabling the WhatsApp watcher removes its startup/readiness/configuration dependency; it does not affect Facebook capture.
- [ ] Protected local QR/status and still-valid reader authentication survive Edge/WAHA container recreation. Use vendor session files by default; any necessary SQLite helper is local, application-owned and authentication-only.
- [ ] In-scope functional tests and one real TEST capture-to-queue demonstration pass.

#### Verification and evidence

- Use controlled text and image posts in TEST and inspect queue/Blob results.
- Recreate the Edge/WAHA containers against the same local auth volume, then start with the watcher disabled and no reader credentials; record both outcomes.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No historical catch-up, offline spooling, application outbox, custom retry, replay UI or full outage testing.
- No loop prevention or ordering guarantee.
- No Niobium SQLite extension or use of the authentication helper for post progress, delivery records, media or offline capture.

#### Design references

- [01_Architecture.md#6-configurable-source-watchers](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#6-configurable-source-watchers)
- [02_Implementation_Design.md#3-mvp-source-capture-and-routing](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#3-mvp-source-capture-and-routing)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-109] Poll Page-authored posts from configured public Facebook Pages

GitHub tracking: [IM-109 (#16)](https://github.com/niobium-nz/intelliman/issues/16)

| Field | Value |
| --- | --- |
| Planning key | IM-109 |
| Logical milestone / epic | M1-production-mvp / [IM-E11](https://github.com/niobium-nz/intelliman/issues/3) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/intelliman, niobium-nz/Niobium |
| Kind / priority / relative size | feature / P0 / M |
| Required dependencies | [IM-107](https://github.com/niobium-nz/intelliman/issues/14) |
| Requirements | R03, R07, R10, R21, R25, R27 |
| Feasibility references | F07 |

#### Outcome

Allow a Facebook-only edge to supply original Page posts to the same Azure WhatsApp dispatcher.

#### Scope

- Implement one PoC-selected backend behind the smallest shared Niobium Facebook-reader boundary: ScrapeCreators or approved Meta Graph; keep Edge polling backend-neutral.
- Normalize text and supported photo attachments, store photos in Blob and publish Direct dispatch jobs through Dapr.

#### Acceptance criteria

- [ ] Multiple public Page IDs/URLs are configurable; CheckpointNZ is an example. Resolve actual identity and prove selected-backend access without Page administration rights; PPCA gates only Meta Graph.
- [ ] Only published Page-authored posts pass the demonstrated endpoint/authorship rule. Visitor and tagged content are excluded; neither feed membership nor a composite ID alone proves authorship.
- [ ] The selected backend preserves the supported image collection and uploads retrieved images to Blob; missing/unsupported media is reported rather than silently reducing an album to one image.
- [ ] Polling follows pagination, uses an explicit initial start policy and stores basic progress in Azure Table; opaque cursors are not permanent checkpoints.
- [ ] A Facebook-only edge runs without WAHA or WhatsApp watcher configuration and publishes the same normalized dispatch contract.
- [ ] Functional tests and actual polling pass on the selected backend; discovery reads alone do not complete this issue. No Facebook-user login or following is assumed.

#### Verification and evidence

- Test Page selection, authorship exclusion, pagination and actual multi-image downloads with fixtures and real TEST access; record backend/credential mode without exposing secrets.
- Run with every WhatsApp watcher setting absent.

#### Rollout and recovery

- Publish and pin the required shared provider extension; record selected backend, Page configuration and tested versions.

#### Outside this issue

- No second Facebook backend, Facebook Groups, browser/session-cookie fallback, webhook receiver or history/retry service.
- No unapproved narrowing of multi-image scope.

#### Design references

- [01_Architecture.md#6-configurable-source-watchers](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#6-configurable-source-watchers)
- [04_Niobium_Reuse_and_Evidence.md#4-minimum-shared-extensions-for-the-selected-feature-slice](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/04_Niobium_Reuse_and_Evidence.md#4-minimum-shared-extensions-for-the-selected-feature-slice)
- [02_Implementation_Design.md#3-mvp-source-capture-and-routing](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#3-mvp-source-capture-and-routing)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-110] Post original content using the Azure-owned WhatsApp sender

GitHub tracking: [IM-110 (#17)](https://github.com/niobium-nz/intelliman/issues/17)

| Field | Value |
| --- | --- |
| Planning key | IM-110 |
| Logical milestone / epic | M1-production-mvp / [IM-E11](https://github.com/niobium-nz/intelliman/issues/3) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/intelliman |
| Kind / priority / relative size | feature / P0 / M |
| Required dependencies | [IM-105](https://github.com/niobium-nz/intelliman/issues/12), [IM-106](https://github.com/niobium-nz/intelliman/issues/13), [IM-107](https://github.com/niobium-nz/intelliman/issues/14) |
| Requirements | R01, R03, R05, R08, R10, R11, R13, R14, R16, R26 |
| Feasibility references | F02, F03, F04, F06 |

#### Outcome

Complete the cloud posting path without calling the edge or depending on any watcher account.

#### Scope

- Consume a Direct dispatch job and call the colocated WAHA instance using its own sending session.
- Expose the minimum authenticated QR/status surface and perform straightforward configured multi-group sends.

#### Acceptance criteria

- [ ] The dispatcher sends original text and supported image/caption posts from a queue job into the configured TEST destination groups.
- [ ] Sender authentication and session files belong to the Azure deployment and remain separate from all reader and TEST/PROD sessions.
- [ ] A protected operator endpoint displays the sender QR and actual status without exposing WAHA credentials or an unauthenticated WAHA API.
- [ ] The dispatcher works while the edge is stopped or has only a Facebook watcher configured.
- [ ] Normal success is returned after the configured send calls succeed; failures retain the documented default runtime behavior without claiming per-target recovery.
- [ ] Implement the PoC-approved ownership guard, storage and bounded readiness wait during normal startup. Send only with ownership and a working session; report unsuccessful for QR-required/failed state, timeout or cancellation. Protected QR/status and ACA HTTP readiness remain independently available. No custom retry or outbox is added.

#### Verification and evidence

- Run controlled text/image fanout in TEST and demonstrate the sender QR/status flow.
- Repeat the normal queue-to-send path with the edge stopped.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No delivery ledger, history checks, duplicate suppression, custom retry, pause/replay controls or uncertain-send repair.
- No atomic transaction across WhatsApp groups or source ordering guarantee.

#### Design references

- [01_Architecture.md#3-deployment-and-provider-ownership](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#3-deployment-and-provider-ownership)
- [01_Architecture.md#4-sender-authentication-at-zero-replicas](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#4-sender-authentication-at-zero-replicas)
- [02_Implementation_Design.md#4-mvp-dispatch-and-callback-semantics](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#4-mvp-dispatch-and-callback-semantics)
- [02_Implementation_Design.md#5-azure-waha-session-bootstrap-and-persistence-poc](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#5-azure-waha-session-bootstrap-and-persistence-poc)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-111] Deploy the small Basic-tier topology with Niobium TEST/PROD conventions

GitHub tracking: [IM-111 (#18)](https://github.com/niobium-nz/intelliman/issues/18)

| Field | Value |
| --- | --- |
| Planning key | IM-111 |
| Logical milestone / epic | M1-production-mvp / [IM-E11](https://github.com/niobium-nz/intelliman/issues/3) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/intelliman |
| Kind / priority / relative size | enabler / P0 / M |
| Required dependencies | [IM-107](https://github.com/niobium-nz/intelliman/issues/14) |
| Requirements | R06, R08, R09, R10, R16, R19, R20, R21, R26, R27, R29 |
| Feasibility references | F01, F03, F04, F05, F06 |

#### Outcome

Provide the minimum repeatable deployment for the functional relay using the project conventions already followed by Niobium.

#### Scope

- Use Intelliman.AppHost for Azure resources and document the Podman Edge deployment; establish intelliman CI rather than assuming a repository workflow already exists.
- Configure Basic dispatch queues, Table/Blob, the PoC-approved sender authentication storage, identities/secrets and isolated environment values.
- Mount the Edge reader authentication volume when enabled; keep Intelliman role configuration and secrets environment-scoped.
- Install and configure the bounded GitHub TEST/PROD workflow with environment-scoped OIDC, scoped Niobium checks and the reviewed initial bootstrap/activation process.

#### Acceptance criteria

- [ ] AppHost provisions or references the approved Service Bus Basic resources and dispatchpostcommand queue in each isolated environment without unsupported broker features.
- [ ] The Dispatcher ACA owns WAHA and the PoC-approved storage layout, with queue activation from zero and the verified runtime/session ownership mechanism; a blanket sessions-directory Azure Files mount is not assumed.
- [ ] Preprocessor configuration, when enabled later, maps to a separate ACA resource with independent scaling; it is not merged into the dispatcher process/deployment.
- [ ] TEST and PROD have distinct accounts, Edge auth volumes, Azure sender storage, source/destination settings and queue/storage boundaries under the Niobium conventions.
- [ ] The repository contains the reviewed and activated TEST/PROD workflows with environment-scoped OIDC: feature pushes run TEST and the reviewed protected-main flow promotes the exact tested image to PROD. Initial trusted workflow activation is recorded explicitly.
- [ ] Implemented CI enforces scoped Niobium functional tests, 90% combined/80% per-module authored line coverage, secret handling and baseline telemetry without importing the deferred reliability/performance suite.

#### Verification and evidence

- Review generated resources and new workflow configuration, execute the bounded reviewed bootstrap, then record the actual TEST pipeline and deployed functional checks through terminal completion.
- Inspect isolated PROD configuration before enabling the pilot.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No recovery queues, broker forwarding, cron sweeps, Edge network bridge, ordinary local application database or HA platform; local reader authentication follows R29.
- No scheduled deployment of unused future resources.

#### Design references

- [01_Architecture.md#5-service-bus-basic-and-dapr](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#5-service-bus-basic-and-dapr)
- [04_Niobium_Reuse_and_Evidence.md#5-configuration-environments-and-infrastructure](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/04_Niobium_Reuse_and_Evidence.md#5-configuration-environments-and-infrastructure)
- [04_Niobium_Reuse_and_Evidence.md#6-development-test-review-and-release-conventions](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/04_Niobium_Reuse_and_Evidence.md#6-development-test-review-and-release-conventions)
- [02_Implementation_Design.md#5-azure-waha-session-bootstrap-and-persistence-poc](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#5-azure-waha-session-bootstrap-and-persistence-poc)
- [02_Implementation_Design.md#6-basic-queues-dapr-and-aspire-provisioning](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#6-basic-queues-dapr-and-aspire-provisioning)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-112] Verify the functional MVP and release the first production pilot

GitHub tracking: [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19)

| Field | Value |
| --- | --- |
| Planning key | IM-112 |
| Logical milestone / epic | M1-production-mvp / [IM-E11](https://github.com/niobium-nz/intelliman/issues/3) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/intelliman |
| Kind / priority / relative size | release-gate / P0 / M |
| Required dependencies | [IM-108](https://github.com/niobium-nz/intelliman/issues/15), [IM-109](https://github.com/niobium-nz/intelliman/issues/16), [IM-110](https://github.com/niobium-nz/intelliman/issues/17), [IM-111](https://github.com/niobium-nz/intelliman/issues/18) |
| Requirements | R01, R02, R03, R06, R08, R09, R10, R11, R16, R18, R19, R20, R21, R23, R25, R26, R27, R29 |
| Feasibility references | F01, F02, F03, F04, F05, F06, F07, F08 |

#### Outcome

Release useful original-content forwarding promptly after functional acceptance, while explicitly retaining the smaller MVP limitations.

#### Scope

- Run the scoped TEST checks and promote the same application digest to the agreed narrow production route set.
- Record the operational settings, observed sends and simple rollback/stop procedure.

#### Acceptance criteria

- [ ] The normal Niobium CI checks for the implemented code pass, including source normalization, configured routing and original text/image forwarding.
- [ ] TEST proves WhatsApp source to Azure sender and authorized Facebook Page source to Azure sender, including Facebook-only edge configuration.
- [ ] The Azure sender resumes after a normal scale-to-zero restart, and the Edge reader retains valid authentication across container recreation using its separate local volume.
- [ ] TEST/PROD remain isolated on the same application image; the selected production route produces intended real messages, with manual owner-admin checks recorded.
- [ ] Unresolved selected-backend Facebook access cannot be silently waived; any narrower pilot requires a revised source-scope decision in IM-104. A successful provider path does not require Meta PPCA approval.
- [ ] The release record states that advanced recovery, application retries, delivery deduplication and performance guarantees are not implemented and identifies the later work.

#### Verification and evidence

- Attach functional TEST results and actual production pilot evidence.
- Demonstrate the documented stop/rollback procedure without deleting credentials or stored content.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No comprehensive fault-injection, recovery drill, load test or minimum reliability certification as a release gate.
- No claim that a successful happy-path pilot implements deferred features.

#### Design references

- [01_Architecture.md#9-small-mvp-and-later-increments](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#9-small-mvp-and-later-increments)
- [04_Niobium_Reuse_and_Evidence.md#6-development-test-review-and-release-conventions](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/04_Niobium_Reuse_and_Evidence.md#6-development-test-review-and-release-conventions)
- [02_Implementation_Design.md#9-verification-boundaries-and-implementation-status](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#9-verification-boundaries-and-implementation-status)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-113] Add cloud persistence and outboxes for reliable handoffs

GitHub tracking: [IM-113 (#20)](https://github.com/niobium-nz/intelliman/issues/20)

| Field | Value |
| --- | --- |
| Planning key | IM-113 |
| Logical milestone / epic | M2-reliability / [IM-E12](https://github.com/niobium-nz/intelliman/issues/4) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/intelliman |
| Kind / priority / relative size | feature / P1 / M |
| Required dependencies | [IM-112](https://github.com/niobium-nz/intelliman/issues/19) |
| Requirements | R10, R12, R21, R22, R27 |
| Feasibility references | Issue-specific later acceptance |

#### Outcome

Reduce loss at capture, storage and queue-publication boundaries using Azure-backed records after the functional MVP is live.

#### Scope

- Persist source and publication intents in Azure Table, with media in Blob and explicit commit boundaries.
- Add reusable Niobium enhancements only where the existing storage/messaging abstractions need the required capability.

#### Acceptance criteria

- [ ] A source event and its publication intent retain a stable identity and versioned payload.
- [ ] Queue publication is retried from persisted intent after process restart, with handoff evidence recorded.
- [ ] The design documents the absence of an atomic Table/Blob/Service Bus transaction and handles each recoverable gap explicitly.
- [ ] Loss of Azure connectivity does not create a false durable-capture claim. The Edge authentication exception is not an offline post/progress/outbox fallback.
- [ ] Direct-mode forwarding remains functional while the new persisted handoff path is rolled out.

#### Verification and evidence

- Inject failures around Blob, Table and queue handoffs and verify persisted recovery evidence.
- Run the existing Direct functional regression.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No guarantee of capture while both Azure and source history are unavailable.
- No per-target WhatsApp reconciliation in this issue.

#### Design references

- [01_Architecture.md#7-data-storage-and-outage-tradeoff](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#7-data-storage-and-outage-tradeoff)
- [04_Niobium_Reuse_and_Evidence.md#3-reuse-existing-functionality-first](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/04_Niobium_Reuse_and_Evidence.md#3-reuse-existing-functionality-first)
- [02_Implementation_Design.md#7-later-reliability-and-cloud-owned-scheduling](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#7-later-reliability-and-cloud-owned-scheduling)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-114] Add per-target delivery records and bounded uncertain-send recovery

GitHub tracking: [IM-114 (#21)](https://github.com/niobium-nz/intelliman/issues/21)

| Field | Value |
| --- | --- |
| Planning key | IM-114 |
| Logical milestone / epic | M2-reliability / [IM-E12](https://github.com/niobium-nz/intelliman/issues/4) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/intelliman |
| Kind / priority / relative size | feature / P1 / M |
| Required dependencies | [IM-112](https://github.com/niobium-nz/intelliman/issues/19), [IM-113](https://github.com/niobium-nz/intelliman/issues/20) |
| Requirements | R11, R12, R13, R14, R22, R27 |
| Feasibility references | Issue-specific later acceptance |

#### Outcome

Resume partial fanout using actual delivery evidence while preserving the preference for eventual delivery over duplicate-free certainty.

#### Scope

- Persist dispatch and per-target state in Azure Table and freeze content/destination snapshots for a job.
- Track attempts, provider identities and bounded uncertain outcomes; add only the verified shared WAHA target-history lookup needed for reconciliation.

#### Acceptance criteria

- [ ] A completed target is skipped on a retry of the same logical job; unfinished targets remain eligible.
- [ ] Distinct source post identities remain distinct even when their text or images match.
- [ ] An uncertain provider result has a persisted reconciliation deadline and never becomes indefinite suppression.
- [ ] Text/image operations use only the selected engine's verified identity capabilities; missing proof is not recorded as success.
- [ ] Partial success and response-loss tests document possible duplicates and the accepted at-least-once boundary.
- [ ] Check available recent target history within a bounded window; record evidence strength and absence of history. An inconclusive match cannot suppress delivery forever; the fallback favors at least one delivery while accepting duplicates.

#### Verification and evidence

- Test one-success/one-failure fanout, lost send responses and restart with existing records.
- Verify saved provider evidence and target completion decisions.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No atomic WhatsApp multi-group transaction, compensating deletes or exactly-once claim.
- No cross-source ordering or loop-prevention feature.

#### Design references

- [01_Architecture.md#2-requirements-and-release-boundaries](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#2-requirements-and-release-boundaries)
- [01_Architecture.md#7-data-storage-and-outage-tradeoff](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#7-data-storage-and-outage-tradeoff)
- [02_Implementation_Design.md#7-later-reliability-and-cloud-owned-scheduling](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#7-later-reliability-and-cloud-owned-scheduling)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-115] Add source history reconciliation and outage-gap reporting

GitHub tracking: [IM-115 (#22)](https://github.com/niobium-nz/intelliman/issues/22)

| Field | Value |
| --- | --- |
| Planning key | IM-115 |
| Logical milestone / epic | M2-reliability / [IM-E12](https://github.com/niobium-nz/intelliman/issues/4) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/intelliman |
| Kind / priority / relative size | feature / P1 / M |
| Required dependencies | [IM-112](https://github.com/niobium-nz/intelliman/issues/19), [IM-113](https://github.com/niobium-nz/intelliman/issues/20) |
| Requirements | R02, R03, R05, R07, R12, R22, R25, R27 |
| Feasibility references | Issue-specific later acceptance |

#### Outcome

Recover eligible missed posts from history retained by each configured source and show where completeness cannot be established.

#### Scope

- Implement source-specific bounded reconciliation for selected WAHA history capabilities and authorized Facebook Page polling.
- Persist application watermarks and unresolved coverage intervals in Azure Table.

#### Acceptance criteria

- [ ] Source history uses the selected engine/API's demonstrated capabilities and visibility limits.
- [ ] Reconciliation begins from a deliberate configured watermark and does not indiscriminately forward all available history.
- [ ] Recovered and live observations of the same provider post use the same normalized identity.
- [ ] Missing images or unavailable intervals remain visible as unresolved work rather than a false complete recovery.
- [ ] Observed recovery is compared with known TEST posts during controlled source/application outages.

#### Verification and evidence

- Run controlled gaps and paginated recovery for each enabled source.
- Record actual coverage limits and unresolved examples.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No unlimited Facebook/WhatsApp history promise or durable capture without Azure.
- No automatic source edits/deletions mirroring.

#### Design references

- [01_Architecture.md#6-configurable-source-watchers](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#6-configurable-source-watchers)
- [01_Architecture.md#7-data-storage-and-outage-tradeoff](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#7-data-storage-and-outage-tradeoff)
- [02_Implementation_Design.md#7-later-reliability-and-cloud-owned-scheduling](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#7-later-reliability-and-cloud-owned-scheduling)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-116] Add bounded retries and explicit Basic-tier dead-letter handling

GitHub tracking: [IM-116 (#23)](https://github.com/niobium-nz/intelliman/issues/23)

| Field | Value |
| --- | --- |
| Planning key | IM-116 |
| Logical milestone / epic | M2-reliability / [IM-E12](https://github.com/niobium-nz/intelliman/issues/4) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/intelliman |
| Kind / priority / relative size | feature / P1 / M |
| Required dependencies | [IM-113](https://github.com/niobium-nz/intelliman/issues/20), [IM-114](https://github.com/niobium-nz/intelliman/issues/21) |
| Requirements | R09, R10, R12, R22 |
| Feasibility references | Issue-specific later acceptance |

#### Outcome

Provide application-level failure handling on the features actually available in Service Bus Basic.

#### Scope

- Define retryable versus action-required outcomes, retry state and continuation behavior through the existing Dapr boundary.
- Implement an explicit DLQ inspection/repair path appropriate to the verified runtime without broker auto-forwarding.

#### Acceptance criteria

- [ ] Application retries have configured limits/backoff and preserve existing target progress.
- [ ] A failed handoff cannot acknowledge unfinished work as durably transferred.
- [ ] Malformed and exhausted work is preserved with enough identifiers for operator repair.
- [ ] The DLQ approach is demonstrated against Basic and does not rely on Standard/Premium forwarding, sessions, transactions or duplicate detection.
- [ ] Any platform operation unavailable through Dapr is isolated in an explicitly reviewed framework integration rather than scattered into relay business code.

#### Verification and evidence

- Exercise transient, permanent, malformed and exhausted-message cases with the real Basic namespace.
- Check the actual queue/DLQ and application state after repair.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No edge-dependent cloud recovery trigger or unverified broker capability.
- No generic enterprise retry framework beyond the demonstrated relay requirements.

#### Design references

- [01_Architecture.md#5-service-bus-basic-and-dapr](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#5-service-bus-basic-and-dapr)
- [04_Niobium_Reuse_and_Evidence.md#4-minimum-shared-extensions-for-the-selected-feature-slice](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/04_Niobium_Reuse_and_Evidence.md#4-minimum-shared-extensions-for-the-selected-feature-slice)
- [02_Implementation_Design.md#7-later-reliability-and-cloud-owned-scheduling](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#7-later-reliability-and-cloud-owned-scheduling)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-117] Schedule cloud-owned recovery independently of the edge

GitHub tracking: [IM-117 (#24)](https://github.com/niobium-nz/intelliman/issues/24)

| Field | Value |
| --- | --- |
| Planning key | IM-117 |
| Logical milestone / epic | M2-reliability / [IM-E12](https://github.com/niobium-nz/intelliman/issues/4) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/intelliman |
| Kind / priority / relative size | feature / P1 / M |
| Required dependencies | [IM-113](https://github.com/niobium-nz/intelliman/issues/20), [IM-114](https://github.com/niobium-nz/intelliman/issues/21), [IM-116](https://github.com/niobium-nz/intelliman/issues/23) |
| Requirements | R08, R10, R12, R22, R26, R28 |
| Feasibility references | Issue-specific later acceptance |

#### Outcome

Wake and inspect cloud-owned unfinished work even when no edge process is running.

#### Scope

- Use the verified ACA KEDA cron scale rule alongside queue scaling and application-owned due-work scanning. A scheduled ACA Job is a separate transport-hosting decision because managed Dapr is unsupported for Jobs.
- Keep preprocessing and dispatch scheduling owned by their respective cloud workloads.

#### Acceptance criteria

- [ ] The selected scheduled mechanism activates cloud recovery while the edge is stopped and no ordinary dispatch message is available.
- [ ] Cron is replica activation, not a method invocation. Startup and periodic checks while awake both execute due-work logic, including when queue traffic kept the app running across a schedule.
- [ ] Scheduled work examines due persisted state and uses the established outbox/retry path without resetting delivery evidence.
- [ ] Dispatcher session ownership remains single-owner across queue and timer activation.
- [ ] The demonstrated implementation documents timezone, active window, completion/cooldown behavior and behavior after a missed schedule.

#### Verification and evidence

- Test a due cloud record from zero replicas with the edge stopped.
- Inspect simultaneous queue/timer activation for the selected deployment limits.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No recovery-sweep commands published by the edge.
- No in-process timer presented as able to run while the container has zero replicas.

#### Design references

- [01_Architecture.md#8-cloud-owned-recovery-scheduling](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#8-cloud-owned-recovery-scheduling)
- [02_Implementation_Design.md#7-later-reliability-and-cloud-owned-scheduling](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#7-later-reliability-and-cloud-owned-scheduling)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-118] Add basic operator recovery status and durable session notifications

GitHub tracking: [IM-118 (#25)](https://github.com/niobium-nz/intelliman/issues/25)

| Field | Value |
| --- | --- |
| Planning key | IM-118 |
| Logical milestone / epic | M2-reliability / [IM-E12](https://github.com/niobium-nz/intelliman/issues/4) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/intelliman |
| Kind / priority / relative size | feature / P1 / M |
| Required dependencies | [IM-114](https://github.com/niobium-nz/intelliman/issues/21), [IM-116](https://github.com/niobium-nz/intelliman/issues/23), [IM-117](https://github.com/niobium-nz/intelliman/issues/24) |
| Requirements | R08, R12, R16, R17, R19, R22, R26, R28 |
| Feasibility references | Issue-specific later acceptance |

#### Outcome

Make authentication and unresolved delivery work visible after the MVP, using existing Niobium identity and notification facilities.

#### Scope

- Expose scoped status, send-pause, resume and replay controls with auditable recovery actions.
- Add durable incident notifications and honest maintenance reminders for cloud and edge sessions.

#### Acceptance criteria

- [ ] Authorized operators can inspect actual source/job/target/session state and distinguish unavailable information from success.
- [ ] Pause blocks new send admissions while already-admitted calls may finish. Resume retains the existing job; intentional replay creates an audited new request.
- [ ] Authentication-needed notifications and recovery notices survive the documented notification handoff/retry path.
- [ ] Session reminders describe actual observed state or a configured maintenance policy; they do not invent a provider expiry timestamp.
- [ ] Scheduled checks work for the cloud sender without requiring an edge WhatsApp session or edge recovery scheduler.

#### Verification and evidence

- Test revocation, operator reauthentication, duplicate notifications and authorized recovery actions.
- Verify status privacy and environment separation.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No advanced dashboard or automatic substitution of another WhatsApp account.
- No automatic group membership changes.

#### Design references

- [01_Architecture.md#4-sender-authentication-at-zero-replicas](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#4-sender-authentication-at-zero-replicas)
- [01_Architecture.md#8-cloud-owned-recovery-scheduling](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#8-cloud-owned-recovery-scheduling)
- [04_Niobium_Reuse_and_Evidence.md#3-reuse-existing-functionality-first](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/04_Niobium_Reuse_and_Evidence.md#3-reuse-existing-functionality-first)
- [02_Implementation_Design.md#7-later-reliability-and-cloud-owned-scheduling](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#7-later-reliability-and-cloud-owned-scheduling)
- [02_Implementation_Design.md#8-later-ai-administration-and-operational-features](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#8-later-ai-administration-and-operational-features)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-119] Prepare the shared Niobium AI adapter for controlled rewriting

GitHub tracking: [IM-119 (#26)](https://github.com/niobium-nz/intelliman/issues/26)

| Field | Value |
| --- | --- |
| Planning key | IM-119 |
| Logical milestone / epic | M3-openai / [IM-E13](https://github.com/niobium-nz/intelliman/issues/5) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/Niobium.AI |
| Kind / priority / relative size | enabler / P1 / M |
| Required dependencies | [IM-112](https://github.com/niobium-nz/intelliman/issues/19) |
| Requirements | R15, R21, R26 |
| Feasibility references | Issue-specific later acceptance |

#### Outcome

Reuse the existing AI framework while addressing the concrete privacy and provider-configuration requirements of message rewriting.

#### Scope

- Review and enhance the shared provider registration, request/response handling and telemetry defaults needed by this application.
- Publish the smallest reusable changes required for the separate preprocessor.

#### Acceptance criteria

- [ ] Provider, endpoint, deployment/model and relevant client configuration cannot unintentionally reuse another configuration's client.
- [ ] Private post text and images are not logged by default through inherited AI telemetry.
- [ ] The selected OpenAI request/response contract supports the typed result needed by the relay.
- [ ] Required shared-package tests pass and the consuming application pins the published version.
- [ ] Provider credentials are scoped to the preprocessor rather than the watcher or dispatcher.

#### Verification and evidence

- Exercise distinct provider configurations and sanitized telemetry in TEST.
- Review the package change against the existing Niobium AI conventions.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No new AI framework, image generation, autonomous tools or agent execution.
- No OpenAI dependency added to the Direct dispatcher.

#### Design references

- [04_Niobium_Reuse_and_Evidence.md#7-deferred-suitability-checks-and-limits](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/04_Niobium_Reuse_and_Evidence.md#7-deferred-suitability-checks-and-limits)
- [02_Implementation_Design.md#8-later-ai-administration-and-operational-features](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#8-later-ai-administration-and-operational-features)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-120] Add the separately hosted preprocessor and versioned rewrite output

GitHub tracking: [IM-120 (#27)](https://github.com/niobium-nz/intelliman/issues/27)

| Field | Value |
| --- | --- |
| Planning key | IM-120 |
| Logical milestone / epic | M3-openai / [IM-E13](https://github.com/niobium-nz/intelliman/issues/5) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/intelliman |
| Kind / priority / relative size | feature / P1 / M |
| Required dependencies | [IM-113](https://github.com/niobium-nz/intelliman/issues/20), [IM-119](https://github.com/niobium-nz/intelliman/issues/26) |
| Requirements | R06, R09, R10, R15, R21, R26, R27 |
| Feasibility references | Issue-specific later acceptance |

#### Outcome

Transform original posts through an independent queue-activated cloud workload while retaining Direct routes.

#### Scope

- Add a separate Preprocessor ACA using PreprocessPostCommand/preprocesspostcommand input and DispatchPostCommand/dispatchpostcommand output.
- Apply configured rewrite profiles and save a versioned result using the existing cloud persistence/handoff path.

#### Acceptance criteria

- [ ] Preprocessor and dispatcher have distinct ACA resources, role identities, queue subscriptions and scaling settings.
- [ ] A configured Preprocess route sends source input to the preprocessor; a Direct route continues to bypass it.
- [ ] Typed text/caption output preserves required factual fields under the configured profile and keeps original media references unless explicitly configured otherwise.
- [ ] The saved output/profile version is reused for subsequent publication attempts rather than silently regenerating content.
- [ ] Only transformed, validated output from an enabled preprocessing route is published as its dispatch job; invalid output follows the selected repair policy.

#### Verification and evidence

- Run typed rewrite and route-selection tests with sanitized fixtures and controlled OpenAI calls.
- Verify separate hosting and persisted output/publication boundaries.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No shared process or WAHA session inside the preprocessor.
- No implicit pass-through of failed AI output unless explicitly selected by configuration.

#### Design references

- [01_Architecture.md#3-deployment-and-provider-ownership](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#3-deployment-and-provider-ownership)
- [01_Architecture.md#5-service-bus-basic-and-dapr](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#5-service-bus-basic-and-dapr)
- [04_Niobium_Reuse_and_Evidence.md#7-deferred-suitability-checks-and-limits](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/04_Niobium_Reuse_and_Evidence.md#7-deferred-suitability-checks-and-limits)
- [02_Implementation_Design.md#8-later-ai-administration-and-operational-features](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#8-later-ai-administration-and-operational-features)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-121] Verify and release optional AI preprocessing

GitHub tracking: [IM-121 (#28)](https://github.com/niobium-nz/intelliman/issues/28)

| Field | Value |
| --- | --- |
| Planning key | IM-121 |
| Logical milestone / epic | M3-openai / [IM-E13](https://github.com/niobium-nz/intelliman/issues/5) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/intelliman |
| Kind / priority / relative size | release-gate / P1 / M |
| Required dependencies | [IM-120](https://github.com/niobium-nz/intelliman/issues/27) |
| Requirements | R06, R15, R19, R26 |
| Feasibility references | Issue-specific later acceptance |

#### Outcome

Enable rewriting for selected production routes while keeping the original-content relay usable.

#### Scope

- Verify the implemented preprocessing contract, deployment separation and handoff behavior in TEST.
- Promote the same tested build and enable one explicitly selected production rewrite profile.

#### Acceptance criteria

- [ ] TEST covers configured successful rewriting, invalid/refused output, required factual fields and Direct-route regression.
- [ ] Preprocessor zero-to-active behavior and independent dispatcher operation are demonstrated.
- [ ] The production route records its model/provider/profile version and publishes the saved transformed result.
- [ ] Disabling new preprocessing work does not change already saved outputs or silently alter existing jobs.
- [ ] The release evidence states the enabled route scope and measured behavior without claiming an untested model-quality guarantee.

#### Verification and evidence

- Attach acceptance results and the actual selected-route production outcome.
- Verify the route rollback procedure and Direct regression.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No group administration dependency or all-routes AI rollout.
- No change to source ordering requirements.

#### Design references

- [01_Architecture.md#9-small-mvp-and-later-increments](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#9-small-mvp-and-later-increments)
- [04_Niobium_Reuse_and_Evidence.md#6-development-test-review-and-release-conventions](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/04_Niobium_Reuse_and_Evidence.md#6-development-test-review-and-release-conventions)
- [02_Implementation_Design.md#8-later-ai-administration-and-operational-features](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#8-later-ai-administration-and-operational-features)
- [02_Implementation_Design.md#9-verification-boundaries-and-implementation-status](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#9-verification-boundaries-and-implementation-status)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-122] Extend the shared WAHA client for group queries and administration

GitHub tracking: [IM-122 (#29)](https://github.com/niobium-nz/intelliman/issues/29)

| Field | Value |
| --- | --- |
| Planning key | IM-122 |
| Logical milestone / epic | M4-administration / [IM-E14](https://github.com/niobium-nz/intelliman/issues/6) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/Niobium |
| Kind / priority / relative size | feature / P1 / M |
| Required dependencies | [IM-106](https://github.com/niobium-nz/intelliman/issues/13), [IM-112](https://github.com/niobium-nz/intelliman/issues/19) |
| Requirements | R01, R04, R05, R21, R26 |
| Feasibility references | Issue-specific later acceptance |

#### Outcome

Add reusable provider operations for the required group administration features after the small forwarding release.

#### Scope

- Implement participant/pending-request reads and supported approval/removal operations for the selected engine.
- Expose provider identity, permission failures and per-participant outcomes without embedding relay policy.

#### Acceptance criteria

- [ ] The client reads members and pending join requests using verified selected-engine contracts.
- [ ] Approved TEST-account calls can approve a controlled request and remove a controlled member.
- [ ] Non-admin and revoked-permission results remain actionable and do not masquerade as success.
- [ ] Opaque participant/group identifiers and partial per-participant results are preserved.
- [ ] The shared package is tested, published and pinned according to Niobium conventions.

#### Verification and evidence

- Run typed contract tests and controlled real-group checks.
- Record capability limits for the actual selected engine/build.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No automatic owner-account assignment or generic moderation agent.
- No application authorization or business audit policy in the provider adapter.

#### Design references

- [01_Architecture.md#2-requirements-and-release-boundaries](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#2-requirements-and-release-boundaries)
- [04_Niobium_Reuse_and_Evidence.md#4-minimum-shared-extensions-for-the-selected-feature-slice](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/04_Niobium_Reuse_and_Evidence.md#4-minimum-shared-extensions-for-the-selected-feature-slice)
- [02_Implementation_Design.md#8-later-ai-administration-and-operational-features](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#8-later-ai-administration-and-operational-features)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-123] Add authorized group queries and audited membership commands

GitHub tracking: [IM-123 (#30)](https://github.com/niobium-nz/intelliman/issues/30)

| Field | Value |
| --- | --- |
| Planning key | IM-123 |
| Logical milestone / epic | M4-administration / [IM-E14](https://github.com/niobium-nz/intelliman/issues/6) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/intelliman |
| Kind / priority / relative size | feature / P1 / M |
| Required dependencies | [IM-112](https://github.com/niobium-nz/intelliman/issues/19), [IM-122](https://github.com/niobium-nz/intelliman/issues/29) |
| Requirements | R04, R16, R18, R19, R26 |
| Feasibility references | Issue-specific later acceptance |

#### Outcome

Let operators inspect and manage configured groups through the Azure sender account that actually has administrator rights.

#### Scope

- Add scoped member/pending-request queries and explicit approve/remove commands.
- Apply operator authorization, configured group/account scope and owner-admin protections before execution.

#### Conditional dependencies

- [IM-116](https://github.com/niobium-nz/intelliman/issues/23): An advanced administration retry/DLQ extension is explicitly selected in addition to the basic audited command workflow.

#### Acceptance criteria

- [ ] Only authorized operators can query or mutate configured groups using the intended sender account.
- [ ] Commands check actual current administrator permission and record actor, reason, target and provider outcome.
- [ ] Approval/removal outcomes are represented per participant, including already-completed and permission-denied cases.
- [ ] Configured owner administrator identities are protected from accidental removal, and the manually maintained redundancy policy is visible.
- [ ] The administration path and its queue/deployment settings are introduced without requiring a WhatsApp watcher or AI preprocessing.

#### Verification and evidence

- Exercise allowed/denied access and controlled membership changes in TEST.
- Check stale permissions and partial results through the administration contract; validate advanced retry integration only when that extension is enabled.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No automatic invitation acceptance policy, account rotation or granting administrator rights.
- No access to arbitrary unconfigured groups.

#### Design references

- [01_Architecture.md#2-requirements-and-release-boundaries](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#2-requirements-and-release-boundaries)
- [02_Implementation_Design.md#8-later-ai-administration-and-operational-features](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#8-later-ai-administration-and-operational-features)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-124] Verify and release group administration

GitHub tracking: [IM-124 (#31)](https://github.com/niobium-nz/intelliman/issues/31)

| Field | Value |
| --- | --- |
| Planning key | IM-124 |
| Logical milestone / epic | M4-administration / [IM-E14](https://github.com/niobium-nz/intelliman/issues/6) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/intelliman |
| Kind / priority / relative size | release-gate / P1 / M |
| Required dependencies | [IM-123](https://github.com/niobium-nz/intelliman/issues/30) |
| Requirements | R01, R04, R18, R19, R26 |
| Feasibility references | Issue-specific later acceptance |

#### Outcome

Enable the requested member-management capabilities on selected production groups after actual permission checks.

#### Scope

- Run end-to-end query/approval/removal acceptance and preserve forwarding regression.
- Release the precise selected administration scope with the operator account inventory.

#### Acceptance criteria

- [ ] TEST demonstrates member listing, pending requests, approval and removal using the intended account/engine.
- [ ] Non-admin, revoked permission, protected owner identities and partial provider results have observed outcomes.
- [ ] The production release identifies enabled groups/actions and verifies manual owner-admin assignments.
- [ ] TEST and PROD identities remain separate and the original forwarding path continues to work.
- [ ] The release record and disable/rollback procedure cover administration independently of AI.

#### Verification and evidence

- Attach real controlled-group acceptance evidence and the scoped production outcome.
- Review audit records and existing forwarding tests.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No broad unattended membership automation or all-groups rollout.
- No requirement to finish optional AI first.

#### Design references

- [01_Architecture.md#2-requirements-and-release-boundaries](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#2-requirements-and-release-boundaries)
- [04_Niobium_Reuse_and_Evidence.md#6-development-test-review-and-release-conventions](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/04_Niobium_Reuse_and_Evidence.md#6-development-test-review-and-release-conventions)
- [02_Implementation_Design.md#8-later-ai-administration-and-operational-features](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#8-later-ai-administration-and-operational-features)
- [02_Implementation_Design.md#9-verification-boundaries-and-implementation-status](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#9-verification-boundaries-and-implementation-status)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-125] Add an operator dashboard for source, delivery and session inspection

GitHub tracking: [IM-125 (#32)](https://github.com/niobium-nz/intelliman/issues/32)

| Field | Value |
| --- | --- |
| Planning key | IM-125 |
| Logical milestone / epic | M5-operations / [IM-E15](https://github.com/niobium-nz/intelliman/issues/7) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/intelliman |
| Kind / priority / relative size | feature / P2 / M |
| Required dependencies | [IM-118](https://github.com/niobium-nz/intelliman/issues/25) |
| Requirements | R16, R17, R19, R25, R26 |
| Feasibility references | Issue-specific later acceptance |

#### Outcome

Reduce routine manual diagnosis once the core status and recovery APIs exist.

#### Scope

- Build a thin authenticated view over existing source, delivery and session status.
- Expose established recovery actions with explicit scope and recorded outcomes.

#### Acceptance criteria

- [ ] Operators can filter by environment, source, route, job and target without seeing unauthorized accounts/groups.
- [ ] The view presents actual pending, action-required, uncertain and completed states without inventing delivery certainty.
- [ ] Existing resume/replay/session actions retain server-side authorization and audit behavior.
- [ ] Cloud and edge session views remain independent; a Facebook-only source has no phantom WhatsApp watcher state.
- [ ] The interface handles unavailable status as unavailable and does not create a new delivery state store.

#### Verification and evidence

- Run functional authorization and representative workflow checks.
- Verify the view against the authoritative stored/API status.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No redesign of message processing or new recovery semantics.
- No mandatory AI/admin screens before those features exist.

#### Design references

- [01_Architecture.md#9-small-mvp-and-later-increments](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#9-small-mvp-and-later-increments)
- [02_Implementation_Design.md#8-later-ai-administration-and-operational-features](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#8-later-ai-administration-and-operational-features)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

### [IM-126] Measure capacity and establish lifecycle operations for the deployed relay

GitHub tracking: [IM-126 (#33)](https://github.com/niobium-nz/intelliman/issues/33)

| Field | Value |
| --- | --- |
| Planning key | IM-126 |
| Logical milestone / epic | M5-operations / [IM-E15](https://github.com/niobium-nz/intelliman/issues/7) |
| Tracking repository | niobium-nz/intelliman |
| Implementation repositories | niobium-nz/intelliman |
| Kind / priority / relative size | enabler / P2 / M |
| Required dependencies | [IM-112](https://github.com/niobium-nz/intelliman/issues/19) |
| Requirements | R05, R08, R12, R19, R20, R21, R22, R26, R27, R29 |
| Feasibility references | Issue-specific later acceptance |

#### Outcome

Tune cost, throughput and retained-state operations from measured workload evidence rather than expanding the first release in advance.

#### Scope

- Measure the actual source/dispatcher workload, queue activation, WAHA startup and storage growth.
- Document supported retention/cleanup, upgrade and recovery verification procedures for enabled features.

#### Conditional dependencies

- [IM-113](https://github.com/niobium-nz/intelliman/issues/20): Lifecycle cleanup includes the later cloud outbox state.
- [IM-114](https://github.com/niobium-nz/intelliman/issues/21): Lifecycle cleanup includes later target-delivery evidence.

#### Acceptance criteria

- [ ] Measurements state the tested workload, versions, cold-start behavior and observed constraints without fabricating a throughput target.
- [ ] Concurrency changes preserve single-owner WhatsApp sessions and separate preprocessor/dispatcher hosting.
- [ ] Retention and cleanup respect pending jobs, image references and evidence needed by configured replay policies.
- [ ] Upgrade checks cover Azure sender persistence, separate local Edge reader authentication and enabled source adapters before production promotion.
- [ ] The operational record identifies cost/capacity settings, retention decisions and verified recovery limits.

#### Verification and evidence

- Run bounded measurements and a controlled lifecycle check in TEST.
- Compare results before and after any selected operational change.

#### Rollout and recovery

- Record the tested code/package/image and configuration versions; follow the Niobium release convention established in IM-101.

#### Outside this issue

- No automatic cross-account horizontal scaling or arbitrary performance SLA.
- No deletion of unresolved work solely to reduce cost.

#### Design references

- [01_Architecture.md#7-data-storage-and-outage-tradeoff](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/01_Architecture.md#7-data-storage-and-outage-tradeoff)
- [04_Niobium_Reuse_and_Evidence.md#6-development-test-review-and-release-conventions](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/04_Niobium_Reuse_and_Evidence.md#6-development-test-review-and-release-conventions)
- [02_Implementation_Design.md#7-later-reliability-and-cloud-owned-scheduling](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#7-later-reliability-and-cloud-owned-scheduling)
- [02_Implementation_Design.md#9-verification-boundaries-and-implementation-status](https://github.com/niobium-nz/intelliman/blob/c9bab1503c8af3c0fab088e37485f829c98b71c0bd6467fe33301956b9d53242/docs/02_Implementation_Design.md#9-verification-boundaries-and-implementation-status)

#### Completion record

- [ ] Link implementation PRs from the actual implementation repositories in this intelliman tracker; record published consuming package versions where relevant.
- [ ] Record current branch/SHA, tested image/configuration and terminal TEST/CI evidence using the established Niobium process.
- [ ] Attach scoped acceptance evidence and operational/configuration notes. Deferred features do not become hidden acceptance criteria.
- [ ] Record the actual release outcome required by this item. Live posts or membership actions need an explicit pilot scope; read-only smoke checks remain separate.

## 11. Historical key mapping

The [complete mapping](backlog/RETIREMENT_MAP.md) accounts for 45 retired v0.2 work-item definitions, their five epics and the 32 active v0.3 keys renamed in v0.4. Historical keys are not remote issue numbers. The active catalogue contains only IM-101..126 and IM-E10..15, all tracked in niobium-nz/intelliman.

The rename and authentication clarification add no development work items: the logical phase split remains 4 / 8 / 6 / 3 / 3 / 2. Local Edge authentication is included in IM-107/108/111 and its scoped verification; a general SQLite framework and offline capture remain outside the plan.
