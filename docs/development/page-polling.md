# Public Page polling

[IM-109 (#15)](https://github.com/niobium-nz/intelliman/issues/15) adds an optional public Page watcher to the [Direct Edge profile](direct-storage.md). The reader uses ScrapeCreatorsPublic. It needs no WhatsApp account or Facebook user login.

## Configuration

The following illustrative fragment extends the Direct Facebook-only example under `Intelliman`. Supply the service credential through `SCRAPECREATORS_API_KEY` outside this document. The route and source aliases must match. Give each approved Page a distinct alias, its verified numeric ID and an explicit UTC start. A canonical URL is optional. If present, its resolved Page identity must also match the configured ID. Check credentials, destination authorization and the first-read boundary before enabling a deployment.

```json
{
  "Dapr": { "PubSubName": "example-publisher" },
  "Watchers": {
    "FacebookPage": {
      "Enabled": true,
      "Backend": "ScrapeCreatorsPublic",
      "Polling": {
        "Enabled": true,
        "IntervalSeconds": 600,
        "TimeoutSeconds": 90,
        "BatchLimit": 4
      },
      "Sources": {
        "example": {
          "PageId": "125",
          "Url": "https://www.facebook.com/Example/",
          "StartUtc": "2026-12-18T00:00:00Z"
        }
      }
    }
  }
}
```

The polling switch defaults to off. An enabled watcher polls each Page independently, with one active poll per Page and a delay after completion. The Dapr publisher uses the local HTTP sidecar and the contract-derived `dispatchpostcommand` queue. Direct mode leaves Preprocessor inactive. Never use an earlier PoC destination file or private operator permit to populate deployment settings.

## Poll behavior

The shared reader verifies the active public Page, matches post authors and uses the [Page timeline timestamp](https://docs.scrapecreators.com/v1/facebook/profile/posts/openapi.json). A missing timestamp excludes the post and increments a warning count. Only original text and supported photos are forwarded. A mixed post retains its explicit album after known thumbnails and link previews are removed. Unsupported attachments are counted. A post with no supported content receives an observation marked `SkippedUnsupported`. It has no publication. Failed photo reads and uncertain handoffs never get this marker. A failed photo retrieval stops the publication of that job.

Each poll starts at the public feed and follows temporary cursors. The configured start is inclusive. Edge uses normal Table observations to avoid reposting known items. A batch containing only content before the start or previously completed observations can end the scan. An empty filtered batch with a continuation still advances. Check the read budget and interval against expected activity before enabling polling.

On a normal path, Edge stores images, publishes the command, records the observation and advances the completed poll in Table. Those writes are separate. An interrupted handoff can lose or duplicate a post. An incomplete poll stops that Page for manual review. Inspect the affected source, storage, queue and downstream outcome before restarting it. No automatic replay is provided. Disable polling and redeploy to stop without deleting credentials or stored content.

## Verification

The normal suite uses synthetic profiles, an in-memory Azure Table transport, private file doubles and a local command sink. It verifies filtered pagination, repeated polls, ordered photos, unsupported media, identity drift, incomplete albums, ambiguous publication and the hosted worker.

### Check public posts through a simulated sender

For [IM-109 (#15)](https://github.com/niobium-nz/intelliman/issues/15), [IM-110 (#16)](https://github.com/niobium-nz/intelliman/issues/16) and [IM-112 (#18)](https://github.com/niobium-nz/intelliman/issues/18), run the manual [public reader check](../../.github/workflows/page-reader-test.yml) on protected main in TEST. It uses the approved public Page and provider credential. It reads two batches and repeats the first read with a new identity check. The sample must have one to twelve eligible photos. If it exceeds the budget the check stops before any photo download. Never truncate an album to make a sample fit.

The [polling test](../../tests/Intelliman.Server.Tests/PagePollingTests.cs) records each downloaded image's type and SHA-256 against the original provider photo. Each eligible post must produce exactly one command with its original source, ID, publication time, permalink, text and ordered images. Reprocessing the same sample must produce no further commands or downloads.

The [Dispatcher test](../../tests/Intelliman.Server.Tests/DirectDispatchTests.cs) submits those commands to the application's Dapr callback in memory. A simulated supervisor records the WAHA client's requests. The check compares the text, photo bytes, media types, order and first-image caption with the verified commands. Any attempted sender network connection fails the test.

Check the sanitized totals in the job result. A text-only post accounts for one simulated request. Each photo accounts for one request, even when the post includes a caption. A largest album of one gives no live multi-photo evidence. A synthetic case checks an album and rejects two valid images in reverse order.

The workflow uses in-memory Table and file services and a simulated queue handoff. It cannot demonstrate Azure access, broker settlement or WhatsApp delivery. Keep the actual workload and phone checks separate.
