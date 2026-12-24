# IM-115 / #21: explicit retained NOWEB text recovery candidate

This source-only draft is based on Intelliman combined
[2c7eb53](https://github.com/niobium-nz/intelliman/commit/2c7eb53ee91cbc7da0b5b1db509aa35311932658)
and independently staged shared Niobium source
[887b37b](https://github.com/niobium-nz/Niobium/commit/887b37b060b7c4c0bacb62d4d8dfbf15c3ab4c60).
Do not merge the shared candidate into pending package PR #23 or change a
published package pin on this evidence. No actual account, group, history
content, provider, Azure or queue operation was accessed.

## Boundaries and actual source behavior

See [shared verified capability and limitations](https://github.com/niobium-nz/Niobium/blob/887b37b060b7c4c0bacb62d4d8dfbf15c3ab4c60/docs/development/waha-retained-history.md)
for pinned NOWEB 2026.11.1 source references. Its API can list currently retained
in-memory ordinary messages and converts history with the same normal
message ID and timestamp as live events. It does not guarantee history
retention, stable listing, exact completeness, or an upstream backfill.
Provider internals load all retained group rows before filter/pagination,
short/empty response can reflect conversion filtering, and offset shifts
are possible even in a fixed time window. ON_DEMAND sync is ignored by the
memory store; restart or newer history sync can clear its rows. No full-sync,
new persistent store, per-message lookup or fake live webhook is used.

The read-only shared candidate checks the actual named/default owning account
fingerprint before and after each exact group/time GET, and uses both top
normalized and underlying raw message identity/direction. Media download is
false, including quoted media. Ordinary unwrapped verified text is eligible.
A photo with media unavailable remains unresolved, not a caption-only post.
Unknown row shape remains unresolved, view-once/group status/disappearing
wrappers are unsupported. No unsupported row is recorded as a durable skip
merely because history could not recover it.

The existing explicit `HistoryRecovery:Enabled` Page flag is unchanged.
New WhatsApp opt-in `Intelliman:Relay:HistoryRecovery:WhatsAppEnabled` is TEST
only, requires existing reader capture + durable publication outbox and a
reviewed optional source/package build (`NiobiumWahaHistory=true`). Each
explicitly chosen source in the owning reader configuration must set
`Watchers:WhatsApp:Sources:<logical-source>:HistoryRecovery:Enabled=true`
and a deliberate UTC `WatchStartUtc`; protected
`Watchers:WhatsApp:Runtime:AccountFingerprint` must come from the existing
owner-selected reader identity projection, not an invented identity. Other
accounts/sources are not read. Legacy/default host has no history registration.
This enables a callable DI service and explicit private container command, no auto-scan, public HTTP path,
scheduled replay, session start, or extra provider call. The caller must
explicitly supply the configured source and a fixed half-open watch interval.
Limits: at most 24-hour requested interval, 8 pages / 200 raw offset, 25 per
request, 200 inspected and two minutes elapsed, bounded shared response bytes.
Even empty pages continue within the chosen finite budget. Attempt records
never assert verified retained-window coverage or advance a watermark.
No durable cursor; every deliberate scan starts from offset zero.

Recovery uses current source routing and the same source/post ID as live
SourceTracking, durably captures original normalized text into existing
PublicationOutbox or selected PreprocessSourceOutbox. No immediate queue send.
Existing live images/unsupported observations remain in their original path.
Durable coverage uses existing conditional history attempt and watermark
repository, not a new auth or message store.

## Related #20 exact-identity candidate, separate and not enabled

The distinct `ScopedWahaTargetHistory` implements ITargetHistory but is not
registered. The current `UnavailableWahaTargetHistory` stays unchanged for
the pending runtime. Only an already-known provider receipt digest for one
exact FrozenTarget/current account/group binding and durable reserved history
claim can even call the shared proof. Validate current claim/index/ETag before
the read and require unchanged row/version afterward. The shared query returns
a numeric inspected count and matches exactly the prior NOWEB-v1 provider
identity digest from an outbound raw key/time/direction; no body comparison,
unknown receipt inference, other groups or auto-retry. Empty/no match is
inconclusive, never proof of failed delivery. Pending accepted direct evidence
is handled by the existing coordinator, not this history proof. The present
private sender supervisor denies the required history and me GET paths.
Do not bypass that boundary or widen normal sender operations. A separate
reviewed supervisor capability with current account/allowed-group proof is
necessary for actual #20 history; no such activation or change is in this draft.

## Offline evidence

SDK 10.0.405 Release build 0 warnings/errors; shared source tests 7/7 (4 new
history/identity/role fixtures, 3 existing receipt regression tests). Intelliman
Core history filter 14/14. Combined Server history filter 6/6: actual private
source/route composition, original live signed fixture deduplicated through
the same durable source identity, extra retained text durably captured but not
sent, missing photo unresolved, unchanged coverage watermark; exact target
claim recheck and deliberate scope registration; previous coverage storage
fixtures. No live use. Full retained-photo recovery remains unsupported
because list retrieval with download=true can fetch and persist quoted media
before eligibility, and store-disabled point lookups are unavailable. A future
provider capability could allow exact target-media retrieval only after
verified scope, or an owner-selected controlled temporary separate history
mechanism under the project's local-storage decision. Do not silently switch
store/full-sync or assert outage coverage.

Before controlled TEST, review and pin the actual shared adapter, configure
the existing owner-selected reader fingerprint and one explicit source watch
boundary, and select a bounded known fictional-text outage window with no new
recipient. Validate real matching serialized IDs, no extra sends and honest
unresolved media/coverage. Activation and any provider/provider-stored-history
scope remain separate.

Selective merge: new WhatsAppHistoryRecovery.cs, WhatsAppHistoryRegistration.cs,
ScopedWahaTargetHistory.cs and three test files. Existing Directory.Build.props
adds only optional history compile constant; HistoryReconciliation.cs adds
Unverified outcome -> ConflictingEvidence; DirectComposition.cs registers
history coverage when either selected history path enabled and checks
durable TEST reader; ReaderCapture.cs adds explicit registration after
existing reader. Preserve current parent composition/receipt package graph.
Do not copy scratch restored locks, binaries or generated artifacts.


## Explicit TEST operator command (source candidate)

Inside the existing opted-in reader container only, use the same private
container exec authority as the Page history command:

`dotnet Intelliman.Server.dll --recover-whatsapp-history TEST <source-alias> <from-UTC> <through-UTC> <max-pages> <max-items> <seconds>`

Dates have exact form YYYY-MM-DDTHH:MM:SSZ. Example bounds are 1 page,
25 items, 60 seconds. The command never starts the web host, listener or
WAHA, and obtains the existing selected account and source from DI rather
than taking these as arbitrary command arguments. The runtime must already
be Working on the exact saved identity; no command-side start is performed.
A local exclusive lock prevents concurrently executing these private
commands, distinct from normal live capture; ordinary outbox conditional
custody deduplicates live and retained event IDs. Output is an aggregate
receipt, never source group/account/message/body. Exit 4 denotes persisted
but unresolved coverage, 2 preflight rejection, 3 incomplete/unknown
outcome, 0 reserved for actually verified full coverage. There is no such
proof with this provider. The existing supervisor/guard's ordinary history
GET restriction remains; this command needs a separately verified
role-local read-only transport admission before an actual scan.
Do not enable it in the deployed release.

The standalone Node `target-history-claim-fixture.cjs` adds only an
independent source candidate for a single exact outbound query. It is not
an HTTP endpoint or part of any released guard/worker. It requires a trusted
current immutable durable claim reader and selected mount proof injected by
its caller, rejects changed ETag or linked account, fixed inclusive seconds,
single exact fromMe=true bounded offset-zero query with no media, denies
other methods and destinations, and strips all body/attachment fields.
Its identity projection currently omits participant-specific identity rows
unless no participant exists; those cannot yield exact verification. This
is not a substitute for the C# transport's identity/status handshake.
The existing sender supervisor does not own the authoritative Target
Delivery Table/claim nor have a trusted handoff for a currently reserved
history claim. Do not wire this fixture to caller-supplied request/header JSON
or expand the existing guard allowlist. Actual integration requires an
independently verified private claim bridge, selected binding proof and the
existing runtime account checks; remain disabled until then.

Private combined server build: zero warnings/errors, six filtered real
composition/storage/claim tests passed, including invocation through the
private command's RunAsync with an held lock rejection and durable retained
text outcome (exit 4); no live calls. Three standalone Node claim fixture
tests passed. These are offline fictional fixtures.
