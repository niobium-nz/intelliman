# Basic Service Bus DLQ inspection and repair intent (IM-116 / #22)

<a id="rule-dlq"></a>

<!-- rule:dlq -->
Peek the owning Basic dead-letter subqueue with bounded reads. Validate broker evidence, application ownership, actor, target and current durable version. Separate inspection, confirmed admission and execution on the owning gated worker. Reuse the stable repair ID for status after an uncertain response. Keep the original row intact. Do not settle, purge, forward or blindly redrive it.
<!-- /rule -->

**Implementation**  [DeadLetterOperatorEndpoint.cs](../../src/Intelliman.Server/Recovery/DeadLetterOperatorEndpoint.cs), [DeadLetterRepairExecutionEndpoint.cs](../../src/Intelliman.Server/Recovery/DeadLetterRepairExecutionEndpoint.cs), [DeadLetterRepairAdmission.cs](../../src/Intelliman.Core/Recovery/DeadLetterRepairAdmission.cs)

**Checks**  [DeadLetterInspectionTests.cs](../../tests/Intelliman.Core.Tests/DeadLetterInspectionTests.cs), [DurableDeadLetterRecoveryTests.cs](../../tests/Intelliman.Core.Tests/DurableDeadLetterRecoveryTests.cs), [DeadLetterOperatorEndpointTests.cs](../../tests/Intelliman.Server.Tests/DeadLetterOperatorEndpointTests.cs), [BasicRepairFixtureTests.cs](../../tests/Intelliman.Server.Tests/BasicRepairFixtureTests.cs), [test-dead-letter-browser.cjs](../../scripts/ci/test-dead-letter-browser.cjs)

