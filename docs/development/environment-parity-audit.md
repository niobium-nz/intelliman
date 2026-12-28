# QA / PROD environment parity audit (26 December 2026)

<a id="rule-parity"></a>

<!-- rule:parity -->
Use the same application implementation, role contracts, configuration schema and enabled capabilities in equivalent TEST and PROD deployments. Isolate credentials, identities, resources and data by ownership. Compare paired fictional profiles and normalized compiled models. Check installed topology and actual behavior independently. Keep legacy wrappers, inactive proposals and withdrawn fixture designs outside evidence of deployed parity.
<!-- /rule -->

**Implementation**  [HostingFoundation.bicep](../../src/Intelliman.AppHost/HostingFoundation.bicep), [check_common_hosting_foundation.py](../../scripts/ci/check_common_hosting_foundation.py), [check_common_onboarding_catalog.py](../../scripts/ci/check_common_onboarding_catalog.py)

**Checks**  [test_common_hosting_foundation.py](../../scripts/ci/test_common_hosting_foundation.py), [test_common_onboarding_catalog.py](../../scripts/ci/test_common_onboarding_catalog.py), [test_common_edge_issuer.py](../../scripts/ci/test_common_edge_issuer.py)

## Changes since the audit

The original findings below describe the inspected commit. Follow the implemented [relay and recovery](publication-recovery-runtime.md), [onboarding](whatsapp-onboarding.md), [administration](group-administration-operator.md), [invitation](invitation-consent-table-projection.md) and [Preprocessor](preprocessor-worker.md) paths for current admission checks. Shared hosted admission and model changes leave separate [Edge staging limits](edge-pod.md) and [native acceptance work](current-engineering-status.md). Do not recreate a TEST-only runtime gate from the historical observations.

## Original audit

