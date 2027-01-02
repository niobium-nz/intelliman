# Operator access window

> **Supporting reference.** [Open and close a protected operator window](hosted-operator-access.md).

The `Open or reconcile authenticated onboarding operator` workflow is a small operator-facing lifecycle entry point. Check [the recorded installations](hosted-operator-access.md) and independently recheck current state before opening a window. The one-time hosted installation establishes a durable app-scope receipt for its exact checked release, guard bundle, and successful protected installer run. The window controller resolves that immutable release automatically, while the one-time masked Entra application/operator identity remains in the protected environment. Older explicitly pinned hosting is supported only when no native receipt has been installed. No identity, key, app URL, account, QR, route or recipient belongs in manual dispatch inputs or public Actions logs. The native PROD review remains.

1. Use the authorized environment's verified permanent browser bookmark (`https://test.intelliman.niobium.co.nz/operator/whatsapp/onboarding` for TEST; `https://intelliman.niobium.co.nz/operator/whatsapp/onboarding` for PROD) once its same-environment managed TLS binding has been installed. During initial certificate preparation the verified Azure default hostname remains the application's exact configured host. If the operator is stopped, run **Open or reconcile authenticated onboarding operator** on protected main, choose the environment, **open**, and 10/20/30 minutes. Confirm the existing native PROD gate where applicable. The workflow automatically verifies its exact image, same-environment managed identity, private binding mount, no relay worker, native authentication policy, HTTPS ingress and stopped state before submitting the start once. It records the deadline and exact revision using selective tags on the existing operator app.
2. Wait for the run's **available** result and exact UTC deadline. The controller independently verifies a native sign-in redirect on the exact HTTPS app without following it or obtaining any session data. Use the private browser and its own platform sign-in, not a key or proxy; manage saved accounts/aliases and logical drafts. The operator window is never a relay activation or recipient selection.
3. At the deadline the workflow closes its own operator revision, verifies **Stopped** and zero replicas, then removes only its exact lease and phase tags. It does not stop the sender, dispatcher, readers, queues or other resources. If interrupted, the runner attempts graceful cleanup. An uncertain start is never retried. Even a still-stopped observation requires an accepted explicit cancellation before retiring that uncertain start's lease. The anonymous readiness probe requests HTML because a generic API request may correctly receive HTTP 401.
4. If the runner disappears or a stop is uncertain, run **inspect**. Keep an unresolved lease on hold. After its recorded deadline, **reconcile-expired** verifies the originating same-environment terminal protected GitHub window, attempt and unchanged revision before stopping only the abandoned operator. It never claims or closes another active or untagged app.

## Finish an interactive window early

