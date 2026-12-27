# Intelliman lifecycle and capacity (IM-126)

<a id="rule-capacity"></a>

<!-- rule:capacity -->
Bind measurements to the release, runtime, route revision, sampling window and workload. Distinguish warm latency from activation and provider delay. Treat missing billing data, partial access and reporting lag as unknown. Keep metadata checks read-only and report aggregate evidence. A bounded fixture cannot establish production capacity or authorize a paid probe.
<!-- /rule -->

**Implementation**  [cost_metadata.py](../../scripts/ci/cost_metadata.py), [check_lifecycle_receipt.py](../../scripts/ci/check_lifecycle_receipt.py), [inspect-cost-metadata.yml](../../.github/workflows/inspect-cost-metadata.yml)

**Checks**  [test_cost_metadata.py](../../scripts/ci/test_cost_metadata.py), [test_lifecycle_receipt.py](../../scripts/ci/test_lifecycle_receipt.py)

This is the operating record for the Direct relay, not a production release or a capacity promise. Verify the deployment's immutable release, source revision, locked provider packages, runtime image and routing revision before comparing measurements. The source baseline for this inventory is `1721674ec112879a8f51e3a08a3b4cd37e3eb3d4`; deployments are not inferred from main. No personal account, address, route name or message contents belong in the shared record.

## What was observed

