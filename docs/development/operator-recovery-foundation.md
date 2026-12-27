# Operator recovery and session notification foundation (#24)

> **Historical record.** [Pause recovery, resume a job or authorize replay](operator-replay-runtime.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

Offline model only. No host, API, app identity, recipient, queue, Table,
deployment setting, notification service or provider operation is enabled.
The existing MVP and independent M2 publication/target ledger remain unchanged.

Authorized operators are matched by authenticated tenant + subject against a
trusted TEST/PROD, role, account and source scope. The job view checks the
actual #19 publication payload reference and #20 frozen manifest/target rows,
including real storage evidence. Missing rows or source state are unavailable,
not zero or success. A complete provider acceptance is not a device delivery.
Source, session and job observations have freshness limits. Do not show raw
group IDs, message contents, QR data, keys, provider identifiers, or private
reason fields publicly or in telemetry.

Pause is an account admission gate, not cancellation: grant and pause must
linearize on the same account partition with conditional ETag replacement and
a create-only permit. A permit granted before pause may complete its existing
target claim under the #20 version/claim guards. The permit is one-use, bounded,
bound to the exact job, target and prior target version, and requires a
separate successful conditional target claim (the target table is job
partitioned; no cross-partition transaction is implied). The future handler
must implement durable permit consumption; it must not use an unconditionally
read boolean. Resume admission opens that gate. Resume-job preserves original
job/target/receipts and does not unpause admission implicitly. Replay creates a
separate explicit audit/request ID linked to the original manifest and target;
it does not send, re-key an old job silently or clear any evidence. Reconcile
claimed jobs before replay. Persist only an authenticated operator's explicit
action ID, actor, reason and scope once via create-only/conditional storage.
Repeated action IDs must compare the immutable fingerprint. Real integration
must recheck authority and unresolved work immediately and serialize lifecycle
operations with the owning runtime.

Session monitor records only scoped, fresh runtime observations. Explicit
authentication-needed opens one incident; a verified same-account Working
observation closes it and creates one recovery notice. Stopped standby,
unavailable/uncertain account or startup state does not imply revoked
authentication or safe recovery. No provider expiry is assumed. A configured
UTC maintenance policy creates at most one notice for the current scheduled
slot; label it a configured reminder and report unknown observation honestly.
Keep cloud sender and local Edge Reader scopes separate; the cloud scheduler
can evaluate sender incidents and due notices without any Edge WAHA session.
Later ACA cron/startup due-work scan must run independently of Edge capture.

Atomic monitor update + deterministic notice-intent create must use one
account partition and conditional Table ETags. Repeated observation/slot IDs
do not produce fresh intents. Claim by real ETag before handoff to the
independent, environment-specific Niobium.Notification contract; fixed
notice IDs correlate downstream readback. A proven failure before submission
can retry at bounded due intervals (3 attempts, two-day lifetime).
Unknown outcome/expired claim is retained for exact independent notice-ID
reconciliation, not automatically resubmitted. Handoff acceptance is not
receipt in an inbox. Actual Notification adapter, its idempotency/readback
contract, secure routing/recipient configuration, storage and scheduled
execution remain unimplemented. Never claim a notification was delivered
from this model or fixture state.

The conditional coordinator can create notices and recover a lost monitor
transition by reading the persisted state; it also requires exact notice claim
readback with a fresh storage ETag before returning handoff authority. The
source status model returns only verified observation and Page-poll timestamps;
an empty or unavailable store is not treated as an observed successful capture.