For [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) and
[#210](https://github.com/niobium-nz/intelliman/issues/210), use the
[operator workflow](../../.github/workflows/onboarding-operator-window.yml)
only after the owner finishes the private session and requests early closure.

1. Cancel only that **open** run. Wait for terminal **cancelled**. Cancellation alone cannot establish that the operator stopped.
2. On the same protected main commit, choose the same environment and **close-completed-owner-window**. Supply only the original run ID, the digits after `/actions/runs/` in its URL, as `originating_run_id`. Leave other fields at their defaults. Keep the normal environment approval. Never paste a URL, account, identity or lease into the form.
3. Expect **stopped** with zero replicas and retired lease, or **already-stopped** for two consistent read-only observations with no lease. Run **inspect** separately and verify stopped power, zero replicas, native authentication and no lease. A **stopped-lease-retained** result confirms zero replicas but fails the workflow because an earlier close was interrupted. For this result or any uncertainty, inspect and use the expiry path when due. Do not retry a write or open another window.

Only a first-attempt interactive open on the same reviewed source and installed common release qualifies. The controller checks the GitHub run, job, management step, main-only environment policy, app identity, configured HTTPS origin, authentication, active revision and exact lease. Before each write it also verifies that the closing run is still in progress on its first attempt, under the same protected workflow, environment and source. Both dispatches must identify the initiating GitHub user as the triggering user. When the selected environment requires review, a current eligible user other than each run’s initiator must approve that run. PROD always requires that protection.

After the readiness probe the interactive window records an `available` phase with a fingerprint of the exact owner, source, revision and deadline. This checks tag consistency. Native authorization remains mandatory. If this write is uncertain, the original controller holds without submitting a stop against stale tags. Both graceful cleanup and early closure record and verify `closing` before requesting a stop. An interrupted start, maintenance run, changed main, missing phase or prior close intent cannot authorize a new early stop. Historical four-tag leases retain their original expiry path.

Only an explicit HTTP 409 `ContainerAppOperationInProgress` permits a bounded stop retry after reading the unchanged owned revision and rechecking authorization. Only a single exact content length with no transfer encoding is eligible. Incomplete or conflicting error responses leave the stop unconfirmed until independent readback. The controller verifies unchanged unrelated tags and zero replicas before and after retirement. The receipt contains aggregate status and the public run reference.

When **close-completed-owner-window** verifies **stopped** and `leaseRetired: true`, its receipt includes the original `deadlineUtc` and the runner's `observedUtc` immediately after the final readback. `verifiedBeforeDeadline` is true only if this observation strictly precedes the deadline and the sampled UTC clock never moved backwards during closure. A false value still confirms shutdown and lease retirement. Leave the operator stopped and do not repeat the close.

For deployed TEST acceptance, record the exact main commit and the three run links for the cancelled open, early close and independent **inspect**. Match the deadline to the original **available** result and require `verifiedBeforeDeadline: true`. An **already-stopped** read-only result confirms no lease remains but cannot demonstrate recovery after interrupted cleanup. Follow the [standing isolated TEST scope](../06_Decisions_and_Conversation_Context.md#17-standing-approval-for-isolated-test-operations-on-27-december-2026-nzdt) and leave the operator stopped with zero replicas and no lease.

Native operations are the [single app Start/Stop actions](https://learn.microsoft.com/rest/api/resource-manager/containerapps/container-apps/start?view=rest-resource-manager-containerapps-2025-07-01) and [selective tag Merge/Delete](https://learn.microsoft.com/rest/api/resources/tags/update-at-scope?view=rest-resources-2021-04-01), not a broad deployment or resource-group modification. The workflow shares its environment's existing operational concurrency group and does not cancel an active window.

A hard runner loss cannot itself prove the app stopped. The durable lease and protected reconciliation avoid an unverified automatic retry, and the result remains unconfirmed until readback. The one-time host setup and an actual isolated TEST hosted-browser/stop exercise remain prerequisites before replacing the previous owner quickstart.

A partial or failed install receipt never falls back to a latest image. The controller verifies the exact successful same-stage installer run and immutable `catalog-release.json` from that run's source before opening. No operator image/hash variable maintenance is required for a newly installed receipt.

### Prospective current operator read-only caller

For [#175](https://github.com/niobium-nz/intelliman/issues/175), the private
[poc_operator_native_caller.py](../../scripts/ci/poc_operator_native_caller.py)
is a source-only prerequisite for checking the prior TEST account/group setup
without an account action. The existing workflow **does not yet expose**
`inspect-native-inventory`. A separate reviewed integration would require
the exact current protected manual TEST first-attempt identity, independent
invocation and private authorized OIDC context, and a clean full-history
checkout; the current shallow sparse checkout alone cannot prove release
ancestry. The caller rechecks the protected current catalog selection,
immutable publication/source and vendor/schema independently of the app's
observed desired image, and uses fixed same-role read-only native metadata
and the original-byte operator inventory collector once. No old incomplete
prefix, failed run, startup, account/QR/send, secret export or alternate
operation qualifies from this path.

Matching current sampled stopped model and verified source of a successful
installed receipt are distinct. Missing, stale or failed provenance stays
unconfirmed; a verified reconciliation is separately classified stopped-only,
never successful installation or promotion. Raw originals remain private
in-process; the returned candidate contains only bounded categories/counts
and public source/run identity, all actual/authority flags remain false.
An independently verified real execution is still required; source tests
are invented only. The existing stopped-release and linked-account gates,
including the unavailable hosted raw export, are unchanged. No workflow
activation or operation is authorized by this source.


### Separate fixed historical attempted-target diagnostic

For the prior PoC reuse question, the refreshed legacy optional catalog
selects an existing compatible public image (publication
[52412156421](https://github.com/niobium-nz/intelliman/actions/runs/52412156421)),
not evidence of its installation. The original failed TEST install
[52262432113](https://github.com/niobium-nz/intelliman/actions/runs/52262432113)
attempt 1 selected a distinct immutable historical record. Its earlier
aggregate Stopped observation and incomplete revision prefix do not establish
a current model, complete replica inventory or lease state. The modern
catalog must still pass current freshness; the historical record must pass
compatibility at its own attempted source, not as the current selection.

The same private source module includes a separate fixed
`_call_historical` seam for that single reviewed original case, with its
own prospective operation/title and no caller-provided historical origin,
fallback or current desired-image self-selection. It verifies immutable
local and native historical source/record/installer/vendor identities,
original exact failed run/attempt/job/steps and existing checked historical
publication, independently of the current protected source and fresh
catalog. The original failed attempt cannot qualify a successful
installation. Both anchor and current protected context are rechecked
around a single same-role original-byte collector, reusing its unchanged
complete stopped model and replica/lease verification. A mismatched
historical model refuses without another collection or current fallback.

The fixed result category is historical-attempt-model-stopped-candidate,
never a current-selected model or successful installation. Separately
classified receipt candidates are not historical failure promotion. Output
is categorical and bounded counts plus public source/run identity; no raw
account, tags, native IDs, source body or private digest is returned. All
actual provenance, completeness, currentness, continuity, installed,
binding and authority remain unverified. Invented
[test_poc_operator_historical_native.py](../../scripts/ci/test_poc_operator_historical_native.py)
fixtures cover the separate entry, exact failed origin and publication,
both source/pin checks, complete replay, no retry and drift on either
fence. Actual native read, existing saved account/group recheck, any
reconciliation or upgrade, and workflow integration remain separate.
No operation is added to the existing workflow by this source.
