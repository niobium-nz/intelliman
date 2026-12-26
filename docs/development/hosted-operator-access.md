# Hosted onboarding access contract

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
- The separate `OnboardingAuth.bicep` template targets only the known stage's existing onboarding app. It requires the exact single-tenant operator web app registration, dedicated platform secret reference and exact set of authorized human principals, sets HTTPS and redirects unauthenticated requests, restricts the token audience and allowed identities, and disables durable provider token storage. It changes no ingress, replica, queue, provider or account. A future guarded installer must prove that this native policy is effective before enabling external application access. The actual app registration, principals and secret are not in the repository or GitHub inputs.
- Only the existing sender operator may enable `HostedAccess:Enabled` with the exact same-stage default West US 2 ACA hostname or the owner-selected permanent hostname (`test.intelliman.niobium.co.nz` for TEST, `intelliman.niobium.co.nz` for PROD) and preverified operator object IDs. The application requires exactly one injected principal from that set, HTTPS and expected host; cookie-backed writes also require the originating same-origin browser plus the existing operation header. Query strings are rejected. Unconfigured mode continues to accept only the prior loopback peer/Host and private bearer. The hosted page uses the platform sign-in session rather than transferring the operator key; hosted export of raw deployment bindings is absent.
- The installer must preserve the onboarding file share, existing role boundaries, stopped worker apps and the single-replica custody claim. It must expose only the application's port, never the WAHA sidecar. The currently deployed Bicep still has no ingress and a loopback listener; **this source does not modify those settings**. Prepare and verify the native policy with external application access disabled, then enable the exact listener/host/HTTPS ingress together, and verify both an unauthorized request and a separately authorized TEST browser. If native policy cannot be verified, leave the existing private access unchanged.
- The existing platform can run a bounded stopped-operator window, then independently check zero replicas. That one-operation start/close workflow and live TEST browser proof are still required. Do not operate a stopped production worker or link an account merely to verify a route draft.

