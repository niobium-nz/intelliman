# intelliman configuration examples

Version 0.4 | 14 December 2026, New Zealand | Approved v0.3 design with the intelliman name and Edge authentication-storage clarification

These are design templates, not a runnable release. Application JSON property names, record/table names and callback registration must be finalized against the implemented Contracts/Core/Server options and consumed Niobium packages. The YAML and WAHA variables use documented provider settings; placeholders, identities, resource composition and the WAHA lifecycle guard still require implementation and PoC evidence. No credentials are included.

## Files and stage boundaries

| File | Purpose |
| --- | --- |
| `mvp-edge-settings.illustrative.json` | Always-on `Intelliman.Server`, role `Edge`, configured WhatsApp and public third-party Facebook Page watchers, Table records, Blob images and Direct publication. |
| `mvp-dispatcher-settings.illustrative.json` | A separate ACA, role `Dispatcher`, consuming the one MVP queue and invoking its own WAHA at localhost. |
| `preprocessor-settings.later.illustrative.json` | Later, a third deployment of the same Server image, role `Preprocessor`; separate ACA with OpenAI credentials and no WhatsApp session. |
| `dapr-component.illustrative.yaml` | Role-specific logical Dapr queue components for cloud managed identity and edge credentials. |
| `aca-scaler.illustrative.yaml` | Explicit MVP queue/HTTP activation, later Preprocessor activation, and a clearly deferred cron-window fragment. |
| `waha-noweb-credentials.candidate.env.example` | Verified WAHA environment names and an unvalidated selective-credentials mount candidate for the mandatory PoC. |

The application configuration root is `Intelliman`. The Server image digest is the same across roles in a release. Role configuration selects registrations: Edge publishes; Dispatcher subscribes to dispatch commands; later Preprocessor subscribes only to preprocessing commands. Disabled roles do not require unrelated credentials or register consumers. Preprocessor and Dispatcher are never combined into one ACA. Proposed TEST Dapr app IDs are `intelliman-edge-test`, `intelliman-dispatcher-test` and `intelliman-preprocessor-test`; PROD uses separate IDs and resource bindings.

## The small production MVP

Provision exactly one application queue, `dispatchpostcommand`, in each isolated **Basic** namespace. `DispatchPostCommand` follows Niobium's lowercase typed queue convention. TEST and PROD use the same queue name in different namespaces. No topics, broker sessions, broker duplicate detection, Service Bus transactions, native auto-forwarding, custom failure queues or recovery queues are configured.

Keep normal Dapr CloudEvent wrapping and unwrapping. Do not set `rawPayload=true`. The Niobium command envelope, if retained, is the CloudEvent's `data`; do not double-wrap it. The Dapr logical topic equals the queue name. This does not add Basic broker duplicate detection or application idempotency. AppHost provisions queue resources and the component sets `disableEntityManagement=true`. Built-in Dapr/broker retries and dead-letter behavior still exist, even though custom delivery/retry/recovery features are deferred.

Both source adapters normalize posts into the same versioned contract: source provider, opaque source post identity, source timestamp, original text/caption, zero or more private Blob image references, and configured destination IDs. Keep IDs provider-qualified. Preserve supported Facebook images returned by the selected backend, including multiple-image attachments where available. Queue messages contain durable Blob references, not image bytes or long-lived expiring download URLs. The final wire schema belongs in Contracts, not in these option files.

The Dispatcher resolves destination IDs against its own configuration and posts with its own sending account. It has no edge URL, reader credentials or reader session dependency. Sending to several destinations is not atomic; MVP has no per-destination checkpoint, history comparison or outage-recovery guarantee. Native broker redelivery can duplicate successful earlier sends.

## Watcher combinations and normalization

The Edge template demonstrates both source providers. For **Facebook-only** deployment, set `Watchers.WhatsApp.Enabled=false`, remove its `Waha`/`Sources` options and the `whatsapp-direct` route, and do not deploy edge WAHA. Leave the Azure Dispatcher unchanged. For WhatsApp-only, disable/remove the Facebook provider options and route similarly. An enabled provider requires its own credentials; a disabled provider must not require them.

