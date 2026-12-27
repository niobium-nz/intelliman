# TEST target history: one generated runtime setting (#20)

> **Supporting reference.** [Bound target retries and reconcile uncertain sends](target-retry-policy.md).

The retained target history draft already had a typed C# proof client and
dedicated private Node supervisor GET, but the source deployment model did
not project the paired opt-in. This meant a later operator could have had
to maintain two flags by hand. Both the existing gated Direct or mixed
Dispatcher model and its optional notice variant now take **one**
`targetHistoryEnabled` boolean, default false. The same `consuming` mode
and this one input derive both
`Intelliman__Relay__HistoryRecovery__TargetEnabled` (Dispatcher) and
`INTELLIMAN_TARGET_HISTORY_ENABLED` (the existing selected-account
supervisor). The generated TEST templates emit explicit lowercase strings for
both switches. The Node supervisor enables history only for literal `true`.
The [TEST worker inventory](operations-health-comparison.md#opt-in-test-worker-topology)
compares both settings in the desired and active revisions. Both are false in standby and never set by the ordinary
Direct model or PROD. No extra actor identity, credential, alias matrix,
route, queue, permission, provider, app or volume is introduced.
Preprocessor and Edge unchanged.

For the existing private, explicitly consuming TEST configuration only,
after publishing/pinning an exact image which actually compiles the typed
history capability and the matching named supervisor bundle, add
`--target-history` to the existing
`scripts/ci/gated_dispatch_test_models.py parameters` command or
`scripts/ci/session_notice_test_models.py parameters` command. All normal
private binding/route, exact image digest, existing operator and profile
inputs remain those already documented; do not hand-maintain paired
environment variables. Without the flag, no target history. It is refused
in a generated stopped standby. Do not add it to the Edge settings. The
typed history proof still requires the exact persisted uncertain target
claim, current account/binding, bounded recent identity-only lookup and
ETag recheck. Absence/inconclusive never asserts receipt or grows
permanent suppression. An older package/image is not accepted as the
new capability; there is no deployment or account/traffic in this source
checkpoint.

Exact offline source tests: gated 7/7, notice 8/8; full Python fixture
suite 723/723. Four materialized Bicep models compiled with verified
0.49.2, four existing worker bundle syntax checks, exact static checks
against their ordinary/gated siblings passed; only the typed single
history input, shared consuming expression and two paired environment
fields changed in gated projection. Existing notice and preprocessor
parameters and Edge projection unchanged. SHA256 compiled JSON:
- Gated Direct `34b35cbb20b5e36b83d16a371f373039c9ce6bfdc26e01fb5477087332d12c93`
- Gated mixed `ec811d997fc8b6c03dc49a410400562df30882f2ee7b105c1c3b5019ce241320`
- Notice Direct `2913b3b61240dc43b31f4cfbf2881f2589d402baee831fa15fc8143429c27aad`
- Notice mixed `c2bb74331742b62f1c46bbfe59c6342bdda9f1385995cc17e3f21d42a2e7d31f`

No source runtime, provider, account, messages, deployment, release or
Azure permissions changed by this projection. Actual selected bounded
target history TEST and public signed dependencies remain outstanding.

For actual deployment, the matching typed Waha history image now exposes the exact generated label `nz.co.niobium.intelliman.whatsapp-retained-history=1`; pin and verify this actual compiled image together with the named supervisor bundle. See [source capability proof](whatsapp-history-staging-proof.md); no substitute image, application activation or history read follows from that label alone.
