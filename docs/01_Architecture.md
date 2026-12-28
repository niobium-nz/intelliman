# intelliman: Architecture

**Current owner decision (29 December 2026 NZDT):** [independent monitor and sender design](development/independent-roles.md) supersedes any shared deployment-configuration or shared routing-version prerequisite below. The on-prem message monitor publishes neutral source messages into Service Bus; the Azure WhatsApp sender owns receiving groups, account and release. Existing media references remain; the queue-count alert is deferred. Historical v1/v2 and later durable contracts remain explicitly separate. No new deployment acceptance is implied.

Version 0.4 | 14 December 2026, New Zealand | Historical accepted design with clarified Edge authentication persistence

The original [IM-101 scaffold and verification](development/verification.md) established local role/configuration hosting. This document preserves the accepted architecture and original release scope. For subsequent completed PoC checks, implemented work and remaining live acceptance, check the [current engineering status](development/current-engineering-status.md), the [development document index](development/README.md) and live issue evidence.

## 1. Decisions from the review

intelliman is owned by [niobium-nz/intelliman](https://github.com/niobium-nz/intelliman). The owner accepted the design and the smaller production MVP, with local authentication persistence explicitly permitted for the Podman Edge. Acceptance establishes the implementation baseline; it does not certify provider access, the application or the hosting PoC.

intelliman has independently deployed Edge, Preprocessor and Dispatcher roles. Edge observes configured sources. Preprocessor, when enabled, transforms posts in its own Azure Container App. Dispatcher consumes dispatch commands in a different Azure Container App and owns the sending account's WAHA runtime and authentication. Dispatcher never calls Edge to send, pair or recover work.

A Facebook-only Edge does not deploy WAHA or require a WhatsApp account. A WhatsApp Edge deploys its own WAHA instance for the reading account. That instance and the Azure sending instance have separate credentials, session identifiers and storage. The default configuration uses different reading and sending accounts; there is no authentication-sharing dependency.

Ordinary application records use Azure Table and photos use Azure Blob. Edge persists its WhatsApp authentication locally, normally through WAHA's own files on a persistent Podman volume. A minimal application-owned SQLite helper is allowed only if needed for authentication; no Niobium SQLite provider is required. This exception does not restore the earlier application journal or offline media spool. The edge-owned sending gateway and edge-generated cloud recovery commands remain removed. Service Bus uses Basic. The first production MVP is a functional Direct relay; delivery hardening is a later increment.

| Earlier proposal | Revised decision |
| --- | --- |
| Edge owns the WAHA runtime used for cloud sending | Azure Dispatcher owns its own WAHA runtime and sending session |
| Cloud sending calls Edge | Cloud sending calls local WAHA inside the Dispatcher replica |
| WhatsApp-only source | Independently configurable WhatsAppGroup and FacebookPage watchers |
| Service Bus Standard | Service Bus Basic, ordinary queues only |
| Application SQLite and local durable capture/media | Table/Blob for ordinary records/media; local Edge authentication is a narrow exception |
| Edge publishes recovery sweep commands | Cloud cron activation and a due-work timer, introduced after MVP |
| Recovery and duplicate reduction gate the first release | Normal-path MVP; advanced reliability and operations deferred |

Preprocessor and Dispatcher are separate deployments, not two background services in one container app. They use the same C# application image with different validated role configuration, identities, Dapr app IDs and scaling. WAHA remains a separate vendor image deployed only with a WhatsApp-owning role.

## 2. Requirements and release boundaries

Existing identifiers remain traceable; implementation responses are revised by the latest owner instruction.

| ID | Requirement | Current response |
| --- | --- | --- |
| R01 | Ordinary WhatsApp groups | WAHA integration with actual existing groups |
| R02 | Reading account may be an ordinary member | Read visible source posts without source administration rights |
| R03 | Text and images | Preserve text/caption and images; a Facebook post can contain an image collection |
| R04 | Member list, join approval, member removal | Later administration release with actual account permissions |
| R05 | NOWEB preferred; WEBJS fallback | Prove NOWEB; fallback only for a demonstrated blocker |
| R06 | Same build; configurable roles | One C# image with Edge, Preprocessor and Dispatcher profiles |
| R07 | Always-on Podman Edge | Watch providers and publish to Azure; no cloud sending gateway |
| R08 | Cloud may scale to zero | Independent queue scalers; Dispatcher persists its own WAHA authentication |
| R09 | Service Bus queues and consumption billing | Basic; no topics, sessions, broker transactions, deduplication or native forwarding |
| R10 | Prefer Dapr | Actual queues through a bounded shared Niobium adapter |
| R11 | One job can target multiple groups | Neutral source publication; independent sender maps its own recipients; MVP has no durable target checkpoints |
| R12 | At least once and duplicate reduction | Later hardening outcome; no end-to-end MVP guarantee |
| R13 | No ordering requirement | No FIFO/session/source-order barrier |
| R14 | No loop prevention | No loop detection or route-cycle feature |
| R15 | Optional OpenAI | Separate Preprocessor ACA and queue in a later release |
| R16 | QR endpoint and persistent authentication | Each WhatsApp-owning host serves its own protected QR/status surface |
| R17 | Session-related email | Later maintenance/authentication alerts; no invented expiry timestamp |
| R18 | Multiple owner-controlled administrators | Manual assignment/check; automated inventory later |
| R19 | TEST and PROD in parallel | Separate resources, accounts, grants and storage; same versioned build |
| R20 | Aspire AppHost owns Azure IaC | Basic, storage, ACA, Dapr, identities and scalers in AppHost |
| R21 | Reuse and extend Niobium | Follow reviewed documentation and consume real shared packages |
| R22 | Outage recoverability; relaxed delay | Later cloud-state/source-history recovery; no offline Edge capture guarantee |
| R23 | Small production MVP after PoC | Functional forwarding; reliability/performance/custom retry deferred |
| R24 | Issue-ready plan | New versioned issues and mapping from the superseded backlog |
| R25 | Facebook Page source | Configurable third-party public Pages; Page-authored posts only; selected backend access is a gate |
| R26 | Independent hosting and account ownership | Separate cloud roles and independent reader/sender WAHA sessions |
| R27 | Azure Table application state, with a narrow Edge authentication exception | Ordinary post/progress/delivery records remain in Table and photos in Blob; no local application journal |
| R28 | Cloud owns recovery scheduling | Cron plus in-process due-work scanning; no Edge sweep commands |
| R29 | Podman Edge persists WhatsApp authentication locally | Default to WAHA vendor files on a persistent local volume; minimal application-owned SQLite auth helper only if needed, without new Niobium SQLite support |

Deferral retains the future requirement. It does not make the MVP recoverable merely because its database and transport are cloud services.

## 3. Deployment and provider ownership

<a id="rule-design"></a>

<!-- rule:design -->
R26 gives independently deployed on-prem monitor and Azure WhatsApp sender distinct roles in one configurable Server image. Use the existing Service Bus Basic queue through Dapr. Neutral direct publications use dispatchpostcommand; the monitor owns its sources and the sender owns its recipient policy, account and deployment. Preserve independent activation. Optional preprocessing and producer-side publication recovery remain independently reviewed later capabilities; a normal sender must not require monitor intent or deployment state.
<!-- /rule -->

### Diagram A: Independent deployment roles

```mermaid
flowchart TD
    FB["Facebook Page"] --> EDGE
    WAG["Watched WhatsApp group"] --> EW
    subgraph PODMAN["On-premises Edge"]
        EW["Optional WAHA: reader account"] --> EDGE["C# Edge and Dapr"]
        EAUTH[("Local reader authentication volume")] --- EW
    end
    EDGE -->|Direct| DQ["dispatchpostcommand queue"]
    EDGE -->|Optional preprocessing| PQ["preprocesspostcommand queue"]
    subgraph PREAPP["Separate Preprocessor ACA, min 0"]
        PRE["C# Preprocessor and Dapr"]
    end
    PRE --> AI["OpenAI API"]
    PQ --> PRE
    PRE --> DQ
    subgraph SENDAPP["Separate Dispatcher ACA, min 0"]
        DISP["C# Dispatcher and Dapr"] --> SW["WAHA: sender account"]
        AUTH[("Sender authentication storage")] --- SW
    end
    DQ --> DISP
    SW --> TARGET["Destination WhatsApp groups"]
    EDGE --> DATA[("Azure Table and Blob")]
    PRE --> DATA
    DISP --> DATA
```

The diagram shows the full intended system. Direct MVP does not provision Preprocessor or its queue. TEST and PROD have independent resource/account boundaries. Shared storage in the diagram means a storage-service choice, not shared write ownership of all records.

| Role | WAHA deployment | Owned state |
| --- | --- | --- |
| Facebook-only Edge | None | Facebook token, Page progress, source observations |
| WhatsApp Edge | On-premises | Reader session on its local Podman volume and live source ingestion |
| Preprocessor | None | Transformation configuration and later saved results |
| Dispatcher | Azure, alongside C# | Sender session, outgoing operations and later delivery state |

ACA supports cooperating containers in one replica. C# can call WAHA on localhost; WAHA is not the public endpoint. Dapr is the managed messaging sidecar. A Facebook-only Edge therefore needs no WhatsApp connection to feed a WhatsApp Dispatcher. [ACA containers](https://learn.microsoft.com/en-us/azure/container-apps/containers)

On Podman, a host-local persistent volume or bind mount may retain the reader's supported WAHA session/authentication directory, including vendor-created SQLite files. Keep TEST and PROD volumes distinct. If a small authentication helper is necessary, it belongs to intelliman's Edge provider boundary and persists only authentication-related state; it is not a shared database framework or a post/outbox store. The Azure sender's persistence and ownership proof below remains unchanged.

## 4. Sender authentication at zero replicas

Persistent credentials are separate from a continuously running connection. At zero replicas the sender is disconnected. On queue or operator HTTP activation, its WAHA runtime reconnects with the persisted sender credentials. A valid session should not need a QR scan on every activation; revocation or a provider challenge may still require the operator. Prove this with the actual account and image.

Azure Table is not a WAHA authentication provider. ACA's persistent file mount is Azure Files; a writable container layer or EmptyDir does not survive scale-to-zero. WAHA also supports PostgreSQL session storage. [ACA storage](https://learn.microsoft.com/en-us/azure/container-apps/storage-mounts) [WAHA storage](https://waha.devlike.pro/docs/how-to/storages/)

The implementation design proposes a narrow Azure Files PoC: separate WAHA's ephemeral main metadata namespace from its persistent NOWEB authentication namespace, disable optional history Store and mount only the authentication namespace. This is an inference from current source, not a documented or tested ACA recipe. The PoC must prove that restored credentials/configuration are sufficient and that the share supports required writes.

Do not blindly mount the whole sessions directory. WAHA's main local metadata uses SQLite and current source enables WAL; SQLite documents that WAL does not work over network filesystems. The selective-mount candidate avoids that database on the share. If it fails, review a supported storage alternative such as PostgreSQL with its additional cost and maintenance. [SQLite WAL](https://www.sqlite.org/wal.html)

Use nominal maxReplicas=1 per sender and Single revision mode. These are not a hard ownership lock: ACA can temporarily prewarm extra replicas. The smallest adequate session-ownership mechanism must be proven, including when C# crashes but WAHA continues. A guard must cover the session/runtime lifetime, not only the send method. Full high availability is outside MVP. [ACA scaling](https://learn.microsoft.com/en-us/azure/container-apps/scale-app)

Keep HTTP readiness and the QR route separate from WhatsApp WORKING and ownership acquisition. Otherwise pairing becomes inaccessible, or replacement waits for an owner that ACA will not stop until the new replica is ready. A protected HTTP request may intentionally wake Dispatcher for pairing. Queue activity remains normal business activation. Neither path calls Edge.

Normal cold-start initialization is not an immediate dispatch failure. A callback arriving while ownership is being acquired or still-valid credentials are reconnecting waits for sender readiness within a PoC-verified bound. It sends only after the local runtime owns a working session; QR-required/failed state, timeout or cancellation produces an unsuccessful outcome. HTTP/QR availability remains independent. Prove that one queued command wakes Dispatcher from zero and reaches the approved TEST WhatsApp group without a preliminary HTTP wake or manual replay, including the actual Dapr callback timeout and Service Bus lock-renewal behavior. This is normal-path startup coordination, not the deferred retry framework.

## 5. Service Bus Basic and Dapr

Basic matches the clarified queue-only, operation-based Service Bus choice. It lacks topics, duplicate detection, sessions, broker transactions and ForwardTo/SendVia. Remove native dead-letter forwarding to ordinary failure queues from the earlier design. Scheduled messages are supported, but the cloud scheduler does not depend on Edge-produced wake commands. [Service Bus feature/billing table](https://learn.microsoft.com/en-us/azure/service-bus-messaging/service-bus-pricing-billing)

Use `pubsub.azure.servicebus.queues`; Dapr's topic argument names a queue. AppHost provisions entities and the component uses `disableEntityManagement=true`. Avoid entity properties unavailable in Basic and prove the chosen managed Dapr runtime against the real namespace. [Dapr queues](https://docs.dapr.io/reference/components-reference/supported-pubsub/setup-azure-servicebus-queues/) [Basic property restrictions](https://learn.microsoft.com/en-us/azure/service-bus-messaging/service-bus-resource-manager-exceptions)

Niobium typed queues use lowercase CLR command names. MVP uses `DispatchPostCommand` and `dispatchpostcommand`; Preprocessor later adds `PreprocessPostCommand` and `preprocesspostcommand`. TEST and PROD use these names in separate namespaces. [Niobium messaging](https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/docs/messaging.md)

MVP needs one application queue per environment, without recovery, custom failure or administration queues. Built-in broker redelivery/dead-letter behavior still exists. Deferring custom retries does not make the transport exactly once. Image bytes remain in Blob and queue envelopes contain references.

Basic's operation billing does not make the whole solution cost-free while idle. Persistent storage, monitoring and future cron-active compute windows can incur charges. The shared Server image uses [public Docker Hub](development/deployment-inputs.md#public-docker-hub-image) under its free plan limits. The region is confirmed as West US 2 (`westus2`); a monetary estimate still requires the workload and selected resource footprint.

## 6. Configurable source watchers

Both watchers emit `RelayPost`: provider, configured source ID, opaque provider post ID, created/observed times, original text/caption, optional permalink and a media array. Source account identity is metadata, never a dependency on the destination account. A route selects Direct or Preprocess and destinations.

For WhatsApp, a post is one message with text or image/caption. The original MVP consumes live notifications. Check the [current history work](development/README.md) for separately scoped recovery. For Facebook, a Page post can contain multiple images. Preserve supported attachments/subattachments instead of silently keeping one preview image. Comments, reactions, video conversion, impersonation and edit/delete mirroring remain outside scope. [Meta attachments](https://developers.facebook.com/docs/graph-api/reference/story-attachment/)

The confirmed source is a configurable set of public Pages that the operator does not administer, reading only posts authored by each Page. [CheckpointNZ](https://www.facebook.com/CheckpointNZ/) is the supplied example, not a hardcoded source. Visitor posts, tagged posts, comments and Facebook Groups are outside this adapter's scope.

The PoC selected `ScrapeCreatorsPublic` for the MVP. The alternatives below document the original selection criteria. Prefer evaluating a public-data service first for the requested absence of a Facebook login; keep the official Meta path as the alternative when its approval is available. Both normalize to RelayPost through the same small Niobium reader boundary. Implementing both is not an MVP requirement.

| Candidate | Authentication and evidence | Constraint |
| --- | --- | --- |
| ScrapeCreators public profile-posts API | Service API key, without supplying a Facebook user login or watched-Page administrator token. One read for CheckpointNZ returned three posts and image references. | Unofficial provider; public visibility only, documented three posts per page, service usage charges. Paging, authorship and image downloads remain PoC checks. |
| Meta Graph with Page Public Content Access | Approved Meta app/business credentials; prefer system-user or app-token mode where validated. No followed-Page relationship is required. | App Review and business verification; actual forwarding use case and posts/attachment access must be accepted and verified. |
| Fully anonymous direct Facebook HTML | No selected production implementation. | The public retrieval available in this review did not establish a usable feed; maintaining an HTML collector is not added to MVP. |

The read-only provider sample is recorded in `evidence/facebook-public-read.md`. It is not a completed application PoC, a source completeness result or proof of indefinite availability. The provider documents publicly visible posts, pagination and API-key authentication. [Provider endpoint](https://docs.scrapecreators.com/v1/facebook/profile/posts/)

For the Meta alternative, PPCA is the official route to read public Pages not managed by the operator. Meta permits app tokens for unrestricted published public Page data and recommends system-user tokens for PPCA. Following the Page with a personal account is not a substitute for application authorization, and a successful metadata call does not establish posts/images access. [Public Content Access](https://developers.facebook.com/documentation/development/features-reference/page-public-content-access) [Page reference](https://developers.facebook.com/docs/graph-api/reference/page/)

Choose polling initially. It fits relaxed forwarding delay and requires no inbound webhook on Edge. For Graph use the documented `/{page-id}/posts` Page-owned-posts edge and validate published/author scope; `/feed` also includes visitors and tagged content. For the public-data provider, verify returned author identity and exclude unrelated entries. Preserve supported images and image collections; do not substitute video thumbnails for original photos. [Page Feed](https://developers.facebook.com/docs/graph-api/reference/page/feed/)

Store basic progress and observed post IDs in Table so normal polls do not repeatedly forward old posts. This is functional bookkeeping, not a crash-consistent outbox or delivery deduplication system. Follow fresh paging links during each scan; do not treat an opaque Graph cursor as a permanent checkpoint. [Meta pagination](https://developers.facebook.com/docs/graph-api/results/)

## 7. Data storage and outage tradeoff

Use existing Niobium repositories for Azure Table records and IFileService/Blob for private image bytes. Deployment configuration owns routes and provider options. Table owns runtime records such as poll progress and source observations. WAHA files remain provider-managed authentication state.

Removing local persistence reduces maintenance and MVP scope. Existing Azure dependencies did not make a local buffer useless: it could record reception while Azure was unavailable. This design accepts losing that offline capability. An unrecorded WhatsApp event can be lost during an Internet/Azure outage. Facebook can later revisit only content still available through its API; no completeness guarantee follows.

Table, Blob and queue operations are separate writes. A saved record followed by a publish is not a transaction. MVP has no automatic repair for those gaps. Later hardening can recover cloud-saved intents and available history, but cannot reconstruct events that were never captured and have disappeared upstream.

The accepted authentication exception permits WAHA's own local session files and internal SQLite on Edge. An optional minimal SQLite helper may support that authentication only. It does not permit moving ordinary source records, delivery state or image capture back to a local database, and it creates no offline-capture guarantee. No new Niobium SQLite package is part of this design.

## 8. Cloud-owned recovery scheduling

Prefer cloud-owned scheduling over Edge sweep messages. When recovery is introduced, add a KEDA cron rule to each relevant normal ACA alongside its queue rule. Cron creates an active replica window; it does not invoke a method. A BackgroundService checks due work on startup and periodically while alive, including when queue traffic kept the process running across the next window. [KEDA cron](https://keda.sh/docs/2.21/scalers/cron/)

### Diagram B: Recovery after the MVP

```mermaid
flowchart TD
    QUEUE["Queue activity"] --> APP["Cloud role is running"]
    CRON["KEDA cron active window"] --> APP
    APP --> TIMER["Startup check and periodic scan"]
    TIMER --> STATE[("Role-owned Table records")]
    STATE --> DUE{"Due unfinished work?"}
    DUE -->|Yes| FLOW["Resume flow or republish command"]
    DUE -->|No| IDLE["Wait; may scale to zero"]
    FLOW --> STATE
```

The role owns its scanner and later concurrency controls. Edge only watches sources. A scheduled ACA Job is an alternative execution model, but managed Dapr is currently unsupported for Jobs; it needs a separate transport-hosting decision. Cron on the ordinary Dapr-enabled app fits this design. [ACA Dapr limitations](https://learn.microsoft.com/en-us/azure/container-apps/dapr-overview)

Recovery scheduling is not in MVP: a scanner is unnecessary before its recovery state and logic exist.

## 9. Small MVP and later increments

MVP delivers configurable WhatsApp and approved Facebook Page adapters, original text/images, Direct routing, one Basic queue, independent Azure WAHA sending, protected pairing/status, Table/Blob, Aspire and parallel TEST/PROD. Its production claim is normal-path forwarding, not an outage or delivery SLO.

Defer outboxes, per-target delivery records, duplicate reconciliation, source history recovery, custom retry/backoff, dead-letter orchestration, recovery sweeps, email incidents, pause/replay UI, performance tuning, capacity tests and backup/restore automation. Keep ordinary authentication, target authorization, input validation, accurate callback outcomes and basic logs needed for implemented features. This does not reinstate a reliability programme.

The eight-item MVP follows four feasibility items. Hardening, AI and administration have separate later release tracks. Feature-specific dependencies are explicit, without making all future reliability work a prerequisite for every product increment.

## 10. Niobium conventions and outstanding inputs

Apply Contracts/Core/Server ownership, model-owned identities and Blob references, business-named Table keys, rich domains and shared adapters. Follow documented queue/resource naming, environment-scoped purpose names, TEST-to-TEST/PROD-to-PROD isolation, published package verification and the existing feature-branch/review/deployment process. The evidence document records exact commits and separates conventions from Functions-specific scripts that should not be copied into ACA.

The repository and project name are confirmed as `niobium-nz/intelliman` and `intelliman`. On 14 December 2026 (New Zealand), the owner also confirmed resource prefix `intelliman` and Azure region West US 2 (`westus2`). TEST and PROD remain isolated; those choices define export-model naming and location, not existing resources or verified access.

The owner assigned the first linked TEST account to the Dispatcher as Sender A and the second to Edge as Reader B. The [deployment input inventory](development/deployment-inputs.md) tracks the remaining operator access, independent Azure pairing, destination selection and runtime grants. The later [PoC evidence](evidence/core-poc.md) records the completed bounded sender persistence and ownership tests; current installed-state verification and the actual pilot remain separate.

The bounded public-Page discovery read and subsequent [scaffold verification](development/verification.md) are separate evidence. Neither alone establishes authenticated WhatsApp sessions, deployed infrastructure or completion of the mandatory provider/hosting PoC. The later [PoC decision record](evidence/core-poc.md) records all eight completed bounded checks.
