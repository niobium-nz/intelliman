# Intelliman lifecycle and capacity (IM-126)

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

The retained state and operational rules are documented; historical single-owner, controlled relay, reader recreation, sender cold restart and synthetic version checks are evidence. Cloud startup phase timings, comparable warm recovery, aggregate retained-state growth, metered cost, and a matched exact-candidate lifecycle comparison remain unmeasured. Keep #32 open until its required TEST receipt exists. Do not claim either a production rollout or a capacity SLA.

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
