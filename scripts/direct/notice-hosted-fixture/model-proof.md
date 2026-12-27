# Local exact hosted-notice fixture proof

> **Historical fixture.** See the [fixture guide](../../../docs/development/native-test-fixture-workflow.md) and [parity requirements](../../../docs/development/environment-parity-audit.md) for current scope. Preserve the original receipt and avoid replaying its operations.

- Application source `903af603e90e06f8a4672f4b881626c9d0412139`, tree
  `053ce0a964957f91178fcd5b9444d9c423e152fc`; harness pin
  `877519124673b841866806610d5dc0b76f76b5df`. Actual full product hosted file
  SHA-256 `d49038c10f23a3605964ea5b60ee3ac63b88f6224a16c395bf27e706c6d7e841`,
  exact extracted class/interface/settings body (only line endings normalized)
  `5e59cf2ad2e11656be7dfc832b811994475cf1a544fb057cb6b8ea4614f4ff5f`.
- Fresh-empty restore and both builds passed 0 warnings/errors; all 34 raw
  pinned packages verified pre/post restore, one local flat feed, no HTTP cache.
- Actual hosted loop against no-network SDK transport passed accelerated manual
  timer and independent actual *real wall-clock* timer tests. Real wall-clock
  startup v1 at 211ms; periodic v2 at 60279ms, exact 60187ms observed gap,
  two fictional HandedOff intents, original ETag unchanged, same worker, no Reader.
- Bicep 0.49.2 compiled ARM SHA-256
  `efbe2acc1c1bbaec1fb6f8f0bd35d8489b0faa86ccc59949d5720f97565c9764`.
  `verify-job.py` checks exact four resources, literal TEST scope, exact startup
  script, immutable official SDK, nonce-only names, queue/provider-free app,
  600s one-replica manual job and identity with one table-scoped grant.
- The isolated real job still requires current native preflight/What-if and
  a separate coordinated execution. No Azure operations, real account, sender,
  email or provider performed in this source-proof step.
