# Recovery control owning custody

> **Supporting reference.** [Pause recovery, resume a job or authorize replay](operator-replay-runtime.md).

The Table recovery control adapter receives the single registered sender
scope from composition. A caller may not substitute another scope object,
including one with the same label or account but different sources or
operators. Gate/audit reads and initialization validate that authority before
requesting a client. Initialization remains paused; it does not replace or
unpause existing state. Audit identifiers must be nonempty.

Conditional batch writes require the gate's exact owned environment/account,
the existing authoritative ETag and the same transition identity. An operator
audit must use an actor authorized by the registered scope. Normal, dispatch
and replay permits must name an owned source. Frozen admission, one-use
claim, lost-response readback and existing audit/partition/schema semantics
remain unchanged. Environment labels identify durable ownership; the adapter
does not choose a product capability based on their value.

The [control store](../../src/Intelliman.Server/Recovery/TableRecoveryControlStore.cs)
and [replay registration](../../src/Intelliman.Server/Recovery/RecoveryReplayEndpoint.cs)
accept the owning TEST or PROD scope. Replay requires the configured gated
Dispatcher, matching ownership and independent authorization. The
[maintenance bootstrap](../../src/Intelliman.Server/Recovery/RecoveryGateBootstrap.cs)
and isolated TEST deployment steps remain TEST-only. See the
[replay runbook](operator-replay-runtime.md) before any operation.

A paired
fictional Table SDK test exercises each owned label and rejects another scope,
account, role, operator, source and invalid audit identity before requesting
a client. It does not create actual infrastructure, grant access, send or
change any live state. Review and qualify the common configured host separately
before enabling it through the existing protected release process.
