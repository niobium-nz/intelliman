# Isolated cloud-sender hosted session-notice proof (#24)

> **Historical fixture.** See the [fixture guide](../../../docs/development/native-test-fixture-workflow.md) and [parity requirements](../../../docs/development/environment-parity-audit.md) for current scope. Preserve the original receipt and avoid replaying its operations.

Read the [model proof](model-proof.md) and [subsequent isolated TEST receipt](actual-test-receipt.md) together. The original fixture targeted **same-instance** startup and periodic session-notice execution. It does not
start the product sender, Reader, Edge, a queue, WAHA or any email provider.
Prior TEST [native cron proof](../../../docs/development/im117-cron-2000-actual-receipt.md)
proved natural cloud activation and a real periodic publication worker, not
this specific service. Prior isolated native notice Table proof (receipt
`e266272`) established coordinator/conditional storage but not hosted startup
or periodic execution. This fixture avoids another queue or cron trial.

The baseline is combined `903af603e90e06f8a4672f4b881626c9d0412139`, tree
`053ce0a964957f91178fcd5b9444d9c423e152fc`. The fixture's bootstrap checks
all 41 exact source-file SHA-256 values, including every linked contract
and `SessionNoticeHostedService.cs`. It extracts the unchanged contiguous
product `SessionNoticeSettings`, `IRecoverySessionObserver` and
`SessionNoticeHostedService` class declarations after verifying the full
original file hash, and compiles them with the actual product notice
coordinator, delivery and Table store. This deliberately omits the product
Resend/WAHA implementations and registration adapter; those roles are
already tested by existing `SessionNoticeHostedTests`/registration tests.
The fixture DI uses the same actual scoped store/coordinator/delivery and
single background service registration, and injects only a scripted
fictional sender observer/handoff. It is not a complete deployed product host.

The real run uses `TimeProvider.System` and the unchanged one-minute
`Task.Delay` in the actual class. After startup a scripted AuthenticationNeeded
observation and successful fictional handoff must create the exact v1
monitor and one terminal intent. Without restarting or manually advancing
the real clock, the second scheduled sweep must see Working and persist v2,
a second distinct terminal intent, matching observed timestamps at least
60 seconds apart and the original accepted row/ETag unchanged. Both sweeps
require actual product summary logs and independent SDK physical Table
readback; zero Reader partitions, no cursor for these complete first pages,
exact three final rows, two calls and one worker instance. Then cancel/stop
within a ten-second bound. No normal actual notice table or queue data.

The bootstrap uses the exact immutable official SDK image, x64 and SDK
10.0.405 check, separately verified 34 raw packages in a sole flat feed,
fresh-empty global package cache, and exact source manifest. Offline
self-test uses actual Azure SDK requests intercepted by a non-network
transport and a manually released synthetic clock timer for its second
iteration. A separate `--self-test-real-clock` option uses the same fake
SDK transport but actual system time; neither contacts Azure or an external
provider. The real job execution uses only `--execute`, strict existing
TEST storage account, a nonce-only table and an explicitly scoped managed
identity. No actual Azure deployment/launch is done by this source.

A separate, one-use management model creates **only** four fresh resources:
nonce Table, UAMI, table-specific Storage Table Data Contributor grant,
and one manual Consumption Job in the existing TEST environment. No queues,
new storage accounts, changes to existing apps/identities/roles, secrets,
Dapr, public ingress, providers or recipients. One replica (1 vCPU, 2GiB),
600-second outer cap, no retries, four-minute internal runtime cap after
bootstrap, and exact cleanup after terminal verification. Maximum compute
600 vCPU-s/1200 GiB-s plus small Table operations; billed cost unknown.
Before any authorized trial exact four absent IDs, Create-only What-if,
identity/role/command readback, no prior executions and unchanged original
TEST resources must be confirmed. After exactly one start, reconcile terminal
and sanitized evidence; no retry on failure/unknown. Clean only those four
verified owned fixture resources and confirm absence and unchanged originals.
