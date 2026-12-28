# Durable target recovery (#23) — isolated candidate

> **Supporting reference.** [Schedule cloud recovery and materialize missing targets](publication-recovery-runtime.md).

Publication recovery only scans unacknowledged handoff intents. After Dapr has
exhausted its own deliveries, an acknowledged publication with unfinished
target state therefore needs independent cloud recovery. This slice scans
persisted target rows in TargetDeliveries. It uses the existing #20 coordinator,
not a new transport or a queue replay. The existing target-store interface
and per-target conditional transition protocol are unchanged.

The Table record adds recovery eligibility, earliest candidate time and expiry
as a query-only projection of each validated state. Every conditional create
and replacement writes the metadata beside the serialized authoritative state;
point read rejects partial or inconsistent metadata. Complete and exhausted
Ready rows are ineligible; unfinished Ready rows are considered only at/after
their persisted retry due time (legacy rows without due remain directly eligible).
Claimed work is considered only after claim expiry;
uncertain work within its reconciliation window can be inspected, including
at the attempt cap. Exhausted uncertain work ceases to be eligible at its
reconciliation deadline. The SDK query filters actual typed Table properties,
not arbitrary JSON. Older rows with all metadata absent remain readable but
will not be discoverable by this index: prove there are no such rows or backfill
using a separately verified conditional transition before enabling recovery.

A bounded page query uses the fixed UTC cutoff stored with its continuation;
resuming a cursor must use the same cutoff and ETag, and the next completed
scan starts with fresh UTC time. Advance only after processing the page.
Cursor conflict ends the sweep; cancellation interrupts without advancing
unfinished pages. Empty pages with continuation do not prove exhaustion.
Each selected row is freshly point-read and checked against current time.
Deduplicate logical jobs within one sweep. Reopen the exact frozen job manifest
and content-addressed payload, verify its digest and authoritative acknowledged
publication, then pass the unchanged command to DurableDispatchCoordinator,
which independently rereads publication and payload, validates current route
and ownership, and conditionally claims each unfinished operation. Completed
targets cannot be submitted again. No new direct submit, Dapr ACK, broker
settlement or mutable route is introduced. Unresolved work remains in its
durable state. A row failure is reported as an aggregate count and cannot
permanently starve later rows. One sweep is limited to configured pages and
rows; caller must enforce the same cooperative time budget as existing cloud
recovery without overlap. No host registration in this slice.

### Interrupted dispatch and accepted receipts

For [IM-114](https://github.com/niobium-nz/intelliman/issues/20) and
[IM-117](https://github.com/niobium-nz/intelliman/issues/23), a sender outage
may interrupt the coordinator before it reaches a destination whose provider
acceptance is already durable. If a later due row for that job holds a pending
accepted receipt, the same sweep may finalize one such receipt through storage
alone. This also applies across page boundaries. The scan rechecks the frozen
plan, payload, acknowledged publication and target snapshot, then verifies the
conditional write by reading the saved receipt. The job still counts once.
An incomplete sibling keeps it unresolved. The sweep never invokes the
coordinator twice for that job or infers acceptance from an uncertain outcome.

### Evidence and limits

The [recovery tests](../../tests/Intelliman.Core.Tests/TargetRecoveryTests.cs)
cover both row orders, lost and refused writes, and a changed publication
between pages. These are simulated storage and sender outcomes.

The in-process synthetic coordinator integration proves one acknowledged job
resumes only its incomplete target after prior worker interruption; subsequent
sweeps skip completed work. An unacknowledged publication cannot submit from
this path. A Ready exhausted target cannot starve the other active target.
Actual Azure SDK fake-transport tests exercise the projected filter and
conditional persisted cursor, and the existing real Niobium conditional
create/competing claim/lost-response/manifest tests also pass. These are not
real Azure Basic, provider or recipient tests.

The [runtime integration](m2-runtime-handoff.md) registers this scan alongside
the exact receipt transport and the separate [acknowledged-publication
discovery sweep](acknowledged-publication-recovery.md). A completed bounded
history observation defers the same automatic operation until its persisted
reconciliation deadline instead of repeatedly probing readiness. A target-row
scan cannot discover an absent manifest or missing rows alone, so the
acknowledged-publication path supplies that discovery. Provision
TargetDeliveries, verify its scoped Table grant, register the current pins and
verify actual
TEST recovery with no Edge, including old rows, cursor interruption, exhausted
work and provider receipt, and repeat stopped standby verification before
rollout. No real traffic or cloud changes have been performed.
