# Acknowledged publication materialization recovery (#23)

> **Supporting reference.** [Schedule cloud recovery and materialize missing targets](publication-recovery-runtime.md).

A native delivery can exhaust retries before the original worker creates its
immutable target manifest or all target rows. The target due query cannot
discover a missing row. This separate cloud-owned discovery sweep covers the
gap using a bounded fixed State=Acknowledged publication query and its own
conditional checkpoint row acknowledged-materialization-v1 in PublicationIntents.
It does not alter the publication retry cursor or the target due cursor. Empty
pages with continuation, cursor conflict, bounded pages/rows and cancellation
have the same handling as the other recovery scans. Caller must enforce the
cooperative sweep time budget and no overlap; registration remains separate.

For each page key, point-read and validate the authoritative acknowledged
publication. When an exact manifest exists, validate its job/payload digest
and length and every materialized target snapshot. When all target rows exist,
return without obtaining another payload or making a resolver, session,
history or provider call. This includes complete jobs, and existing unfinished
jobs already owned by the due-target recovery scan. The scan therefore only
revisits bounded Table records, not provider history. It does not silently
drop unresolved or corrupt state.

For a missing manifest or partial materialization, retrieve the exact stored
publication payload and validate it against the authoritative intent. Invoke
the existing DurableDispatchCoordinator, which independently reads publication
and payload, resolves the actual owning identities and route version, validates
the immutable manifest and creates and rereads every target before attempting
any conditional claim or provider submit. An invalid route, manifest, or
unconfirmed target create cannot start a submission. If all target rows are
confirmed but some work remains, the due-target scan subsequently owns that
work. No new direct submission, arbitrary queue replay or special broker ACK.

The synthetic coordinator fixtures verify an acknowledged job that never reached
the first dispatcher, and partial target creation interrupted before any send.
The next sweep repairs only after current route ownership is revalidated and
every target exists. A fully materialized repeated sweep does not read the
payload or re-run binding/session logic. An actual SDK fake-transport fixture
verifies the acknowledged-only query and independent conditional cursor.
Remaining: wire both scans alongside publication recovery within one bounded
awake Dispatcher schedule; register cursor repository in PublicationIntents;
TEST #20/23 exact release, source disconnection, failure, restart and
stopped standby readback. No actual provider/broker or Azure writes occurred.
