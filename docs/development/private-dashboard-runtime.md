# Private status dashboard runtime (IM-125 / #31)

The DashboardEndpoint is an actual read-only operator surface for the
existing gated durable TEST Dispatcher, enabled alongside
Relay:RecoveryControl:Enabled. It reuses the configured RecoveryScope and
single actor, and existing WHATSAPP_SENDER_OPERATOR_KEY. There are no new
credentials, provider connections, worker loops or status tables. Normal
standby/default profiles do not register it. It rejects unexpected profiles
or missing mapped scope; no PROD activation is included.

Private loopback-only routes:

- GET /operator/dashboard (static shell) with same-origin CSS/JS. The shell
  carries no private data; data endpoints require the existing operator
  bearer, which is entered in the password field and not stored persistently.
- GET /operator/dashboard/api/catalog (authorized source/route aliases only).
- POST /operator/dashboard/api/status (JSON environment, sourceKey, routeId,
  optional jobId and targetKey; target requires job; operator bearer and
  X-Intelliman-Operation: dashboard). A target or environment is never a
  caller-selected credential. Source and route grants are derived from the
  verified owner scope and current private route projection before any read.

No query string, forwarded request or external peer is accepted. Responses
are private/no-store; the static shell has same-origin restrictive CSP.
Render text via textContent, never interpret provider strings as markup.
The UI exposes source/Page checkpoint, independent workload and Sender/Reader
status, job capture timestamps and ordered target receipt state. It labels
incomplete listings and unavailable evidence; accepted means provider
acceptance, not recipient-side delivery. The recovery section reads actual
GET /operator/recovery/admission using the same bearer and lists the exact
existing pause/resume, DLQ inspection/admission/status and conditional repair
execution endpoints with their HTTP methods. The dashboard has no mutate,
pause, resume, replay or execute API; those separate endpoints keep their
existing actor/reason/conditional authorization. DLQ inspection may reside on
its dedicated operator profile rather than the current Dispatcher.

## Actual evidence reads and bounds

The SDK adapter queries only the authorized source partition, using the
existing Niobium IAzureTableClientFactory with Query permission. For a job
filter it additionally uses the exact immutable JobId predicate. Every
returned partition/key is checked, no cross-partition scan, and no duplicate
key is accepted. Each query uses at most two pages of 25 (50 rows; a smaller
requested bound is enforced). An empty page with continuation is not a
complete listing. If the continuation remains or a read fails, the view
reports partial/unavailable rather than pretending a complete history or
absence. Job ordering is capture time within these verified bounded results,
not globally latest history.

Publication rows are point-read through the existing #19 adapter; the exact
saved payload is decoded and checked against source, job, route and current
sender/account/destination aliases, before even exposing its ID. A
historical changed revision can be shown if the same route and target
aliases still belong to the owning sender; unrelated/moved routes are not
exposed. #20 manifest is validated against exact payload bytes and all rows
are read through the authoritative target store; total target point reads
capped at 64 per request. Missing rows and budget exhaustion are unavailable,
not pending or accepted. A verified absent manifest is Pending (or
ActionRequired if the publication itself is action-required). Target
ActionRequired is derived from persisted attempt cap/deadline, distinct from
uncertainty during its bounded window. No status is inferred from queue
counts or content matches.

SourceObservation has a hashed row key, not a chronological index. Therefore
latest observed post time/skip marker is only shown when that exact bounded
source partition scan exhausts and evidence is unambiguous. A separate
exact FacebookPollProgress latest point read can be shown even if the post
scan remains incomplete. It is a stored poll checkpoint, not a claim that
new Facebook content is available. The dashboard does not call the Page
provider.

Session observations read the actual role-local SessionRecoveryNotices
monitor row through TableSessionNoticeStore, with exact environment/role/
account and provider ETag. SessionNotifications stores Unavailable when
owning identity was unverified; no promotion occurs in the dashboard.
Missing/stale/wrong-identity monitor means unavailable. WhatsApp Reader
scope is derived only from the existing exact source-specific watcher
account alias projection; if the cloud Dispatcher lacks that metadata,
Reader is unavailable, not inferred to be Sender. Facebook never has a
WAHA Reader. Cloud Dispatcher and source Edge-role host health are separate
from session health and remain unavailable until an independently attested
workload observation adapter exists. Do not invent running or stopped state
from a session or configured route. The narrow IDashboardObservedStatusReader
permits future verified workload observations without changing delivery
storage.

## Offline verification and integration gaps

The actual Azure Table SDK transport fixture proves bounded exact partition/
job predicates and continuation behavior, exact Page checkpoint point read,
independent stored Reader/Sender monitor reads, foreign-row rejection, and
redacted pending/action-required/uncertain/provider-accepted/unavailable
status. The in-memory HTTP TestServer exercises actual registration,
private authenticated catalog/status, pre-read cross-environment denial,
redaction and absence of mutating dashboard endpoints. No native host,
provider account, actual Azure request or external action occurred.

Use parent-owned current OperatorRecovery projection and TableSessionNoticeStore
adapter. The current application depends on the reviewed, not-yet-released
combined framework candidate. The SDK fixture build used exact local
candidate assemblies in a disposable proof checkout; product package pins
and lockfiles are unchanged. Merge the small Program registration/map seam
alongside the existing RecoveryAdmissionEndpoint and repair execution mapping,
not over them. Provision only necessary read access to SourceObservations,
FacebookPollProgress and SessionRecoveryNotices on the owning TEST account,
using the existing scoped publication/target/media read access. No write or
extra provider permission for the dashboard. Actual operator access,
independent host evidence and controlled TEST readback remain the next
acceptance step; do not infer verified workload availability from this test.
