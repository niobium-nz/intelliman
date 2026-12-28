# intelliman: Detailed Implementation Design

**Current owner decision (29 December 2026 NZDT):** [independent monitor and sender design](development/independent-roles.md) supersedes any shared deployment-configuration or shared routing-version prerequisite below. The on-prem message monitor publishes neutral source messages into Service Bus; the Azure WhatsApp sender owns receiving groups, account and release. Existing media references remain; the queue-count alert is deferred. Historical v1/v2 and later durable contracts remain explicitly separate. No new deployment acceptance is implied.

Version 0.4 | 14 December 2026, New Zealand | Historical accepted implementation design

Read the [current engineering status](development/current-engineering-status.md) and [development document index](development/README.md) for subsequent implementation and current verification boundaries; this document retains the originally approved design.

## 1. Solution and deployment boundaries

Use the `intelliman` repository with `Intelliman.Contracts`, `Intelliman.Core`, `Intelliman.Server` and `Intelliman.AppHost` projects plus the normal test projects. Build Server once into one versioned C# image. Deploy that image with an Edge, Preprocessor or Dispatcher profile. The application configuration root is `Intelliman`. Role selection controls dependency registration, hosted services, Dapr subscriptions, endpoints and configuration validation. An unused provider must not require credentials.

| Project or shared boundary | Responsibility |
| --- | --- |
| Intelliman.Contracts | Source-neutral post, image reference, typed commands, configuration and persisted model representation |
| Intelliman.Core | Rich domains and flows for capture, routing and dispatch; later transformation, recovery and administration |
| Intelliman.Server | ASP.NET/Dapr/HTTP entry points, operator authorization, role composition and background services |
| Intelliman.AppHost | Azure resources, identities, Dapr components, scale rules, storage and environment deployment composition |
| Niobium shared adapters | Table and Blob mechanics, minimal Dapr transport, WAHA HTTP operations and approved Facebook Page access |

The `Intelliman.*` application project names are selected. IM-101 verifies package ownership and published dependencies before implementation. Use existing GenericDomain/IRepository and IFileService extensions. Do not introduce parallel persistence, local file-journal or messaging frameworks. Models own identity, key, fingerprint and file-reference construction. The narrow Edge authentication exception below does not require a Niobium SQLite provider. See the commit-pinned conventions in document 04.

The deployments are independent:

- Podman Edge runs source watchers continuously. It includes WAHA only when a WhatsApp watcher is enabled and retains that reader's authentication in its own persistent local volume.
- Dispatcher ACA runs C# plus its own WAHA vendor container, with managed Dapr. It owns the sender's account and persisted credentials. C# calls its local WAHA API.
- Optional Preprocessor ACA runs C# and managed Dapr, without WAHA. It has separate identity, configuration, scale rules and lifecycle. It is introduced after the Direct MVP.

The same C# build does not imply that all roles share a deployment, provider account or storage directory. Never configure a cloud send path to call Edge. TEST and PROD use separate instances of the chosen topology and distinct provider accounts or explicitly approved isolated fixtures.

## 2. Contracts and application state

### Diagram C: Source-neutral contract ownership

```mermaid
classDiagram
    class RelayPost {
        SourceKind provider
        string sourceId
        string providerPostId
        DateTimeOffset createdAt
        DateTimeOffset observedAt
        string text
        string permalink
    }
    class MediaReference {
        string objectId
        string contentType
        string blobReference
        string originalName
    }
    class DispatchPostCommand {
        int schemaVersion
        string jobId
        string routeId
        string configurationVersion
    }
    class DestinationReference {
        string destinationId
    }
    RelayPost "1" *-- "0..*" MediaReference
    DispatchPostCommand "1" --> "1" RelayPost
    DispatchPostCommand "1" *-- "1..*" DestinationReference
```

Historical v1/v2 commands carry logical destination IDs from the old route configuration. This is not the new neutral format. The sender retains explicitly approved historical version/account bindings for those messages; new v3 carries only the source post and its identity, with recipient selection owned by the sender. Edge does not require sender-account/group configuration. The command configurationVersion identifies the producer route configuration; later M2 delivery state also freezes the resolved destination configuration before resumable sends.

Use opaque provider IDs without extracting account semantics from their formatting. A source identity includes provider, configured source/account identity and provider post ID. A stable business ID is useful for tracing and later duplicate reduction; it is not a Basic-tier broker deduplication guarantee.

