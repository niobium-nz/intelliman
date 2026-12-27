# Private invitation admission (#172), offline only

> **Historical record.** [Validate consent and deliver an existing invitation link](invitation-consent-table-projection.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

This is an isolated contract, conditional audit and policy model. The invitation
feature is disabled by default. The versioned command defines the dedicated
queue name but no Dapr subscription, role grant, provider, storage or host wiring
is introduced. Wire data is one explicit E.164 number, stable business UUID,
logical destination alias, optional owning sender qualifier, and bounded UTC
validity. Strict JSON rejects additional or duplicate fields; no raw group IDs,
links, free-form message, batches or inferred country codes. Syntax does not
prove a real mobile account. Only trusted producer configuration and independently
verified recipient consent authorize a particular owner-enabled group binding.
Consent may be revoked; recheck scope, consent and opt-out before claim. A bare
alias that appears across accounts is ambiguous even when one binding is disabled.

The private audit keeps a keyed recipient/request commitment, never the raw
phone or link. Keep the commitment key and version private and available through
the retention horizon; rotate only with safe dedup migration. The frozen
binding digest must cover the actual owning account/group; separately pin the
owner-approved existing link identity. Never redirect a repointed alias or
select a different owner. An already-member result requires a current verified
membership observation; invalid or unavailable contact/identity is never consent.

Persist the initial audit before any provider action. Compare duplicate command
IDs against the immutable request commitment. Claim a single attempt and both
per-producer and per-group hourly quota counters atomically in the same scoped
storage partition (future adapter) before allowing submission. Quota defaults
5/hour each, cap 20, not a capacity SLA. A failed quota reservation must not
submit. Only two conservative preflight deferrals are modeled, before any
submission claim. Recheck the exact owner, permission, group/link identity,
verified contact and current consent immediately before the conditional claim.
Its 30-second window is also bounded by proof, command and consent expiry.
An ambiguous commit or lost response is never fresh submission authority;
recover by point read and record uncertainty, never replay an existing claim.
A provider acceptance ID is not handset receipt and does not mean the person
joined. The provider interface is abstract; no fixed invite copy or actual send
method is implemented.

## Pinned provider evidence

WAHA Core NOWEB 2026.11.1 at
[exact source](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/api/groups.controller.ts)
exposes GET of the current group invite code, separate invalidate/revoke, and
the existing group add operation. The
[NOWEB source](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/core/engines/noweb/session.noweb.core.ts)
uses the existing code getter, and the
[provider docs](https://waha.devlike.pro/docs/how-to/groups/#invite-code)
describe obtaining that link; [sending docs](https://waha.devlike.pro/docs/how-to/send-messages/)
describe one-to-one messaging. Neither the selected controller nor these
documented public APIs establish a recipient-specific native invitation
operation. The existing relay guard admits only group-addressed post sends,
not private recipient messages or invite-code GET. Do not widen that guard.
The model therefore supports only owner-enabled existing-link mode and rejects
native mode; no actual link acquisition or private send adapter is implemented.
An ordinary link can be forwarded and is not single-use. Never silently add
someone, change group privacy, rotate an invite code, approve a join or fall back
after a privacy refusal.

Remaining: separately authorize queue producers, storage and operator runtime;
use a scoped private destination resolution, exact contact/LID lookup, current
owner/admin and membership proof; implement atomic Table/ETag audit + quota
readback, bounded private retention and redacted completion/DLQ telemetry (no
phone, link, credential or raw group ID). Verify actual native capability if
ever selected, and test only one explicitly consenting recipient and one
owner-approved TEST group, with duplicate delivery proof and independent
receipt/unchanged membership, then restore standby. No PROD, link read,
membership change, send or deployment is authorized by this model.
