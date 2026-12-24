# Basic Service Bus DLQ inspection and repair intent (IM-116 / #22)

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
queue settlement safeguards. No automatic redrive exists here.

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
