# One-operation checked stopped hosted operator promotion (#175)

Use **Promote the checked stopped hosted operator** after the existing
explicitly authorized public image publication and checked catalog pin
have succeeded. It never publishes an image, changes the release pin,
configures an account/source/destination/route or activates a relay.
The protected current main source and exact compatible, already pinned
optional release are independently checked against the publication
receipt and anonymous immutable registry digest. A newer unpinned
candidate, expired receipt or changed current main fails closed.

The single workflow offers:

- **preview-test** or **preview-prod**: existing protected read-only
  stopped operator planning.
- **test-install-and-verify**: TEST preview, exact stopped install, the
  autonomous existing linked-account group metadata check, one full
  no-send/no-new-QR saved-link pause/restore check only if the group
  check passed, then independent exact release/stopped/no-lease
  readback. No human acceptance test.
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
advance to PROD.

Each dispatch intent and exact returned child run ID is written to a
bounded aggregate checkpoint. A lost response without an exact run ID
is specifically unresolved and never resubmitted. Native review wait
or a child still pending when the parent reaches its deadline leaves
that same recorded child intact; inspect, do not start another parent
as a substitute for resolving an existing operation. In a known
terminal parent, inspection reopens the exact checked artifact and
independently reads each known child attempt. A hard runner loss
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