| Boundary | Controlled evidence | Limit |
| --- | --- | --- |
| TEST cold sender | One text, then one dummy PNG, each accepted after broker delivery. The first scaled to zero before the second, which used a distinct replica. Both queues finished empty. [Initial zero](https://github.com/niobium-nz/intelliman/actions/runs/50957068217), [receipt](https://github.com/niobium-nz/intelliman/issues/16#issuecomment-7935262384), [stopped standby](https://github.com/niobium-nz/intelliman/actions/runs/50959941153). | No independent handset readback in this linked receipt; no clocked split of queue delay, container startup and WAHA readiness. |
| TEST public Page relay | One Page start and one JPEG with original caption; one sender acceptance and independent recipient observation. Start 11:31:10 UTC to acceptance 11:32:17 UTC, 67 seconds across the whole path, **not** the WAHA or queue startup latency. [Preflight and result](https://github.com/niobium-nz/intelliman/issues/18#issuecomment-7949194953), [activation](https://github.com/niobium-nz/intelliman/actions/runs/51044319356), [restoration](https://github.com/niobium-nz/intelliman/actions/runs/51047608136), [independent standby](https://github.com/niobium-nz/intelliman/actions/runs/51048940043). The separate no-send read measured one 85,660-byte JPEG ([receipt](https://github.com/niobium-nz/intelliman/issues/18#issuecomment-7945752740)). | Not a rate test or a measurement of billable storage. Live provider was ScrapeCreators 5.0.108. |
| TEST WhatsApp source | One approved text and one captioned dummy photo, 2 source observations, exact versioned image readback, 2 incoming and 2 completed isolated dispatch jobs, no dead letters. [Receipt](https://github.com/niobium-nz/intelliman/issues/14#issuecomment-7973729638), [activation](https://github.com/niobium-nz/intelliman/actions/runs/51202209186), [restoration](https://github.com/niobium-nz/intelliman/actions/runs/51209341857). Tested `6505774de057194d1ca628a8ac60d7097771484c`, routing `test-direct-v1`, WAHA package 5.0.104, Page package 5.0.108, Server digest `sha256:e71f939781cc88ea596f32db2e340792e5721a5d5375d7c4c86bcdb70b89e747`. | Queue completion is not handset proof; no latency distribution or aggregate service usage. |
| Session / disk recovery | The saved Reader session reached WORKING without QR, stopped cleanly, and the same account reached WORKING after exactly one recreation and stopped again. An earlier abrupt stop hit an 18-second grace period and was killed; it was not counted as a pass. A disposable smoke consumed around 464 MiB of persistent VFS space (702.36→238.66→702.36 MiB free); the earlier 921 MiB full-profile estimate is **not** a measured full run. [Reader recovery](https://github.com/niobium-nz/intelliman/issues/14#issuecomment-7937866720), [disk boundary](https://github.com/niobium-nz/intelliman/issues/17#issuecomment-7939905303). | This establishes the pinned Reader recovery procedure, not authority to migrate its mount or measure Sender Azure Files growth. |
| Hosted/offline baselines | [Exact package/consumer integration](https://github.com/niobium-nz/intelliman/actions/runs/51307242220): signed Niobium.SNS.Facebook 5.0.115, locked consuming files, 47 Page and 34 stage/preflight checks. [Historical released synthetic relay](https://github.com/niobium-nz/intelliman/actions/runs/50486800884): 3 commands, 8 simulated requests across 2 destinations. [Rollback source rehearsal](https://github.com/niobium-nz/intelliman/issues/18#issuecomment-7946429172): former release restored in a rehearsal checkout, 385 tests passed. | Offline fixtures do not measure provider latency, Azure restart, billing or live equivalence of provider IDs. Do not substitute LurkAPI or declare a deployed rollback from these results. |

## Capacity & cost settings

- Keep an exclusive owner of each saved session and mount. Reader, Dispatcher, and any future Preprocessor remain separate; Reader and Sender credentials are never shared. The Direct Dispatcher profile uses one active revision and at most one replica; only worker mode has the queue scaler and consumes. The observed management cooldown was 300 seconds ([handoff](https://github.com/niobium-nz/intelliman/issues/17#issuecomment-7930339788)); measure elapsed worker stop separately from the configured cooldown. Do not raise replicas to work around latency. See [Direct worker](direct-worker.md) and [dispatch ownership](direct-dispatch.md).
- Use existing Basic Service Bus and reviewed queue scopes, trace the current Page polling interval and batch/download caps, and keep each image at or below the documented 8 MiB bound. Record profile and per-source override, actual pages requested, delivery attempts, fanout, worker resources and replica-active seconds. Longer polling intervals trade freshness for fewer API calls; they do not prove a cheaper bill. Separately record attributable provider credits, storage operations and meters (Blob bytes and requests, Table requests, Azure Files, broker operations, replica-active resource use, telemetry ingestion) from the same UTC period. Report missing or account-wide meters as unmeasured/unattributed, never as zero. No price, monthly extrapolation, or rate target is established.
- Leave Source publication outbox (#19) and per-target delivery ledger (#20) out of the Direct measurements until enabled. Do not infer stronger guarantees from the queue scaler, health response or a successful sender call.

## Retention and cleanup

| State | Safe default and exception |
| --- | --- |
| Queue / scheduled / dead letter / uncertain in-flight work | Do not purge, replay or shorten TTL while work is unresolved. Stop producers, inspect active/scheduled/dead-letter counts and correlate private acknowledgments and recipient evidence. Empty after is not proof of delivery. Follow [dispatch recovery](direct-dispatch.md). |
| Media blobs and versions | A reference can outlive a poll or a replica. Content-addressed bytes may be shared by jobs. Do not enable a blanket expiry rule. First establish no pending/retry/dead-letter/replay reference, preserve exact versions and evidence, dry-run with counts/bytes and bounded horizon, then separately approve deletions and independently verify. No safe time horizon has been verified. |
| SourceObservations / FacebookPollProgress | Keep active source aliases and their persisted history. Removing rows can cause duplicate publication; do not clear checkpoints for upgrade or provider switching. Stop source first and only retire records under a documented replay policy with recoverable backup and readback. |
| Sender share / Edge local auth / onboarding catalog | Never clean using general storage rules. Preserve unique ownership, environment, role and auth custody. Do not copy sessions between roles or fresh-start when status is unknown. A fresh QR is a separate operation. |
| Local scratch/cache and telemetry | Remove only known disposable test artefacts and reproducible, unreferenced images after checking active/rollback use. Read back disk space, evidence references and preserved mounts. Keep credentials, QR, signed URLs, group IDs and content out of logs and metrics. |

## Remaining bounded TEST receipt

Use the already verified authorized TEST route only. No production selection, configuration or traffic. This is a plan, not permission to send. Capture counters and clocks as aggregate evidence and retain run links in the private receipt.

1. Pin the exact TEST image, source, routing revision, WAHA and Page packages. From stopped standby independently verify expected active/ready revision, no ingress or active trigger, no old owners, and zero active, scheduled and dead-letter jobs. Baseline the targeted Blob's aggregate object/byte count, source Table row counts, sender share usage (if account isolation and counter resolution permit), and available billable meters. Record unsupported meters as unknown.
2. No-send upgrade/recovery checks: use the authorized operator-only Sender profile, queue trigger off, verify the same saved session reaches Working without QR, close window and verify stand-down. Separately check the local Reader's existing volume with one supported stop/recreate and same-account no-QR verification; no capture/publisher while doing a recovery-only check. For each enabled source adapter run a bounded no-send preflight on the exact candidate; do not compare live providers without an authorized read budget and historical ID/media reconciliation.
3. Within the already authorized private TEST scope (obtain approval only for a new recipient/scope), measure one cold isolated dispatch and, one warm dispatch within that same scope in the same bounded worker window; one text and one known dummy image are enough to get phase timings and retained-byte deltas, not throughput. Record clock sources and UTC markers (source observed, broker accepted, first replica ready, WAHA working, sender accepted, independently observed delivery when available); also capture terminal queue figures, media versions, counts/bytes and replica duration. Use reason codes for absent telemetry. Separate short-window deltas from billing totals and don't compare text vs image as a cold/warm performance experiment. Compare before/after an operational setting only in bounded, authorized matched samples on the same inputs/path/config except that setting. Do not repeat an uncertain submission.
4. Stop source first, allow only the approved in-flight job to settle, then return Dispatcher to verified stopped standby. Independently read both queues, active/ready revision, replica inventory, trigger and ingress; recheck Reader stopped and existing mounts preserved. Stop the check on any unknown acceptance, second owner, unauthorized route, nonempty queue or unexpected revision. Preserve evidence, do not replay or purge. A rollback uses a separately approved known-good release and existing mount, not a volume copy. Validate equivalent safeguards and all enabled adapters before any promotion.

The retained state and operational rules are documented; historical single-owner, controlled relay, reader recreation, sender cold restart and synthetic version checks are evidence. The subsequent dated records below add measured cloud resource, retained-state and lifecycle observations and scoped actual-cost accounting. A matched warm comparison or candidate upgrade remains a separate check where required. Keep #32 open until its required release dependency and TEST evidence are satisfied. Do not claim either a production rollout or a capacity SLA.

### Offline receipt validation

After an authorized run, `python3 -B scripts/ci/check_lifecycle_receipt.py < receipt.json` checks the
content-free reported values. See `scripts/ci/test_lifecycle_receipt.py` for a synthetic example.
Each snapshot requires both isolated queues and their active/scheduled/dead-letter counts (read
from the management plane), stopped power, zero replicas, ingress/trigger off, and aggregate storage
counts. Report unavailable storage or phase marks as JSON `null`. Enter phase marks as integer
milliseconds on one reconciled time axis; use `null` when clocks cannot be aligned. ACA replica
readiness readback may lag WAHA readiness; their relative offset is signed. The tool makes
no requests and does not attest that observations are accurate, a message was delivered, a sample
is statistically meaningful, or a charge was incurred. Keep links, package/runtime versions and
meter provenance in the separately reviewed operational record.

### New isolated saved-session lifecycle measurement, 24 December 2026 UTC

[Run 51594572694](https://github.com/niobium-nz/intelliman/actions/runs/51594572694) reproduced a named Pause issue without sending. Application pause request 12.123 s, provider credential save 57.764 s, manager stop enter to finished marker 58.176 s. The application did not confirm Stopped in 164.123 s. The isolated host returned to zero replicas; this is a failed individual-session lifecycle test, not a successful pause or a storage throughput measurement. See [#173 phase evidence](issue-173-pause-trace.md).

### Actual Azure metrics readback, 24 December 2026 UTC

All below are existing TEST management-plane observations. No additional relay
or provider call, data grant, or deployment was made. The namespace is Basic,
the media account is Standard_LRS StorageV2 in West US 2. Every counter is
provider-reported and rounded by its time grain; no billing inference is made.

| Measure | Exact time window (UTC) and result |
| --- | --- |
| Two prior broker-activated cold samples | 22 December 02:45–03:15, Service Bus dispatch queue one-minute Total: 2 incoming (02:52, 03:00); 2 completed (02:53, 03:01). All 30 minute values present. The timestamps are minute buckets, not one-minute measured end-to-end latency. |
| Sender replica and memory | Same 30-minute window, one-minute Average: both input time buckets had one replica, zero between active intervals (02:58–02:59). The first sample's 02:52–02:57 averages total 5.5 replica-minutes, as do the second sample's 03:00–03:05 averages. Peak sampled average working set 708,601,856 bytes and 683,753,472 bytes respectively (~676 and 652 MiB); no CPU sample at either initial queue bucket. The two samples differ in content and are not a matched benchmark. |
| Storage operations | Same window account-wide Blob Transactions Total 22; Table Transactions Total 10 (30/30 samples each). These are service operations, not per-post costs. |
| Blob retained capacity | Hourly account-wide BlobCapacity/BlobCount: 22 December 07:00–13:00 558 bytes/1 object; 14:00 86,498 bytes/2; 23 December 04:00 289,959 bytes/3; unchanged through 24 December 12:00. The two measured capacity deltas are +85,940 and +203,461 bytes (one object each). Account scope and hour grain do not attribute either delta uniquely to a specific message. |
| Table capacity | Hourly TableCapacity 100 bytes on 22 December 00:00, 325 bytes from 19:00, 1,575 bytes from 23 December 16:00 through 24 December 12:00; TableCount 2→3 at the latter timestamp. This is table count, not row count; no raw entity inventory was read. |
| Sender Files capacity | Hourly sender Files account FileCapacity/FileCount 23 December 00:00–01:00 1,058,900 bytes/1,135 files, 02:00 onward 1,071,380 bytes/1,147 files (+12,480 bytes/+12 files), unchanged through 24 December 12:00. No file contents or individual names read; earlier/latest missing marks not interpreted as zero. |
| Latest saved-profile cold activation | [Run 51598427806](https://github.com/niobium-nz/intelliman/actions/runs/51598427806): exact selected sender profile ready at 13:58:34.772, first C# status receipt Unavailable at 13:58:57.584, Starting on next 3 reads, Working at 13:59:34.309 (59.537 s from management readiness, 36.725 s from first status receipt, including exec/readback); actual individual Stopped verified beforehand at 104.833 s and same account restored. No QR or send. Host zero at 14:00:45.868; original TEST profiles unchanged. |
| Latest catalog resource sample | 24 December 13:49–14:03, 14 one-minute replica averages, max 1; 6 replica-minutes (~360 aggregate replica-seconds, not invoiced). Four resource samples; peak average working set 610,875,392 bytes (~583 MiB). Missing resource samples remain unmeasured. |

The direct Blob content inventory was denied for the current management user,
so no keys were fetched and no permissions changed; retain the management
metrics as explicitly account-wide observations. The scoped Cost Management
ActualCost query returned HTTP 429; monetary charges remain unavailable,
not zero. No optional provider polling, additional send, or resource setting
change was introduced. The actual TEST recovery, queue, lifecycle, retained
storage and resource observations are now recorded; exact warm matched
performance comparison or authoritative bill is not claimed. Keep the formal
#18 release dependency and any selected future configuration comparisons open
until their evidence is available.

### Acceptance checkpoint, 24 December 2026 UTC

The earlier ActualCost query was rate-limited. A single subsequent management-plane
read succeeded for the existing TEST resource group only, with a custom UTC
range 22–24 December 2026, daily granularity, ActualCost (PreTaxCost summed by
ServiceName). All nine returned rows were NZD; no continuation was returned.
The scoped totals are resource-group accounting observations, not workload
allocation or a finalized invoice. No sign-in, resource, authorization, settings
or workload change was needed.

| UTC usage date | Storage (NZD) | Service Bus (NZD) | Bandwidth (NZD) |
| --- | ---: | ---: | ---: |
| 22 Dec | 0.049953 | 0.000119 | 0 |
| 23 Dec | 0.717355 | 0.000084 | 0 |
| 24 Dec | 0.255596 | 0.000007 | 0 |
| Returned total | 1.022904 | 0.000211 | 0 |

The unrounded combined amount is approximately NZ$1.023115. The 24 December
row may be incomplete because cost data can lag and the current UTC day is not
closed. Container Apps, telemetry and any other services absent from the
response remain **unreported**, not zero; external Page provider credits are not
part of this Azure group query. Do not divide these costs by the two observed
messages, extrapolate a monthly bill, or attribute the storage cost to media
bytes: these meters include the whole group and different activities.

The hosted [verification 51602612002](https://github.com/niobium-nz/intelliman/actions/runs/51602612002)
was a successful push run for [701f077e](https://github.com/niobium-nz/intelliman/commit/701f077e12b6a5fce165fefccc6d5a1bc8abe5a4).
All substantive steps succeeded, including the guarded offline sender/reader,
private operator, tests and isolated Linux image. Its Direct release manifest
still pins source `cc4c5de7cca41cd8174acd1cdf66dc2b63b3c197`, publication
[51024048395](https://github.com/niobium-nz/intelliman/actions/runs/51024048395),
Server digest `sha256:e71f939781cc88ea596f32db2e340792e5721a5d5375d7c4c86bcdb70b89e747`.
That manifest and a hosted build do not attest deployment of main. The
[accepted #173 lifecycle receipt](https://github.com/niobium-nz/intelliman/issues/173#issuecomment-8035640101)
confirms individual Stopped then same saved account Working without QR; its
provider stop phase took 47.054 s, after an earlier 57.764 s reproduction and a
provider-side 30 s limit. No blanket named-stop time guarantee is implied.

| IM-126 acceptance | Assessment |
| --- | --- |
| Measured workload, versions, cold-start constraints | Supported for the recorded Direct TEST cases, including controlled delivery, storage growth and sampled cold activation. Not a throughput benchmark, warm comparison or SLA. |
| Single owner and separate hosts | Existing Direct policy, separate Edge/Dispatcher and real exclusive saved-account handoff verified, including the [read-only post-shutdown ownership receipt](https://github.com/niobium-nz/intelliman/issues/173#issuecomment-8018665346). No concurrency change was selected. |
| Retention and cleanup | Supported operational decisions for Direct: preserve unresolved jobs, images and checkpoints; no blanket expiry or destructive cleanup performed. If #19/#20 are enabled, keep immutable publication intents/payload/blob versions, broker handoff evidence, frozen target plans/attempts/receipts, unresolved deadlines and repair/replay audit together until an explicitly chosen retention horizon and reference proof exist. No such deletion horizon is yet validated. |
| Upgrade and recovery | Historical TEST verifies both source routes and separate Reader recreation; named Sender recovery verified on the published operator. Exact enabled candidate / final production promotion must still verify Azure sender persistence, Reader local auth, and each enabled adapter (including provider identity if changed). |
| Cost/capacity and verified recovery limits | Supported by the recorded settings, account-wide storage and sampled resource use, scoped accounting response, no-send lifecycle and its limits. Costs for absent meters and a matched comparative change remain unknown. |

A matched before/after comparison is required **when an operational change is
selected**; none was selected here. Do not introduce a change or extra traffic
solely to produce a comparison. The explicit required dependency [#18](https://github.com/niobium-nz/intelliman/issues/18)
remains open because the production pilot route and account are not selected;
#19/#20 are conditional dependencies only when their new state is enabled.
Close neither #18 nor #32 on this evidence alone. For the final release, attach
existing exact-candidate no-send/recovery and source receipts where valid;
otherwise use the bounded TEST procedure above on the selected release, and
record final retention policy, immutable versions and verified standby. No
additional production decision, recipient, provider call or paid activation
was made for this checkpoint.


## Cost data readiness (#177)

**Inspect project cost data availability** is a bounded on-demand read-only workflow using the existing exact TEST/PROD resource-group deployment identity. It queries seven complete UTC usage days older than 48 hours using the [Cost Management Query API](https://learn.microsoft.com/rest/api/cost-management/query/usage?view=rest-cost-management-2025-03-01). This is a data query, not a budget, export or resource change. [Cost Management for Azure is provided without additional charge](https://azure.microsoft.com/en-us/pricing/details/cost-management/); the existing subscription offer and permissions determine availability. Microsoft's documented [billing-data delay and rerating](https://learn.microsoft.com/azure/cost-management-billing/costs/understand-cost-mgt-data) mean even these older usage days remain provisional, not a final invoice.

The public repository's Action reports only observed coverage/freshness (available, partial, unavailable), never billing amounts, currency or private rows. Missing days are not treated as zero and amounts in different currencies are never added. The same exact query returns private daily values in memory for a future authenticated dashboard; use the existing private Azure Cost Analysis for authorized actual amounts until that integration is installed. Provider credits are not queried using copied keys, no paid Page/model calls are made, and no threshold or automated budget change is introduced. This is a free metadata readiness step and not yet the full private cost dashboard.
