# Public Page polling

[IM-109 (#15)](https://github.com/niobium-nz/intelliman/issues/15) adds an optional public Page watcher to the [Direct Edge profile](direct-storage.md). The watcher uses a provider-neutral Facebook Page reader. Choose one backend when preparing a new Edge image. Existing installations can keep ScrapeCreators. It needs no WhatsApp account or Facebook user login.

## Configuration

The following illustrative fragment extends the Direct Facebook-only example under `Intelliman`. For `ScrapeCreatorsPublic`, keep the existing `intelliman-edge-<env>-pages-key` Podman secret, which staging maps to `SCRAPECREATORS_API_KEY`. For `LurkApiPublic`, create the separate `intelliman-edge-<env>-lurk-pages-key` secret, exposed only to the watcher as `LURKAPI_API_KEY`. Staging selects the secret from `Intelliman:Watchers:FacebookPage:Backend`; it never injects both keys. LurkAPI requires an image built with provider selection. The route and source aliases must match. Give each approved Page a distinct alias, its verified numeric ID and an explicit UTC start. Verify the numeric identity when setting up a source; the optional canonical URL is a human reference, not a runtime lookup. The ordinary poll and one-shot watcher both read the pinned numeric ID directly. The separate single-post preflight can still independently reconcile the selected URL and numeric ID. If a Page becomes unavailable, reconcile the source without following a different URL; to replace a Page use a new source alias so it cannot inherit old progress. Check credentials, destination authorization and the first-read boundary before enabling a deployment.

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

The polling switch defaults to off. Set `Polling.IntervalSeconds` for the watcher-wide default (1800 seconds if omitted). An individual Page can override it with `Sources.<alias>.IntervalSeconds`, as shown above. Both accept whole seconds from 1 to 86400. Existing explicit polling intervals are preserved. Changes take effect when the Edge host restarts. Each enabled Page polls independently, with one active poll per Page and its own delay after completion. A single-post trial still exits after one attempt. The Dapr publisher uses the local HTTP sidecar and the contract-derived `dispatchpostcommand` queue. A destination next hop does not use the Preprocessor. Never use an earlier PoC destination file or private operator permit to populate deployment settings.

## Poll behavior

The shared reader requests only the pinned public Page and matches each returned post author to that ID and uses the [Page timeline timestamp](https://docs.scrapecreators.com/v1/facebook/profile/posts/openapi.json). A missing timestamp excludes the post and increments a warning count. Only original text and supported photos are forwarded. A mixed post retains its explicit album after known thumbnails and link previews are removed. Unsupported attachments are counted. A post with no supported content receives an observation marked `SkippedUnsupported`. It has no publication. Failed photo reads and uncertain handoffs never get this marker. A failed photo retrieval stops the publication of that job.

Each poll starts at the public feed and follows temporary cursors. The configured `WatchStartUtc` is an inclusive publication cutoff. Older `StartUtc` settings remain readable during migration. Edge uses normal Table observations to avoid reposting known items. A batch containing only content before the start or previously completed observations can end the scan. An empty filtered batch with a continuation still advances. Check the read budget and interval against expected activity before enabling polling.

On a normal path, Edge stores images, publishes the command, records the observation and advances the completed poll in Table. Those writes are separate. An interrupted handoff can lose or duplicate a post. An incomplete poll stops that Page for manual review. Inspect the affected source, storage, queue and downstream outcome before restarting it. No automatic replay is provided. Disable polling and redeploy to stop without deleting credentials or stored content.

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

## Select one public post for a TEST trial

The normal watcher is continuous and its start time is only a lower bound. Do not aim that mode at a test group when only one post is in scope. For [IM-112 (#18)](https://github.com/niobium-nz/intelliman/issues/18), stage the `TEST pages-trial` Edge profile with one configured public Page and one approved TEST destination alias. Verify the public Page ID, exact post ID and its publication time before staging. Add `TrialPostId` to `Intelliman:Watchers:FacebookPage` in the private settings; in that profile set the source's `WatchStartUtc` to **the exact provider publication UTC**, and cap `Polling:BatchLimit` at eight. The staging command requires a reviewed Server image that implements the trial mode, then sets its explicit switch. An older pinned image cannot silently use continuous polling instead. A trial without the selected ID or an ordinary Page profile with that ID refuses to stage. Do not copy the trial profile into a normal release.

The watcher looks for just that ID, checks the Page and timestamp, transfers one to eight supported images in the provider's original order and attempts one queue publication. It neither downloads neighbouring posts' photos nor advances normal poll progress. A missing, ambiguous, mismatched or oversized selection causes no publication. An existing observation is not published again. The worker exits after the attempt; it does not wait for another poll. The setting does not authorize activation or a send, and the content at the public provider can change. Verify the sample and recipient privately in the approved window and do not restart after an uncertain outcome. If disabled or absent from a normal Page profile, the usual polling behavior applies.

For an approved **single-photo** send, use the [TEST services workflow](../../.github/workflows/azure-test-services.yml) with `operation=enable-worker-mode`, an empty `queue_run`, and the `test_page_trial` input. The ordinary worker is not safe for this test: Service Bus can redeliver the same command if WhatsApp's response or the broker acknowledgment was lost. The optional [TEST guard](../../scripts/ci/azure_page_trial.py) restricts the sender to one existing destination binding and one exact photo with its original caption. The guard writes a permanent reservation on the existing private sender share before the first provider request. It never retries after that reservation, even across a new worker replica. A reservation proves an attempt was reserved, not that WhatsApp accepted or delivered it. Do not remove the reservation to repeat an uncertain send.

Supply a JSON object with four fields: `selection` is the SHA-256 of the string `Page ID/post ID`; `caption` is the SHA-256 of the original UTF-8 caption; `photo` is the SHA-256 of the actual JPEG or PNG bytes; `expires` is the UTC expiry as integer Unix seconds. All hashes are lowercase hex. Verify the source, media count and exact private group before dispatch. Set expiry no more than 20 minutes after the workflow verifies it and leave time for the approved test and cleanup. Do not pass a group ID, credentials, caption or media in the input. Use the same JSON with `operation=disable-worker-mode` even if the deadline has expired. This restores the original guard and powers the previously stopped sender down after checking the queue. Verify the independent standby inspection. If the send is uncertain, first stop the Edge source and keep its attempt record; inspect the queue and approved receiving group without submitting the post again. If the queue prevents the ordinary standby transition, stop the exact TEST sender rather than reactivating it or discarding a message to get a green report.

### Validate the exact post before starting the sender

Run this on the stopped, prepared TEST Edge host **before** requesting worker activation. Use the standalone verifier assembly built from the reviewed checkout as [described for storage readback](#read-back-one-test-page-observation-and-its-images). Supply its SHA-256 and an operator-owned JSON file with exactly `pageUrl`, `pageId`, `postId`, and the UTC `publishedUtc` string. Do not include provider credentials or a group identifier.

```sh
python3 -I -B scripts/direct/edge/check_page_preflight.py "$STORAGE_CHECK_SHA256" < "$PRIVATE_PAGE_SELECTION"
```

This runs only the pinned application reader and its existing TEST provider key. It verifies the canonical Page, exact publication time and one original supported photo within eight batches. It retains no caption, media or signed images. The JSON result has only `captionSha256`, `photoSha256` and `contentType`; save it privately and use the two fingerprints in the approved sender guard. A raw HTTP response from the provider is not a substitute for this check. A mismatch or provider rejection leaves Edge and the sender stopped. This check has no Azure, Dapr, addressee or sender access.

After an authorized test, verify the observation and every Blob as below, verify the broker and receiving group's image and original caption independently, then return to standby using the [Edge stop procedure](edge-pod.md#activation-and-recovery). A selected ID and a successful transport request are not a phone receipt. Multi-image fixture evidence remains separate: this guarded live route authorizes one photo, not a live album or the ordinary watcher.

## Read back one TEST Page observation and its images

Use this only after a scoped TEST publication. Run the storage-only verifier on the prepared Linux Edge host with the unchanged [TEST storage projection](edge-pod.md#project-the-two-azure-identities). It starts no watcher, broker, WhatsApp session or destination. Keep the criteria file under operator control outside the repository and supply it on stdin, never in the command or tool output.

```sh
python3 -I -B scripts/direct/edge/check_storage.py page-readback "$STORAGE_CHECK_SHA256" < "$PRIVATE_PAGE_CRITERIA"
```

Build the standalone storage checker and compute `STORAGE_CHECK_SHA256` as for [reader readback](reader-capture.md#read-back-the-two-test-observations-and-image). The private JSON takes exactly `sourceAlias`, `postId`, `fromUtc`, `throughUtc`, and `media`. Use the configured logical Page source alias, the exact opaque provider publication ID, and a UTC capture window of no more than 15 minutes. The `media` array takes one to eight objects with only `sha256` and `contentType`, one per expected received image. Use the bytes actually fetched by the Page reader, not a new provider download that could yield different bytes.

The check point-reads one Page observation, rejects skipped or out-of-window records, and verifies each expected private image against a single Blob version. It performs only GET and HEAD against the TEST storage account and prints a fixed verdict. It does not prove the referenced image's position, the caption, queue settlement or receipt by a destination; verify those separately. This check does not authorize a send or a retry.
