# Prepared sender standby (#174)

<a id="rule-standby"></a>

<!-- rule:standby -->
Reopen the exact private revision in its owning environment. Preview the selected sender, aliases, release, stopped state and bounded deployment diff. Keep this preparation Direct-only. Reject a Queue route without the required overlay. Preserve the saved account claim and verify stopped state independently. Leave Edge, dispatch, pairing and live sends disabled.
<!-- /rule -->

**Implementation**  [prepared_sender_standby.py](../../scripts/ci/prepared_sender_standby.py), [azure_prepared_sender.py](../../scripts/ci/azure_prepared_sender.py), [prepared-sender-standby.yml](../../.github/workflows/prepared-sender-standby.yml)

**Checks**  [test_prepared_sender_standby.py](../../scripts/ci/test_prepared_sender_standby.py), [test_prepared_route_plan.py](../../scripts/ci/test_prepared_route_plan.py), [test_standby_candidate.py](../../scripts/ci/test_standby_candidate.py)

The browser stores a prepared routing revision; use **Prepare stopped sender from a verified private revision** in GitHub Actions after private inspection passes. Select the same environment and the opaque `r-…` revision from the UI. Start with **preview**, which reopens the revision and binding, checks both queues and stopped resources, and admits only the exact existing sender's resource-ID-level change. No recipient ID, provider credential, runtime key, or private binding is entered as a workflow input or logged. For **install**, the protected environment runs the same admission again, updates only that stopped sender, and independently verifies its exact pinned image, runtime-off mode, selected group secrets, and empty replica list. If submission is uncertain, inspect the existing deployment and app before retrying.

This direct-only first stage does not deploy the independently needed AI queue overlay, stage Edge profiles, start capture/polling, enable dispatch, link an account, or send anything. A prepared revision containing a Queue next hop is reported as requiring the corresponding installed overlay; it cannot be silently converted to a Direct route. The existing operator and workload must be stopped and the prepared catalog revision unchanged; pending durable messages cannot be reassigned to a different routing revision. Both stages use the existing scoped keys and Azure environment, with no new credential creation or raw values in the release record.

## Verification and handoff

The pure model tests exercise both stages, selected alias and secret readback, cross-environment/replica rejection and exact single-resource what-if. The hosted verification compiles the precise standby-only projected model in both stages. No real selected private revision has been deployed by this commit; the native TEST preview/readback is the next acceptance once the hosted sign-in platform and existing catalog access are configured. PROD remains stopped; no selected destination or account is implied.