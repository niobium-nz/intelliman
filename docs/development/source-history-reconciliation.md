# IM-115 / #21: bounded source history reconciliation foundation

<a id="rule-source-history"></a>

<!-- rule:source-history -->
Run each bounded history command only in the owning durable Edge profile with matching environment, configured alias and authorized UTC interval. Keep the Page and WhatsApp opt-ins separate. WhatsApp requires the optional history build and verified reader. Reuse durable source identity and retain explicit coverage gaps. Do not infer completeness from an empty page or advance ordinary live progress from a partial scan.
<!-- /rule -->

**Implementation**  [PageHistoryCommand.cs](../../src/Intelliman.Server/Direct/PageHistoryCommand.cs), [WhatsAppHistoryCommand.cs](../../src/Intelliman.Server/Direct/WhatsAppHistoryCommand.cs), [HistoryReconciliation.cs](../../src/Intelliman.Core/Direct/HistoryReconciliation.cs)

**Checks**  [HistoryReconciliationTests.cs](../../tests/Intelliman.Core.Tests/HistoryReconciliationTests.cs), [WhatsAppHistoryRecoveryTests.cs](../../tests/Intelliman.Core.Tests/WhatsAppHistoryRecoveryTests.cs), [PageHistoryCommandTests.cs](../../tests/Intelliman.Server.Tests/PageHistoryCommandTests.cs), [ReaderHistoryCompositionTests.cs](../../tests/Intelliman.Server.Tests/ReaderHistoryCompositionTests.cs)