A dedicated reader on Linux must retain its own native saved-session storage. The hosted sender catalog can consume only its approved same-environment logical reader aliases through the table-reader grant. Remote reader onboarding itself belongs to the host-bound management path (#176), not a transfer of session files or tokens into Actions.

No actual external ingress, app registration, new role grant, account linkage, public image release or activation is authorized merely by this source change. No owner procedure is replaced until the real browser/stop/readback evidence exists.


## One-time installation prerequisite inventory and model

The **Inspect hosted onboarding prerequisites** workflow is a read-only entry point for the existing TEST or PROD operator. It uses that environment's normal protected Azure login and independently verifies the exact existing app/environment/workload identity, zero/current replica count, native auth and client-secret-reference presence. It checks an already configured app registration or the dedicated exact registration name against the expected single-tenant callback and inspects only relevant Table role assignments. The operator's work identity, client/principal IDs, private hostname and token are not logged. An unavailable directory/role read remains unverified, not evidence that broader permission is required. The stopped prerequisite report also classifies existing secret-reference shape and required references, protected stable-host configuration and the selected cookie redirect category using fixed booleans and labels only. The installer separately reports the exact failed admission phase. These are read-only diagnostics: a missing or noncanonical reference or redirect does not authorize repair, installation, new credentials, or a wider role. Existing inherited workload read grants are recognized; unrelated human administrator access is not modified. The official [Azure CLI role assignment list](https://learn.microsoft.com/cli/azure/role/assignment#az-role-assignment-list) and [Table Data Reader role](https://learn.microsoft.com/azure/role-based-access-control/built-in-roles/storage#storage-table-data-reader) define the scoped lookup.

The pure `hosted_operator_install_plan.py` builds an exact stopped upgrade from verified existing metadata: preserve the private session mount and existing secret references, use the checked public Server digest and pinned vendor bundle, enable the logical draft editor, enable reader catalog only after the matching read access is verified, and expose only main HTTPS ingress after the separate native auth policy and client-secret reference have been installed and verified. The planned final model is checked by the same admission validator used by the bounded operator window. Existing verified hosted state is a no-op when it already matches. No cloud mutation or runtime start occurs in either the planner or prerequisite inventory.

The installer configures both the application-specific `HostedAccess__Host` and ASP.NET Core's separate `AllowedHosts` with the same exact environment ingress, retaining only the local probe names. Without the latter, the checked image's loopback-only default can return HTTP 400 Invalid Hostname after successful native authentication. A browser-shaped anonymous request can prove the native sign-in redirect, but never proves authenticated application rendering. An authenticated listing is also not proof of cookie-backed writes. The native authentication policy derives one exact `allowedExternalRedirectUrls` HTTPS origin from the selected same-stage host; no unrelated or wildcard redirect is accepted. This addresses the documented [native session-cookie POST CSRF checks](https://learn.microsoft.com/azure/app-service/overview-authentication-authorization#mitigation-of-cross-site-request-forgery) without changing the existing application principal or POST Origin/operation requirements. The evidence is configuration readback plus the actual owner browser action, not merely a synthetic request. Existing missing/incorrect host filtering is repaired using the same checked image and stopped installer; no wildcard or unrelated hostname is admitted.

The actual installer must apply the native authentication setup before the [exact ACA ingress/template PATCH](https://learn.microsoft.com/rest/api/resource-manager/containerapps/container-apps/update?view=rest-resource-manager-containerapps-2025-07-01) and verify the real stopped app and policy afterward. The [authConfigs PUT](https://learn.microsoft.com/rest/api/resource-manager/containerapps/container-apps-auth-configs/create-or-update?view=rest-resource-manager-containerapps-2025-07-01) does not start a replica. Installation, actual owner sign-in, saved-revision no-send TEST proof and deployment handoff remain separate from this model verification.


## Guarded native installation workflow

Use **Install stopped hosted onboarding operator** with the target environment and preview/install. It requires the existing `catalog-release.json` checked publication to match current Server inputs. A one-time dedicated Entra registration/authorized principals and ACA-native `onboarding-entra-client` secret reference are prepared by an authorized administrator; the ordinary release workflow does not list, transfer, rotate, or recreate that credential. No raw owner input is a workflow parameter. The one protected environment secret `ONBOARDING_OPERATOR_OBJECT_IDS` contains comma-separated verified object IDs in the same tenant; the release controller derives both the native allowed-identities array and application setting from it. One or several operators can sign in; missing, duplicate, extra or divergent identities fail admission. Accepted tenant guest users and tenant member users use the same exact-object-ID contract. No email addresses, IDs, or secret values are committed.

### One-time missing canonical return-origin recovery (#201)

The normal install/current-model gate still refuses an established operator whose actual native return origin is not exact. The separately protected `preview-origin-repair` operation is read-only: it requires the verified historical legacy install, the checked common target, existing bound canonical stable host, absent (not wrong) native `allowedExternalRedirectUrls`, verified existing secret references, exact current native tenant/issuer/authorized principals and all remaining actual stopped app/revision/lease/scope checks. It validates a copy of the current auth properties with **only** the missing one exact HTTPS return origin supplied, and independently validates the normal target upgrade projection. It does not claim the actual native origin is already correct.

The protected receipt-signing prerequisite is a separately authorized temporary high-entropy `HOSTED_ORIGIN_REPAIR_RECEIPT_KEY` in the selected GitHub environment, never an existing product/runtime credential or repository-wide fallback. The same mode, workflow and key validation apply in either environment; configure the key only in the specifically authorized environment. This is exceptional migration custody, not a required ordinary application configuration or a new Azure permission. Generate/store the key only through an authorized protected environment-secret operation; the workflow neither creates nor rotates it and never receives it as a dispatch input. If absent or malformed, the fixed `repair-receipt-key-admission` phase refuses before any resource read/write, without printing the key or its shape. Keep the exact same key only from an authorized read-only preview through its separately approved one-time repair; replacement/rotation invalidates that preview and requires a fresh approved preview (never repeat an attempted repair). The raw key is removed from the process environment before any subprocess; a domain-separated HMAC commitment binds the exact observed private native metadata and projected plan, prior and target model, verified deployment client, source SHA, and preview run ID. The read-only summary publishes only the opaque commitment, never the raw credential, private observation, identity or low-entropy unkeyed metadata hash. After independent stopped readback and terminal reconciliation, retire the key and exceptional repair lane by the explicitly authorized secret retirement and normal reviewed source removal. Do not create a key or perform a repair merely because this design is merged.

An independently approved `repair-origin` operation requires the exact successful first-attempt protected repair-preview run ID, its opaque commitment and the same current source SHA, checked publication and environment. It verifies the authentic historical installation-kind receipt, freshly re-reads actual private native metadata, compares its keyed commitment and refuses any change since the preview. Complete recognized native workflow history below the provider's 1,000-result filtered-list cap must establish the current first-attempt repair as the sole invocation for this one-time environment transition; earlier or separately queued same-environment repair attempts, including other previews or failed/cancelled/uncertain outcomes, refuse. Protected workflow concurrency coordinates both modes; the actual protected main SHA is rechecked just before the write. It issues a single [existing AuthConfig PUT](https://learn.microsoft.com/rest/api/resource-manager/containerapps/container-apps-auth-configs/create-or-update?view=rest-resource-manager-containerapps-2025-07-01) with its prior properties preserved except that one missing origin. The documented API does not specify a conditional field PATCH: protected same-environment workflow concurrency and exact fresh readback narrow the change; no uncertain request is repeated. An unexpected creation response, changed native properties, changed app/revision/receipt, incomplete observation, or nonzero/running state is unconfirmed and must not advance the release. Do not delete native run history or try a different preview to bypass an attempted repair. Independently reconcile the actual same app native policy and stopped/zero-replica state; a separately reviewed recovery, not automatic repetition, is required. No operator/template/release-tag mutation, resource/secret/role creation, account/link/route or start is part of this repair. Only after exact independently verified stopped repair may the ordinary preview and stopped installation proceed through their unchanged protected gates. This exceptional migration recovery is not a routine operator configuration field or manual command; neither mode authorizes itself through the read-only prerequisite result.

The workflow reads the operator's current state, existing scope, mount and role; verifies/installs the exact native policy before admitting main-port HTTPS; then submits only the stopped operator ingress/template update and independently reads back the exact installed model. If Azure reports the accepted new revision Running with zero minimum replicas, it closes only the verified operator and independently confirms Stopped and zero replicas. A failed or uncertain write is never retried automatically. It preserves unrelated tags and makes the already-matching stopped install a no-op. It checks existing same-environment reader catalog access; unavailable read access leaves the Page-only draft capability available instead of modifying roles.

After exact stopped readback, the workflow writes a selective app-scope provenance receipt containing only the immutable source, successful install-run identity and public vendor guard hash. The window controller reopens that authenticated run and immutable release record to derive the proper image and guard, avoiding per-release settings maintenance. The new workflow itself does not publish a public image, start the normal sender, reader, Page poller or AI worker, link an account, or activate any route. Real TEST sign-in and bounded stopped-state proof remain necessary.


One-time catalog prerequisites: create each environment's Reader table with the existing Edge storage identity as its table-scoped Data Contributor. The Dispatcher identity needs only table-scoped Data Reader for source selection. The exact federated deployment principal needs Data Reader on the two catalog tables to verify prepared revisions. Admin setup resolves both requested directory principals, uses a distinct single-tenant registration with the native callback and one ACA-owned client secret per environment, and sets the two protected identity inputs without transferring that secret into GitHub. Do not create a new human identity or modify existing administrator access. The scopes are checked with `az role assignment list --scope ... --include-inherited`; adding `--all` to an explicit scope causes CLI argument rejection rather than a permission failure. Any missing access is distinguished from unavailable readback.

Credential maintenance: use the recorded native expiry date to schedule rotation before expiration, keeping the existing credential effective until the replacement is staged and verified. The ordinary install/window workflow neither reads nor regenerates the credential.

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