The [inspection host](#dedicated-callable-hosted-operator-profile) and [repair execution path](#explicit-one-use-execution-on-the-normal-configured-gated-dispatcher) are separate. The [fixture receipt](basic-repair-fixture-proof.md) records the storage proof. The initial design and integration gaps below predate both runtime paths.

## Initial inspection design

This source-only candidate separates the native Service Bus operation from
business rules. The framework package Niobium.Messaging.ServiceBus previously
exposed only main-queue peek and receipt/settlement; its receiver cache is
keyed by queue name, so using that receiver for a subqueue would be wrong.
The new explicit ServiceBusDeadLetterInspector takes a pre-authorized
ServiceBusClient for one exact namespace/queue and opens a separate native
DeadLetter subqueue receiver. Azure.Messaging.ServiceBus 7.20.2 constructs
the actual queue/$DeadLetterQueue path without connecting; the SDK fixture
verifies that path, PeekLock configuration, zero prefetch, inclusive cursor,
maximum 50 rows, and rejects wrong scope/order. It calls only PeekMessagesAsync
with a 20-second cancellation budget. No receive, lock, settle, delete,
purge, send, forward, duplicate detection or transaction is used.

The application adapter checks the server-bound TEST/PROD scope and exact
framework namespace and queue. It returns redacted sequence, body hash/length,
broker MessageId hash, classification, delivery count and valid business
job hash. Raw body, DLQ reason text, credentials and original ID are not
operator output. Broker MessageId and Dapr CloudEvent id are distinct from
the job ID. Never infer the job from broker ID. The typed Dapr envelope
decoder requires the expected producer/component/topic, supported schema,
JSON content, a bounded ID, strict command fields and internally valid
job identity. Unknown envelope/body forms remain malformed and preserved;
the exact actual Basic DLQ envelope still requires controlled TEST readback.
A short or empty peek is not proof of permanent absence.

A repair preview requires a protected explicit approval receipt and exact
fresh peek at the original sequence, unchanged body and broker ID hash. A
valid typed command must match #19's point-read immutable publication and
exact saved payload bytes, #20's frozen manifest, active route/revision and
owned binding verification supplied by trusted configuration. All target
rows require real ETags; active claims block every repair. Completed work
cannot be resumed. An unresolved/uncertain operation requires explicit
reconciliation, not blind redrive. Ready exhausted targets may be considered
for explicit repair. Preview returns only a digest of the verified current
publication/target ETags and versions; there is no cross-partition atomic
snapshot.

The separate actor/reason-bound confirmed repair intent requires a second
protected receipt verifier, an unchanged ownership digest and re-peek.
The actual Niobium Table adapter creates the immutable row conditionally
(no replace/upsert). Partition scope digest plus row ownership key derived
from original sequence, broker ID, body and ownership digest prevents two
different repair IDs owning the same evidence/snapshot. Same exact approved
request can read its prior intent; lost create responses require exact
ETag-backed readback, changed fingerprint rejects. Audit contains the
operator actor/reason, action and redacted evidence. This is an admission
record, not execution or broker settlement. A future consumer must
revalidate actual current target ownership and use the target CAS; a repair
intent cannot bypass #24 gate permits, #20 attempt/receipt semantics, or
queue settlement safeguards. The explicitly authorized normal coordinator
repair below is one operation only; no automatic broker redrive exists.

## Integration and actual TEST gaps

The framework candidate was built locally (default 1.0.0 package is not a
release), and the application adapter was compiled against its exact local
DLL through a proof-only MSBuild Reference. The application project files
and lockfiles are unchanged. Do not copy the temporary proof reference into
product source. Integrate the actual reviewed and released
Niobium.Messaging.ServiceBus version and refresh lockfiles before compiling
the application adapter normally. The current framework detector follows reverse project dependencies: this
change selects both Niobium.Messaging.ServiceBus and its direct dependent
Niobium.Platform.ServiceBus, plus the non-packable test project. Obtain
normal approval for that exact package scope; no release was attempted.

Compose only on a private authorized operator host with environment-bound
Data Receiver identity, exact namespace/queue config and protected receipt
verifiers. Use existing #19/#20 Table/Blob adapters, and verify active route
plus current owning group binding digests in the trusted route adapter
before even admitting an explicit repair. Do not grant sender/admin broker
permissions merely to inspect. Provision the repair intent table via
reviewed deployment. A future execution path needs actual gate/target CAS,
bounded continuation/backoff and deliberate settlement policy. Never remove
malformed or ambiguous messages just because an intent exists.

Controlled Basic TEST still needs fictional malformed/transient/exhausted
inputs, actual native envelope/ID readback, confirm original DLQ preserved
while repair intent is admitted, independently reconcile application target
state and queue/DLQ counts, and separate approval for any actual operation
beyond readback. No live broker, provider, data, settlement or redrive was
used for this candidate.

## Dedicated callable hosted operator profile

Opt in with Intelliman:DeadLetterOperator:Enabled = true on a **dedicated
configured hosted Dispatcher** with Direct/Relay, consuming workers,
onboarding, WAHA runtime, watchers, other optional roles and probes disabled.
This host is separate from the active relay; Program returns before any normal
worker registration or mapping. The historical TEST-only deployment evidence
below is preserved for exactly its old scope and is not PROD qualification.

The owning deployment injects one verified scope: `Relay:RecoveryControl:CustodyEnvironment`
matches the configured hosted label only for durable key naming;
`Relay:RecoveryControl:ServiceBusNamespace` names the exact canonical owning
namespace; `Storage:ApplicationState` and `Storage:Media` are the exact canonical
owning Azure endpoints. The dedicated `DeadLetterOperator` settings
`Namespace`, `TableEndpoint` and `BlobEndpoint` must match those values.
The namespace alias and fixed dispatch queue keep the existing historical
durable scope key when the same owning resources are configured.

All remaining role settings are under Intelliman:DeadLetterOperator.
Supply OwningAppName matching actual native app metadata and ClientId matching
both the selected existing managed identity and its native process metadata. Reuse the existing
WHATSAPP_SENDER_OPERATOR_KEY and Relay:RecoveryControl:OperatorTenantId /
OperatorSubjectId (the configured owning actor); no additional credential or
actor. PublisherApp/PublisherComponent, optional RecoveryPublisherApp/
RecoveryPublisherComponent and explicitly enabled independent Preprocessor pair
must match the corresponding existing owning Dapr projection exactly.
RoutingRevision, AccountAlias, CatalogAccountFingerprint, Routes and
Destinations are its private owning route projection. The current attempt cap
is authoritative from each target row (legacy/default 3). No names or account
details are supplied by a request; all clients use the explicitly selected
existing managed identity. Scope configuration is not proof of actual cloud
role assignment; a future protected deployment must separately verify real
native ownership, exact existing data-plane authority and least-privilege
scope. Old installations must be qualified with the exact existing settings,
not guessed or rekeyed. No actual deployment or new grants are included in
this source change.

The browser asset shell and its static script use GET; operation endpoints
use POST. All are loopback only, no query or forwarded requests, no-cache;
operations require the existing private operator bearer convention plus
X-Intelliman-Operation: dead-letter. Use a private container exec/bridge
rather than public ingress. Never include credentials in URL or logs.

For the private browser review at /operator/dead-letter, open the
authenticated private loopback shell (not public ingress). Enter the existing
operator credential once in memory, inspect the first page, follow opaque next
pages, select evidence and preview the exact action/target. The safe validated owning custody label (TEST or PROD) is rendered by the server;
no namespace or identity is placed in the shell. Browser evidence selection
requires the label's exact environment and dispatch queue representation and
consistent already-private scope across the page/continuation; actual server
scope authorization still controls every preview and record. The UI locks
additional changes on an ambiguous recording and offers readback of the same
receipt; it never executes a delivery. Browser-only /ui API serializes exact
numeric versions as decimal strings, without changing the machine API.
No provider positions, credential, evidence or receipt are persisted by the
browser. Existing legacy readback remains available on the authenticated
machine API; new browser intents use opaque evidence only.

- /operator/dead-letter/inspect: JSON maximumMessages (1–50) and optional
  opaque continuation returned by the previous observation. Omit continuation
  to start a new scan; retain it unchanged. New evidence includes opaque
  EvidenceId and EvidenceReference; SequenceNumber=-1 is an obsolete
  compatibility sentinel, not a broker position. The explicit Service Bus
  compatibility edge maps at most five native rows per request with exact
  neutral point readback (follow the continuation even for a short page).
  A legacy client may still supply fromSequenceNumber instead of continuation
  while reading old evidence; never supply both. New intents require the
  opaque representation; legacy evidence only supports existing recorded
  intent readback/reverification. Existing durable repair
  ownership keys and recorded native positions are preserved privately: a new
  representation of the same delivery cannot create a second intent. A
  vanished row or a changed native/reference association blocks preview.
- /operator/dead-letter/preview: JSON evidence (one exact returned item),
  action (RepairAction numeric enum), repairId (stable UUID), reason and
  optional targetKey. The initial preview lists eligible exhausted targets
  as logical target keys and current operation/version/attempt count.
  Select one targetKey and repeat preview before admitting ResumeExhausted.
  Returns preview and request with a five-minute HMAC receipt bound to
  the authenticated actor, exact evidence/action/target, repair ID, reason
  and current ownership digest.
  The server generates its own process-local HMAC key; no additional
  operator-maintained secret. Restart invalidates previews, not durable intents. Keep this private host
  single-replica; a preview is local to that process.
- /operator/dead-letter/admit: explicit authenticated POST confirmation.
  JSON repairId (same stable UUID), reason (same), request (unchanged preview),
  expectedOwnershipSha256 (preview value), confirm=true. Records conditional
  repair grant with actor/reason, selected immutable target operation, version,
  ETag, next attempt and publication/manifest ownership. Returns job/repair ID,
  ownershipKey and executableGrant; executionAvailable=false on this dedicated
  inspection host. The operator never settles the original DLQ row.
- /operator/dead-letter/status: bearer-only authenticated exact point read
  of previously recorded intent using repairId, evidence and
  expectedOwnershipSha256. No broker I/O and no re-admission. This allows
  readback after a lost response even after the preview receipt expires;
  returned originalNotSettledByOperator describes our action, not a claim
  that other actors have not changed the DLQ since admission.

The route projection uses the identical configured fingerprint/group digest
formula as CatalogDispatchBindings from the durable Dispatcher candidate.
It establishes configuration continuity, not a live provider identity check.
Extract this formula into the common binding helper when merging the two
features so they cannot drift.

## Explicit one-use execution on the normal configured gated Dispatcher

Opt in only on the existing consuming durable configured hosted Dispatcher with
Relay:RecoveryControl:Enabled and Relay:DurableDispatch:RepairExecution:Enabled.
Reuse its mapped owning RecoveryScope/actor and WHATSAPP_SENDER_OPERATOR_KEY.
The same configured custody label, namespace and canonical Table/Blob endpoints
as the separate inspector must be provided and independently qualified by the
protected deployment. No additional actor or credential. The explicit opt-in must qualify before
role precedence, and the initial configured custody projection is retained
by Direct composition; a changed post-composition namespace/storage/actor
refuses. Register only after exact native publisher admission (including any
configured independent Preprocessor pair), the one real conditional gate,
and the same existing composed admission and session credentials/owner. A
post-composition credential or publisher change or duplicate registration
refuses before installing the repair intent store; credentials are compared
privately, never exposed or replaced. The Core gets
an immutable owner scope/actor authority, so a different caller scope or actor
cannot even read a repair grant. The existing scope and ownership key format is
unchanged; no historical record migration, no automatic execution or new grant. Grant the Dispatcher read-only access to the approved
repair intent table; inspection host has create-if-absent access. Do not
grant it broker DLQ settlement/send rights just for repair.

POST /operator/dead-letter/execute on the owning Dispatcher's loopback operator
surface, same bearer and X-Intelliman-Operation: dead-letter. JSON:
ownershipKey (from admission), repairId (same UUID), confirm=true. This route
is not mapped on the dedicated inspection host. It point-reads the exact
durable grant, requires matching authenticated actor, immutable publication
source/post/payload, active revision/live owning binding, exact whole manifest
and current ownership digest, and the selected target's original ETag,
version, operation index and granted attempt. No raw job, group or new
business ID can be supplied to the endpoint.

A repair is only eligible when the selected existing operation is Ready and
has exhausted its frozen ordinary attempt cap (default three). The actual #24 gate grants the same
bounded claim permit as ordinary work, checked before and after target CAS
and at the transport submission deadline. The conditional claim atomically
records repair ID, grant fingerprint, operation and granted attempt in the
target state. Exactly one extra operation is submitted through the ordinary
receipt transport, conditional acknowledgement and known-identity
reconciliation; do not reset attempts or receipts. A confirmed accepted
operation retains its repair ID with its provider receipt. Other targets
and following album operations are not part of this one-use grant.

If claim or acknowledgement response is lost, exact readback is required.
Only the current invocation's distinct claim ID may start transport; further
calls with the same grant return observed status without submission.
Concurrent different callers cannot win the same target ETag. A proven
pre-submit refusal consumes the grant and increments attempts; a different
individually authorized repair of the changed Ready state may add one more
attempt. After an unknown result, the ordinary cap remains exhausted even
after its reconciliation window; no automatic extra retry and no blind
operator reattempt. Explicit ReconcileUncertain remains a recorded intent
until exact or otherwise separately authorized recovery evidence is
available; current WAHA history does not establish that evidence. The
latest grant marker persists through completion, and accepted receipts
record its repair ID; older grant retries also fail their stale original
version/ETag even if superseded by a later individually approved grant.
This is not an exhaustive historical execution ledger for every failed
grant: immutable admission rows and authoritative latest state are retained.

An aggregate ownership digest is a verified set of point reads, not a
transaction across publication and target partitions. The final selected
target ETag CAS is the atomic admission boundary; siblings can progress
after the aggregate read but the repair cannot change their state or
submit their operations. Never settle/delete/purge/redrive the original
DLQ row based on admission, execution response, ambiguity or operator click.
No broker operation is part of this endpoint.

## Evidence and remaining release / TEST work

In-memory HTTP tests exercise both separate registrations and endpoints,
one actor/reason/target/ownership signed preview, unauthorized/stale
rejection, exact status readback and explicit one-use execution through the
actual named WAHA receipt client over fictional SDK transport. Synthetic
Niobium Table SDK conditional requests prove competing CAS claims,
persisted attempt/repair ID and exact readback; Core fixtures prove lost
claim/ack response, partial album preservation, ordinary attempt cap,
distinct individually approved repair, wrong actor/revision/binding,
paused/expired permit, and unknown result refusal. No native host or real
broker, group, account, provider, deployment, or send was used. Release the
reviewed shared candidates and update consuming pins/locks normally, wire
the actual gate and private TEST least-privilege grants/table, and perform
the separately authorized controlled Basic-tier receipt before acceptance.