MVP uses `DispatchPostCommand` on `dispatchpostcommand`. The later AI path uses `PreprocessPostCommand` on `preprocesspostcommand`, carrying the original post, destinations and a selected transformation profile/version. Normal Dapr CloudEvents wrap these contracts. The business ID is a field in the command even if the generated CloudEvent has a different transport ID.

Use finite enums for source kind, destination kind and meaningful outcomes, with explicit scalar storage representation compatible with the installed Table adapter. Use business-named key properties and Niobium EntityKey attributes; keep physical PartitionKey/RowKey construction private to the model.

| MVP data | Owner and persistence |
| --- | --- |
| Page polling progress | Edge; Azure Table; source identity and observation time/last completed poll |
| Source observation | Edge; Azure Table; provider identity and normal polling bookkeeping |
| Image bytes and metadata | Capture flow; private Azure Blob through IFileService |
| Routes and account aliases | Deployment configuration; versioned with the released configuration |
| Edge reader credentials/configuration | WAHA vendor files on a persistent local Podman volume; optional minimal local SQLite authentication helper only if needed |
| Azure sender credentials/configuration | Owning WAHA runtime's PoC-approved persistent storage; never copied from the Edge reader |
| Delivery ledger, outbox and transformation result | Beyond the original Direct MVP. See [durable delivery](development/durable-dispatch-coordinator.md), [publication recovery](development/publication-recovery-runtime.md) and [preprocessing](development/preprocessor-worker.md) for implemented paths. |

Blob references are stable logical container/object identifiers, not long-lived public URLs. Grant the receiving identity read access and stream or encode the media using the selected WAHA operation. If the provider operation needs a signed URL, create a short-lived URL at that boundary and do not publish an expiring URL as the durable queue payload. Keep binary bytes out of Service Bus; Basic's message limit is 256 KB. [Service Bus billing/features](https://learn.microsoft.com/en-us/azure/service-bus-messaging/service-bus-pricing-billing)

## 3. MVP source capture and routing

The initial route mode is Direct. Edge normalizes one provider post, resolves configured destinations, uploads supported images, and publishes one dispatch command through Dapr. This is a normal-path sequence with separate Table, Blob and queue writes. There is no transactional outbox or automatic gap repair in this stage.

For a WhatsApp source:

1. Enable the configured reader account's Edge WAHA session and the relevant incoming-message webhook/event handler.
2. Accept only configured source groups and supported text/image posts. An ordinary member can read only what the provider makes visible to that account; no administrator privilege is assumed for reading.
3. Normalize the provider message identity, text/caption and image. Retrieve image bytes promptly from WAHA and store them in Blob before publishing a reference.
4. Publish the Direct command and write the appropriate normal-path observation record. Log the business identity and outcome without logging credentials, QR payloads or message/image contents.

