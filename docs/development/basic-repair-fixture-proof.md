# IM-116 / #22 isolated application/storage repair receipt

> **Historical record.** [Inspect the Basic dead-letter queue and admit repairs](basic-dead-letter-repair.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

Source-only proof against Intelliman `6a05ad435c68068b1cf1e50e5bddfde38214a581` and private reliability adapters at Niobium `91c778f1e0bcf6a176ed6393b822bcc1b9cdd2b4`. The five new Server tests ran on .NET 10.0.405 in a clean source archive, Release compilation 0 warnings / 0 errors, direct MTP 5 passed / 0 failed / 0 skipped. This is the ordinary Direct build; no AI adapter was needed or exercised. No production source, routes, release allowlist, lockfiles or Phase A source changed.

## Evidence boundaries

The test creates fictional immutable publication and target manifest/row using actual Niobium Table repository contracts, mapped to exactly three fixture-prefixed table names. A synthetic Azure Table HTTP transport checks exact route, insert-only repair rows, If-Match conditional writes, lost committed responses, competing creates and ETag conflicts. The fixture-only Blob adapter uses the actual Azure Blob SDK against an isolated fake HTTP transport and exact physical container/content-addressed spelling. The actual `BlobPublicationPayloadStore` checks payload digest and length. All bytes are synthetic and no real Azure endpoint is used.

Actual `DurableDeadLetterRecoveryState`, inspection, admission and coordinator work on that state. The five cases prove:

- Ordinary coordinator persists three failures, refuses a fourth ordinary submission, and uses an explicit admitted grant for the fourth only.
- Two concurrent admissions of the same grant with a committed create response lost return the one exact durable intent. A different repair ID cannot overwrite it. Actor-bound status rejects a different subject.
- Competing target claims use actual conditional SDK ETags; committed claim/ack responses lost still result in one scripted accepted operation. Restart/readback cannot repeat the grant; exact receipt retains repair ID/attempt. A stale target ETag rejects a grant before submission.
- Corrupt payload refuses admission. A scripted unknown result consumes the one-use grant and does not permit blind repetition.
- Original synthetic DLQ evidence remains byte-for-byte intact through peek/admission/execution. Fixture table mappings reject an unmapped logical name and the product decoder rejects a physical fixture topic.

The gate issues scripted bounded permits and submission uses a strictly fictional in-process transport; no WAHA/session/real destinations or provider call is configured. This is actual SDK **synthetic response** evidence, not actual Azure Table/Blob traffic; the broker is a read-only fixture and does not prove actual DLQ preservation. The real Basic Phase A job is separately controlled.

The released decoder and coordinator are still deliberately bound to the normal logical topic/environment; the test envelope uses that logical topic. The test proves the isolated physical table/container naming and the physical-topic refusal, not decoding of a raw Dapr event from the disposable physical queue. For actual Phase B, independently review a fixture-only exact-topic and scope composition that admits only the selected nonce-named queue; do not edit/broaden the release allowlist, rewrite original broker evidence, or use active dispatch state. Create three separate disposable Tables and a new fixture-only Blob container; grant precise least privilege and preserve/store the original broker-body hash. If a full fixture composition cannot be reviewed as a scoped substitute, keep that gap explicit. Repeat the real state/repair and readback cases only under separate TEST authorization with the original DLQ preserved, then remove exact fixture resources and roles. Do not close #22 on these synthetic cases alone.
