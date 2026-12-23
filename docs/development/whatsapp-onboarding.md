# WhatsApp onboarding UI handoff (#171)

This branch is an implementation checkpoint, not deployed or complete. It starts with a provider-independent onboarding coordinator and offline tests. No existing operator, worker or deployment starts it.

- The catalog is scoped to one environment and owning runtime role. Reader and sender keep independent saved authentication. The same operator alias can identify the same underlying WhatsApp account in both roles, but it does not share the session.
- Account list reads the catalog without starting any session. Only an explicit link operation allocates a fresh runtime slot. Status/QR are private. Cancelling a pending link stops only its candidate; it never logs out, deletes or replaces an existing account. A completed scan must be reconciled rather than cancelled.
- Group aliases are scoped by account; a choice is bound to the verified account and current group metadata. Saving has a fresh inventory and a durable readback. When group access changes, the old alias remains visible but cannot be selected. No group send, membership mutation, or route start in this workflow.
- Existing sender and Edge supervisors each own one `default` session on their own isolated storage. The current flow stays unchanged; do not hand a new multi-session WAHA instance to a legacy worker or start competing consumers against its queue. Use a controlled onboarding runtime boundary and retain explicit route/worker activation separately.
- Remaining: concrete private operator UI, persistent catalog, WAHA-backed read and lifecycle endpoints with account/role isolation; browser/HTTP fixture checks, pinned-runtime verification and installation documentation. Evaluate a catalog-to-route export/resolver for the legacy sender bound to the correct account. Do not copy or expose session material to achieve it.

No provider calls, sign-ins, sends or infrastructure changes. [Acceptance criteria](https://github.com/niobium-nz/intelliman/issues/171).
