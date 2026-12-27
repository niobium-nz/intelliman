# Direct routing and storage

<a id="rule-storage"></a>

<!-- rule:storage -->
Keep provider-independent source identity, post and media references in Contracts. Use Niobium Table repositories for observations and progress, and Blob for images. Match the source and immutable media reference before consuming bytes. Bind Storage:ApplicationState and Storage:Media to the owning environment. Preserve the distinction between a configured watcher and active capture or polling. Keep local persistence limited to reader authentication.
<!-- /rule -->

**Implementation**  [DirectComposition.cs](../../src/Intelliman.Server/Direct/DirectComposition.cs), [SourceObservation.cs](../../src/Intelliman.Contracts/Direct/SourceObservation.cs), [MediaStorage.cs](../../src/Intelliman.Core/Direct/MediaStorage.cs)

**Checks**  [DirectTests.cs](../../tests/Intelliman.Core.Tests/DirectTests.cs), [DirectHostTests.cs](../../tests/Intelliman.Server.Tests/DirectHostTests.cs), [DurableSourceTests.cs](../../tests/Intelliman.Server.Tests/DurableSourceTests.cs), [test_edge_storage.py](../../scripts/ci/test_edge_storage.py)

[IM-107 (#13)](https://github.com/niobium-nz/intelliman/issues/13) adds an opt-in host profile for the [Direct design](../02_Implementation_Design.md). The configurations below start without contacting a provider or opening an account. [Page polling](page-polling.md) has its own explicit switch. [WhatsApp capture](reader-capture.md) has an independent switch. [Dispatch](direct-dispatch.md) has separate operator and worker settings. Leave existing PoC deployments on their own pinned images.

## Host configuration

Each deployment supplies its own settings under `Intelliman`. The default leaves `Relay:Enabled` off. See [routing compatibility](routing-configuration.md) for earlier key names. Setting it to true excludes the operator, sign-in and transport probes and rejects Preprocessor. The inactive scaffold still supports all three roles. Keep TEST and PROD endpoints, identities, queues and account files separate. An enabled Edge needs one route for each configured source and at least one route per enabled watcher. A consuming Dispatcher needs its own allowlist. An operator-only host may start unbound. Configuration IDs are case-sensitive ASCII letters, digits, dots, underscores or hyphens, up to 128 characters.

These synthetic examples illustrate the separate inputs to the same image. They contain no login settings. The host checks configuration at startup. A successful health check does not attest to storage or provider access.

### Facebook-only Edge

```json
{
  "Intelliman": {
    "Environment": "TEST",
    "Role": "Edge",
    "PipelineMode": "Direct",
    "Relay": { "Enabled": true },
    "RoutingRevision": "synthetic-v1",
    "Storage": {
      "ApplicationState": "https://exampletest.table.core.windows.net",
      "Media": "https://exampletest.blob.core.windows.net"
    },
    "Watchers": { "FacebookPage": { "Enabled": true } },
    "Routes": {
      "FacebookPage": {
        "pages": { "SourceId": "example", "NextHop": { "Kind": "Destination", "Destinations": ["north"] } }
      }
    }
  }
}
```

For an Edge reader, enable `Watchers:WhatsApp:Enabled` and define `Routes:WhatsApp` with the same shape. A source ID names one configured account and source within its provider. Keep this alias stable and retire it when that binding changes. The route key must be unique across enabled providers. Use a single destination list for fanout. Unconfigured sources fail routing. The Edge requires no sender alias or destination group addresses. Only its WhatsApp authentication may persist locally under R29.

### Dispatcher

```json
{
  "Intelliman": {
    "Environment": "TEST",
    "Role": "Dispatcher",
    "PipelineMode": "Direct",
    "Relay": { "Enabled": true },
    "Storage": { "Media": "https://exampletest.blob.core.windows.net" },
    "WhatsApp": { "AccountAlias": "sender" },
    "Destinations": { "north": { "GroupId": "100@g.us" } }
  }
}
```

The Dispatcher resolves the complete list of destination IDs against its own configuration. An unknown ID rejects the entire lookup. The deployment owner must verify actual group authorization separately. Each account keeps its own credentials.

## Wire and persistence

Unscoped v1 and account-scoped v2 dispatch commands map to `dispatchpostcommand` through the published Dapr adapter. It preserves original text or caption, timestamps, opaque post ID, optional public Facebook permalink and ordered media references. A stable job ID depends on provider, source, post and route. It carries no delivery guarantee. The producer stamps the configuration version separately. Keep the PoC fixtures isolated from this wire format.

Edge writes supported JPEG or PNG images up to 8 MiB to the pre-provisioned private `intelliman-media` container. A v1 reference holds a SHA-256 digest and MIME type. The model derives the complete name under `/direct/v1/` using the digest. This prevents arbitrary paths and signed URLs from entering the media lookup. Repeated writes replace identical bytes. The Dispatcher checks the remaining length of a seekable stream before copying it. For streams without a length it reads at most 8 MiB plus one byte, rejecting excess content before sending the image. The Dispatcher sets the same 8 MiB adapter limit, originally verified with [Niobium.File.Blob 5.0.106](https://www.nuget.org/packages/Niobium.File.Blob/5.0.106). That adapter checks the stored size before downloading and binds the download to the version it checked. It also checks the response length before buffering and caps the read. Edge writes and the application’s existing size checks are unchanged. The reader checks the digest and file signature. The size and signature checks follow the selected WAHA client and do not decode the image.

The Edge uses `SourceObservations` for provider/source and hashed post keys plus UTC observation time, and `FacebookPollProgress` for the latest completed poll per Page. GenericDomain saves use ordinary upserts. Scope tracking to a single poll or event to bound the Niobium domain cache. Concurrent updates have no cross-process ordering guarantee. Storage, queue and WhatsApp calls remain separate failure boundaries. There is no local spool. Durable profiles add a [publication outbox](publication-outbox.md) and [target ledger](durable-dispatch-coordinator.md) under separate switches.

The host uses Niobium's Azure credential chain with dedicated HTTPS service endpoints. Provision infrastructure and least-privilege access separately. No runtime creation of tables or containers is required. The [dependency record](dependency-baseline.md) describes package evidence. Run [the normal verification](build-and-run.md) for host combinations, SDK serialization and synthetic Dapr round trips. The isolated image check in `scripts/ci/check_image.sh` exercises the same Linux build across roles without provider access.

## Verified TEST image

[IM-107](https://github.com/niobium-nz/intelliman/issues/13) uses the [19 December 2026 release record](https://github.com/niobium-nz/intelliman/blob/bef77a4dd1a979f81e16ecda285fc5af3d568f96/scripts/ci/direct-release.json). [Main verification](https://github.com/niobium-nz/intelliman/actions/runs/50486530478) checked serialization, routing, host combinations and storage. [Native staging](https://github.com/niobium-nz/intelliman/actions/runs/50486530475) included a Facebook-only Edge with no reader.

The [published image inspection](https://github.com/niobium-nz/intelliman/actions/runs/50486800884) verified the registry digest and exercised the role profiles and isolated relay. The relay used synthetic sources, Azurite, local Dapr and a simulated sender. After Edge exited, three commands produced eight simulated requests across two destinations and drained the queue. The [separate client check](apphost.md#verify-the-published-waha-client-with-sender-a) confirmed receipt on a phone. Live source capture, Azure workload access and end-to-end delivery still need their own evidence.
