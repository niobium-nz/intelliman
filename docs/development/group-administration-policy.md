# Scoped group administration (#29, IM-123): offline model

> **Historical record.** [Authorize group membership reads and changes](group-administration-operator.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

This source-only slice models an explicit operator command; it does not register
a host, queue, Table, web endpoint, WAHA client, scheduled policy, or invitation
automation. The deployed forwarding and onboarding paths remain unchanged.
The separate #28 shared admin client must be published/pinned through its own
reviewed release; an actual sender account and TEST membership change are not
established by these fixtures.

Trusted composition selects TEST/PROD, routing revision, exact group and account
aliases, exact private group address and independently verified sender identity.
The verified Entra tenant + subject comes from the authenticated operator context,
never a request field. Scope holds the operator allowlist and manually maintained
owner-controlled administrator inventory (minimum two distinct identities).
A private inventory adapter must verify the actual owning runtime and group,
complete member/pending lists and current role. The policy refuses stale,
incomplete, inconsistent or ambiguous data, wrong environment/account/group,
non-admin sender, lost owner redundancy and duplicate identity. It protects
every configured owner and the sender including independently observed aliases.
A verified secondary alias is protection evidence, not a second mutation target.
No invite, granting of rights or automatic owner/account assignment.

A command freezes environment, revision, actor, operation, reason, ordered
opaque targets and a scope fingerprint. An already-present approval or
already-absent removal is recorded as already completed only against a complete
current inventory. A missing pending request is not permission to add a member.
Unknown permissions are not success. Store the audit record in the private
environment and create only by (environment, command ID); repeat requests must
match the fingerprint, never replan an existing command. Keep raw target and
actor identifiers and reason out of public logs and telemetry.

Before a provider mutation, win a conditional transition on the exact saved
record and recheck current permissions, group binding, inventory and redundancy.
Expose only still-eligible target IDs in the bounded 30-second submission window
(which never outlives inventory freshness). The actual runtime must continue
exclusive ownership and refuse expired authority immediately before submission.
A provider acknowledgement is a per-participant acceptance response, not
independent post-mutation membership verification. Missing, conflicting or
unmatched provider evidence is unknown. A lost response or crash after claim
must be reconciled by private readback; never automatically resubmit an unknown
operation or treat a duplicate command as a new one. An independently authorized
new command is required for a later unresolved action.

The store interface is a contract for conditional creation/replacement, not
implemented Azure persistence. Integration must add scoped operator authentication,
validate stored audit schema/key/fingerprint at readback, ensure conditional
ETag CAS, receipt handling, bounded native provider calls and actual current
inventory readback. Configure a dedicated administration mode/queue without
a Reader or Preprocessor. Keep payloads, credentials, group addresses and
actor/participant identities private. Test a protected owner, ordinary member
and approved pending request in an expressly authorized TEST group; confirm
permissions before and after, audit outcomes, and restore stopped standby.
Neither live group changes nor release acceptance are part of this offline model.
