# Replay owned-custody compatibility

Replay request evidence already contains the durable environment label.
Recognizing both hosted schema labels in the pure ledger does not authorize
a different identity, account, source, or execution. The original reader,
replay admission/status, execution coordinator, and Table replay/lookup
adapters use one registered owning recovery scope. Foreign scope, actor,
source, or account cannot reach their owned storage or mutate custody.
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
