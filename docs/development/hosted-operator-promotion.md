# One-operation checked stopped hosted operator promotion (#175)

Use **Promote the checked stopped hosted operator** after the existing
explicitly authorized public image publication and checked catalog pin
have succeeded. It never publishes an image, changes the release pin,
configures an account/source/destination/route or activates a relay.
The protected current main source and exact compatible, already pinned
optional release are independently checked against the publication
receipt and anonymous immutable registry digest. A newer unpinned
candidate, expired receipt or changed current main fails closed.

The normal **Intelliman verification** already runs the ordinary and
optional Linux image checks with networking disabled. After both
succeed on the exact current main first attempt, CI now retains a
small checked-image receipt with both local image IDs and archive
SHA256s, plus the exact source, originating run and attempt. Feature
CI remains source-only; it cannot qualify a release. No tested image
archive or additional container registry/identity is uploaded by this
receipt. The first-attempt exact-main publication workflow independently
checks the completed native CI run, both named image-check/hash jobs,
receipt artifact origin, digest and decoded bytes before publication.
A failed, rerun, stale, missing, expired or ambiguous receipt cannot
authorize a publication. Publication remains a separate explicitly
authorized dispatch, with its own checked archive/anonymous registry
pull comparison. The new version-2 publication receipt links the
qualifying CI metadata to that separately tested release; historical
version-1 deployment pins remain supported. The pre-existing explicit
owner-and-exact-SHA temporary direct-main candidate exception is
retained for publication only, not for protected promotion.

For the common explicitly authorized release-and-pin path, use the
existing **Intelliman Server image** workflow once with `operation=publish`,
the intended adapter profile, and **pin_after_publish=true**. It still
checks the actual archive and reads the public digest anonymously.
After successful publication it submits only the fixed protected pin
workflow, once, with the exact originating run and current source.
The originating job has Actions write (dispatch) only, not registry,
Azure or repository contents write credentials. The pin child waits
read-only for this exact parent run to finish successfully, verifies
the originating handoff checkpoint's artifact digest/ownership and
its exact returned child ID, reopens the successful publication
receipt and rejects a newer, different or stale candidate. It changes
only the existing profile's release-record path using the existing
normal fast-forward and requests exact new-main verification. A lost
dispatch response cannot authorize the child: parent failure or no
exact checkpoint stops the child. Inspect the linked originating
child, do not dispatch another. This option defaults off and requires
protected main; ordinary check-only and publication-only paths remain
available. No deploy or activation is added to an image publication.

Promotion also independently qualifies the exact current pinned-source
CI (including the first-attempt repository-dispatch verification after
a pin) and records that qualification beside its immutable image and
known child runs.

The single workflow offers:

- **preview-test** or **preview-prod**: existing protected read-only
  stopped operator planning.
- **test-install-and-verify**: TEST preview, exact stopped install, the
  autonomous existing linked-account group metadata check and a separate
  independent stopped/no-lease readback, one full no-send/no-new-QR
  saved-link pause/restore check only if **both** passed, then another
  independent exact release/stopped/no-lease readback. No human
  acceptance test.
- **promote-stopped-prod**: the same exact TEST acceptance, then stopped
  PROD preview, install and independent stopped readback through the
  existing separate PROD native GitHub reviews. These native approval
  gates remain mandatory and may require the authorized reviewer. No
  PROD window, provider operation or worker start.
- **inspect-origin**: read only the precise terminal originating
  promotion run's checkpoint and known child run metadata. Choose the
  original run ID only for reconciliation, not a routine installation.

The protected first-attempt coordinator uses the GitHub REST
[workflow dispatch run ID response](https://docs.github.com/en/rest/actions/workflows?apiVersion=2026-03-10#create-a-workflow-dispatch-event)
instead of guessing the latest run. It uses repository-scoped
Actions permission only to dispatch the fixed existing install/window
workflows and requires each child to admit the exact parent source.
The parent has no Azure identity, deployment/registry credentials,
contents-write permission or arbitrary workflow/command input. Azure
mutations still run in the unchanged child identity and concurrency
boundaries. The exact child source, workflow, same repository, first
attempt, requested mode, successful named job and required steps must
all agree before the next child is dispatched. No ordinary interrupted
job, failed group proof, stale main, skipped gate or failed child can
advance to PROD. A known exact terminal non-success of either linked TEST
window leads solely to its independent read-only stopped inspection,
never a repeat or extra QA window. If the independent read also refuses,
the operation remains held. An unknown/lost dispatch or unexpected
origin is not permission to run another action. The normal child window
still closes its own lease in finally, including test failure; the
separate child verifies the actual stopped state rather than assuming
cleanup worked.

Each dispatch intent and exact returned child run ID is written to a
bounded aggregate checkpoint. A lost response without an exact run ID
is specifically unresolved and never resubmitted. Native review wait
or a child still pending when the parent reaches its deadline leaves
that same recorded child intact; inspect, do not start another parent
as a substitute for resolving an existing operation. In a known
terminal parent, inspection reopens the exact checked artifact and
independently reads each known child attempt. Schema 2 checkpoints record
terminal failing TEST windows and their exact separate stopped inspection;
the original schema 1 checkpoint sequence remains readable. A hard runner loss
without a retained checkpoint remains unconfirmed, not authorization
to repeat. Use the child's ordinary read-only inspection/expiry
reconciliation as appropriate. The older separate manual workflows
remain the emergency fallback.

The source-only fictional tests cover exact dispatch response,
cross-repository/foreign source or job/step refusal, temporary read-only
polling, lost POST/bounded checkpoint, halted before PROD after group
failure, and read-only origin reconciliation. No actual child workflow
has been dispatched, published, installed, started or promoted by
this source branch. Actual independent TEST linked-account acceptance
and stopped PROD gate evidence remain required.

### Actual first coordinator checkpoint and readback correction

The first actual protected parent [51876796388](https://github.com/niobium-nz/intelliman/actions/runs/51876796388)
recorded exactly one returned child ID for a stopped TEST preview, then
failed before recording its completion. Its immutable checkpoint was
reopened independently; the exact child [51876833328](https://github.com/niobium-nz/intelliman/actions/runs/51876833328)
completed successfully with the checked pinned source and no activation.
The separate read-only [inspect-origin run 51877082147](https://github.com/niobium-nz/intelliman/actions/runs/51877082147)
verified that same terminal observation without any new dispatch. The
precise initial API response was not retained; do not claim the
hypothesized attempt-visibility problem was directly observed. To reduce
fresh-run materialization races, the corrected source polls only the
exact returned current run ID with first-attempt and full provenance
constraints, tolerates only missing (not conflicting) preterminal
metadata, and independently reopens attempt 1 and its required job after
terminal status. A disagreement, unknown dispatch or foreign source
still refuses; only exact GET polling may repeat. Fixed phase and
run-only diagnostics replace an opaque readback refusal. The existing
protected individual child workflows remain the emergency continuation
path after an independently reconciled parent, never reissuing an
already-submitted or uncertain operation. No new live test or PROD
mutation is implied by this source correction.
