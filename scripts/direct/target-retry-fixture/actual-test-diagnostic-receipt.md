# IM-116 / #22: native changed retry-policy custody, official package graph

Result: **PASS**, one isolated TEST job execution, 2026-12-25 03:18:48–03:20:34 UTC (106 seconds), terminal Succeeded. This separate diagnostic trial does not assert the cause of the first unsuccessful trial (see actual-test-first-receipt.md). No retry of that execution or of this one.

## Exact custody
- Product main `3db4ce845946decd38dc04a63eb9e1cd41801ebf`; diagnostic harness `fc0ca13fc876d347837e8fa29adcc4c3c81dc492`; exact model `bec638bc41ed66df112fe49a1c913276069bea55`.
- Compiled model SHA256 `a830e8afe7ad7a65cb2fc8dea896bb3e9c4e1d5a09ae6c2b55ebdd5593ba2e99`; exact verifier and startup hashes recorded in diagnostic-model-proof.md. Fresh official MCR SDK immutable manifest/config digest verified against Linux amd64 SDK10.0.405.
- Current existing isolated West US 2 Consumption TEST environment, shared-key-disabled storage and Basic namespace management metadata checked. Original five apps stopped, both existing queues empty, 18 exact known grants and all 22 original scoped grants, seven existing jobs verified.
- Fresh nonce: four absent resource IDs (one physical fictional target Table, one UAMI, one Table-only Writer child role, one bounded manual ACA job), no existing assignment changes. What-if exactly four Create, 22 independently verified existing Ignore. Single deployment HTTP201, exact four resource and role readback; repeat after role propagation, no prior execution. Single manual start HTTP200, no overrides, one exact execution; retry limit zero, cap 600s.
- Actual job retrieved 89 raw public hash-locked packages with zero transport retries, verified three official signed Niobium .122 package artifacts, restored from sole local flat source into a fresh cache and performed both offline and real builds. Full evidence readback recorded all eight expected markers in exact order.

## Sanitized witnessed markers
```text
BOOT retry-fixture stage=arguments
BOOT retry-fixture stage=sdk
BOOT retry-fixture stage=identity-readiness
BOOT retry-fixture stage=work-directory
BOOT retry-fixture stage=public-source-fetch
BOOT retry-fixture stage=exact-source-checkout
BOOT retry-fixture stage=public-raw-feed
BOOT retry-fixture public-feed-complete packages=89 retryUsed=0
BOOT retry-fixture stage=locked-bootstrap
BOOT retry-fixture stage=restore-arguments
BOOT retry-fixture stage=restore-sdk
BOOT retry-fixture stage=exact-product-tree
BOOT retry-fixture stage=fresh-cache
BOOT retry-fixture stage=raw-manifest
BOOT retry-fixture stage=exact-flat-hashes
BOOT retry-fixture stage=signature-niobium.whatsapp.waha
BOOT retry-fixture stage=signature-niobium.messaging.dapr
BOOT retry-fixture stage=signature-niobium.messaging.servicebus
BOOT retry-fixture stage=locked-restore
BOOT retry-fixture stage=restored-cache-hashes
BOOT retry-fixture stage=offline-build
BOOT retry-fixture stage=offline-selftest
EVIDENCE synthetic deferred cap=2 initialBackoff=7 maxBackoff=14 attempts=1 partialReceipt=1 siblingReceipts=2 callback=RETRY sweepExamined=0 providerCalls=4 gateCalls=4 targetETagsUnchanged=true
EVIDENCE synthetic restarted configuredCap=5 frozenCap=2 beforeDueExamined=0 dueExamined=1 attempts=2 exhausted=true staleETagRejected=true originalPartialReceipt=true siblingETagUnchanged=true providerCalls=5 gateCalls=5
EVIDENCE synthetic repair grantedAttempt=3 sameJob=true consumed=true repeatReadbackOnly=true finalCallback=SUCCESS finalSweepExamined=0 targetRows=2 manifestRows=1 cursorRows=1 providerCalls=6 gateCalls=6 earlierReceiptsUnchanged=true siblingETagUnchanged=true
PASS offline target retry mapped callback, native SDK transport fixture; no Azure/provider
BOOT retry-fixture stage=real-build
BOOT retry-fixture stage=locked-bootstrap-complete
BOOT retry-fixture stage=execution-deadline
BOOT retry-fixture stage=actual-execution
EVIDENCE actual deferred cap=2 initialBackoff=7 maxBackoff=14 attempts=1 partialReceipt=1 siblingReceipts=2 callback=RETRY sweepExamined=0 providerCalls=4 gateCalls=4 targetETagsUnchanged=true
EVIDENCE actual restarted configuredCap=5 frozenCap=2 beforeDueExamined=0 dueExamined=1 attempts=2 exhausted=true staleETagRejected=true originalPartialReceipt=true siblingETagUnchanged=true providerCalls=5 gateCalls=5
EVIDENCE actual repair grantedAttempt=3 sameJob=true consumed=true repeatReadbackOnly=true finalCallback=SUCCESS finalSweepExamined=0 targetRows=2 manifestRows=1 cursorRows=1 providerCalls=6 gateCalls=6 earlierReceiptsUnchanged=true siblingETagUnchanged=true
PASS actual isolated target retry custody; loopback callback and fictional transport only
```

Actual Table SDK persisted/read back target claims, ETags, partial image and sibling receipts, immutable cap 2 and retry delay 7/14. Actual mapped HTTP callback and recovery sweep did not consume admission before persisted due; reconstructed runtime configured cap 5 could not override frozen cap 2. At due exactly one eligible scripted retry exhausted ordinary budget; stale ETag rejected, sibling ETag and earlier provider receipts unchanged. Individually granted same-job repair attempt 3 was consumed once; repeated repair readback only, final callback SUCCESS and sweep zero. Controlled fixture clock and immutable publication/binding, authority/repair grant and provider transport are fictional; no real broker, Dapr sidecar, Blob, WhatsApp provider/account/recipient, actual external message, or PROD action. Earlier native Phase A/B separately establishes original Dapr/Basic DLQ, actual publication/Blob and durable repair grant custody. This proof specifically covers the new retry-policy persistence/dispatch boundary; it does not imply verified actual provider receipt semantics.

## Cleanup
Exact post-execution ownership/grant and original baseline independently verified with execution count one. One exact DELETE per fixture resource, results HTTP202/200/204/200. All four exact resource IDs independently absent afterward, zero residual grants both scope and principal; original apps/queues/roles/storage/ACA/jobs unchanged. No other resources removed or modified. No credentials, actual account IDs or raw tenant/principal identifiers retained in this receipt.

Prepared by delegated automated technical agent.
