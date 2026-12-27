# Public Page polling

<a id="rule-page"></a>

<!-- rule:page -->
Select one backend per public Page watcher, ScrapeCreatorsPublic or LurkApiPublic. Inject only its key. Pin a verified numeric Page identity, a distinct alias and an inclusive UTC publication cutoff. Accept only Page-authored content. Keep progress across restarts. Require separate approval for provider or source changes. Reject historical TrialPostId and enabled trial profiles. Leave WAHA out of a Page-only Edge.
<!-- /rule -->

**Implementation**  [PagePolling.cs](../../src/Intelliman.Server/Direct/PagePolling.cs), [PagePoller.cs](../../src/Intelliman.Core/Direct/PagePoller.cs)

**Checks**  [PagePollingTests.cs](../../tests/Intelliman.Server.Tests/PagePollingTests.cs), [PageDurableCaptureFailureTests.cs](../../tests/Intelliman.Server.Tests/PageDurableCaptureFailureTests.cs), [test_edge_page_preflight.py](../../scripts/ci/test_edge_page_preflight.py)

[IM-109 (#15)](https://github.com/niobium-nz/intelliman/issues/15) adds an optional public Page watcher to the [Direct Edge profile](direct-storage.md). The watcher uses a provider-neutral Facebook Page reader. Choose one backend when preparing a new Edge image. Existing installations can keep ScrapeCreators. It needs no WhatsApp account or Facebook user login.

## Configuration

The following illustrative fragment extends the Direct Facebook-only example under `Intelliman`. For `ScrapeCreatorsPublic`, keep the existing `intelliman-edge-<env>-pages-key` Podman secret, which staging maps to `SCRAPECREATORS_API_KEY`. For `LurkApiPublic`, create the separate `intelliman-edge-<env>-lurk-pages-key` secret, exposed only to the watcher as `LURKAPI_API_KEY`. Staging selects the secret from `Intelliman:Watchers:FacebookPage:Backend`; it never injects both keys. LurkAPI requires an image built with provider selection. The route and source aliases must match. Give each approved Page a distinct alias, its verified numeric ID and an explicit UTC start. Verify the numeric identity when setting up a source; the optional canonical URL is a human reference, not a runtime lookup. The ordinary poll reads the pinned numeric ID directly. Initial identity reconciliation is separate from the continuous runtime. If a Page becomes unavailable, reconcile the source without following a different URL; to replace a Page use a new source alias so it cannot inherit old progress. Check credentials, destination authorization and the first-read boundary before enabling a deployment.

```json
{
  "RoutingRevision": "r1",
  "Dapr": { "PubSubName": "example-publisher" },
  "Routes": {
    "FacebookPage": {
      "updates": { "SourceId": "example", "NextHop": { "Kind": "Destination", "Destinations": ["north"] } }
    }
  },
  "Watchers": {
    "FacebookPage": {
      "Enabled": true,
      "Backend": "ScrapeCreatorsPublic",
      "Polling": {
        "Enabled": true,
        "IntervalSeconds": 1800,
        "TimeoutSeconds": 90,
        "BatchLimit": 4
      },
      "Sources": {
        "example": {
          "PageId": "125",
          "Url": "https://www.facebook.com/Example/",
          "WatchStartUtc": "2026-12-18T00:00:00Z",
          "IntervalSeconds": 3600
        }
      }
    }
  }
}
```

The polling switch defaults to off. Set `Polling.IntervalSeconds` for the watcher-wide default (1800 seconds if omitted). An individual Page can override it with `Sources.<alias>.IntervalSeconds`, as shown above. Both accept whole seconds from 1 to 86400. Existing explicit polling intervals are preserved. Changes take effect when the Edge host restarts. Each enabled Page polls independently, with one active poll per Page and its own delay after completion. The watcher polls continuously. Startup rejects the [retired one-post trial](#select-one-public-post-for-a-test-trial) settings, including any `TrialPostId` or an enabled, malformed or nested `TrialEnabled`. Explicit false remains compatible. Never start continuous polling under a single-sample approval. The Dapr publisher uses the local HTTP sidecar and the contract-derived `dispatchpostcommand` queue. A destination next hop does not use the Preprocessor. Never use an earlier PoC destination file or private operator permit to populate deployment settings.

## Poll behavior

The shared reader requests only the pinned public Page and matches each returned post author to that ID and uses the [Page timeline timestamp](https://docs.scrapecreators.com/v1/facebook/profile/posts/openapi.json). A missing timestamp excludes the post and increments a warning count. Only original text and supported photos are forwarded. A mixed post retains its explicit album after known thumbnails and link previews are removed. Unsupported attachments are counted. A post with no supported content receives an observation marked `SkippedUnsupported`. It has no publication. Failed photo reads and uncertain handoffs never get this marker. A failed photo retrieval stops the publication of that job.

Each poll starts at the public feed and follows temporary cursors. The configured `WatchStartUtc` is an inclusive publication cutoff. Older `StartUtc` settings remain readable during migration. Edge uses normal Table observations to avoid reposting known items. A batch containing only content before the start or previously completed observations can end the scan. An empty filtered batch with a continuation still advances. Check the read budget and interval against expected activity before enabling polling.

On a normal path, Edge stores images, publishes the command, records the observation and advances the completed poll in Table. Those writes are separate. An interrupted handoff can lose or duplicate a post. An incomplete poll stops that Page for manual review. Inspect the affected source, storage, queue and downstream outcome before restarting it. The base path has no automatic replay. Under [durable capture](publication-outbox.md), inspect the persisted intent and [cloud recovery](publication-recovery-runtime.md) before considering a bounded [history scan](source-history-reconciliation.md). Disable polling and redeploy to stop without deleting credentials or stored content.

## Evaluate alternative providers

The [Meta PPCA evaluation](meta-ppca-evaluation.md) describes a separate read-only proof. An approved Graph read would not itself authorize forwarding Graph content to WhatsApp. The [LurkAPI comparison](lurkapi-compatibility.md) explains why the matching endpoint paths still require a separate parser. Provider selection changes only the reader, not the route, Page identity or stored checkpoint. Before changing an active route, compare a bounded no-send sample of Page IDs, outer post IDs and timestamps, captions and ordered photos. Do not clear saved history to test a switch. Existing ScrapeCreators opaque IDs or differently represented posts may need reconciliation; the offline fixture only verifies matching Facebook post IDs. The standalone TEST Page preflight accepts `--lurkapi` after the assembly path to use only the chosen LurkAPI key.

## Verification

The normal suite uses synthetic profiles, an in-memory Azure Table transport, private file doubles and a local command sink. It verifies filtered pagination, repeated polls, ordered photos, unsupported media, identity drift, incomplete albums, ambiguous publication and the hosted worker.

### Check public posts through a simulated sender

For [IM-109 (#15)](https://github.com/niobium-nz/intelliman/issues/15), [IM-110 (#16)](https://github.com/niobium-nz/intelliman/issues/16) and [IM-112 (#18)](https://github.com/niobium-nz/intelliman/issues/18), run the manual [public reader check](../../.github/workflows/page-reader-test.yml) on protected main in TEST. It uses the approved public Page and provider credential. It reads two batches and repeats the first read with a new identity check. The first batch and its fresh read must overlap on at least one supported post.

The [polling test](../../tests/Intelliman.Server.Tests/PagePollingTests.cs) uses the oldest eligible publication time in the initial pair as its inclusive start. Across both reads, distinct eligible posts at or after that start must have one to twelve photos in total. A repeated ID with a changed publication time, photo count or eligibility fails the check. These checks run before any photo download. Never truncate an album to fit the budget.

The first Edge host processes the initial pair. A new Edge host reads the saved checkpoint and processes the fresh first batch. Only the final cursor of each sample is clipped. The test checks that the second checkpoint advances, known IDs produce no more downloads or commands, and each new eligible ID produces one command. It compares the original source, ID, publication time, permalink, text and the type and SHA-256 of each image in order. It checks the first observation of each ID. Edits to previously seen posts are outside the relay scope.

The Niobium publisher serializes the command. An in-memory HTTP handler captures its JSON, publisher component and topic. The [Dispatcher test](../../tests/Intelliman.Server.Tests/DirectDispatchTests.cs) uses all three in the application's Dapr callback. An unexpected component or topic must produce `RETRY` without contacting the simulated supervisor. A simulated supervisor checks the WAHA client's text, photo bytes, media types, order and first-image caption. The publisher and sender transports cannot make network connections.

Check the sanitized totals in the job result. The initial scan uses two batches. Post and photo totals cover unique eligible IDs across both scans. Unverified publication times count occurrences across all three batch reads. `repeatKnown` counts known observations in the fresh batch, including previously skipped unsupported posts. `repeatPublished` counts new commands from that batch. A text-only post accounts for one simulated request. Each photo accounts for one request, even when the post includes a caption.

A largest album of one gives no live multi-photo evidence. Synthetic cases cover an unchanged album, a moving feed, conflicting photo counts and reversed image order. The recent-post check uses in-memory Table and file services and a simulated queue handoff. It cannot demonstrate Azure access, broker settlement or WhatsApp delivery. Keep the actual workload and phone checks separate.

### Check a complete public album through Blob storage

For [IM-109 (#15)](https://github.com/niobium-nz/intelliman/issues/15), select `sample=album` in the same protected [TEST workflow](../../.github/workflows/page-reader-test.yml). The default `recent` check above remains separate. Check the available provider budget first. The album check makes one profile lookup and at most eight post requests. Its HTTP/1.1 transport uses explicit empty request bodies to prevent transparent replay after a lost response. It stops at the first Page-authored publication with at least two supported photos. Only that album is downloaded. More than twelve photos, an incomplete download or fewer than two distinct image digests fails the check. A missing album in the sample leaves the live check open. Never re-run a failed attempt automatically.

The [runner](../../scripts/ci/check_page_album.sh) first uses a network-disabled fixture with the pinned Server image. The live process receives the provider key through standard input. The [guest](../../scripts/direct/local/album-guest.sh) uses the image's application assemblies and disposable TLS Azurite on its own loopback. The provider and CDN require outbound access during this step. The job has no Azure login, live destination or WhatsApp session.

The [test](../../tests/Intelliman.Server.Tests/PagePollingTests.cs) feeds one complete publication to the poller with its publication time as the inclusive start. The application writes each photo through Niobium.File.Blob. An independent read-only client verifies every referenced Blob. A simulated queue and the real Dispatcher callback check the original text, ordered image digests and caption on the first image only. The receipt counts photo positions and simulated requests separately from distinct verified Blob names. Different photo URLs can yield identical bytes, which share one Blob while preserving every position. The caption flag indicates whether the source had text. Do not retain content, URLs, provider responses or private inputs. This test uses an emulated Blob service and in-memory Table state. The [Azure TEST storage check](edge-pod.md#verify-page-progress-and-an-album-in-test-storage) covers the cloud storage permissions separately. Neither check proves end-to-end delivery.

<a id="select-one-public-post-for-a-test-trial"></a>

## Retired one-post TEST trial

The older one-post live rehearsal used an explicitly bounded TEST-only
`pages-trial` profile, a verified Page/post/time and independent sender
reservation. Its accepted evidence and [historical pinned instructions](https://github.com/niobium-nz/intelliman/blob/b57acb6b8a52b6abdb5253619b60592f58c74e86/docs/development/page-polling.md#select-one-public-post-for-a-test-trial) remain in Git history. The historical sender trial control-plane input remains separately protected and is outside this Edge/product retirement; do not invoke it for a new trial or assume its compatibility. The supported current Edge refuses the old profile. Do not rerun an uncertain historical delivery. Any legacy sender-lane retirement must separately preserve exact stopped recovery.

The current product provides the same continuous watcher and configuration
schema in TEST and PROD. `TrialPostId`, enabled, malformed or nested legacy
`TrialEnabled` settings, and `pages-trial` staging are refused across both
scopes; explicit legacy false remains accepted. A new image no longer
advertises the historical live one-post capability. The old explicitly
invoked one-shot `PagePoller` remains exercised by the isolated fictional
provider/storage/queue fixture, without registering or starting a background
watcher. This preserves its exact post selection, original ordered media,
deduplication and no-checkpoint-advance evidence without a separate deployed
TEST product mode.

Do not use a continuous watcher when only one sample is authorized. Any
new live TEST acceptance must explicitly authorize the normal product source,
actual destination, watch start, observation interval and stop/readback;
never turn an old bounded trial into a continuous relay implicitly. The
current owner route editor contains only normal Page-level settings.

## Read back one TEST Page observation and its images

Use this only after a scoped TEST publication. Run the storage-only verifier on the prepared Linux Edge host with the unchanged [TEST storage projection](edge-pod.md#project-the-two-azure-identities). It starts no watcher, broker, WhatsApp session or destination. Keep the criteria file under operator control outside the repository and supply it on stdin, never in the command or tool output.

```sh
python3 -I -B scripts/direct/edge/check_storage.py page-readback "$STORAGE_CHECK_SHA256" < "$PRIVATE_PAGE_CRITERIA"
```

Build the standalone storage checker and compute `STORAGE_CHECK_SHA256` as for [reader readback](reader-capture.md#read-back-the-two-test-observations-and-image). The private JSON takes exactly `sourceAlias`, `postId`, `fromUtc`, `throughUtc`, and `media`. Use the configured logical Page source alias, the exact opaque provider publication ID, and a UTC capture window of no more than 15 minutes. The `media` array takes one to eight objects with only `sha256` and `contentType`, one per expected received image. Use the bytes actually fetched by the Page reader, not a new provider download that could yield different bytes.

The check point-reads one Page observation, rejects skipped or out-of-window records, and verifies each expected private image against a single Blob version. It performs only GET and HEAD against the TEST storage account and prints a fixed verdict. It does not prove the referenced image's position, the caption, queue settlement or receipt by a destination; verify those separately. This check does not authorize a send or a retry.
