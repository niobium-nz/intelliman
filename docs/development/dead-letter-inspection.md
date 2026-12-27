# Basic queue failure handling (#22 / IM-116)

> **Historical record.** [Inspect the Basic dead-letter queue and admit repairs](basic-dead-letter-repair.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

## Verified present boundary

The consuming project pins Niobium.Messaging.Dapr 5.0.96, source commit
[d7ab2f938](https://github.com/niobium-nz/Niobium/tree/d7ab2f938d15a98cb75bfb512c6e2d21d4334063/Niobium.Messaging.Dapr).
Its documented publication acknowledgement is HTTP 204, and its mapped private
callback returns SUCCESS only after the handler has returned successfully with
a live token; malformed or failed callbacks return RETRY. It does not provide a
native Service Bus DLQ peek, repair, broker settlement, deduplication or an
application-level durable retry ledger. Intelliman's existing Direct dispatcher
uses that interface on dispatchpostcommand; its inspected deployment checks
require Basic queues with 1-minute lock and maximum delivery count 10.
The application outbox and per-target ledger remain responsible for durable
handoff, backoff, explicit uncertain outcomes and existing target progress.

Dapr's [Azure Service Bus queues documentation](https://docs.dapr.io/reference/components-reference/supported-pubsub/setup-azure-servicebus-queues/)
describes its separate application dead-letter-topic queue and retry policy.
That is different from the broker's native DLQ; no currently shipped Dapr callback
can enumerate an existing native DLQ. A separate application queue is not a substitute
for inspecting broker-exhausted/malformed messages. This slice does not enable either
a new Dapr subscription or a broker policy.

Microsoft documents the [native DLQ](https://learn.microsoft.com/en-us/azure/service-bus-messaging/service-bus-dead-letter-queues)
on queues, [non-destructive peek](https://learn.microsoft.com/en-us/azure/service-bus-messaging/message-browsing),
and .NET SDK [SubQueue selection](https://learn.microsoft.com/en-us/dotnet/api/azure.messaging.servicebus.servicebusreceiveroptions.subqueue)
and [sequence-based PeekMessagesAsync](https://learn.microsoft.com/en-us/dotnet/api/azure.messaging.servicebus.servicebusreceiver.peekmessagesasync).
The documented SDK surface permits an isolated framework integration using
ServiceBusReceiverOptions.SubQueue=DeadLetter, PrefetchCount=0 and explicit
bounded peeks. The application does not reference Azure.Messaging.ServiceBus
and no native receiver was run; an actual Niobium framework adapter should own
these transport mechanics. Basic does not support
[broker duplicate detection](https://learn.microsoft.com/en-us/azure/service-bus-messaging/duplicate-detection)
or [transactions](https://learn.microsoft.com/en-us/azure/service-bus-messaging/service-bus-transactions);
there is no atomic complete-and-resend or automatic forwarding assumption.

## Offline slice

Inspect one configured environment/namespace/queue at a time, at most 50
messages per read, explicit inclusive sequence cursor. A short or empty page
does not prove permanent absence. Report only sequence, bounded body length,
digest, normalized reason and delivery count, and a validated logical job digest
when the raw input matches the configured Dapr envelope. The existing framework
callback decoder is private; the provisional read-only decoder mirrors its typed
dispatch validation, not provider authorization. Exact broker raw envelope
shape must be checked in TEST; unidentified payload remains in DLQ. No raw body,
broker MessageId, provider payload or free-form reason is exposed in previews.

A repair preview re-peeks the exact sequence and requires the same scoped
evidence; verifies a protected receipt granting the requested action (the
reference alone does not confer authorization); and matches authoritative frozen
job/target recovery evidence. The future durable state adapter must decode
and compare the original command to the saved frozen payload and correlate the
exact observed raw body digest. The raw CloudEvent digest by itself is not
the durable application payload digest. Malformed messages may be inspected but
cannot become dispatch; unclear/uncertain targets permit reconciliation only;
exhausted known jobs without uncertain targets permit a preview of how to resume
existing state at its exact version, rather than reset completed targets. Complete,
missing, mismatched, replaced, unidentified and invalid work are not resumed.
An oversized body cannot be used as verified repair evidence. The entire slice
has no send, receive-lock, settlement, state write or real broker connector.

## Remaining isolated TEST gate

1. Verify a reviewed shared framework integration using actual Azure SDK and
   scoped TEST receive permission; demonstrate that peek reads native Basic
   DLQ and changes no queue counts. Verify raw broker CloudEvent fields instead
   of assuming they match the callback fields.
2. Send only synthetic TEST commands under approved isolated scope; demonstrate
   configured transient/backoff, permanent/malformed and exhausted work, exact
   application and queue/DLQ state, existing successful target preservation.
3. Wire protected receipt verification and conditional durable repair state
   transitions, recheck current version and receipt, match exact frozen job,
   and reconcile unknown sends before any resume. Preserve the original DLQ
   message until durable transfer and outcome are verified; if a later reviewed
   settlement operation is needed, use a lock on the exact message rather than
   receive-and-delete. An expired or ambiguous lock/ack cannot be assumed to
   establish success. No Basic-tier atomic forwarding or dedupe.
4. Prove actual counts, original custody and retry state through restart,
   acceptance uncertainty and repair. No live recipients or PROD activation
   follow from this offline work.
