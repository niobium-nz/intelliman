# Hosted onboarding access contract

<a id="rule-access"></a>

<!-- rule:access -->
Use the verified environment-specific HTTPS address, native sign-in and protected operator workflow. Check exact release, lease, revision and UTC deadline. Restrict access to the authorized actor and purpose. Close only the owned window and verify Stopped, zero replicas and lease removal. Inspect interrupted or uncertain operations before reconciliation. Keep relay activation and any account, route or provider changes separately scoped.
<!-- /rule -->

**Implementation**  [HostedOperatorAccess.cs](../../src/Intelliman.Server/Onboarding/HostedOperatorAccess.cs), [onboarding_window.py](../../scripts/ci/onboarding_window.py), [onboarding-operator-window.yml](../../.github/workflows/onboarding-operator-window.yml)

**Checks**  [HostedOperatorAccessTests.cs](../../tests/Intelliman.Server.Tests/HostedOperatorAccessTests.cs), [HostedOnboardingIntegrationTests.cs](../../tests/Intelliman.Server.Tests/HostedOnboardingIntegrationTests.cs), [test_onboarding_window.py](../../scripts/ci/test_onboarding_window.py), [test_close_completed_window.py](../../scripts/ci/test_close_completed_window.py)

The ordinary hosted browser path now has verified stable TEST and PROD
addresses and a bounded operator window. Both operators were independently
verified stopped/zero replicas after the stable installation; authorized
TEST sign-in, saved-account listing and a native-origin protected status
action were confirmed on [51775904306](https://github.com/niobium-nz/intelliman/actions/runs/51775904306).
The separate [stopped PROD stable installation 51773039733](https://github.com/niobium-nz/intelliman/actions/runs/51773039733)
does not choose a PROD account/route or establish a live sender. See the
[browser-only owner quickstart](prod-owner-quickstart.md) for the ordinary
procedure. The historical implementation boundary below explains why the
native path is separate from the retained loopback emergency console; source
and historical model notes are not an indication that the installed stable
addresses are unavailable.

## Exact hosting boundary

- The native Azure authentication sidecar protects the app's **main** HTTPS ingress port. See [Container Apps authentication and authorization](https://learn.microsoft.com/azure/container-apps/authentication), [Entra configuration](https://learn.microsoft.com/azure/container-apps/authentication-entra), and the [pinned authConfigs schema](https://learn.microsoft.com/azure/templates/microsoft.app/2025-07-01/containerapps/authconfigs). External clients cannot set the principal headers when the native authentication feature is enabled. There is no trust in those headers on a generic proxy.
- The separate `OnboardingAuth.bicep` template targets only the known stage's existing onboarding app. It requires the exact single-tenant operator web app registration, dedicated platform secret reference and exact set of authorized human principals, sets HTTPS and redirects unauthenticated requests, restricts the token audience and allowed identities, and disables durable provider token storage. It changes no ingress, replica, queue, provider or account. The guarded installer must prove that this native policy is effective before enabling external application access. The actual app registration, principals and secret are not in the repository or GitHub inputs.
- Only the existing sender operator may enable `HostedAccess:Enabled` with the exact same-stage default West US 2 ACA hostname or the owner-selected permanent hostname (`test.intelliman.niobium.co.nz` for TEST, `intelliman.niobium.co.nz` for PROD) and preverified operator object IDs. The application requires exactly one injected principal from that set, HTTPS and expected host; cookie-backed writes also require the originating same-origin browser plus the existing operation header. Query strings are rejected. Unconfigured mode continues to accept only the prior loopback peer/Host and private bearer. The hosted page uses the platform sign-in session rather than transferring the operator key; hosted export of raw deployment bindings is absent.
- The installer must preserve the onboarding file share, existing role boundaries, stopped worker apps and the single-replica custody claim. It must expose only the application's port, never the WAHA sidecar. The historical loopback-only template predates authenticated hosted access. Prepare and verify the native policy with external application access disabled, then enable the exact listener/host/HTTPS ingress together, and verify both an unauthorized request and a separately authorized TEST browser. If native policy cannot be verified, leave the existing private access unchanged.
- The existing platform can run a bounded stopped-operator window, then independently check zero replicas. See the [operator window workflow](onboarding-operator-window.md) and recorded TEST sign-in above. Do not operate a stopped production worker or link an account merely to verify a route draft.

A dedicated reader on Linux must retain its own native saved-session storage. The hosted sender catalog can consume only its approved same-environment logical reader aliases through the table-reader grant. Remote reader onboarding itself belongs to the host-bound management path (#176), not a transfer of session files or tokens into Actions.

No actual external ingress, app registration, new role grant, account linkage, public image release or activation is authorized merely by this source change. Verify actual access and stopped readback on the selected release.


## One-time installation prerequisite inventory and model

The **Inspect hosted onboarding prerequisites** workflow is a read-only entry point for the existing TEST or PROD operator. It uses that environment's normal protected Azure login and independently verifies the exact existing app/environment/workload identity, zero/current replica count, native auth and client-secret-reference presence. It checks an already configured app registration or the dedicated exact registration name against the expected single-tenant callback and inspects only relevant Table role assignments. The operator's work identity, client/principal IDs, private hostname and token are not logged. An unavailable directory/role read remains unverified, not evidence that broader permission is required. The stopped prerequisite report also classifies existing secret-reference shape and required references, protected stable-host configuration and the selected cookie redirect category using fixed booleans and labels only. The installer separately reports the exact failed admission phase. These are read-only diagnostics: a missing or noncanonical reference or redirect does not authorize repair, installation, new credentials, or a wider role. Existing inherited workload read grants are recognized; unrelated human administrator access is not modified. The official [Azure CLI role assignment list](https://learn.microsoft.com/cli/azure/role/assignment#az-role-assignment-list) and [Table Data Reader role](https://learn.microsoft.com/azure/role-based-access-control/built-in-roles/storage#storage-table-data-reader) define the scoped lookup.

The pure `hosted_operator_install_plan.py` builds an exact stopped upgrade from verified existing metadata: preserve the private session mount and existing secret references, use the checked public Server digest and pinned vendor bundle, enable the logical draft editor, enable reader catalog only after the matching read access is verified, and expose only main HTTPS ingress after the separate native auth policy and client-secret reference have been installed and verified. The planned final model is checked by the same admission validator used by the bounded operator window. Existing verified hosted state is a no-op when it already matches. No cloud mutation or runtime start occurs in either the planner or prerequisite inventory.

The installer configures both the application-specific `HostedAccess__Host` and ASP.NET Core's separate `AllowedHosts` with the same exact environment ingress, retaining only the local probe names. Without the latter, the checked image's loopback-only default can return HTTP 400 Invalid Hostname after successful native authentication. A browser-shaped anonymous request can prove the native sign-in redirect, but never proves authenticated application rendering. An authenticated listing is also not proof of cookie-backed writes. The native authentication policy derives one exact `allowedExternalRedirectUrls` HTTPS origin from the selected same-stage host; no unrelated or wildcard redirect is accepted. This addresses the documented [native session-cookie POST CSRF checks](https://learn.microsoft.com/azure/app-service/overview-authentication-authorization#mitigation-of-cross-site-request-forgery) without changing the existing application principal or POST Origin/operation requirements. The evidence is configuration readback plus the actual owner browser action, not merely a synthetic request. Existing missing/incorrect host filtering is repaired using the same checked image and stopped installer; no wildcard or unrelated hostname is admitted.

The actual installer must apply the native authentication setup before the [exact ACA ingress/template PATCH](https://learn.microsoft.com/rest/api/resource-manager/containerapps/container-apps/update?view=rest-resource-manager-containerapps-2025-07-01) and verify the real stopped app and policy afterward. The [authConfigs PUT](https://learn.microsoft.com/rest/api/resource-manager/containerapps/container-apps-auth-configs/create-or-update?view=rest-resource-manager-containerapps-2025-07-01) does not start a replica. Installation, actual owner sign-in, saved-revision no-send TEST proof and deployment handoff remain separate from this model verification.


## Guarded native installation workflow

Use **Install stopped hosted onboarding operator** with the target environment and preview/install. It requires the existing `catalog-release.json` checked publication to match current Server inputs. A one-time dedicated Entra registration/authorized principals and ACA-native `onboarding-entra-client` secret reference are prepared by an authorized administrator; the ordinary release workflow does not list, transfer, rotate, or recreate that credential. No raw owner input is a workflow parameter. The one protected environment secret `ONBOARDING_OPERATOR_OBJECT_IDS` contains comma-separated verified object IDs in the same tenant; the release controller derives both the native allowed-identities array and application setting from it. One or several operators can sign in; missing, duplicate, extra or divergent identities fail admission. Accepted tenant guest users and tenant member users use the same exact-object-ID contract. No email addresses, IDs, or secret values are committed.

### One-time missing canonical return-origin recovery (#201)

The normal install/current-model gate refuses an established operator whose actual native return origin is not exact. The one-time legacy PROD return-origin discrepancy was separately reconciled: [read-only preview 51915391481](https://github.com/niobium-nz/intelliman/actions/runs/51915391481), [one authorized native auth-only write 51915885743](https://github.com/niobium-nz/intelliman/actions/runs/51915885743), [independent exact native canonical-origin/Stopped/0 readback 51916192014](https://github.com/niobium-nz/intelliman/actions/runs/51916192014). The temporary protected receipt key was retired after that independent readback. The unchanged ordinary [stopped preview 51916413759](https://github.com/niobium-nz/intelliman/actions/runs/51916413759), [stopped install 51916581707](https://github.com/niobium-nz/intelliman/actions/runs/51916581707) and [final separate exact installed-release inspection 51916862798](https://github.com/niobium-nz/intelliman/actions/runs/51916862798) passed. The exceptional source/dispatch lane is retired; keep the immutable historical [reviewed source and audit evidence](https://github.com/niobium-nz/intelliman/tree/934f5b5b8f677d46d37ea89af51fb3f9eb6fa695) rather than retaining a reusable repair entry point or signing secret. Historical preview/repair runs are not installed-release provenance. An absent or different origin on any future established app requires separate diagnosis and authorization; no ordinary preview or install relaxes the actual native policy, stops an unrelated window, invents a new secret or repeats an uncertain mutation.

The workflow reads the operator's current state, existing scope, mount and role; verifies/installs the exact native policy before admitting main-port HTTPS; then submits only the stopped operator ingress/template update and independently reads back the exact installed model. It preserves unrelated tags and makes the already-matching stopped install a no-op. It checks existing same-environment reader catalog access; unavailable read access leaves the Page-only draft capability available instead of modifying roles.

For an established ingress, the planner accepts only the known [pinned 2025-07-01 REST ingress contract](https://learn.microsoft.com/en-us/rest/api/resource-manager/containerapps/container-apps/update?view=rest-resource-manager-containerapps-2025-07-01#ingress) and [writable ARM schema](https://learn.microsoft.com/en-us/azure/templates/microsoft.app/2025-07-01/containerapps#ingress). The stopped image update is **template-only**: the documented Azure update uses JSON Merge Patch, so it omits non-versioned configuration entirely rather than resubmitting a stale copy that could overwrite concurrent access-policy tightening. Existing custom-domain bindings, IP restrictions, client-certificate mode, CORS, sticky affinity, transport and supported single-latest-revision traffic are not rewritten. Unknown fields/shapes, extra ports, TCP or explicit revision/label/split traffic refuse the ordinary plan. The private semantic ingress fingerprint must agree across planning, observed established ingress custody after PATCH, exact stopped and pre-tag readback, and final readback. Only documented empty/default representations for no extra bindings/rules/ports, no sticky affinity and the single latest revision are equivalent; mTLS/CORS and selected transport remain exact. No access-control values or fingerprint are logged. An observed established ingress drift refuses qualification; the installer never repairs it in this lane. The initial legacy no-ingress setup still requires separate verified native authentication and specific operational admission before creating its original default listener. This is not an external ARM lock or an invented conditional-write guarantee.

A native template PATCH is submitted once. A lost response or rejection is an uncertain installation, not permission to repeat it. While the controller survives, it performs at most the original 48 observation iterations (5-second pauses, within the native job timeout) using one shared budget and the same consumed-stop latch, including ordinary caught Python interruption after submission. Only an independently admitted exact target at zero minimum replicas, with no operator-lease prefix and unchanged prior release receipt, may receive the one guarded containment stop if the provider reports Running.

The [ARM tag operation](https://learn.microsoft.com/en-us/rest/api/resources/tags/get-at-scope?view=rest-resources-2021-04-01) reads the complete exact scoped tag dictionary; [names are case-insensitive to ARM](https://learn.microsoft.com/en-us/azure/azure-resource-manager/management/tag-resources), so reserved receipt aliases or case duplicates are conflicts, not omitted evidence. A missing, null or malformed map isn't an empty map. Read a fresh exact tag point immediately before each actual native auth PUT, template PATCH, guarded stop or receipt merge. The native adapter records positive tag evidence immediately, before later target/auth/revision reads can fail. This is not an atomic external lock or a new native endpoint.

The read-only preview and both planning reads bind the actual verified predecessor's desired/active immutable server and vendor image/launch pair, exact predecessor revision and complete writable versioned template, and the independently validated projected target pair/template. The [Azure REST 2025-07-01 CommonDefinitions](https://github.com/Azure/azure-rest-api-specs/blob/main/specification/app/resource-manager/Microsoft.App/ContainerApps/stable/2025-07-01/CommonDefinitions.json) defines each writable Template/BaseContainer/Container, scale, probe/action, env, mount and volume field. The private exact fingerprint includes termination grace, all configured probe timings/actions/hosts/headers, scale cooldown/poll, explicitly configured revision suffix, ordered containers/env, resources and mount options as well as the prior checked application model. Unknown fields fail closed; explicit init-container, bound-service, other volume or scale-rule topology is not this reviewed operator. Only documented scalar defaults (including 30-second template grace, 300/30 scale cooldown/poll, probe failure/success/period/timeout and HTTP scheme), no-configured optional forms, independent distinct probe types and the documented provider-readOnly ephemeral quantity are normalized. Two conflicting actual ephemeral quantities remain incomplete. Do not equate an omitted whole probe set, unspecified initial delay/path or probe grace inheritance with an explicit value by guessing portal-added defaults. The projected versioned object uses the documented recursive JSON Merge Patch semantics: omitted nested objects (such as existing cooldown/poll or mount options) remain, arrays replace, explicit null deletes. No new probe/provider capability is introduced by this custody check.

No raw launch, guard or binding values enter diagnostics. Record positive scoped desired model evidence immediately after the app GET and each individually scoped active revision observation immediately after the revision GET, before later GET failure or an unrelated malformed field/row can erase it. Explicit known unsupported nonempty init-container, service-binding, scale-rule, volume or other container topology is competing custody even if a separate field cannot be parsed. Independently validated image, launch and other writable components (including individual probe timing, resource and scale values) must jointly remain consistent with the same captured predecessor or target normalized model, constrained by the independently scoped active revision identity when known; a positive incompatible combination cannot be erased by malformed sibling evidence. A different scope-verified active revision after first target admission remains positive evidence even when its template cannot be retrieved. Structured fields are compared only at independently validated boundaries; absent/null plain environment bindings without a valid secret reference, required launch halves or whole model arrays (including environment, mount, probe and volume inventories), and absent/null scalar values do not prove positive defaults. A validated explicit empty list or explicit different scalar remains positive. The complete typed model may normalize documented defaults only when its exact projection matches an eligible cohort; a full mismatch solely from inferred omitted component values is incomplete, not independently positive competing custody. An unexplained different full fingerprint despite matching completed components remains competing custody. The exact required volume inventory must be returned; null is not an explicitly empty volume graph. Full model validation is still necessary for any stop or receipt. Missing scope/model/power/replica evidence is incomplete, not proof of absence. Only the validated predecessor revision/model and projected target may appear during ordinary old-to-new propagation, including a same-image configuration change. An exact projected new template whose actually observed native identity, authentication, scope, ingress, active model or other required metadata refuses admission remains incomplete even if that evidence later reverts; legitimate InProgress power alone does not establish a defect or authorize a stop. A positively verified alternate same-stage canonical host with its matching other model is competing custody, not just an unconfirmed ingress read. Every complete planning, native-auth readiness, target, stopped, pre-tag, final and recovery observation must also retain the actual returned managed-environment resource identity, West US 2 region and exact default domain, not simply an app environment reference. On an exact returned app resource ID, independently typed incompatible name, region, environment or assigned identity coordinates are positive competing custody even if a later sibling or GET is unreadable. A wrong/unverified app ID or missing/malformed coordinate cannot itself prove positive foreign custody. Both full admission and positive partial scope checks use bounded canonical ARM paths with valid subscription/resource-group segments and known resource-name syntax, ASCII Container Apps name casing, literal West US 2 identifier/display casing, applicable native identity enum forms and canonical provider DNS domains (see [ARM resource naming](https://learn.microsoft.com/en-us/azure/azure-resource-manager/management/resource-name-rules) and [managed environment GET](https://learn.microsoft.com/en-us/rest/api/resource-manager/containerapps/managed-environments/get?view=rest-resource-manager-containerapps-2025-07-01)). Unicode lookalikes, controls, arbitrary whitespace, malformed IDs or DNS are unknown evidence, not a positive different coordinate or an admitted match. A genuine typed distinct coordinate remains sticky. Stable alias matching and its certificate scope likewise require actual canonical ASCII DNS/ARM representations, including one bounded named same-environment [managed certificate resource](https://learn.microsoft.com/en-us/rest/api/resource-manager/containerapps/managed-certificates/get?view=rest-resource-manager-containerapps-2025-07-01), never a URI dot segment. A positive conflicting coordinate is sticky; missing scope is incomplete, not permission to accept a receipt. During the separate historical native-auth readiness poll before any template submission, each observation must still match the original exact predecessor pair, writable template, active revision, scope, prior ingress (including absence), Consumption profile, succeeded provisioning, Single revision mode, disabled Dapr, existing secret-reference names and receipt; only auth readiness can wait, no reversion of other observed drift or pre-template power operation is accepted. No secret values enter this custody view. A different valid immutable operator or vendor image/launch pair, fully validated binding other than the admitted predecessor/projected target, known predecessor model on a different active revision, differing target model asserted on the immutable predecessor revision, positively observed competing lease, or changed/aliased receipt irreversibly denies further stop and receipt writes for this admission. A target Running or Stopped admission requires both the desired and exact active revision to match the complete captured target pair, checked normalized binding and canonical host; a template PATCH cannot qualify its predecessor revision. The first fully admitted target revision (including exact Running before containment) becomes the only admitted target revision; a later scope-verified different latest/active revision is competing custody, even with the same image. Matching later GETs cannot erase these conflicts; only bounded readback remains. An already matching no-op and separate recovery-only receipt also bind the exact existing desired/active model across reads; recovery remains tag-only and never conveys ordinary install qualification or power authority.

A lost or rejected containment response consumes that one stop opportunity and permits GET-only observation, never a repeat. The exact stopped and pre-tag reads must both pass current ownership, native target and ingress custody. A late pre-tag wake, failed read or ordinary caught interruption, including the initial stopped-ingress diagnostic, resumes the same remaining observation budget and consumed stop latch, refuses the receipt, and can contain only the independently verified exact target without a conflict. A first observed wake/failure after tag submission has already been attempted refuses native success and calls for separate stopped inspection, not another receipt or a fresh power lane. A later stopped target after uncertainty, interrupted/incomplete observation or ownership conflict is safety readback, never successful installation or permission to write a receipt. The separate read-only stopped inspection remains required before another reviewed action; no failed-run rerun, blind stop or replay. Hard runner termination, process loss, repeated cancellation or unavailable native observations can prevent containment; absence of a successful receipt is not proof the app is stopped.

The installer never requests a start. Nevertheless, an unexpectedly created replica may run the existing bundled sidecar bootstrap and transiently acquire its mounted catalog/auth-state custody even though automatic session restart is disabled. Sampled zero replicas (or a later stopped/zero readback) are not proof no transient replica ran. An observed replica or incomplete observation after the PATCH refuses installation qualification even if containment subsequently verifies Stopped/zero. Positive replica evidence from an individually scoped row is retained immediately even if its active flag, another row or later environment GET is unavailable; this does not claim an aggregate count from a partial inventory. No account linkage, provider status request or message is intended by this stopped-only operation.

After exact stopped readback with complete admitted observations and unchanged ingress, the workflow writes a selective app-scope provenance receipt containing only the immutable source, successful install-run identity and public vendor guard hash. The native run must also finish successfully after the final independent readback; a written tag alone is not qualification. The window controller reopens that authenticated run and immutable release record to derive the proper image and guard, avoiding per-release settings maintenance. The new workflow itself does not publish a public image, start the normal sender, reader, Page poller or AI worker, link an account, or activate any route. Real TEST sign-in and bounded stopped-state proof remain necessary.


One-time catalog prerequisites: create each environment's Reader table with the existing Edge storage identity as its table-scoped Data Contributor. The Dispatcher identity needs only table-scoped Data Reader for source selection. The exact federated deployment principal needs Data Reader on the two catalog tables to verify prepared revisions. Admin setup resolves both requested directory principals, uses a distinct single-tenant registration with the native callback and one ACA-owned client secret per environment, and sets the two protected identity inputs without transferring that secret into GitHub. Do not create a new human identity or modify existing administrator access. The scopes are checked with `az role assignment list --scope ... --include-inherited`; adding `--all` to an explicit scope causes CLI argument rejection rather than a permission failure. Any missing access is distinguished from unavailable readback.

Credential maintenance: use the recorded native expiry date to schedule rotation before expiration, keeping the existing credential effective until the replacement is staged and verified. The ordinary install/window workflow neither reads nor regenerates the credential.

## TEST revision inventory and interrupted upgrades

On 28 December 2026 UTC, the [TEST install](https://github.com/niobium-nz/intelliman/actions/runs/52262432113)
reached template readback and then failed. The [separate read-only inspection](https://github.com/niobium-nz/intelliman/actions/runs/52263789346)
also failed. Neither result confirms the installed image, power state, replicas
or lease. Keep the original run ID for [#175](https://github.com/niobium-nz/intelliman/issues/175).
Do not repeat the template submission or open an operator window.

The TEST revision reader previously refused any continuation for the onboarding
app. A fictional 21-revision inventory reproduced that failure. The public log
does not distinguish pagination from other read failures. The reader now uses
the same bounded, same-resource continuation checks as the TEST sender. Partial
pages cannot qualify a power operation or an installation. The installer still
checks individual rows for replica and ownership conflicts when a later page
fails. The PROD pagination policy is unchanged.

Use the existing protected TEST **inspect** operation for a read-only power
and lease observation. A stopped result alone cannot qualify the failed install.
The **inspect-stopped** operation additionally requires a successful install
record for the selected release.

The [follow-up TEST inspection](https://github.com/niobium-nz/intelliman/actions/runs/52268705162)
also failed. A separate [metadata inventory](https://github.com/niobium-nz/intelliman/actions/runs/52269824374)
observed the expected configured image and a stopped app. The active revision,
replica count and lease remained unverified. Keep the installation on hold.

An ordinary TEST inspection now names the failed read or validation phase
without publishing provider messages, URLs or tag values. A list or row
containing an error cannot prove zero replicas. The installer retains any
scoped positive observations from that response. TEST status checks also
require a tag map with no unknown reserved operator keys before reporting
lease absence. A failure label is diagnostic only. It gives no permission
to replay installation, write a recovery receipt or operate the app.

The [28 December 2026 TEST read](https://github.com/niobium-nz/intelliman/actions/runs/52274653498/job/161659827668#step:5:1)
failed during `page-envelope`. That label could describe an empty first
page with a continuation or an invalid later response. It cannot identify
the cause retrospectively. Ordinary TEST inspection now distinguishes
malformed lists, error markers, oversized pages and empty pages. For an
empty page without a continuation, `page-empty-after-full` means every
earlier page filled the advertised page size. `page-empty-after-short`
means at least one did not. Both outcomes still block acceptance. Keep
page contents, resource identifiers, page sizes and continuation values private.

For the specific `page-empty-after-full` refusal, an ordinary TEST `inspect`
can now additionally report one `TEST revision prefix diagnostic` aggregate
from the same already returned app and revision prefix, with no extra GET,
retry, endpoint or permission. It preserves the original failure phase and
fails with the same incomplete observation. The aggregate gives a bounded
returned-row count, counts of scope-verified observed active/inactive
revisions and observed revisions with positive replicas, plus whether the
two valid latest/ready references are represented among those observed rows.
These are prefix observations only. A false reference-presence result does
not prove the revision absent from the service. Invalid or competing scope,
row metadata or oversized input remains unconfirmed. Alternate field spellings
or misplaced interpreted fields do not supply scope/status evidence; an
explicit null or malformed resource type is unconfirmed, distinct from a
truly omitted optional type with independently verified resource ID and name.

The declared `maxInactiveRevisions` value is recorded only if explicitly
returned as a valid integer in the app configuration. Do not infer the
[documented retention default](https://learn.microsoft.com/en-us/azure/container-apps/revisions)
from a missing field. Equality between the observed inactive count and that
configuration is a diagnostic observation, not proof of provider cause,
complete pagination or absence of other active/draining replicas. The
[2025-07-01 revision listing contract](https://learn.microsoft.com/en-us/rest/api/resource-manager/containerapps/container-apps-revisions/list-revisions?view=rest-resource-manager-containerapps-2025-07-01)
does not establish completeness of this refused continuation edge case.
`inventoryComplete` and `stoppedReleaseAccepted` stay false; the original
install remains held, and no receipt, power operation or retry follows.
No template, revision name, identity, page size, cursor or arbitrary provider
text is exported. This is source-level diagnostic support until a separately
qualified current TEST read produces real evidence.

## Permanent hosted addresses

The default app FQDN is derived from the managed environment's DNS suffix, not a
revision name; ordinary image updates do not rename it. The selected stable
browser address is `https://test.intelliman.niobium.co.nz/operator/whatsapp/onboarding`
in TEST and `https://intelliman.niobium.co.nz/operator/whatsapp/onboarding` in PROD.
The direct CNAME and `asuid` TXT ownership records map each alias to its own
existing app and Azure subscription. Do not proxy/flatten those CNAMEs through
another service. Keep the original and stable Entra callback HTTPS URIs in the
same dedicated stage registration; no new principal or API permission.

The installer derives the canonical host from the current app ingress. It
selects the permanent alias only when that exact hostname has an SNI-enabled
managed certificate in the same Container Apps environment. It retains the
normal generated hostname during initial certificate preparation and never
accepts the other stage or an arbitrary hostname. The stopped application
update carries the existing TLS domain binding through future deployments
without manual editing, and both ASP.NET Core Host Filtering and the operator
origin/principal checks use the same canonical host. The bounded window probes
that exact HTTPS name and verifies the Entra callback when the native redirect
is direct to Microsoft.

See [Azure's default DNS suffix](https://learn.microsoft.com/azure/container-apps/environment-custom-dns-suffix)
and [managed certificates and custom domains](https://learn.microsoft.com/azure/container-apps/custom-domains-managed-certificates).
Azure requires ingress to be reachable while issuing/renewing managed certificates;
an explicitly stopped app does not serve the CA challenge. Keep the ordinary
operator stopped rather than quietly enabling an always-running worker. A bounded
initial certificate operation and expiry/readback check are separate from an
owner's onboarding window. Do not claim that DNS setup alone has issued a
certificate or that a source check proves actual authenticated browser rendering.

### Certificate maintenance

The TEST managed domain was independently bound with SNI and a valid public TLS
chain on 25 December 2026; its observed certificate expiry was 25 June 2027.
**Inspect hosted operator TLS certificates** checks the two fixed public TLS
names weekly without sending an HTTP request or starting an app. It reports the
observed expiry (45-day renewal threshold); an unknown certificate is not a
successful observation. The bounded **Onboarding operator** `renew-certificate`
operation first verifies the stopped app, native authentication, same-stage SNI
binding and current TLS expiry. A valid certificate outside the renewal threshold
is a no-op. TEST checks are scheduled weekly; production renewal remains an
explicit protected-environment operation. When due, the exact existing managed
certificate configuration is resubmitted during the same owned operator lease;
only an independently observed later valid TLS expiry proves renewal. The window
closes the exact operator and verifies zero replicas even if renewal is not
confirmed. The operation never links accounts, starts a relay, changes DNS or
retries an uncertain certificate write. Future actual renewal still needs its
own expiry readback; offline maintenance tests do not establish it.

## Prospective original-byte TEST operator inventory for existing account reuse

The existing [saved TEST account and receiving alias](https://github.com/niobium-nz/intelliman/issues/171#issuecomment-8011832161)
and the later [linked groups-only result](https://github.com/niobium-nz/intelliman/actions/runs/52178985344)
were verified historically. The later incomplete native revision observation
remains refused and does not prove the old account or group is lost. The owner
selected reuse where current supported evidence permits; do not re-pair or
replace a group merely because the operator's current release is unverified.

The immutable [2025-07-01 ARM revisions schema](https://github.com/Azure/azure-rest-api-specs/blob/b2965096067d6f8374b5485b0568fd36e7c9d099/specification/app/resource-manager/Microsoft.App/ContainerApps/stable/2025-07-01/ContainerAppsRevisions.json)
defines a required array without a minimum item count and an optional next
link. The API's [generated Go client v4.0.0](https://github.com/Azure/azure-sdk-for-go/blob/sdk/resourcemanager/appcontainers/armappcontainers/v4.0.0/sdk/resourcemanager/appcontainers/armappcontainers/containerappsrevisions_client.go)
follows its next links without a nonempty-page requirement. An empty terminal
page can therefore be a protocol-consistent response; the former parsed
prefix is not independently qualified evidence of that condition.

[The private prospective TEST operator native collector](../../scripts/ci/poc_operator_native_inventory.py)
retains bounded original bytes and distinct native request/role/parent
references of the exact unfiltered same-app revision chain. In addition to
an ordinary nonempty final page it recognizes only a single explicit empty
terminal array with no next link after complete nonempty equal-page-size
predecessors and the exact validated provider continuation. Empty first,
continuing, short-prefix, ambiguous or unsupported bodies still refuse.
All observed rows must be scope-valid and unique; the same selected active
latest/ready revision is checked separately and every row has a separately
bound explicit empty native replica collection. Exact desired, role, auth
and tag observations before and after preserve the existing full stopped
operator validator and no-lease requirement. Observations are sampled, not
atomic. A native request or a self-consistent supplied context cannot itself
prove current completeness, installed immutable release, role custody,
account binding or action authority.

This is source only with [invented intercepted response tests](../../scripts/ci/test_poc_operator_native_inventory.py).
The original global revision collector, past diagnostic and all current
operator/installer/window controls are unchanged. No new workflow/entry
point, actual native call, power operation, provider access, credential,
private transfer, account/group read or accepted stopped release is
authorized. A later independently qualified current read must also verify
the exact immutable installed release/receipt, current role and native
custody; a missing receipt after an uncertain earlier install requires
reconciliation, not another install. Only after that may the ordinary
protected no-send saved-account verification be considered. The hosted
raw binding export remains unavailable and #215 is separate.