The [Page outage fixture](../../tests/Intelliman.Server.Tests/PageDurableCaptureFailureTests.cs) uses fictional feed, storage and queue responses for [#19](https://github.com/niobium-nz/intelliman/issues/19) and [#21](https://github.com/niobium-nz/intelliman/issues/21). After a failed poll, a separate host scans across two pages. It skips known posts, captures a missed post and records the gap left by a missing photo. The watermark stays at the start of the window. After a lost queue acknowledgement, a third host retries the same job with the original payload. This test leaves actual feed retention and delivery unverified.

## Current command boundaries

The [entry point](../../src/Intelliman.Server/Program.cs) runs a bounded command under a private lock and exits before opening a listener. Both parsers accept the matching hosted TEST or PROD label, a source alias, UTC start and end, one to eight pages and one to 120 seconds. The [staging script](../../scripts/direct/edge/stage_edge.py) still limits durable Edge opt-ins to TEST.

| Command | Required configuration in the owning Edge | Maximum scope |
| --- | --- | --- |
| `--recover-page-history` | Publication outbox, Page polling and `Relay:HistoryRecovery:Enabled` | 1,000 items |
| `--recover-whatsapp-history` | Publication outbox, active reader capture, optional history build and `Relay:HistoryRecovery:WhatsAppEnabled` | 200 items in 24 hours |

The following audit records the initial synthetic foundation and a later TEST procedure. The [retained-history staging proof](whatsapp-history-staging-proof.md) covers the separate reader adapter. Neither command starts periodic polling or a listener.

## Verified capability audit (not live evidence)

**Public Facebook Page.** The original
Niobium.SNS.Facebook 5.0.115 nuspec pins
[ae839114](https://github.com/niobium-nz/Niobium/blob/ae839114fbda52f938664608589fcafb6d101d24/Niobium.SNS.Facebook/IFacebookPageReader.cs).
Its provider-neutral contract exposes `ReadByIdAsync` for the existing pinned
numeric Page ID, `FacebookPostBatch` containing posts, `HasMore` and
`UnverifiedTimes`, and the existing photo-download function. Each fresh
enumeration starts without a provider cursor. This does not expose a durable
cursor, a guaranteed retention horizon or historical completeness. Use the
same configured backend, normalized outer publication ID, and source alias as
the live path; don't assume ID equality across provider changes. A terminal
batch can mean the end of the available provider feed, not that deleted,
unavailable, unverified or filtered posts never existed. Unknown times remain
unknown rather than being assigned the polling time.

The current [Page poller](../../src/Intelliman.Core/Direct/PagePoller.cs) advances
its normal completion checkpoint when a batch ends or crosses its existing
known-content boundary. That timestamp is not evidence of historical coverage
and must not seed a proven reconciliation watermark. The new
`PageHistoryReader` reuses the published reader and `ImageWriter`, freezes
eligible normalized content through a durable capture delegate, and never
marks provider-retained coverage verified solely from HasMore=false.
It does no Page identity lookup, does not request another page after the
application budget is reached, and downloads media only for an eligible
previously unknown post. The API may still fetch more results internally than
the application processes. No provider calls take place unless the new reader
is explicitly invoked by a later scoped workflow.

**WhatsApp NOWEB.** The checked vendor source at
[985aa2de](https://github.com/devlikeapro/waha/tree/985aa2de9cadd2eb9320418b669da98ed69fba30)
for NOWEB 2026.11.1 exposes
[GET chat messages](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/api/chats.controller.ts)
with the session and exact chat path, inclusive epoch-second timestamp filters,
from-me filter, offset/limit, sort and media-download options. The similarly
named POST messages/read operation changes read state and is not a history
scan. The NOWEB conversion
[uses the serialized message ID and live message shape](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/core/engines/noweb/session.noweb.core.ts)
in its GET result. History and live identity equality still needs exact TEST
evidence, including alternate group addressing, filtering rules and media
visibility. The vendor result is filtered after conversion, so a short response
is not inherently an exhausted stable listing.

Current store-disabled runtime selects
[NowebInMemoryStore](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/core/engines/noweb/store/NowebInMemoryStore.ts):
it can list messages actually retained in memory with filters/pagination but
individual lookup is unsupported there. It loads all stored messages for the
chat internally before filter/pagination, so an API response limit is not a
server memory bound. Its memory store processes live append/notify and some
history-sync events, ignores ON_DEMAND sync, can clear data on a latest sync,
and is not durable across process restart. Full history sync defaults off;
turning on the persistent/full-sync Store would alter the accepted auth-only
local storage boundary. Do not silently enable it or copy unrelated messages
into local durable storage. Offset pagination can shift even inside a fixed
time window as late messages arrive. Neither an empty response nor a short
page proves coverage. This implementation must use only a deliberately
selected source chat and actual reader role, no account activation or broad
history listing by default.

The installed Niobium.WhatsApp.Waha 5.0.104 nuspec pins
[93e03eac](https://github.com/niobium-nz/Niobium/blob/93e03eac1fe916a8d92d3b5787780ddb4f5eb9f1/Niobium.WhatsApp.Waha/WahaReader.cs).
Its WahaReader validates an authenticated live envelope's event, default
session, expected group, inbound flag and timestamp, and binds valid photo
metadata/downloads to that reader. It has no supported GET history method or
explicit result normalization API. No fake live webhook, invented provider
history API, alternate media download or new package is implemented here.
The generic reconciler exercises synthetic history from the WhatsApp source
identity only. A real history adapter requires a later reviewed shared-package
extension or demonstrated existing capability; recover only supported
ordinary messages, not view-once/group-status/outbound content, and verify
the same opaque IDs and original image bytes. If image metadata remains but
bytes are absent, retain unresolved evidence. Do not downgrade the post to a
caption-only forwarding to manufacture a successful recovery.

## Window, identity and persistence semantics

- Require a deliberate configured WatchStartUtc and a fixed half-open UTC
  interval [FromUtc, ThroughUtc). Never forward older available history, and
  never include the endpoint of one interval twice. Reject future intervals.
  WhatsApp inclusive provider filters can be wider than the application
  interval; apply exact local membership before attempting capture.
- Bound provider page requests, processed entries, and scan elapsed time;
  an oversized page is not permission to exceed the item budget. Count all
  inspected items including known and out-of-window ones. The published Page
  reader owns ephemeral cursors and detects provider pagination errors; the
  generic scanner can also detect repeated cursors when explicitly provided.
  Never persist credentials, raw cursors or provider content in coverage rows.
- Knownness must point-read the existing source observation or durable outbox
  intent using exactly SourceObservation.Identity(source, providerPostId).
  An existing durable live post is not recovered again. Each scan suppresses
  same-ID repeats; conflicting timestamps are unresolved. Do not use matching
  caption/image or a provider URL as post identity. The persistence delegate
  must acknowledge durable state, not just a queue send or volatile object.
- The new [coverage/watermark models](../../src/Intelliman.Contracts/Direct/SourceHistoryCoverage.cs)
  use source partition and attempt row, versioned primitive counters/flags,
  requested UTC bounds and completion timestamp. Missing media, unknown time,
  failed/uncertain persistence, budget exhaustion, source mismatch, repeated
  or incomplete pagination and absent provider coverage evidence remain visible
  over the conservative requested interval. An attempt may recover eligible
  known-visible posts even when its whole interval remains unresolved.
- The separate watermark denotes **verified retained-window coverage only**
  (not delivery, provider completeness for deleted posts, or account activity).
  It starts at the explicit configured start; only contiguous or overlapping
  evidence with a verified retained window and zero unresolved flags/items
  advances it. Normal available-list termination never grants that proof.
  Future adapters must establish a verified capability before setting that flag;
  the current Page projection never sets it. A scheduler may plan later bounded
  intervals from recorded attempt rows, but must preserve unresolved older
  intervals and must not label those attempted intervals as verified coverage.
  No automatic broad backfill or infinite repeat of the first unknown window.
- Persist the attempt to its own Table before any conditional watermark
  update using actual ETag. Failures to persist attempt evidence must be
  reported, not logged as a durable recovery claim. Use environment-specific
  Table provisioning and resource-scoped access; no Azure/Blob/provider changes
  are included here.

## Offline evidence and remaining work

The [Core fixtures](../../tests/Intelliman.Core.Tests/HistoryReconciliationTests.cs)
exercise the same source/post identity for live and replay, bounded pagination,
duplicates, end-exclusive cutoffs, unseen interval and corrupt/missing media
classification, and a synthetic provider-neutral Page source. They do not read
source history or prove retained results from a real account. The contracts and
Core build passed alongside the preexisting Direct tests using SDK 10.0.405 and
locked existing package cache. The actual scope still requires persistence and
conditional watermark mapping tests, disabled-by-default source-specific
selection/activation and deliberate retry scheduling, a reviewed WhatsApp
history API adapter (if the selected engine can support it within the agreed
storage model), and controlled TEST gaps checked against known private posts
without introducing new recipients. No automatic source edits/deletions,
unlimited history, or offline capture guarantee is provided.

## Staged durable coverage and explicit Page recovery

The coverage attempt and watermark now have a narrow conditional Niobium Table
adapter. A first-write ambiguity requires exact immutable attempt readback
before any watermark can advance. Wrong source/watch start, conflicting
attempt payload, noncontiguous coverage, unverified provider window and
missing media cannot advance the watermark. A competing watermark write is
read back and re-evaluated with a bounded retry; never regress or replace an
existing watermark with a different watch start.

The explicit bounded Page recovery service reuses the selected provider-neutral
reader, normal SourceTracking keys and exact routing, and durably captures the
original to the same publication outbox. It registers only behind
`Intelliman:Relay:HistoryRecovery:Enabled` with the opt-in durable Page source,
and does not register a timer or public route. This introduces no automatic
paid history calls. Future private operator/scheduling work must deliberately
choose the interval and request budgets rather than replay the entire Page.
Two real pinned SDK synthetic tests cover accepted-but-lost evidence write,
repeat evidence, conflicting receipt and verified-vs-gap watermark behavior.
Still required: actual scoped Table provisioning, controlled source outage and
history capability validation, and hosted TEST on the integrated release.

## Explicit private TEST Page gap recovery

The Page gap adapter now has an explicit, one-shot command inside the existing
private Edge Server container. It uses the existing authenticated container
operator path, selected source alias, stored numeric Page ID and normal route;
it starts neither hosted watchers nor a web listener, requires no new operator
key, accepts no raw Page/post/recipient ID and is disabled unless the existing
`Intelliman:Relay:HistoryRecovery:Enabled` and publication outbox are enabled.
The history command now uses the same admitted role/capability path in both
hosted scopes. Its explicit TEST or PROD argument must match the owning
runtime's configured custody label exactly; LOCAL, mismatch, disabled
history and wrong role cannot scan. The existing historical
`HistoryRecoveryTestState.bicep` was used for TEST verification only;
common environment-local infrastructure/roles remain tracked in #185.
Do not enable a new PROD account/source/recovery or perform paid polls
merely because the source is common. This is not an automatic extra poll.

From the authorized **existing opted-in Edge** container, use the following form
with the configured alias and exact past half-open UTC interval; this fictional
example must be replaced with the intended window:

```
dotnet Intelliman.Server.dll --recover-page-history TEST page-alias 2026-01-01T00:00:00Z 2026-01-01T00:05:00Z 2 100 15
```

Arguments after the cutoff: maximum provider pages (1–8), maximum inspected
items (1–1000), scan seconds (1–120), additionally within current configured
polling page and time bounds. Concurrent command invocations in one container
are refused. On success it outputs counts and immutable attempt ID, not post
contents or provider IDs. A code of 4 reports persisted but unresolved coverage
(the current Page provider does not certify retained-history completeness); 0
requires verified complete retained coverage; 2 means preflight rejection; 3
means incomplete/unknown outcome. Inspect durable attempt and outbox records
after 3; do not blindly repeat an uncertain operation. Captures share the
normal publication identity and next-hop selection. Direct captures leave the
normal durable publication due state for cloud recovery; Queue next-hop
captures use the existing typed preprocessor input. A missing/unsupported
attachment is unresolved rather than a recovered caption-only post. Known
records are not reread/downloaded, and normal Direct poll behavior is unchanged.
