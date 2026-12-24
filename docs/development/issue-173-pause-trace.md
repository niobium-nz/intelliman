# #173: TEST-only named pause phase measurement (WIP, no live release)

The exact saved-account handoff passed in [51486551944](https://github.com/niobium-nz/intelliman/actions/runs/51486551944):
the catalog account was Linked, the explicit Pause returned Stopped, then the exact published
selected sender reached Working without a QR; all apps ended stopped. This is sufficient
for that handoff, **not** evidence of the original internal 30-second WAHA timeout's cause.
The combined export/pause interval was about 135 seconds; individual pause request latency
and each provider stage were not separately measured.

At the pinned provider [985aa2d](https://github.com/devlikeapro/waha/commit/985aa2de9cadd2eb9320418b669da98ed69fba30),
the [session service](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/core/services/SessionService.ts#L126-L132)
unassigns then stops under a [30,000 ms manager lock execution timeout](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/core/abc/manager.abc.ts#L61-L91).
[NOWEB stop](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/core/engines/noweb/session.noweb.core.ts#L696-L715)
can wait for credential save without an explicit bound, socket connection/close, and serial data/auth
store close. The latter individual bounds do not guarantee the combined operation finishes inside
30 seconds. The manager's stopped log also precedes its deletion/update/sleep sequence.
The source gives plausible delay locations, not proof any particular one caused the earlier live timeout.

This isolated WIP adds only timing diagnostics. The TEST operator projection enables an allowlisted
classifier of the pinned vendor's fixed lifecycle messages (manager stop enter/return, save enter/return/fault,
socket close timeout, and close-store faults). It emits only stage labels and monotonic elapsed milliseconds;
bounded transient parsing drops other/oversized lines. Normal PROD projection does not enable it. The pinned provider uses [PRETTY logging by default](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/utils/logging.ts#L67-L80); only this TEST diagnostic sets JSON/info for the in-memory classifier. The first hosted fictional run completed both actual named stops (~1,005–1,006 ms) but did not emit classified markers under that default. The format correction is a diagnostic change, not a provider timeout fix.
The existing no-account network-disabled fixture checks the real stop stages, while synthetic fixtures
prove raw payloads are not forwarded. The selected-account smoke logs each Pause HTTP status,
request elapsed and total reconciliation time, not the payload. Before the private TEST app stops,
it reads only those allowlisted phase labels and provider-relative timestamps from its supervisor logs.
Missing diagnostic output is not a handoff failure. The selected-worker bundle is unchanged.

Next: after the stopped PROD operator gate is resolved, decide whether additional private TEST
measurement is useful; on one existing authorized no-send saved-account handoff, correlate the
HTTP timing with these provider stages. If a 30-second timeout recurs, record the last proven stage and
whether the existing reconciliation reaches Stopped without another stop. Do not claim that
a successful no-account fixture reproduces a linked-account timeout. No live test or rollout
was started from the original WIP. The current TEST projection reuses the
exact published Server image and no-send saved-account handoff. The diagnostic
submits Pause once and reads only status until Stopped or the bounded deadline,
even after a lost or 503 response. No change to the pinned approved PROD release.


The successful selected sender subsequently stopped at zero. A separate provider-free
TEST readback can verify whether its exclusive marker was actually released
after that shutdown. `scripts/direct/catalog-stopped-claim-readback.cjs` reports
only owner directory existence and two saved-file metadata booleans. It does not
read their contents, remove a marker, launch WAHA, or run any account. Use only
the exact isolated previously stopped TEST smoke app with its original apps
stopped, then verify it returns to zero. This is independent of the installed
stopped PROD operator and does not delay manual setup.

## Reproduced named stop on 24 December 2026 UTC

[Live isolated TEST run 51594572694](https://github.com/niobium-nz/intelliman/actions/runs/51594572694)
exported the exact saved account and group alias without a QR or send. The application
Pause returned HTTP 200 Pausing after 12,123 ms. It read Linked then unavailable;
no application Stopped result was obtained within 164,123 ms. No second stop was
submitted. The provider classified the following monotonic times, relative to its startup:

| Phase | Milliseconds |
| --- | ---: |
| Manager stop enter | 67,076 |
| Credential save enter | 67,078 |
| Credential save return | 124,842 |
| Manager stop finished marker | 125,252 |

The credential-save phase consumed **57,764 ms**, longer than the manager's 30-second
execution timeout. The manager finished marker followed the save by 410 ms; the marker
does not itself prove a read of stopped session state. The [local multifile auth store](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/core/engines/noweb/useMultiFileAuthState.ts)
uses a per-file lock and atomic credential-file write. This identifies the delayed
stage; it does not attribute the duration uniquely to the filesystem, scheduling or
lock contention. The [manager](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/core/manager.core.ts#L441-L460)
deletes the runtime entry after logging completion; its [named status](https://github.com/devlikeapro/waha/blob/985aa2de9cadd2eb9320418b669da98ed69fba30/src/core/manager.core.ts#L585-L607)
then reads the offline metadata. The Server's 12-second provider read budget can also
hide this result. The isolated app returned to zero replicas and the original apps
passed the unchanged snapshot guard. No production, message, or pairing operation.

Next bounded no-send TEST revision submits one named pause. If ordinary operator
readback is inconclusive, it performs one exact selected-slot provider GET with
110-second total budget using the existing loopback runtime, validates pinned version,
no history store/hooks and exact slot, and prints only state and duration. It does
not restart, retry the stop, read messages or expose auth data. If it proves
individual Stopped, the existing independently selected cold sender checks the same
stored account reaches Working with no QR. That proves the provider lifecycle
before whole-host shutdown, **not** that the current short-budget UI reconciled it.
The application status/UX fix must be separately tested and promoted before #173 closes.

## Staged application fix

The provider's own 30-second manager timeout is unchanged. The operator now
represents an ambiguous stop as Pausing and waits for a single bounded
provider-status read owned by the process, independent of the browser polling
deadline. Only the exact named session read uses a 100-second limit after
the normal runtime/version guard; the overall background read is cancelled
after 115 seconds. Ordinary reads retain their 12-second timeout. A status
poll does not issue another stop or start overlapping readbacks, or report
Linked while an uncertain stop is still in progress. On the three-minute
display deadline it reports PauseUnconfirmed and retains the saved link.
The operator can use Check link to continue read-only reconciliation;
the group/export operation cannot resume that slot until Stopped is actually
observed. The independent host stop remains a separate operational control.

Fixtures verify a delayed same-slot read across repeated short requests and
the display deadline, account independence, one named stop, no group resume
while uncertain, exact provider reads, and eventual Stopped. The browser
poll accepts Pausing and handles an ambiguous original HTTP reply without
submitting a second stop. The changed application image is **not** deployed;
keep the current published operator on main while testing this isolated
candidate. Hosted checks and live exact-candidate verification are required
before the issue is closed.
