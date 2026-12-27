# Replay owned-custody compatibility

> **Historical record.** [Pause recovery, resume a job or authorize replay](operator-replay-runtime.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

Replay request evidence already contains the durable environment label.
Recognizing both hosted schema labels in the pure ledger does not authorize
a different identity, account, source, or execution. The original reader,
replay admission/status, execution coordinator, and Table replay/lookup
adapters use one registered owning recovery scope. Foreign scope, actor,
source, or account cannot reach their owned storage or mutate custody. Admission
checks the exact requested source and logical job/target digests, bounded reason,
replay identity and preview digest before its first custody read, including
when a receipt for the specified ID already exists. Malformed or foreign
selections never become a storage probe.
The exact TEST partition, request hash, conditional ETag, original immutable
state and replay receipt formats stay unchanged; equivalent PROD-shaped
fictional stores use their own partition and evidence. No storage fallback
or cross-environment lookup is introduced.

This is a source-only prerequisite to the common recovery operator
configuration. The existing hosted TEST-only endpoint, recovery bootstrap,
and replay admission gate remain deliberately unchanged pending the distinct
verified common host/authority/deployment model. Merely accepting this source
does not authorize an enabled PROD recovery profile, a provider send,
deliberate replay, queue operation, route or grant. Fictional paired
custody tests do not assert live eligibility.

Audit-only status matches the exact requested receipt, owning actor and account,
but the audit does not carry the original source key. Until an exact replay
custody row binds current source ownership, it returns only a redacted,
non-executable AwaitingCustody state with no job, target or operation details.
No source scan, implicit admission, historical rewrite or provider read.
The dashboard recognizes only this redacted state; a wrong receipt or
unexpected identifiers cannot become executable choices.