No MVP history backfill, offline journal, source completeness guarantee, loop detection or source-order barrier is introduced. WAHA's temporary media cache is not the application's durable copy. [WAHA storage](https://waha.devlike.pro/docs/how-to/storages/)

For a Facebook Page source:

1. Configure a list of public third-party Page IDs/URLs, Page-authored-only scope, the selected reader backend and its credential reference. CheckpointNZ is the supplied example; no Page admin role or following relationship is assumed. Resolve and validate its numeric Page identity during the PoC rather than inventing one.
2. Poll the selected backend for posts published by the Page. Verify author/published scope and exclude visitor/tagged posts. Read text, provider ID, timestamps, permalink and all supported images/attachments. The shared adapter handles provider-specific response shapes.
3. Follow fresh pagination links for that poll. Treat opaque cursors as transient API navigation, not permanent recovery checkpoints.
4. Compare provider identities with ordinary Table observations, upload all supported image attachments and publish a command for a newly observed post. Record progress after the relevant normal-path work.

This bookkeeping prevents routine repeated polling from reposting every historical item. It does not close the publish/checkpoint crash window: a process failure can still cause a duplicate or a missed handoff. The first-run policy must be explicit, preferably a configured start time for the pilot so enabling a Page does not unexpectedly publish its whole history. Deliberate historical import is later scope.

The selected source mode is public third-party Pages. One backend is implemented for MVP following IM-104; a second backend is not required merely because the design records an alternative.

The first no-Facebook-login candidate is ScrapeCreators `GET /v1/facebook/profile/posts` with its service API key. A single read for CheckpointNZ returned three posts, a cursor and image references without supplying a Facebook login or target-Page administrator token. This is preliminary evidence only; author filtering, repeated polling, pagination, image download and relay integration remain unexecuted. The adapter must map `image`/`images`, link previews and video details deliberately, preserve actual supported photos and exclude video-only conversion. Do not treat a video preview as a photo post. Confirm service usage cost and public-content coverage before selecting this backend. [Provider endpoint](https://docs.scrapecreators.com/v1/facebook/profile/posts/) [Bounded read evidence](evidence/facebook-public-read.md)

The official alternative is Meta Graph Page Public Content Access, requiring App Review and business verification for Pages not administered by the operator. Prefer system-user/app credentials without personal browser cookies or a following relationship in the running watcher. The Page reference permits app tokens for unrestricted published public data and recommends system-user tokens for PPCA; actual post/attachment access still needs proof. These approval requirements apply to this Graph route, not automatically to the separate public-data-provider route. [Public Content Access](https://developers.facebook.com/documentation/development/features-reference/page-public-content-access) [Page token and edge requirements](https://developers.facebook.com/docs/graph-api/reference/page/)

For Graph, `/{page-id}/posts` is documented as the Page's own posts. `/feed` includes visitor/tagged content, so do not broaden the source accidentally. Confirm the endpoint's author/published restriction using actual responses; `from` availability varies by token and a composite post ID alone is not author proof. For either backend, a restricted/unavailable Page remains an explicit access failure. The selected backend is not silently replaced with a personal-login scraper. [Page feed](https://developers.facebook.com/docs/graph-api/reference/page/feed/) [Pagination](https://developers.facebook.com/docs/graph-api/results/)

Preserve multiple image attachments. Do not mistake `full_picture`, a preview, for the complete image collection. Comments, reactions, video processing and edit/delete mirroring are excluded from the current feature slice. [Story attachments](https://developers.facebook.com/docs/graph-api/reference/story-attachment/)

## 4. MVP dispatch and callback semantics

### Diagram D: Direct dispatch without a delivery ledger

```mermaid
flowchart TD
    CMD["Dapr dispatch callback"] --> VALID["Validate configured targets and media references"]
    VALID --> AUTH{"Local sender state"}
    AUTH -->|Owned and working| TARGET["Select next destination or image part"]
    AUTH -->|Starting or normal handoff| WAIT["Await initialization within verified bound"]
    AUTH -->|Auth required or unavailable| FAIL["Report unsuccessful callback"]
    WAIT --> READY{"Owned and working before deadline?"}
    READY -->|Yes| TARGET
    READY -->|No, failed, or cancelled| FAIL
    TARGET --> SEND["Read Blob media and call local WAHA"]
    SEND --> ACCEPT{"Provider accepted the send?"}
    ACCEPT -->|No or uncertain| FAIL
    ACCEPT -->|Yes| MORE{"More destinations or image parts?"}
    MORE -->|Yes| TARGET
    MORE -->|No| OK["Return successful callback"]
```

Validate route destinations against configured account/group permissions, then send the original content to each destination. A post with several images can map to several WhatsApp messages; use a documented caption rule, for example text on the first image with subsequent images attached separately. Preserve image association within the logical post without imposing chronological ordering between source posts.

One command is one business operation, not an atomic transaction across groups. WhatsApp cannot roll back a successful send to group A when group B fails. In MVP, there is no per-target success record or history check, so a broker redelivery can resend A. That is the explicitly accepted smaller release boundary.

Return the selected Dapr success result only after every configured operation has received the required provider acceptance response. A failed/uncertain operation must not be reported as success. Provider acceptance does not prove that every recipient received or read the message. Minimal accurate logging and callback results are part of functional correctness; custom retries, error classification, quarantine services and delivery guarantees are deferred.

The callback must distinguish **normal initialization** from **authentication-required or failed state**. If it arrives while the local runtime is acquiring ownership, handing over during replacement, or reconnecting still-valid credentials, await that initialization within the PoC-approved bound before attempting sends. Do not immediately fail each callback merely because WAHA has not finished its ordinary cold start; rapid default redelivery could otherwise exhaust the broker delivery count before the sender becomes ready. QR-required/failed state, elapsed startup budget or request cancellation still returns an unsuccessful outcome. This bounded readiness wait neither acknowledges unfinished work nor introduces an application retry/outbox system.

Keep the startup-wait budget within a verified total callback budget that also permits normal processing. The PoC must record the actual Dapr `handlerTimeoutInSec`, Service Bus lock duration, Dapr `lockRenewalInSec` and cancellation behavior needed for the chosen startup path. If that budget can outlast a broker lock, demonstrate renewal while the callback waits. A proposed value or an assumed lock extension is insufficient evidence. No unverified Dapr subscription-pause or app-health feature is prescribed: a normal in-handler bounded await is the baseline candidate, while the protected HTTP/QR endpoints stay available.

Dapr and Service Bus retain their configured broker/client retry and dead-letter behavior. “No custom application retry” does not disable those mechanisms or promise one attempt. Record the effective deployment settings and let the operator use the available platform inspection tools during MVP; do not add an automated DLQ platform to this release. [Dapr queue component](https://docs.dapr.io/reference/components-reference/supported-pubsub/setup-azure-servicebus-queues/)

## 5. Azure WAHA session bootstrap and persistence PoC

Expose protected operator session-status and QR endpoints on the owning C# host. Proposed routes are `GET /operator/whatsapp/{accountAlias}/status` and `GET /operator/whatsapp/{accountAlias}/qr`; exact route names are application decisions. Authorize the account alias and operation, return no cached QR in logs or shared caches, and keep WAHA's administrative API private. Initial QR pairing is an explicit operator action.

Dispatcher owns its sender account even when the source is Facebook. Edge's reader session has its own operator surface and persistence when present. A protected HTTP request may wake Azure Dispatcher for pairing; queue scaling wakes it for ordinary dispatch. Pair and verify a sender before enabling its production route.

### Edge authentication persistence

The Podman Edge may mount WAHA's supported authentication/session directory on a persistent host-local volume or bind mount. Use separate directories for each environment and actual account. The default is WAHA-managed vendor files; its internal SQLite files are allowed on this local storage. Do not copy reader credentials into the Azure sender's store, and do not assume a network share has the same semantics as the local Podman volume.

If the chosen authentication flow needs a small application-owned SQLite helper, implement only that auth-related state behind the Edge provider boundary. No new Niobium SQLite repository, reusable SQLite package or general local persistence layer is required. Ordinary source observations/progress remain in Azure Table, photos remain in Blob, and no local post/outbox/media spool is introduced. This option is not a mandatory task when WAHA's own persistent directory is sufficient. A normal Edge restart should retain still-valid credentials; provider revocation can still require the operator to scan again.

### Azure sender authentication persistence

The Edge exception does not change the Azure design. The following flow and persistence experiment apply to the Dispatcher, whose scale-to-zero storage and runtime ownership still require the mandatory PoC.

### Diagram E: Session activation is independent of Edge

```mermaid
flowchart TD
    WAKE["Queue or operator HTTP activation"] --> HOST["C# and WAHA start; HTTP becomes ready"]
    HOST --> OWN{"Local runtime owns this sender session?"}
    OWN -->|No| WAIT["Leave sender stopped; expose status"]
    OWN -->|Yes| RESTORE["Load sender credentials and start session"]
    RESTORE --> STATE{"Authentication result"}
    STATE -->|Working| SEND["Allow configured sends"]
    STATE -->|QR required| QR["Show protected local QR endpoint"]
    QR --> SCAN["Operator scans and credentials persist"]
    SCAN --> STATE
    SEND --> ZERO["Scale down; connection ends, credentials remain"]
    ZERO --> WAKE
```

The PoC must establish a safe supported persistence layout before this hosting choice becomes production implementation. Current WAHA source opens the main local SQLite database during runtime initialization, independently of session autostart, and enables WAL. SQLite states that WAL does not work over a network filesystem. A whole-directory `.sessions` mount to Azure Files is therefore not an accepted default. [WAHA local store source](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/core/storage/LocalStoreCore.ts) [SQLite WAL](https://www.sqlite.org/wal.html)

Candidate to test with a pinned NOWEB image:

| Setting or location | Proposed purpose |
| --- | --- |
| `WAHA_NAMESPACE=metadata` | Keep the main metadata database in a distinct local namespace |
| `WAHA_SESSION_NAMESPACE` unset | Retain the default NOWEB session namespace |
| Mount only `/app/.sessions/noweb` | Persist NOWEB authentication and session configuration on the proposed Azure Files share |
| `/app/.sessions/metadata/waha.sqlite3` | Ephemeral local metadata, recreated rather than placed on the network share |
| `noweb.store.enabled=false` | No optional persistent message-history Store for the MVP sender |
| `WAHA_WORKER_RESTART_SESSIONS=False` | Disable worker-driven automatic session restoration |
| `WHATSAPP_RESTART_ALL_SESSIONS=False` | Disable global automatic session startup |
| `WHATSAPP_START_SESSION` unset | No startup session outside the chosen ownership mechanism |

This layout is an inference from the current namespace/auth implementation, not a validated ACA recipe. NOWEB's current local auth implementation writes credential/key JSON files with atomic file replacement, while session configuration has its own JSON repository. Verify all credential/configuration paths, share semantics and the sufficiency of recreated metadata with the chosen vendor image. Do not copy it into production merely because these paths exist in source. [WAHA storage](https://waha.devlike.pro/docs/how-to/storages/) [NOWEB authentication](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/core/engines/noweb/useMultiFileAuthState.ts) [Session configuration](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/core/storage/LocalSessionConfigRepository.ts) [Startup controls](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/config.service.ts)

Use `minReplicas=0`, nominal `maxReplicas=1` per sender and Single revision mode, but do not mistake them for a mutex. ACA maintenance/replacement can temporarily overlap replicas. The PoC must choose the smallest adequate mechanism that prevents two local WAHA runtimes from owning the same credentials at once. If using a lease, supervision must stop the WAHA session/runtime when ownership is lost, including when C# crashes independently. A lease in the C# process alone cannot fence a still-running WAHA sidecar. [ACA scaling](https://learn.microsoft.com/en-us/azure/container-apps/scale-app)

Readiness means the HTTP process can serve its endpoints, not that WhatsApp is authenticated or that a new replica already owns the account. This allows QR access and avoids replacement deadlock. A dispatch callback waits through normal initialization as described in section 4; it does not treat every transient starting state as an immediate failure. Authentication-required/failed state, timeout or cancellation remains an unsuccessful outcome.

Prove an initial scan, scale-to-zero, fresh replica/revision and a subsequent successful send without another scan. The joint hosting/transport check enqueues one dispatch command while Dispatcher is at zero with still-valid credentials: queue activation alone must result in its controlled TEST WhatsApp send, without a preliminary operator HTTP wake or manual replay. Record sender-startup timings, the bounded wait, the actual callback timeout and successful lock renewal as applicable; normal initialization must not exhaust broker deliveries. Also prove credential updates and the selected runtime-ownership arrangement. This is a hosting feasibility gate, not a full outage/HA programme. If the selective mount is unsuitable, document a supported alternative such as PostgreSQL and its extra cost/maintenance before accepting the architecture. WEBJS is a fallback for an actual engine blocker; it does not automatically solve persistence. Current WAHA storage documentation marks MongoDB deprecated.

There is no verified universal authenticated-session expiry timestamp. Later notifications can react to QR/auth-required or failed state and provide a policy-based maintenance reminder; they must not invent an “expires tomorrow” prediction.

## 6. Basic queues, Dapr and Aspire provisioning

AppHost is the source of truth for Azure deployment resources. Use the verified installed Aspire Azure integration/provisioning model; configure missing platform properties through the appropriate supported customization. Example snippets in this package describe intended configuration and are not a compiled AppHost implementation.

| MVP infrastructure | Implementation rule |
| --- | --- |
| Service Bus | Basic namespace and one queue, `dispatchpostcommand`; no topic/session/dedup/transaction/ForwardTo properties |
| Dapr | `pubsub.azure.servicebus.queues`, `disableEntityManagement=true`; scoped to the appropriate app; managed identity in ACA |
| Activation | Explicit `azure-servicebus` KEDA queue rule for Dispatcher, separate from Dapr subscription configuration |
| Storage | App-owned Table and Blob plus the WAHA persistence option accepted by PoC |
| Dispatcher | C# and private local WAHA, managed Dapr, operator HTTP access and independent sender identity/configuration |
| Edge | Podman deployment, Dapr sidecar, cloud credentials appropriate to a non-Azure host; no assumed ACA managed identity on-premises |
| Isolation | TEST namespace/storage/accounts/grants and PROD equivalents, with matching purpose-named settings |

Dapr invokes handlers while an app is running; it does not by itself wake a zero-replica app. The queue scaler handles activation and requires its own correctly scoped authentication. Normal HTTP activation remains available for the protected operator endpoint. Do not make WAHA's HTTP API public to support scaling. [Dapr/KEDA integration](https://learn.microsoft.com/en-us/azure/container-apps/dapr-keda-scaling)

Basic does not support native queue/DLQ forwarding or broker transactions. Do not carry forward the earlier failure-queue auto-forwarding recipe. Keep provisioning compatible with Basic-specific property restrictions and verify against the real namespace in the PoC. [Service Bus restrictions](https://learn.microsoft.com/en-us/azure/service-bus-messaging/service-bus-resource-manager-exceptions)

Use Niobium's lowercase CLR contract queue convention. Environment isolation belongs in independent namespaces/resources, not unexplained environment-prefixed queue destination names. Follow the reviewed resource naming and OIDC workflow conventions, adapting the implementation to Aspire rather than copying Functions-only deployment files. Shared configuration purpose names remain identical across GitHub `test` and `prod`; their values and secrets differ.

## 7. Later reliability and cloud-owned scheduling

M2 introduces saved publication intents/outboxes, per-destination/part delivery evidence, conditional claims, bounded retries, operator repair and source reconciliation. Design Table partitions and ETag transitions around actual single-partition atomicity and adapter semantics. No distributed transaction is claimed across Table, Blob, Service Bus and WhatsApp.

A later dispatcher retries only incomplete targets after checking its own evidence. History matching is capability-gated and supplementary, since a fingerprint or similar text cannot prove identity and history may be incomplete. An uncertain external send can always produce a duplicate; prefer eventual at-least-once delivery under the documented availability/retention assumptions, rather than silently dropping uncertainty. The future claim excludes content that disappeared before any capture.

Cloud recovery is owned by the cloud role. Add KEDA cron to the ordinary ACA alongside queue scaling; its active window keeps a replica alive. Run a due-work scan at startup and repeatedly while the process is alive, using BackgroundService/PeriodicTimer and role-owned Table state. This also works when queue activity means no new startup occurs at the cron boundary. A timer alone cannot wake zero replicas, and cron alone does not execute code. No Edge recovery command is needed. [KEDA cron](https://keda.sh/docs/2.21/scalers/cron/)

Use `Pacific/Auckland` only when the recovery schedule is intended to follow New Zealand local time; select actual cadence/window/duration in M2 from the workload. Scheduled ACA Jobs are an alternative with a separate Dapr-hosting decision because managed Dapr is currently unsupported for Jobs. [ACA Dapr](https://learn.microsoft.com/en-us/azure/container-apps/dapr-overview)

Basic native DLQ inspection/replay requires explicit capability verification. Do not assume a Dapr queue subscription automatically exposes the broker's dead-letter subqueue or that automatic forwarding is available. Prefer a supported Dapr/shared-framework boundary; retain manual platform handling until it is proven. Direct Service Bus SDK use in relay business code remains excluded.

## 8. Later AI, administration and operational features

M3 adds the separately deployed Preprocessor and `preprocesspostcommand` queue. Edge publishes there only for Preprocess routes. The preprocessor reads originals, calls the verified Niobium AI adapter, validates the configured transformation, saves a versioned result, and produces `DispatchPostCommand`. Dispatcher remains unaware of OpenAI credentials. Preserve images unless a future product requirement explicitly requests image transformation. Replays should use a saved result rather than unintentionally rewriting the same post differently; the corresponding durable-handoff dependency is explicit in the backlog.

M4 adds member lists, pending-join review/approval and removal for groups where the sending account has the required administrative rights. These use the owning Azure WAHA session. Keep queries, operator authorization and deliberate membership mutations distinct. The operator manually assigns multiple owner-controlled administrators; automated account rotation, takeover or restriction avoidance is not an MVP feature.

M5 adds richer operational views, capacity measurement, lifecycle/retention/restore procedures and refinements justified by observed use. No throughput or latency SLO is invented. No FIFO, source ordering or loop-prevention feature is added in any stage by implication.

## 9. Verification boundaries and implementation status

The [IM-101 scaffold](development/build-and-run.md) now implements the four project boundaries, role-scoped configuration, Niobium service defaults, local health/diagnostic endpoints and an Aspire resource-model export. Its [test evidence](development/verification.md) is separate from the live MVP verification below. Dapr, providers, storage operations and deployment were outside the original scaffold scope. The later [PoC decision record](evidence/core-poc.md), implementation evidence and current issue status distinguish those now implemented from the remaining deployed acceptance.

MVP verification proves configured source text/images, complete multi-image normalization, independent sender authentication, Basic/Dapr activation, same-image role selection and isolated TEST/PROD deployment. Tests cover actual implemented logic under Niobium's documented quality process. Performance, fault-injection matrices, recovery guarantees and retry behaviour beyond the selected platform configuration belong to later issues.

The examples, diagrams and issue bodies are implementation inputs. A separate bounded public-provider read is recorded in the evidence file; it does not prove a compiled application, accepted Meta access, working WAHA persistence or a deployed release. Record those outcomes in the PoC and feature issues before describing them as validated.