Facebook is explicitly `AccessMode=PublicThirdPartyPage` and `ContentScope=PageAuthoredOnly`: the operator does not administer the watched Pages. The example uses [CheckpointNZ](https://www.facebook.com/CheckpointNZ/) as a friendly URL and leaves its numeric Page ID for verification during the application PoC. `Sources` is an array: add separately configured Pages, source IDs and destination routes; the second placeholder is disabled until configured. Do not treat the URL, username and numeric API ID as interchangeable stable identities.

Select **one Facebook backend for MVP**, through `Backend`: `ScrapeCreatorsPublic` or `MetaGraph`. Implement the selected provider slice; a configuration seam does not require delivering both integrations. Only the selected backend's settings and credentials are required. Leaving conditional MetaGraph options in the template does not require a Meta token or PPCA review when using ScrapeCreatorsPublic.

`RequirePageAuthorMatch=true` expresses the selected content scope: validate a returned post's author against the configured, verified Page identity instead of trusting a matching display name. Do not accept visitor posts or comments merely because they appear in a Page-related response. A community-branded **Page** is not a Facebook Group. Poll frequency and initial observation time are operator choices, not promises of source-history completeness. The Table records are basic source bookkeeping, not a transactional outbox.

### ScrapeCreatorsPublic candidate

The example selects `ScrapeCreatorsPublic` and references `SCRAPECREATORS_API_KEY`. This is a third-party provider API, not Meta's official Graph API. Its documented posts endpoint returns public posts visible without Facebook login, with three posts per response page, pagination, and one credit charged per request. The host supplies a provider API key, not a personal Facebook login session or Page-admin token. Request costs grow with configured Pages, polling frequency and pagination. Public visibility, field/image coverage and continuing availability remain provider-dependent; no completeness or future-access guarantee is implied.

A bounded read of CheckpointNZ during this review returned three posts with image references, author IDs and a pagination cursor, using one provider credit and no supplied Facebook login or Page-admin token. The [sanitized public-read evidence](../evidence/facebook-public-read.md) records that observation. It is evidence of a provider read at that time, not proof of continuous capture, image-byte storage or the application's end-to-end PoC. Verify the author mapping and supported images before enabling a Page.

### Conditional MetaGraph candidate

For `Backend=MetaGraph`, use the Page's `/{page-id}/posts` edge; Meta documents that edge separately from `/feed`, which also contains visitor/tagged content. This official third-party route requires **Page Public Content Access (PPCA)**, successful App Review and business verification. Before review, test access is limited to a Page whose admin also holds an app role. A successful ScrapeCreators read does not establish Meta Graph access. The review submission must accurately describe the relay's intended use; approval remains a dependency only of this backend.

The conditional `SystemUserAccessToken` is a **candidate runtime mode**, following Meta's PPCA recommendation. Meta also documents App tokens for published, unrestricted public Page data. Test the exact token, endpoint and text/image fields before selecting a mode. `FACEBOOK_GRAPH_ACCESS_TOKEN` represents Meta-issued credentials; the intent is no personal Facebook token/session in the running host, while retaining the required app/business setup. This is not anonymous Graph API access. Restricted Pages are outside the default scope.

On the edge, `http://intelliman-waha-reader:3000` represents a private container-network name. Resolve it for the actual Podman network; if containers share one network namespace, a local address may be used. In ACA, `http://localhost:3000` addresses the sender WAHA container in the same replica. The two deployments can each use the session name `default` while representing completely different accounts and credential stores.

## Placeholder and environment rules

Replace angle-bracket placeholders for enabled roles, enabled sources and the selected backend before validation. Disabled sources and unselected backend options do not demand credentials or resolved placeholders. Expand group IDs from the actual WAHA identifier; do not append `@g.us` twice. Store actual timestamps and, if MetaGraph is selected, a verified Graph version. `Adapter` values identify reuse intentions; they are not claims that the packages expose those JSON keys.

Use the same purpose-based setting/secret names in GitHub `test` and `prod` environments, with different values, identities and access grants. Resolve `*SecretReference` values at the provider boundary through the selected supported configuration mechanism; these illustrative keys are not an implemented secret resolver. Grant Edge the source/media/publish access it uses and Dispatcher its own media/receive/scaler access. The cloud Dapr client ID and KEDA identity resource ID are different identifiers for the intended assigned managed identity. Edge Azure credentials are independently supplied to its Dapr and existing Niobium storage adapters.

The components use distinct names `intelliman-edge-queues`, `intelliman-dispatch-queues` and, later, `intelliman-preprocess-queues`, matching the role options. Different cloud components in one ACA environment require different resource names so their scoped identities/settings remain distinct. All publish/consume the appropriate typed queues in the same environment's Basic namespace.

AppHost owns Basic SKU selection, explicit queues/tables/Blob containers, identities, Dapr resources, two cloud app definitions when AI is introduced, ingress and scale rules. Translate the logical Dapr YAML into ACA's actual resource schema; do not apply both component documents to one runtime. Infrastructure names follow the approved Niobium prefix and environment naming conventions. These examples intentionally contain no speculative Aspire fluent API.

## Edge authentication: persistent local Podman storage

The approved Edge default is WAHA's own session/authentication files on a persistent local Podman bind mount. Vendor-created SQLite files are permitted there. For a TEST reader, the proposed mount argument is:

```text
--volume /srv/intelliman/test/waha-reader-sessions:/app/.sessions:Z
```

This is a mount fragment, not a complete deployment command. `/srv/intelliman/test/waha-reader-sessions` is an illustrative host-local directory; the container target `/app/.sessions` is WAHA's supported session directory. Adapt ownership and the optional SELinux `:Z` label to the real host. PROD and other accounts receive different local directories. Keep the directory when removing/recreating the container so still-valid credentials can be reused. Verify pairing, container removal/recreation and a resumed reader session during Edge functional verification. Stop the previous account runtime before starting its replacement; the directory must not be used by two active reader sessions.

A minimal application-owned local SQLite helper is permitted **only if the chosen Edge authentication flow needs it**. It stores authentication-related state, not posts, media, polling progress or an outbox. WAHA's own directory is the first choice; do not create a helper without a concrete need. This exception does not require a Niobium SQLite provider, GenericDomain mapping or reusable local-persistence framework. Ordinary application records remain in Azure Table and durable media in Azure Blob. There is no offline message journal.

The full `.sessions` bind mount above is for a host-local Podman filesystem. It does not approve the same mount layout on an Azure Files network share. Reader state is never copied into the independent Azure sender's credentials.

## Azure sender authentication: unchanged PoC candidate

WAHA's credential storage is separate from application Table/Blob state. The candidate env file uses a local metadata namespace and a persistent NOWEB credentials namespace, with sender history Store disabled:

```json
{
  "noweb": {
    "store": {
      "enabled": false
    }
  }
}
```

This is a WAHA **session configuration fragment**, not a complete session-creation request. Auto-start is disabled; implementation must start the selected local session only after establishing ownership. Persist only the NOWEB credential/config directory for this candidate; do not mount the entire `.sessions` directory to Azure Files. Main WAHA metadata and optional NOWEB history use SQLite WAL, which is not a network-filesystem deployment assumption we can validate from documentation alone.

The ownership guard must control WAHA's whole runtime/session lifetime. A C# lease-renewal loop plus graceful shutdown callback is insufficient when C# crashes and its WAHA sidecar remains alive. Validate fail-closed supervision, lease loss, concurrent replacement, real zero-to-one credential reuse and file-update behavior. Cap one replica and Single revision are baseline settings, not exclusive ownership. If the candidate fails, select a supported session backend or revise hosting constraints explicitly; this file is not production approval.

A protected operator HTTP endpoint can activate the Dispatcher for pairing; its availability must not depend on an already authenticated WhatsApp session or an owned sender lease. Account/session status and HTTP readiness are separate. Valid stored credentials can resume, but no universal authenticated-session expiry timestamp is promised. QR expiry is not the account-session lifetime. Notification automation is later scope.

The Dispatcher callback waits through **normal initialization** within the illustrative `SenderInitialization.ReadyWaitTimeout` value; it does not immediately fail a wake-up command simply because WAHA is still starting. Once ownership and a working session are established, normal sending proceeds. QR-required/failed state, timeout or cancellation remains unsuccessful. HTTP/QR readiness stays independent throughout. This is a bounded startup wait, not an application retry system or an assumed Dapr subscription-pause feature.

Choose the startup wait and Dapr `handlerTimeoutInSec`/`lockRenewalInSec` together in the PoC, accounting for normal processing after startup and the actual queue lock duration. If the chosen callback budget can outlast a broker lock, demonstrate renewal while the callback waits. Verify one queued command starts a fully cold Dispatcher and reaches the approved TEST group without a preliminary HTTP wake, manual replay or delivery-count exhaustion caused only by ordinary initialization. The component placeholders must be replaced with the observed, verified configuration before deployment.

## Later additions remain separate

For the AI release, provision `preprocesspostcommand`, deploy the separate Preprocessor app and activate its queue scaler. Change selected Edge routes to publish `PreprocessPostCommand` to that queue and choose an approved preprocessing profile; Direct routes can continue publishing `DispatchPostCommand`. The Preprocessor publishes the transformed command to `dispatchpostcommand` while preserving supported image references and configured destinations. Do not deploy the later app/queue or require OpenAI credentials for Direct MVP.

Recovery cron is also later scope. KEDA cron establishes an awake window; it does not run a recovery callback. A hosted due-work check runs on startup and through an in-process timer while awake, including when the queue already kept the app running. No edge recovery command is required. Scheduled ACA Jobs are not an equivalent managed-Dapr substitute: current ACA documentation excludes Dapr support for Jobs.

## Primary references

- [Niobium typed queue conventions](https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/docs/messaging.md)
- [ScrapeCreators public Facebook posts API](https://docs.scrapecreators.com/v1/facebook/profile/posts/)
- [Meta Page Public Content Access, review and business verification](https://developers.facebook.com/documentation/development/features-reference/page-public-content-access)
- [Meta Page public-data token requirements and posts edge](https://developers.facebook.com/docs/graph-api/reference/page/)
- [Meta Page feed requirements](https://developers.facebook.com/docs/graph-api/reference/page/feed/)
- [Meta app and system-user access tokens](https://developers.facebook.com/documentation/facebook-login/guides/access-tokens)
- [Dapr Service Bus queues](https://docs.dapr.io/reference/components-reference/supported-pubsub/setup-azure-servicebus-queues/)
- [ACA Dapr and KEDA](https://learn.microsoft.com/azure/container-apps/dapr-keda-scaling)
- [KEDA Cron scaler](https://keda.sh/docs/2.21/scalers/cron/)
- [ACA Dapr limitations](https://learn.microsoft.com/en-us/azure/container-apps/dapr-overview)
- [WAHA storage namespaces](https://waha.devlike.pro/docs/how-to/storages/)
- [Podman bind-mount syntax and persistence options](https://docs.podman.io/en/latest/markdown/podman-run.1.html)
- [WAHA verified environment implementation](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/config.service.ts)
- [WAHA local SQLite initialization](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/core/storage/LocalStoreCore.ts)
- [WAHA NOWEB JSON authentication files](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/core/engines/noweb/useMultiFileAuthState.ts)
- [SQLite WAL filesystem constraints](https://www.sqlite.org/wal.html)
