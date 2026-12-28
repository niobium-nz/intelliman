# intelliman: decisions and conversation context

Version 0.4 | 14 December 2026, New Zealand | Approved design baseline and subsequent naming, authentication and deployment-input clarifications

## 1. Status, identity and how to use this record

The owner approved the v0.3 architecture and delivery proposal, then named the application **intelliman**, selected the repository **`niobium-nz/intelliman`**, and clarified that Edge WhatsApp authentication may use persistent local files or SQLite. Version 0.4 records those decisions without reopening the approved deployment model or enlarging the production MVP.

The application projects are `Intelliman.Contracts`, `Intelliman.Core`, `Intelliman.Server` and `Intelliman.AppHost`; the application configuration root is `Intelliman`. The current plan uses `IM-*` tracking keys. These are planning identifiers, not assumptions about GitHub issue numbers. Niobium remains the shared framework and repository-convention source, not an alternative application name.

This document preserves the owner's intent and the reasons for consequential revisions. Read it with [architecture](01_Architecture.md), [implementation design](02_Implementation_Design.md), [delivery stages](03_Delivery_Plan.md), [Niobium conventions and evidence](04_Niobium_Reuse_and_Evidence.md), and the [feature development plan](05_Feature_Development_Plan.md). User-approved later clarifications supersede earlier proposals. A design decision, a documentation review, a provider discovery response and a passed application PoC are different kinds of evidence.

## 2. Conversation progression and superseded assumptions

