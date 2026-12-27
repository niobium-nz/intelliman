# IM-115 / #21: explicit retained NOWEB text recovery candidate

> **Historical record.** [Reconcile bounded Page and WhatsApp history](source-history-reconciliation.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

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

## Related #20 exact-identity candidate: private named-worker bridge (default off)

The distinct `ScopedWahaTargetHistory` implements ITargetHistory only when
the isolated TEST durable Dispatcher opts in. Otherwise the existing
`UnavailableWahaTargetHistory` remains unchanged. The existing coordinator
owns the affirmative conditional-write reservation; a lost CAS response
never authorizes a probe. The adapter reads the exact frozen target row,
checks selected account and configured destination binding digest, exact
operation index, known provider receipt digest and reserved Inconclusive
history marker/ETag, then repeats exact snapshot and ETag checks after the
proof. An unknown provider ID is not queried. This is a narrowly scoped
attempt to reconcile exact accepted identity; absence is inconclusive,
not proof of failure or permission to suppress a retry.

Do not call the ordinary shared WAHA target-history transport on this
sender supervisor: its ordinary version/status GET handler calls start().
The new `catalog-target-history.cjs` intercepts exactly one private
history proof endpoint only for the existing named worker, with the
existing supervisor X-Api-Key, without starting the runtime or permitting
generic GET /me /history or any new POST/membership path. It refuses if
not already ready, checks existing exclusive auth mount and actual named
Working account fingerprint both before and after the one pinned-version
NOWEB list query, uses exact group, fixed half-open UTC second interval,
offset 0, 1–50 rows, fromMe=true, merge=false, downloadMedia=false, and
bounded request/response/time. The normal provider API uses inclusive
integer seconds; the client rounds both boundaries upward and Node
passes through minus one to the inclusive upper filter. It checks exact
raw key + serialized ID, direction, time and expected digest, never body
matching. Participant suffixes are verified and normalized as the actual
shared implementation; only an independently matching known receipt
digest and exactly one occurrence is a positive proof. It returns only
bounded numeric inspected count and Boolean exact match, with dedicated
history proof plus existing selected account fingerprint response headers.
No provider bodies, raw IDs, group or participant data leave the guard.

Trust boundary: only the authenticated same-app Dispatcher holds the
guard key and owns durable Table custody and current projected routes.
The existing send path already trusts this role-local key to submit exact
physical targets; the new read-only proof discloses less than a normal
send. There is no external endpoint accepting arbitrary history scope,
and no independent Node Table credential or duplicate owner-maintained
group allowlist is needed. Node independently verifies the selected
physical account and mount and bounds the one exact query; C# owns the
actual durable claim, route/current destination mapping and ETag checks.
The former standalone `target-history-claim-fixture.cjs` remains an
unregistered historical fixture, not the actual bridge or an authority.

Source-only activation contract for a later reviewed owning hosted
deployment: use one owner-selected `targetHistoryEnabled` projection to
set both `Intelliman__Relay__HistoryRecovery__TargetEnabled=true`
(Server) and `INTELLIMAN_TARGET_HISTORY_ENABLED=true` (named supervisor
worker). Default both absent/false in either hosted scope and set neither
in ordinary operator/standby/administration modes. The source runtime has
equivalent TEST/PROD admission; the existing generated projection is still
TEST-only infrastructure pending the shared deployment model (#185).
Do not infer PROD activation from the common runtime. This draft modifies no deployed
configuration/template; no new secrets, account, group, or grant.
It requires a reviewed combined optional history build and matching
supervisor bundle; old guards return no history proof and C# refuses.
Normal queue worker startup/readiness remains as before; the proof
operation itself makes no start/readiness request. Actual live TEST is not
performed here and the guard will never establish full history coverage.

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


## Explicit owning hosted-scope operator command (source candidate)

Inside the existing opted-in reader container only, use the same private
container exec authority as the Page history command. The explicit TEST or
PROD custody label must match the configured owning Edge runtime; the same
role, account fingerprint and capability checks apply. LOCAL and mismatched
scope reject before any history scan. The current native staging restriction
on durable source deployment remains until #185 common infrastructure
qualification; there is no PROD activation from this source change:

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
proof with this provider. The reader is not the sender guard: existing
Edge staging owns one raw loopback WAHA in a shared pod network and an
exclusive auth-volume flock. Its role-local existing reader API key is
already used for status/media. The explicit private command selects the
current configured group and fingerprint, and shared typed provider
adapter verifies version and actual Working account before/after the
bounded read. It calls only GET operations, not session lifecycle or
arbitrary inputs. No extra reader guard/secret needed. Reject in the
separate challenge-limited TEST reader-trial staging profile, which
must not be bypassed by historical recovery. Do not enable in existing
deployed release.

The earlier unregistered claim fixture is retained for comparison; actual
implementation and default-off trust boundary are documented above.

Latest source candidate, offline:
- Combined private server Release build 0 warnings/errors, nine focused
  real composition/storage/custody tests. New private sender proof client
  sends one bounded GET, rejects wrong guard/account, unavailable supervisor
  and malformed receipt, rechecks the immutable durable claim after proof.
  Separate real typed reader transport fixture proves an unselected source
  never reads, STOPPED does not start, changed saved account never reads a
  group, and only exact Working account reads the configured group. A
  fictional returned text enters durable outbox and no immediate queue send.
- Node 21/21 across existing guard, named catalog worker, standalone prior
  fixture and actual new private history proof endpoint. The proof fixture
  covers disabled, idle, wrong credential/malformed path, wrong/duplicate
  identity, changed live account, stopped state, lost mount and oversized
  result. No live provider operation; supervisor bundle syntax checked.
- 36 Edge staging tests pass, including rejection of history opt-in in
  the challenge-limited reader trial before any pod creation.
- Cross-language SHA-256 receipt vector (ASCII allowed JID/raw message ID)
  is pinned in C# and Node fixtures to the existing NOWEB-v1 contract.

Merge selectively: latest changed paths include the new guard module and
its Node tests, exact typed C# client and sender registration (existing
key passed into durable registration), ScopedWahaTargetHistory ETag
checks, bundle manifest, reader/target tests, the Edge trial preflight
check/test and this document. No unrelated current main changes or
generated artifacts. Parent combined branch may independently have Page
history CLI changes; preserve both Program handlers. Do not alter pending
shared package PR #23 or publish any new package from this draft.


### Current source-only target history projection

The single optional `--target-history` input in the gated TEST Dispatcher generator (including mixed and notice variants) now generates both C# and named-supervisor switches from the one consuming mode; no manual dual maintenance or Edge/provider/PROD change. See [the exact tested projection](target-history-test-projection.md). The earlier source-only no-template state above is superseded only for this explicit generated TEST option; actual matching published image, common deployable model and controlled acceptance are still required. Paired source integration exercises default-off and explicit optional history registration in both hosted scopes, refusing non-consuming, non-durable, wrong role and Local profiles. The exact owner-bound retained-proof transport and immutable target claim/ETag checks are unchanged, and no phone or provider read occurs in the fictional tests.


## Current typed retained-history staging verification

The exact source staging improvement [57171d0d](https://github.com/niobium-nz/intelliman/commit/57171d0dbe3fb02846e328798220359c55faff8b) is integrated: normal opt-in now validates the current canonical selected Reader account, its existing private 64hex fingerprint and at least one explicitly enabled *selected-account* source with a deliberate nondefault UTC WatchStartUtc. Original source alias spelling and other account selection stay authoritative, and ordinary TEST, PROD and challenge-limited Reader mode unchanged. Generic durable-source capability retained; exact new `nz.co.niobium.intelliman.whatsapp-retained-history=1` label emitted only by the matching typed history compile condition. The existing staging inspection verifies both for this opt-in before creating an isolated stopped pod, rather than accepting an older outbox-only image and failing on startup. 47/47 mocked staging tests and six actual MSBuild compile/label cases passed. [Exact proof](whatsapp-history-staging-proof.md). No real provider, account, source history read, pod, image publication or deployment.
