# Private reliability operator, notification and dashboard runtime

> **Historical record.** [Pause recovery, resume a job or authorize replay](operator-replay-runtime.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

Source-only extension to [the combined reliability runtime](m2-runtime-handoff.md);
current released image/pins and stopped PROD remain unchanged. Every operation
described here is staged and disabled by default. Exact combined framework
PR #23 still needs actual published pins before ordinary CI/rollout.

- #22: the dedicated private TEST operator has actual bounded native DLQ
  inspect/preview/admit/status and no destructive broker operations. Exact
  old or malformed envelope and cross-pair publisher metadata are refused.
  A confirmed exhausted target selection writes an immutable repair permit;
  the separately opted-in owning gated Dispatcher can perform **one**
  additional audited attempt against the same original operation. The
  marker is saved in the target claim CAS; prior attempts/receipts and
  accepted siblings cannot reset or be resent. An uncertain extra attempt
  does not automatically replay. Receipt means provider acceptance, not
  recipient readback. A deliberate new replay is a separate work item.
- #24: actual TEST `Relay:RecoveryControl:Enabled` uses the existing
  mapped owner actor and role-local existing sender operator bearer. The
  conditional Table gate update plus audit/permit create is one same-partition
  SDK transaction. The coordinator checks the exact scope/target/version/
  ETag/claim and bounded permit deadline before and after claim; pause denies
  new admissions without interrupting already admitted completion. Private
  GET status and explicit POST pause/resume are mapped; action ID/reason
  replay is idempotent with exact audit readback. Deployment seeds the fresh
  gate explicitly (the runtime never silently unpauses a missing/existing
  gate). No worker or queue changes in the Table-only TEST projection.
- #24: the role-local session monitor, incident notices and reminder cadence
  are immutable/conditional Table state. Observe atomically replaces the
  monitor and creates each deterministic notice. Due notice pages retain
  their own fixed-cutoff cursor. The owning cloud sender hands off each
  exact claimed notification via existing public Niobium Resend **5.0.94**
  (whose Email abstraction is 5.0.94). This optional configuration uses a
  privately projected existing actor, authorized email From/To and TEST
  provider key; it never selects a recipient or sends by default. The
  typed-client pipeline removes internal service discovery, retries and
  request logging for this fixed external provider. A true client result
  is recorded as handoff, not recipient receipt; false/lost response is
  uncertain, not blind retransmission. Edge persists its own role-local
  notices without an email credential, and cloud scans separately scoped
  configured reader accounts. The current legacy reader API does not
  independently verify the linked account fingerprint, so its session
  observation remains unavailable; a configured cadence reminder can
  still be stored. Named sender's authenticated, selected supervisor
  reports actual session state. Nothing invents a provider expiry time.
- #31: the actual private dashboard reads only authoritative bounded source,
  intent, manifest, target and role-local monitor rows. It distinguishes
  pending, action-required, uncertain, accepted and unavailable; no
  new delivery store or provider calls. Existing recovery actor/credential;
  independent host observation is unavailable without independent proof.
  See [private dashboard](private-dashboard-runtime.md).

All 130 Core and 27 selected gated repair/notification/dashboard Server
fixtures passed in the combined local candidate, including actual Niobium
and Azure SDK HTTP fixtures, synthetic existing Resend client, one-use
repair after lost responses, no provider retry on 503, gate exact
transaction ETags, and private scoped status. Fifteen gate/onboarding
regressions also passed. Actual private assembly references and public
Resend 5.0.94 were restored only in disposable local project files; no
local paths or unpublishable placeholder versions are committed. After
the exact shared packages publish, pin them normally with existing Resend
5.0.94, regenerate official locks and rerun hosted tests. TEST Table state
and access templates are scoped, not deployed. Controlled real acceptance
and receipt verification remain, with PROD account/source/destination/
route choices and final #18 acceptance explicitly separate.