Baseline: [184dbad38bbf27fcbbab12936ff75ec674e86ab8](https://github.com/niobium-nz/intelliman/tree/184dbad38bbf27fcbbab12936ff75ec674e86ab8) (the signed exact checked-image pin). Inspected 153 application C# source files (Contracts, Core, Server), 40 AppHost C# and Bicep files, 39 workflows, configuration and associated controllers. A literal/predicate scan identified 52 application files containing TEST/PROD labels or related environment markers. That is a review set, not 52 bugs: an environment label carried in durable records and compared with an authenticated configured scope is legitimate custody metadata. Environment-based feature selection or hard-coded environment-specific runtime resources are not.

## Corrected design

The same release artifact, role, runtime contracts, enabled-capability graph and infrastructure model must work in equivalent QA and PROD configurations. Supply only each deployment's resource identifiers, credentials, hostname, accounts/aliases, routing revision, role, explicit capability flags and operational limits through GitHub environment variables and secrets. Do not infer capabilities from TEST/PROD names. A QA scenario may deliberately inject fictional data, and workflow environment selection, review gates and no-PROD-write restrictions remain appropriate at the deployment/test orchestration boundary. They must not become a second product implementation. Keep exact configured authority, independent account roles, canonical host and authorization, custody/partition identity, deduplication, durable intents, retry boundaries and provider consent. Never remove those checks merely to eliminate a literal.

## Verified findings and implementation backlog

- [#182](https://github.com/niobium-nz/intelliman/issues/182) **Relay/recovery:** `DirectComposition` and `DurableDispatchRuntime` reject enabled normal capabilities outside TEST. `DirectDispatch`, `SenderRuntime`, history commands and the Page trial contain TEST resource names or TEST-only admission. Replace with explicit role/capability and exact configured publisher/storage scope; old trial harness separate from product admission.
- [#183](https://github.com/niobium-nz/intelliman/issues/183) **Operator surfaces/recovery/notice:** `OnboardingEndpoint` selects environment-named config sections and references the opposite environment; `HostedOperatorAccess` maps names to hard-coded hosts. Dashboard, DLQ/repair/replay, gate bootstrap and notice registration reject or construct TEST scopes and assume TEST queue/storage/publisher authority. Parameterize topology and authorization while preserving strict host/origin/principal, account and record ownership/lease checks; retain durable label compatibility. The current actual stopped operator proof qualifies TEST only, not equivalent PROD behavior.
- [#184](https://github.com/niobium-nz/intelliman/issues/184) **Optional capabilities:** `PreprocessorHost` fixes TEST app/component IDs and rejects PROD; `GroupAdminEndpoint`, invitation registration/consent/sender bind TEST scope/endpoint in shared implementation. Use role, explicit capability configuration and precise configured authorized authority. No provider, invite or message needed for paired synthetic config admission tests.
- [#185](https://github.com/niobium-nz/intelliman/issues/185) **Infrastructure/model drift:** `AppHostOptions` and `AppHostComposition` use named TEST/PROD exports and mount/mode choices; duplicate onboarding, issuer, federation and old TEST-only state/worker templates and legacy source-build vs digest model remain. Current hosted operator installer has used the same checked image; historical source templates alone do not demonstrate current live resource drift. Inventory actual topology/read-only permissions, then consolidate common per-role models and enforce normalized config/model parity in CI. Do not remove protected review, environment isolation, or default stopped standby.

## Onboarding migration qualification (#183, first slice)

The common runtime schema removes the TEST/PROD settings subtrees and binds the explicitly configured stable hostname. Environment labels remain only for existing persisted catalog ownership and protected environment selection. The existing immutable legacy operator is identified by verified installation/publication provenance before an in-place stopped template migration; common images are not admitted through the older stage-prefixed bootstrap. The same generated operator model is read back for QA and PROD, including the actual active revision, native identity, exact role-specific configuration and secret references. This does not admit other runtime roles or watchers merely because desired and active templates match.

The installer never intentionally starts an operator. Azure can report a power transition after an accepted template update. Record every valid scoped replica-count observation before stricter single-active-revision admission, including transitional inventories. A positive count or an incomplete post-patch observation prevents a successful install receipt even if later independently stopped. The protected recovery-only reconciliation described in [onboarding migration](onboarding-parity-migration.md#failed-migration-stopped-reconciliation-not-acceptance) recognizes only the exact stopped target after a verified failed installation; it never supplies an ordinary qualification receipt or promotes that failed attempt. Stop only the exact verified operator when its ownership and model permit; ambiguous state requires inspection, not a repeated write. A successful receipt reports the observed sampled counts, not proof of continuous absence between reads. A running acceptance must have its actual replica on the exact ready active revision, not an older inactive revision. The linked-account acceptance preflight's stable hostname, installed receipt and revision are revalidated during the window claim and on the later acceptance observations. Fictional negative cases exercise these distinctions; actual normal QA acceptance of the common image remains required before stopped PROD promotion. No new resource, provider account, route or send is implied.

## Withdrawn #178 approach

The proposed additional storage and UAMI were intended to isolate fictional cleanup and avoid touching real QA records, not to implement normal runtime. However, a different storage/identity cannot verify the actual QA role's permission topology. Owner withdrew approval before any resource, grant, per-run table or job submission. The [read-only foundation preview](https://github.com/niobium-nz/intelliman/actions/runs/51872953614) refused with no write. Retire its two native workflow entry points and preserve the historical source/fictional model tests without Azure login. The earlier exact historical fixture evidence is not erased, but is not qualification of the ordinary role. Rework [#178](https://github.com/niobium-nz/intelliman/issues/178) around actual configured QA roles and existing permissions; use safe unique fictional ownership/conditional cleanup only where supported by the normal authority, otherwise report a real gap. Never extend the normal role or create separate resources to manufacture a representative acceptance pass. No Prod change.

## Acceptance regime

1. Paired fictional configuration profiles with distinct resource identities and equivalent capabilities exercise registration, runtime bindings, startup/denial, persisted schema and exact results; normalized render checks compare Azure resource/role/queue topology, authority semantics, health and release digest. Negative cases prove that incorrect configured ownership still fails. This is source-level equivalence, not actual live QA.
2. Read-only protected inventory checks the actual selected QA and PROD deployment metadata and bounded exact scoped role/secret references without exporting values. Compare permitted configured differences explicitly.
3. Autonomous QA exercises the actual normal release and configured QA dependencies with approved existing links and no unwanted external sends; exact provider behavior and post-run receipt/cleanup remain independently verified. No owner manual QA required. Keep both deployed environments inactive outside explicitly bounded approved actions.
4. A successful TEST-only diagnostic, historical synthetic fixture, successful source test or provider send acceptance cannot be misrepresented as equivalent PROD capability. Source corrections are not activation or selection of an owner's WhatsApp account/source/destination/route. Review and deploy only through the relevant separately governed release/install workflow.

## TEST worker evidence

The [protected TEST inventory](https://github.com/niobium-nz/intelliman/actions/runs/52177511059) recorded historical probe images and a separate product sender image. The [worker evidence](preprocessor-worker.md#test-worker-topology) explains the difference. The opt-in [TEST observation](operations-health-comparison.md#opt-in-test-worker-topology) uses the existing management identity to compare each role with the selected model. This QA diagnostic leaves product templates, role assignments and activation state unchanged. Compare the common product model and independently observed PROD configuration separately for [#185](https://github.com/niobium-nz/intelliman/issues/185).


The [offline mixed-route assignment model](preprocessor-worker.md#offline-mixed-route-assignment-evidence-26-and-185)
compares the same selected Direct, conditional Preprocessor and explicitly
prepared state role contracts in disjoint fictional environments. It is not
an extension of the Direct-only admission policy. The pure comparison consumes
only independently scoped complete metadata; neither its matching result nor
its tests prove installed effective data-plane authority or representative
runtime acceptance in either environment. The actual read-only and hosted
acceptance gates above remain required.