| Discussion or clarification | Current accepted decision |
| --- | --- |
| Initial goal: read text/images from a WhatsApp group, publish to a queue, consume and post to other groups | A configurable C# application supports source watchers and destination dispatch. Reading and sending accounts can differ. |
| The owner selected ordinary WhatsApp groups and WAHA | Integrate with existing ordinary group chats through WAHA. NOWEB is preferred; compare WEBJS only when a demonstrated blocker justifies it. |
| Group management was added | This was a later release in the plan. Current [administration policy](development/group-administration-policy.md) distinguishes implemented commands from live authority. |
| Independently hosted workloads and one reusable build were requested | Always-on Podman Edge, separate Preprocessor ACA when enabled, and separate Dispatcher ACA use one Server image with role configuration. |
| Sending was previously proposed through an Edge-owned WAHA gateway | Superseded: Dispatcher owns a WAHA runtime and sender credentials in Azure and has no Edge send/pair/recovery RPC dependency. |
| Preprocessor and Dispatcher were previously allowed to share a cloud host | Superseded: they are separate ACA resources, with independent configuration, identities, Dapr app IDs and scaling. |
| Earlier service-tier discussion mixed Standard and Premium capabilities | Clarified to **Service Bus Basic**, ordinary queues and operation-based billing. Do not carry forward topic, deduplication, session, broker transaction or native forwarding assumptions. |
| Earlier recovery activation came from Edge commands | Superseded: later cloud recovery uses the cloud app's own KEDA cron window plus an in-process due-work check. |
| Earlier application persistence included SQLite and a local durable journal | Superseded for ordinary application data: Azure Table records and Azure Blob photos, with no local post/media/outbox spool. |
| The initial production MVP included substantial reliability work | Superseded by four bounded PoC items followed by **eight production MVP items**. Reliability, performance, custom retry and advanced operations are later increments. |
| Facebook source ownership was initially unspecified | Confirmed as public third-party Pages without administrator rights, Page-authored posts only, multiple configurable Pages, and a preference for no personal Facebook session in the running host. |
| A public provider read succeeded for the supplied Page | Discovery alone established a candidate. The [bounded F07 trial](evidence/core-poc.md#live-page-and-local-publication) subsequently qualified ScrapeCreatorsPublic for the MVP. Access to other Pages needs separate evidence. |
| Approved naming and final Edge storage clarification | Use intelliman throughout. WAHA's local session files/vendor SQLite are allowed on Edge, and a minimal app-local SQLite authentication helper is permitted only if actually needed. No Niobium SQLite provider feature is required. |

The owner subsequently confirmed West US 2 (`westus2`) and resource prefix `intelliman`, deferred operator identity and WhatsApp account/group selection, and requested reusable Niobium container defaults. The dated decision below records those follow-ups without changing the three-role model or expanding the MVP.

These revisions retire the relevant earlier assumptions. They do not silently remove the owner's eventual recoverability, optional preprocessing or administration goals.

## 3. Functional requirements that remain in force

### Sources, destinations and post meaning

- The WhatsApp source account may be an ordinary member that can read visible messages but cannot post to the source group. Source administration rights are not required or assumed.
- Destination accounts must have permission to post to their configured ordinary groups. A single logical post may be dispatched to several configured destinations.
- A WhatsApp post is one supported message: text, or an image with its caption. A Facebook Page post may carry text and several images; preserve their association within the logical post.
- A source-neutral contract carries provider/source identity, opaque provider post identity, timestamps, original text/caption, optional permalink, image references and the selected destination identities. Media bytes belong in Blob, not in the queue envelope.
- There is **no source-post ordering requirement**. Do not introduce FIFO queues, Service Bus sessions, chronological barriers or a requirement that destination order match source order.
- There is **no loop-prevention feature**. Do not add cycle detection, loop markers or route-history machinery by implication.
- Forwarding delay is relaxed. No latency, throughput, availability or capacity SLO has been committed.

The initial supported scope is original text and images. Video conversion, audio support, reactions/comments, edit/delete mirroring and impersonation are not part of the small MVP. An image that is merely a video's preview must not be substituted for an original photo post.

### Account ownership and role separation

`Edge` observes sources and publishes commands. It owns a reader WAHA instance only if WhatsApp watching is enabled. A Facebook-only Edge requires no WAHA process, WhatsApp account or reader credentials.

`Dispatcher` owns the sending account's WAHA runtime and session in Azure. Its C# container calls that WAHA container locally. It can process a supplied dispatch command while Edge is stopped; neither the reader account nor its storage is a dependency.

`Preprocessor` is optional and independently hosted. When introduced, it reads a preprocessing command, transforms text through OpenAI using the selected Niobium integration, and publishes a dispatch command. It does not own a WhatsApp session or share a container app with Dispatcher.

One versioned `Intelliman.Server` image is deployed with distinct role configuration. The WAHA image is separately versioned vendor software. Disabled roles/providers do not register unrelated consumers or demand unrelated credentials.

## 4. Authentication persistence: Edge and Azure are deliberately different

<a id="rule-accounts"></a>

<!-- rule:accounts -->
R26, R27 and R29 keep WhatsApp reader authentication on Edge and sender authentication in the Azure Dispatcher. Never send through Edge or share sessions. A Facebook-only Edge needs no WAHA. Local files or minimal local SQLite on Edge are for authentication only. Keep ordinary records in Table and photos in Blob. Do not add a local message journal or media spool.
<!-- /rule -->

### Edge Podman: approved local persistence

The normal Edge choice is WAHA's own persistent session directory. A host-local directory such as `/srv/intelliman/test/waha-reader-sessions` can be bind-mounted to `/app/.sessions`; PROD and each actual account use different directories. That directory survives removing and recreating the container. Edge functional verification must prove that the reader reconnects with still-valid credentials after that operation. Provider revocation or an authentication challenge can still require a new QR scan. [WAHA storage](https://waha.devlike.pro/docs/how-to/storages/) [Podman mounts](https://docs.podman.io/en/latest/markdown/podman-run.1.html)

WAHA vendor files, including its internal SQLite databases, are permitted on this persistent local filesystem. Keep one active runtime for the same account/session storage; do not copy the directory into the Azure sender or another environment.

If the chosen Edge authentication flow requires a small application-owned SQLite helper, implement only that authentication state behind the provider boundary. It is optional, not a required new component. It does **not** require a reusable Niobium SQLite provider, a GenericDomain repository adapter, a general local data layer or an offline journal. Ordinary source observations and poll progress remain in Azure Table; durable images remain in Azure Blob.

This is a narrow clarification of authentication persistence. It does not reverse the decision to avoid local post/outbox/media storage.

### Tested Azure Dispatcher session layout

The sender must resume its own valid session after Azure Container Apps scales from zero. The [TEST sender](evidence/core-poc.md#controlled-delivery-and-credential-update) kept SQLite metadata local, persisted NOWEB credentials on Azure Files and disabled the history store. The [ownership checks](evidence/core-poc.md#runtime-ownership-during-replacement) cover the tested replacement scenarios. Production still requires its own deployment and verification.

A full `.sessions` directory bind mount on a local Podman filesystem does not establish that the same layout is suitable for an Azure Files share. WAHA's main local SQLite uses WAL, and SQLite documents the network-filesystem constraint. Keep SQLite local and revalidate recovery if the storage layout changes. [SQLite WAL](https://www.sqlite.org/wal.html)

ACA nominal `maxReplicas=1` and Single revision mode do not establish exclusive session ownership during replacements or maintenance. The minimal ownership guard must cover the whole WAHA runtime/session lifetime, including a C# crash while its WAHA sidecar survives. This is necessary hosting correctness, not a requirement to build full high availability into MVP. HTTP readiness and the protected QR endpoint must remain available independently of WhatsApp being authenticated or a sender lease being held.

The first queue callback must allow ordinary sender initialization to complete within a verified bound rather than immediately failing through broker redeliveries. Authentication-required/failed state remains distinct from normal startup. The joint PoC must show one command activating a zero-replica Dispatcher and reaching WhatsApp without a preliminary HTTP wake or manual replay, with actual callback-timeout and lock-renewal behavior recorded. This remains part of the accepted normal forwarding path, not an additional retry feature.

## 5. Facebook Page decisions and bounded evidence

The selection below records the original trial. [Page polling](development/page-polling.md) also supports LurkApiPublic in current source. Verify the configured provider for each Page and keep its credentials separate.

The source category is a configurable list of **public third-party Pages**, not Facebook Groups or Pages the operator administers. The supplied example is <https://www.facebook.com/CheckpointNZ/>. Read only posts authored by the configured Page, validating returned author identity rather than trusting a display name. Keep stable source identities separate from friendly URLs and provider-specific numeric identifiers.

The preferred runtime direction avoids a personal Facebook login session. The selected backend still has its own credentials and access conditions:

| Candidate | Current decision and condition |
| --- | --- |
| `ScrapeCreatorsPublic` | Selected for MVP after [F07](evidence/core-poc.md#live-page-and-local-publication). The host supplies a service API key. Verify access, Page identity, the first-read boundary and routing for each enabled source. |
| `MetaGraph` | Conditional official alternative. Public third-party content requires approved PPCA access and business verification. Test an app/system-user token against the actual posts/images endpoints; approval and end-to-end access are not established by documentation. |
| Direct anonymous HTML collector | No selected implementation. Do not add a custom collector or personal browser-login automation to MVP. |

**Implement one backend for MVP.** Recording the second candidate and a configuration selection does not require both provider integrations. Unselected backend credentials and placeholders are not mandatory. PPCA approval gates MetaGraph, not the separate third-party API integration. [Public provider endpoint](https://docs.scrapecreators.com/v1/facebook/profile/posts/) [Meta PPCA](https://developers.facebook.com/documentation/development/features-reference/page-public-content-access)

The [initial discovery read](evidence/facebook-public-read.md) established only the response shape. F07 subsequently verified author IDs, pagination, a repeat read, photo bytes and local queue publication. The [pilot](https://github.com/niobium-nz/intelliman/issues/18) still needs to demonstrate the complete Facebook route to WhatsApp.

For Graph, use the documented Page-owned `posts` edge rather than assuming the broader `feed` is Page-authored only. For either backend, preserve supported photo collections and keep ordinary repeated-poll progress in Table. The user did not accept a guarantee that all historical/deleted/unavailable content can later be recovered. [Meta Page reference](https://developers.facebook.com/docs/graph-api/reference/page/)

## 6. Messaging, storage and delivery semantics

Use Dapr's `pubsub.azure.servicebus.queues` component and normal CloudEvents. The business command is the CloudEvent data; avoid raw-payload exceptions and double wrapping. AppHost provisions queues and the component uses `disableEntityManagement=true`. Business code should not depend directly on the Service Bus SDK. Extend the appropriate shared Niobium transport boundary where a capability is missing. [Dapr queues](https://docs.dapr.io/reference/components-reference/supported-pubsub/setup-azure-servicebus-queues/)

Preserve Niobium's lowercase CLR command queue convention. MVP uses `DispatchPostCommand` on `dispatchpostcommand`. The optional [Preprocessor](development/preprocessor-worker.md) uses `PreprocessPostCommand` on `preprocesspostcommand`. TEST and PROD use those same queue names in separate namespaces. Rename the application/configuration/component identities to intelliman without renaming these accepted command contracts merely for branding.

Service Bus Basic has no topics, broker duplicate prevention, sessions, broker transactions or native auto-forwarding. The one-queue MVP does not provision custom failure/recovery queues. Platform redelivery and dead-letter behavior still exist; deferring custom retry does not disable them. Images remain Blob references within broker envelope limits. [Service Bus tier comparison](https://learn.microsoft.com/en-us/azure/service-bus-messaging/service-bus-pricing-billing)

The original request described sending one message to multiple channels as a transaction. The accepted practical model is one **logical dispatch operation**: successful WhatsApp sends cannot be rolled back atomically across groups. Later work records destination outcomes, checks available history where useful, and retries incomplete/uncertain destinations to pursue at-least-once delivery with best-effort duplicate reduction. Exact duplicate elimination is not required.

The original MVP scope excluded per-target ledgers and history reconciliation. Check [durable dispatch](development/durable-dispatch-coordinator.md) and the [current verification boundary](development/current-engineering-status.md) for subsequent implementation. A partial fanout followed by broker redelivery can duplicate a destination without durable evidence. Preserve uncertainty when the outcome is unknown.

Application Table, Blob and queue operations are separate commits. Removing a local journal accepts that an event not committed during an Edge/Internet/Azure outage can be lost. Later recovery can revisit cloud-saved work or provider content that still exists; it cannot reconstruct content that was never captured and is no longer accessible. The local authentication exception does not change this tradeoff.

## 7. Optional transformation, administration and operations

OpenAI rewriting is optional and introduced after Direct MVP. The separate Preprocessor takes the original post plus configured transformation profile, retains supported image references, and emits a dispatch command. The plan includes saved/versioned output so a replay need not unintentionally rewrite again. OpenAI credentials stay in that role; Dispatcher remains independent of the AI provider.

Later group administration includes member lists, pending join requests, approvals and member removal where the owning account has the required group permissions. The protected operator surface authorizes the account/group/action. These capabilities do not require a WhatsApp watcher or the OpenAI release.

For groups controlled by the owner, the operator manually assigns multiple owner-controlled administrator accounts so losing one account does not remove control. Reading-side account-restriction risk was explicitly accepted; there is no redundant-reader requirement. No automatic account rotation, takeover or restriction-avoidance feature is implied.

Each WhatsApp-owning host has its own protected QR/status endpoint. Pairing persists that host's own session and should not be repeated merely because a container restarts. The owner requested near-expiry email notification, but there is no established universal expiry timestamp for a WhatsApp linked-device session. Later notifications therefore use observable authentication-required/failure state and clearly labelled maintenance policy, rather than inventing an expiry prediction.

Later recovery is scheduled in the relevant cloud app. KEDA cron creates an active window alongside the queue scaler; a startup/periodic hosted check actually scans due work. A timer alone cannot wake zero replicas, and cron does not invoke the scan. This removes the dependency on Edge-generated recovery commands. Scheduled ACA Jobs are a different option because managed Dapr is currently unsupported there. [KEDA cron](https://keda.sh/docs/2.21/scalers/cron/) [ACA Dapr limitations](https://learn.microsoft.com/en-us/azure/container-apps/dapr-overview)

## 8. Approved stage plan and the small MVP

| Stage | Work items | Intended outcome |
| --- | --- | --- |
| M0: Core PoC | Four, IM-101 through IM-104 | Confirm inputs, prove sender/session/storage and Basic/Dapr hosting, prove selected sources and separate roles, then record the feasibility decision. |
| M1: Production MVP | **Eight**, IM-105 through IM-112 | Minimum shared Dapr and WAHA capabilities; source-neutral composition; WhatsApp and selected Facebook watchers; independent Azure dispatch; Aspire TEST/PROD deployment; functional production pilot. |
| M2: Reliability | Six, IM-113 through IM-118 | Durable handoffs, per-target outcomes, source reconciliation, bounded retry/DLQ handling, cloud recovery scheduling and basic notifications/status. |
| M3: Optional AI | Three, IM-119 through IM-121 | Shared AI suitability, separate Preprocessor implementation and optional release. |
| M4: Administration | Three, IM-122 through IM-124 | Shared WAHA administration support, authorized operations and release. |
| M5: Operations | Two, IM-125 through IM-126 | Operator views and measured capacity/lifecycle work. |

The plan has 26 executable items plus tracking epics. The functional first release follows the PoC; it does not wait for the full future system. A separate pass-through Preprocessor may be used in the PoC to establish deployment independence, but Direct production MVP does not provision the AI app or preprocessing queue.

MVP excludes delivery ledgers, outboxes, source-history recovery, custom retry/backoff, automated DLQ repair, recovery sweeps, email automation, a dashboard, load/soak testing and broad operational drills. Basic input checks, authorization, configuration validation, accurate success outcomes and the minimum session-lifecycle proof remain part of the functions being delivered. They do not import a comprehensive error-handling programme.

Source or hosting blockers must remain explicit at the PoC gate. A fixture, a metadata-only API success or a working alternative topology cannot silently satisfy the chosen source/hosting requirement. The owner must explicitly approve any narrower pilot that omits a required source; no such omission is inferred from the smaller MVP.

## 9. Niobium, environments and infrastructure ownership

Reuse the reviewed Niobium contracts, rich domains, repositories, Table/Blob services, identity patterns and shared provider boundaries. Models own their key/identity/file-reference representation; Core owns business flows; Server owns entry points and composition. Enhance Niobium where a reusable missing capability belongs there, but do not create a generic channel framework or a SQLite provider for a narrow optional Edge authentication need. Follow the exact repository conventions and version evidence recorded in document 04.

Aspire AppHost owns Azure resource composition: Basic queues, storage, cloud role resources, Dapr components, identities, ingress and scale rules. Both cloud roles may scale to zero; each enabled consumer needs an explicit queue scaler. No direct application dependency on the Edge is introduced to activate Azure sending or recovery.

TEST and PROD run in parallel with separate resources, grants, session stores and appropriate accounts. The same purpose-based GitHub environment setting names have different environment-scoped values. Proposed component names are `intelliman-edge-queues`, `intelliman-dispatch-queues` and `intelliman-preprocess-queues`; durable media container naming is `intelliman-media`. Resource prefix `intelliman` and region `westus2` are owner-confirmed. Actual tenant/subscription, resource identities/bindings and deployment permissions remain pending; derived export names do not establish deployed resources or access.

The documented Niobium development, in-scope test coverage, independent review and TEST-to-PROD delivery conventions remain applicable. This decisions record creates no implementation, workflow, deployed resource or claim of passed checks. The [examples](examples/README.md) remain illustrative until option schemas and provider/IaC composition are implemented.

## 10. Evidence and next-stage inputs

The approved region and prefix are `westus2` and `intelliman`. See the [input inventory](development/deployment-inputs.md) for the TEST account choices and outstanding grants. Keep TEST and PROD credentials separate and outside the repository.

All [eight bounded checks](evidence/core-poc.md) passed. The [IM-104 decision](evidence/core-poc.md#release-owner-decision) authorizes functional MVP development and its scoped package releases. Any production pilot requires separate authorization.

Record evidence as PASS, FAIL or NOT EXECUTED with the tested version/configuration. Approval of this architecture authorizes its documented development scope; it is not evidence that the mandatory PoC or production acceptance has already succeeded.

## 11. Decision recorded on 14 December 2026: deployment inputs and container defaults

**Confirmed:** Azure West US 2 (`westus2`) and resource prefix `intelliman`. The local AppHost export takes explicit TEST/PROD, prefix and location inputs and assigns the selected region to both top-level Azure resources. TEST/PROD isolation remains unchanged. This confirms the desired model, not subscription selection, name availability, existing resources or access.

The owner initially deferred operator identity and WhatsApp account and group selection so scaffold work could continue. Section 12 records the subsequent TEST account choices.

**Shared framework.** The owner requested reusable Niobium container defaults for readiness (`/health`) and liveness (`/alive`). [Niobium PR #11](https://github.com/niobium-nz/Niobium/pull/11) supplied `AddContainerServiceDefaults()` and `MapContainerHealthEndpoints()`. Server consumes the [published 5.0.94 package](development/dependency-baseline.md). [Local verification](development/verification.md) covers the scaffold. Live hosting and provider validation remain open.

## 12. TEST WhatsApp roles on 16 December 2026

The owner designated the first linked account **Sender A** for the Azure Dispatcher. The second account remains **Reader B** for Edge. Reader B completed the [read-only F08 trial](evidence/core-poc.md#live-group-capture-and-verification). Keep both local sessions paused between tests.

The original local reader on A stays stopped. The operator [linked Sender A independently in Azure and selected the TEST destination](evidence/core-poc.md#linked-azure-sender-and-test-destination). Keep that selection private and preserve both logins. Do not pair again or treat the F08 source as a destination. No PROD account or route was assigned.

## 13. TEST closeout on 18 December 2026 UTC

The operator confirmed [one text and one captioned photo](evidence/core-poc.md#controlled-delivery-and-credential-update), then [one queued text](evidence/core-poc.md#f05-live-queue-delivery) in a separate trial. All three were received once. Do not replay any attempt or reuse an approval. Any further delivery needs fresh authorization.

The operator Mac removed the temporary dispatch grant and verified its absence. The final management check found the read-only observer at zero replicas. Both F06 apps were stopped. Leave Reader B paused and the operator page closed.

## 14. Private review time on 20 December 2026 NZDT

The owner requires **at least ten minutes** for the [IM-106 private comparison](https://github.com/niobium-nz/intelliman/issues/12). A two-minute preview expired while the operator was comparing the group on a receiving phone. Use a ten-minute window for the two proposed client posts. The browser and supervisor must agree on the duration. Checking the link must never renew the deadline.

Keep the login, destination, group membership, posting rights, administrator checks and one-time reservation requirements. Expiry or closure cancels the comparison. Never transfer a decision to another preview, retry a submission or replay a previous test. This change does not reopen F05, change its separate queue permit or authorize a production send.


## 15. Retain existing TEST administration without blocking rollout

The owner directed Intelliman to retain the existing work-account grants. The [earlier queue rule](https://github.com/niobium-nz/intelliman/pull/118) treated every inherited subscription-level Service Bus data grant outside the app identities as a stop. That was an extra project assumption, not an Azure failure or an agreed TEST requirement. The [original queue trial](https://github.com/niobium-nz/intelliman/actions/runs/50283161193) had worked with this human admin grant already present. The agent must not require its removal again to finish TEST.

The [runbook](development/deployment-inputs.md#retain-the-owners-existing-test-queue-administration-grant) now distinguishes the one owner-designated human `Azure Service Bus Data Owner` assignment from superseded or extra application access. No Azure role is changed. The owner accepts that the designated human retains TEST queue data access even while a worker is active. The check reports expected access, not a guarantee of workload-only queue access. PROD isolation, named application grants and issuer and federation verification stay separate. A managed identity, old sender or unlisted grant is not covered by this decision.

**Maintainer rule:** Before making a new TEST-only assumption a rollout blocker, point to the approved requirement, platform limit or concrete failure that makes it necessary. If it is instead a material choice, explain the practical impact and ask the owner for a decision once. Record that decision and test the boundary. Do not invent or silently add release conditions for TEST.


## 16. Standing approval for public Docker Hub images on 27 December 2026 NZDT

At 19:39 NZDT the owner replied to the exact approved-main optional Intelliman Server image publication request:

> new image publication to Docker hub is always permitted and approved, please document this in your repo and do not ask again

This is standing approval, with no per-publication owner re-approval, for routine new Intelliman Server images through the existing protected-main [Intelliman Server image workflow](../.github/workflows/server-image.yml) and its existing public destination `docker.io/niobiumnz/intelliman`. Both existing ordinary and optional compile profiles are eligible when their exact native CI and immutable checked publication prerequisites hold. Check whether an equivalent qualified publication exists first; no repeated or ambiguous push, mutable tag overwrite, registry configuration/credential/access change, or unrelated package/image publication is implied. Follow the [release receipt process](development/workflow-release-receipts.md) and retain the verified digest, profile and original run/attempt evidence.

Publication alone does not change either release pin or any installed environment. The ordinary independently reviewed release-record PR, precise native TEST/PROD environment gates, private handoff/account and route choices, provider or membership/send actions, paid calls, and any actual activation or deployment remain separate. This decision supersedes earlier *per-publication* approval requirements only for this exact existing routine image publication path; historical approvals and evidence remain historical. It cannot replace native access, safety or confirmation requirements. The separate current isolated TEST standing authorization is recorded in section 17 below; this publication decision is not itself deployment authority.

## 17. Standing approval for isolated TEST operations on 27 December 2026 NZDT

At 22:43 NZDT the owner explicitly directed:

> no problem at all. document this: TEST environment is only for test, nothing important in there, do whatever to it is accepted, no approval needed

Treat the isolated Intelliman TEST environment as disposable test infrastructure. This is standing authorization for necessary in-scope TEST deployment/upgrade, restart/stop, resource and application configuration, and isolated/fictional test data and synthetic verification. Do not ask the owner for repeated per-run approval for those operations, including the exact checked stopped TEST operator install and existing no-send/no-new-QR saved-link/group-metadata verification. A newer eligible reviewed immutable TEST source/image may be qualified through the normal exact release process without asking the owner to reapprove each in-scope TEST run. Confirm actual environment, intended scope, immutable release, native gates and readback before claiming completion; leave the applicable stopped service at zero replicas/no lease when the operation calls for it.

This decision is for TEST only. It does not authorize PROD, native Edge installation or machine changes outside the isolated TEST environment; real external posts/messages, account pairing/QR, real membership/contact/source/destination or route changes; paid or new external provider calls; new permissions, credentials, roles, grants, cross-tier access or bypass of protected native/platform policies. Preserve TEST/PROD isolation, same common application implementation and configuration/security boundaries. Reviewable source changes still require the [documented exact independent PR and native CI process](pr-approval-handoff.md); a standing operation authorization is not a source review, access grant, provider credential or evidence of passed acceptance. Never retry an uncertain dispatch, silently reuse or duplicate a previous operation, or bypass mandatory checks. Stop and reconcile incomplete or ambiguous custody through the existing exact read-only/native gates. Ask only if the intended action crosses this standing scope or a material previously unapproved risk/permission is actually required.

For the [connector-reviewed stopped TEST intent proposal](development/reviewed-test-promotion-intent-proposal.md), bind an exact reviewed immutable request to the current authenticated standing owner grant and its narrow operation bounds; the normal independent code/security approval by itself is not a standing operation grant. A future machine-verifiable grant record must bind this actual owner decision through the owner or a specifically owner-authorized independently verified attestor, its scope and revision/delegation/revocation custody; mere collaborator or code-review eligibility does not supply that authority. Request admission must independently check current authority and delegation, exact source/record/intent and all native review, preview, replay and stopped-state gates. The standing grant removes repetitive owner decisions for in-scope isolated TEST work; it is not a generic Actions dispatch bridge or automatic authorization of arbitrary new workflows or access. Design, separate explicit activation authorization, exact independent review and safe controlled integration of a new executing trigger remain mandatory. The separate [standing public image publication decision](#16-standing-approval-for-public-docker-hub-images-on-27-december-2026-nzdt) is unchanged; no PROD activation authority is added.


## Independent monitor and sender (29 December 2026, NZDT)

Wen corrected the architecture: the on-prem message monitor must not even know the existence of the Azure WhatsApp sender. They operate independently, using the existing Service Bus queue as their message broker. The published message identifies the source/post and carries normalized content and attachment references, not a selected recipient, sender account, sender version or deployment state. The Azure WhatsApp sender owns its approved receiving-group policy, account, release and lifecycle. Published messages wait under the existing broker retention/delivery/dead-letter contract when the sender is stopped. The private deployment-configuration Blob introduced by the earlier preparation design is rejected. This does not reject Blob media used for legitimate message attachments. Defer a paid active-message-count threshold alert until more customers.

This decision supersedes the combined preparation and deployment-config Blob prerequisite, not past facts or the old queued wire behavior. [#220](https://github.com/niobium-nz/intelliman/issues/220) is not planned, not completed. [#215](https://github.com/niobium-nz/intelliman/issues/215), [#17](https://github.com/niobium-nz/intelliman/issues/17), [#18](https://github.com/niobium-nz/intelliman/issues/18) and [#175](https://github.com/niobium-nz/intelliman/issues/175) retain independent role-specific actual acceptance. Preserve old v1/v2 exactly with explicit sender-owned historical binding; no live rewrite, purge, replay, new permission or resource removal. Producer publication recovery stays producer-owned or separately reviewed; durable target freezing and neutral M2/M3 adaptation are future scope. See the [independent monitor and sender design](development/independent-roles.md). Source and native acceptance remain distinct.
