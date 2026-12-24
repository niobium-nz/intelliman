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
