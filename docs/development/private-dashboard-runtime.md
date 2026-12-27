# Private status dashboard runtime (IM-125 / #31)

<a id="rule-dashboard"></a>

<!-- rule:dashboard -->
Serve status only through the private gated Dispatcher and its exact configured operator and sender scope. Limit reads to owned evidence. Distinguish missing, stale, partial and unavailable evidence from successful delivery. Keep raw payloads, physical addresses and credentials out of responses. Route pause, resume and replay through the existing authenticated, confirmed recovery actions.
<!-- /rule -->

**Implementation**  [DashboardEndpoint.cs](../../src/Intelliman.Server/Dashboard/DashboardEndpoint.cs), [TableDashboardEvidenceReader.cs](../../src/Intelliman.Server/Dashboard/TableDashboardEvidenceReader.cs), [OperatorDashboard.cs](../../src/Intelliman.Core/Dashboard/OperatorDashboard.cs)

**Checks**  [OperatorDashboardTests.cs](../../tests/Intelliman.Core.Tests/OperatorDashboardTests.cs), [DashboardEndpointTests.cs](../../tests/Intelliman.Server.Tests/DashboardEndpointTests.cs), [DashboardConsoleBridgeTests.cs](../../tests/Intelliman.Server.Tests/DashboardConsoleBridgeTests.cs), [test-dashboard-recovery.cjs](../../scripts/ci/test-dashboard-recovery.cjs)

The DashboardEndpoint is an actual read-only status surface and thin client for existing scoped recovery actions on the
owning gated durable TEST or PROD Dispatcher, enabled alongside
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
execution endpoints with their HTTP methods. The dashboard adds no backend mutation, pause, resume, replay or execute API. Its recovery controls invoke those existing separate endpoints directly with their existing actor/reason/conditional authorization. DLQ inspection may reside on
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

> **Historical evidence.** For later results see the [Azure receipt](dashboard-azure-fixture-actual-proof.md) and [resume receipt](dashboard-status-resume-actual-proof.md).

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

## Preprocessing custody visibility (#26/#31)

When an authorized source route selects the Queue next hop, its persisted input
may exist before a Dispatch publication. The dashboard now reads that same
`PreprocessInputs` source partition using two bounded pages, at most 50 rows,
with the optional exact opaque JobId filter. The stored JobId field is validated
against the normalized serialized intent, source/post keys and content-addressed
payload. This table schema is new and has not been deployed; do not interpret
missing or inconsistent JobId as valid old input. The existing TEST Dispatcher
read roles for PreprocessInputs and RewriteResults in the common PreprocessorHost.bicep
already cover the additional reads; no write grants or new credential.

The route/account/version binding and frozen profile must match. Captured-only
jobs show preprocessing Pending, InFlight or ActionRequired; an acknowledged
input without its expected output is Unavailable. A target filter requires an
actual downstream frozen target. If the downstream publication exists, it takes
precedence only after verifying the original input, saved rewrite and exact
immutable Dispatch payload as the same logical source/job; stale/conflicting
joins, unreconciled scans or unavailable reads are marked partial/unavailable.
The input timestamp is capture evidence, not an inferred provider observation.
This is a bounded, nontransactional status view as of the read, not a new store,
worker status/heartbeat, or delivery receipt. No original or rewritten text,
provider identity, payload bytes, physical group or ETags are returned by the UI.
Normal Direct routes retain their existing scoped read behavior.

Offline evidence: base bd3eacf1cbd9b46a9de8365f46009a7f8a0cca08; scoped source
commit d002199fc978b010778c98871135d56e61b55df9, fixture c5def4997d8d9c1147fe9878b11fc261271999b3,
repository constructor compatibility 1ca60da8c4442e562e020d35e7b34f933306b6bd.
Release Server build zero warnings/errors, 7/7 DashboardEndpointTests and
PreprocessorRuntimeTests (actual Table SDK via synthetic HTTP); Release Core
build zero warnings/errors, 10/10 OperatorDashboardTests and
PreprocessRuntimeCustodyTests. Fixtures verify pending/claimed/blocked input,
missing output, exact joined accepted status, stale revision, mismatch of indexed
JobId and normalized row, continuation, exact job/target filters, and content
omission. Compiled in a disposable isolated checkout with the rebuilt exact
combined framework candidate (91c778f1e0bcf6a176ed6393b822bcc1b9cdd2b4) and public
package pins; source package pins/lockfiles unchanged. No Azure/provider call,
paid inference, actual queue, delivery, account or deployment occurred.


## Explicit existing recovery actions in the same private view

The current status results populate the selectable immutable job/target keys; unavailable targets and preprocessing-only input have no send selection. The operator enters the reason, reads the current gate, and explicitly confirms pause/resume or same-job resume. A new action UUID is displayed with its recorded response or unconfirmed outcome. Same-job resume uses the existing ordinary coordinator and does not reset attempts. A deliberate replay requires a user-created/recovered replay UUID, server preview for the selected source/job/target, and separately confirmed admission using the exact returned evidence digest. Admission is not execution. Explicitly read existing replay status; only an exact selected target, Ready custody and non-ambiguous result enables another separately confirmed bounded execution step. A changed target, reason, key or filter invalidates the preview and execution readiness. No automatic mutation or retry occurs, including after a missing response. The UI reports provider acceptance rather than handset delivery; uncertain outcomes stay uncertain. It sends no raw post, group address, provider credential or new recipient. Existing server-side gate, route/actor verification, CAS, attempt limits and audit are authoritative; browser enablement is not authorization.

The no-send session maintenance interface belongs to the respective Reader or Sender operator profile and remains separate as documented. This dashboard neither calls session lifecycle nor exposes a general provider route; DLQ inspection and explicit repair also retain their own profiles and authorization. Actual private loopback access on a deployed TEST worker, using an exact dashboard-only console route rather than a general tunnel, remains a separate source/deployment acceptance step. No live driver, replay, send or account operation was executed here.

Four deterministic Node VM fixtures execute the actual shipped JavaScript against a fictional DOM, fake fetch and synthetic receipts: read-only status, cancelled vs confirmed gate action, same-job exact request/response, separate replay stages and lost responses, and invalidation when selection or reason changes. The direct MTP DashboardEndpointTests suite also passed 5/5 using its existing in-process HTTP and scoped synthetic Table handler. The Server and test assemblies compiled in the staged ordinary no-AI source checkout with no errors or warnings. These checks do not establish actual browser/Cloud operator access or live recovery acceptance.
