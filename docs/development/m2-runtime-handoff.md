# Reliability runtime integration — source-only staging

> **Historical record.** [Schedule cloud recovery and materialize missing targets](publication-recovery-runtime.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

This handoff preserves working application source ahead of the required shared
package releases. It is **not** the deployed image or a replacement for main.
The currently published pins deliberately remain unchanged here. A normal build
against those old pins cannot compile the new adapter interfaces; the exact
source candidates below were used as private assembly references in a disposable
fixture checkout. Do not activate an app or modify a production configuration.

## Exact shared source

Combined Niobium source candidate:
[91c778f](https://github.com/niobium-nz/Niobium/commit/91c778f1e0bcf6a176ed6393b822bcc1b9cdd2b4),
tree `63a966d1753481e44d337a73d55f1c677023c34a`, source parent
`0faf0b83fa3bdb4c96c41d90143189fc93875cd3`. It is additive, containing the
exact receipt client plus separate group-admin API, exact Dapr publisher pairs,
and native read-only Service Bus DLQ inspector. No credentials or real account
identifiers are contained in the source. The expected affected public packages
are Niobium.WhatsApp.Waha, Niobium.Messaging.Dapr, Niobium.Messaging.ServiceBus
and its dependent Niobium.Platform.ServiceBus. Verify the official detector and
current signed package versions before normal consuming package/lock updates.

For local reconstruction, build those exact Niobium modules in a private
checkout with .NET 10.0.405 and their locked/cached published dependencies.
Only in an isolated untracked fixture checkout, replace the old WAHA and Dapr
PackageReferences with the exact local assembly References; reference the
new ServiceBus assembly in Server and Server.Tests, and the WAHA assembly
in Core, Core.Tests, Server and Server.Tests. Add the Dapr assembly to Server
and Server.Tests, restore disposable locks from the existing cache and build.
These are reconstruction steps, not a release procedure. Do not commit local
paths, temporary lock files, placeholder package versions, binary artifacts,
or provider credentials.

## Working opt-in runtime

- #19/21/23: existing capture/outbox worker is unchanged by default. The TEST
  Dispatcher publication recovery path now runs its bounded startup and
  periodic scan without Edge, and only accepts the exact second Dapr pair.
- #20: use the named-slot owning supervisor's private catalog fingerprint
  proof, exact current route projection and configured group address. The
  real additive WAHA receipt API validates the provider's group/self/message key.
  Frozen target/operation evidence uses conditional Table rows. Completed
  operations are never resubmitted by a queue retry or an awake scan.
  An unknown send is retained until the bounded reconciliation window.
  With no durable NOWEB history available, absence is not considered proof
  the message failed; a new attempt is bounded, may duplicate, and is not
  a guarantee of recipient-side delivery. Unresolved queue invocation is
  not acknowledged as success.
- #23: in addition to the publication scan, a separate fixed acknowledged
  scan detects missing manifests or rows and materializes through the same
  coordinator; completed materialization skips the provider entirely.
  A due-target scan reads only projected keys, verifies the actual state and
  exact immutable manifest/payload/publication again and uses the same
  coordinator. The two target lanes alternate every awake cycle, each
  cooperatively bounded at 110 seconds and two pages of 25, followed by
  a 30-second delay, with no overlapping lane calls. The earlier publication
  scan is independently bounded, and cannot submit to WAHA itself. The
  existing single-owner named worker is maintained; concurrent queue and
  scan delivery share the conditional target claims. The state template
  declares two TEST tables and four narrowly scoped grants; no changes
  were applied. The cron output is still an explicit projection requiring
  wiring into the real TEST deployment.
- #22: native read-only Basic DLQ adapter + strict source/target evidence
  validation and a conditional operator repair intent have been staged.
  See [Basic DLQ repair](basic-dead-letter-repair.md). This does not yet
  expose an operational repair interface or perform a broker redrive,
  settlement, deletion or purge.

## Opt-in configuration and evidence

Use the existing Relay-enabled consuming TEST Dispatcher with
`Relay:PublicationRecovery:Enabled` and `Relay:DurableDispatch:Enabled`
true. Same exact RoutingRevision, ordered source route definitions,
destination/account aliases and owner-selected sender binding as captured by
Edge. Set `WhatsApp:CatalogAccountFingerprint` through the existing private
named-sender binding config, not a manual guessed value. The named worker
returns only its verified private fingerprint alongside its existing
ownership response; no fingerprint, group or post is emitted in public
logs or examples. An old or mismatched supervisor cannot acknowledge as
this binding. The live guard still checks the actual selected account before
each send. Enable Edge durable publication only together with matching
cloud recovery; keep stopped standby flags and rules off otherwise.

The combined shared source tree built without warnings and all 42 selected
shared WAHA/Dapr/Service Bus adapter tests passed. Exact local combined
application builds passed zero warnings/errors and all 120 Core and
168 selected Server tests passed, including the history-not-before
regression. They include actual SDK HTTP test transports, exact Dapr pair
admission, complete versus unfinished album restoration after lost response,
wrong supervisor/route/receipt rejection, conditional storage, no-edge
materialization/target recovery and native DLQ intent admission.
The named worker/legacy guard checks passed 15 and 12 tests respectively;
both Bicep templates compiled locally, including two tables/four grants.
All inputs are fictional; no new real messages, Azure changes, paid provider
calls, account selections, package publishing or rollout occurred.

After the approved shared release: verify exact signed public versions and
pin them normally, rerun hosted tests and appropriate package integration;
compose the reviewed scale/state templates and selected binding automatically
in a private TEST-only activation. Demonstrate no-Edge durable job, missing row,
queue + timer concurrency, provider receipt and restored zero replicas in that
same TEST. The recorded PROD remains stopped and unchanged; owner choices
are outside this implementation. The formal #18 acceptance dependency
remains. Do not claim these issues closed solely on source-only proof.
