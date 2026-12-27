# Signed shared-framework adoption (#180)

> **Historical record.** [Update package versions and build profiles](dependency-baseline.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

Source-only candidate; no application image publication, deployment, provider
call, queue settlement, live account operation, paid request, or send.

Framework [signed release matrix](https://github.com/niobium-nz/Niobium/blob/58d1ef21373cbc2e9f24892f9c0ec9940bfbeae3/docs/architecture-handoffs/signed-release-2026-12-26.md)
and [Intelliman capability handoff](https://github.com/niobium-nz/Niobium/blob/58d1ef21373cbc2e9f24892f9c0ec9940bfbeae3/docs/architecture-handoffs/intelliman.md).
The resolved consuming graph uses 5.0.139 for common messaging, Dapr, platform,
abstractions, file and helper; 5.0.142 for Service Bus, table data, blob and
identity; SNS, Facebook and WAHA 5.0.144. The separate AI preview libraries
remain 1.0.0-preview.1 in the optional graph; ordinary Direct excludes them.

The exact [hosted lock regeneration](https://github.com/niobium-nz/intelliman/actions/runs/51806125299)
from source `1660027e906e1e1ca827ac66694218dd7955b9f8` verified signature
of all 17 resolved Niobium packages, locked ordinary/optional restores and
both standalone storage-helper builds. Independently downloaded artifact
17856775727 hashes to
`c2e6eeb78ab45587f6fb4d37e1cf26dc7806a5661aa4d1ba54b5b818a4b1b0d1`.
All ten resolved lock files are included in the candidate; the temporary
lock-generation workflow stays out of the final source. Full repository checks
and subsequent release certification are separate gates.

## Capability and custody boundaries

- Core uses only neutral SNS feed/inbound/sender capabilities and application
  custody contracts. Facebook uses the pinned numeric ID in periodic reads,
  with the source/author proof, time boundaries, dedup, ordered media and no
  cross-reader media handle changes. The explicit one-off Page preflight
  still verifies the URL's Page identity. Provider/secret selection is host
  composition, not an application capability. WAHA event ingress validates
  private HMAC at the native edge; selected identity and Working proof do
  not come from a group address.
- Dispatch message and publication handlers use IMessageHandler and
  IMessagePublisher; Dapr queue, publisher-source authorization, delivery
  acknowledgement and frozen route/job wire formats remain at host edge.
  Provider acceptance is not recipient delivery. One attempted send remains
  uncertain if the provider response is lost. A native account guard still
  precedes any send. Optional retained history is deliberately a separate
  application capability translated at the owning host, never inferred from
  the universal SNS interfaces; short/empty retained pages do not prove
  coverage, media gaps remain unresolved.
- The private dead-letter inspection bridge maps a bounded native page onto
  neutral exact evidence references; it uses no lock/settle/redrive API.
  Both exact reference and legacy association must agree again before a
  preview. The original persisted legacy ownership key remains authoritative,
  preventing a duplicate grant for the same arrival and target snapshot when
  switching representations. New intents persist opaque evidence, legacy
  rows remain readable; no live migration or mass rewrite. The provider's
  opaque token is never decoded. See [private repair contract](basic-dead-letter-repair.md).
- The synthetic SDK Blob fixture now injects its fake into an isolated
  instance-local configured-authority cache (no global mutation). It asserts
  the actual selected client before any repository call and retains all
  original create-only/ambiguous readback and capture-failure assertions.
- The frozen historical notice fixture remains pinned to its original
  separately certified dependencies, not a deployed app dependency.

Source/TEST qualification must precede any runtime pin change. No current
PROD or TEST runtime was switched by this candidate.
