# Common invitation standby model (#185, source only)

> **Supporting reference.** [Validate consent and deliver an existing invitation link](invitation-consent-table-projection.md).

The historical `InvitationTestState.bicep` and
`InvitationWorkerTestProjection.bicep` were TEST-only incomplete candidate
models, not representative product deployment descriptors. Their source
history and test records remain intact. The common replacements below
have no environment-dependent feature switch and are not deployed.

- `InvitationStandbyState.bicep` takes exact owner-environment Service
  Bus namespace and application-state Storage account names from protected
  deployment configuration. The default `provision=false` predicts no resource declarations in
  the offline model. It is not a promise about an arbitrary live ARM
  deployment mode.
  Only a separate, reviewed future installation can set it true. The
  fixed invitation queue is always Disabled, TTL 15 minutes, lock one
  minute, three deliveries, and the separate audit table is
  `InvitationAudits`. No grant, host, producer or consent table is
  provisioned here. Any future protected installation must use **Incremental** mode
  only, exact live what-if and existing data/queue/claim custody
  readback. Never use Complete mode (omitted/condition-false resources
  can be deleted), or deploy this inert template over an activated
  invitation queue.
- `InvitationStandbyProjection.bicep` is output-only: the durable owning
  scope and explicit owning app name are parameters. All remaining role,
  queue, supervisor, and scale semantics are identical; no app resource,
  no grant, no auto-wake, zero minimum replicas.

Offline CI compiles one shared source for each template with the checksum-pinned
Bicep compiler. Its complete unbound ARM contract includes the exact schema,
content version, generator and remaining metadata (only the derived numeric
template hash is omitted), all parameter constraints, expressions, resource
properties and outputs. It uses two fictional parameter profiles with different
names and scopes, refuses unexpected or mistyped snapshot fields and resolves
only the permitted exact resource names/context before comparing complete
normalized inert snapshots. Header, metadata, expression, unexpected role,
changed property/key and JSON type mutations are covered. These are compiler/
model checks, not actual cloud resource or provider proofs. QA acceptance
must use the actual deployed common product with same configuration
schema and separate environment-local state, identity and resources.

An actual future protected role model must derive the same verified
owning app name and scope into both worker and private supervisor,
isolated queue-scoped Sender and Receiver only for the selected producer
and consumer, table-scoped audit Contributor, and trusted read-only
consent lookup with separate authority and no implicit issuer. It must
preserve exclusive saved-account mount/claim/ownership and leave ordinary
relay unchanged. Consent selection, existing link, recipients,
deployment, queue activation and any real invitation remain independent
owner/provider prerequisites. This source intentionally creates no actual
new TEST/PROD resource or role grant and requests no manual QA.
