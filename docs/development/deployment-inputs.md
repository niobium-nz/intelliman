# intelliman deployment inputs

<a id="rule-deploy"></a>

<!-- rule:deploy -->
Verify the owning environment, qualified release and actual permissions before deployment. Retain the owner-designated human TEST queue grant and check application grants independently. Use the standing isolated TEST decision within its limits. Preserve native gates, independent readback and stopped cleanup when required. The automatic TEST inventory uses protected main after qualified CI and reads metadata only. Reconcile uncertain operations before acting.
<!-- /rule -->

**Implementation**  [azure-test-feature.yml](../../.github/workflows/azure-test-feature.yml), [azure_feature.py](../../scripts/ci/azure_feature.py), [azure_test_source_admission.py](../../scripts/ci/azure_test_source_admission.py)

**Checks**  [test_azure_feature.py](../../scripts/ci/test_azure_feature.py), [test_ci_inventory_receipt.py](../../scripts/ci/test_ci_inventory_receipt.py), [test_azure_test_source_admission.py](../../scripts/ci/test_azure_test_source_admission.py)

## Starting a deployment review

For the current plain MVP, first follow the [independent monitor and sender design](independent-roles.md). The monitor owns source settings and native publisher/reader scope; sender owns recipient policy and account/release. Neither needs the other’s private prepared revision or deployment Blob. Older dependency and input tables below record legacy evidence rather than new startup requirements.

Check [the last engineering checkpoint](current-engineering-status.md) and current native inventory before using any of the dated tables below. The [original PROD standby](../evidence/prod-unbound-standby-2026-12-23.md) and later [hosted operator](hosted-operator-access.md) have different scopes. For new work follow the [checked release](workflow-release-receipts.md), [stopped promotion](hosted-operator-promotion.md) and [private revision](routing-draft-validation.md) guides. The original pending-input lists preserve the history of those deployments.

Tracking: [IM-101 (#7)](https://github.com/niobium-nz/intelliman/issues/7) | Design baseline: v0.4

This is a nonsecret inventory for the scaffold and the subsequent feasibility/deployment work. A confirmed design choice is not an existing Azure resource, an authenticated provider session or a verified permission. Pending values remain pending; they do not prevent an isolated scaffold build/test. On 14 December 2026 (New Zealand), the owner confirmed Azure region **West US 2 (`westus2`)** and resource prefix **`intelliman`**, and deferred operator identity and WhatsApp selection. The [16 December decision](../06_Decisions_and_Conversation_Context.md#12-test-whatsapp-roles-on-16-december-2026) assigns the two TEST accounts.

Read this with the [architecture](../01_Architecture.md), [implementation design](../02_Implementation_Design.md), [Niobium conventions](../04_Niobium_Reuse_and_Evidence.md) and [owner decisions](../06_Decisions_and_Conversation_Context.md). The [scope and verification checklist](im-101-scope.md) defines what IM-101 establishes.

## Direct state in TEST

On 18 December 2026 UTC, [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) reached the [table bootstrap](apphost.md#direct-application-tables) step on [c6a242c](https://github.com/niobium-nz/intelliman/commit/c6a242c71ced7a9a2e35405f660094a6f5a398d5). [Validation](https://github.com/niobium-nz/intelliman/actions/runs/50383339705) identified only two missing tables. [One incremental deployment](https://github.com/niobium-nz/intelliman/actions/runs/50383621784) created `SourceObservations` and `FacebookPollProgress`. An [independent check](https://github.com/niobium-nz/intelliman/actions/runs/50384371425) verified both under the existing storage account.

Before enabling [Edge](edge-pod.md) or the [private worker](direct-worker.md), verify the actual identities and data access. The [19 December TEST inspection](https://github.com/niobium-nz/intelliman/actions/runs/50534434931/job/155928009499) confirmed all six scoped assignments, including Dispatcher media read access. The two Edge trusts and overlapping queue access still require attention. The deployed PoC sender keeps its own pinned configuration until an explicit switch.

### Inspect access before the first Direct cutover

[IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) uses `inspect-direct-access` in the [TEST activation workflow](../../.github/workflows/azure-test-activation.yml). Select protected main and leave both the trial and window blank. The [inspection](../../scripts/ci/azure_direct_access.py) uses management reads. It cannot create a grant, sign into WhatsApp, start a consumer or submit a message.

Run the inspection before removing ingress and repeat it after [verifying the detached resolver](direct-worker.md#remove-test-ingress-before-the-first-deployment). The [sender trial](apphost.md#verify-the-published-waha-client-with-sender-a) is complete. Keep the resolver attached while access remains blocked. Only the read-only inspection accepts either state. The removal operation still requires the attached resolver.

Before and after reading access, the job checks the desired and active resolver templates, zero replicas, both paused PoC consumers with no draining replicas, and both empty Basic queues including scheduled and dead-letter work. Verify that the reported ingress state matches the intended stage. A change to ingress during the inspection invalidates the result even if the active revision name stays the same.

| TEST principal | Expected [built-in role](https://learn.microsoft.com/en-us/azure/role-based-access-control/built-in-roles) | Exact resource scope |
| --- | --- | --- |
| Edge storage | Storage Table Data Contributor | One assignment per application table, `SourceObservations` and `FacebookPollProgress` |
| Edge storage | Storage Blob Data Contributor | Private `intelliman-media` container |
| Edge publisher | Azure Service Bus Data Sender | `dispatchpostcommand` queue |
| Dispatcher | Azure Service Bus Data Receiver | `dispatchpostcommand` queue |
| Dispatcher | Storage Blob Data Reader | Private `intelliman-media` container |

After a matching inspection, verify [actual TEST Edge storage access](edge-pod.md#verify-test-edge-storage) separately before switching. The management check does not exercise data operations.

Review [Edge identity preparation](edge-pod.md#prepare-the-edge-identities) and the [federation requirements](https://learn.microsoft.com/en-us/entra/workload-id/workload-identity-federation-create-trust-user-assigned-managed-identity) separately. Store the independently approved issuer and exact subject per Edge workload in the TEST environment secret `EDGE_FEDERATION`. Use a JSON object with exactly two fields, `storage` and `publisher`. Each contains only `issuer` and `subject` strings. Use distinct subjects even when the issuers differ. Never put the assertions themselves in that setting. Each Edge identity must have one matching binding for `api://AzureADTokenExchange`. The Dispatcher uses its Container Apps identity without external trust.

A successful inspection reports either `MATCHED` or `BLOCKED` in the summary and the `direct-access` job output. Only `MATCHED` satisfies this inventory check. Missing expected trust, conditional or broader grants for the named identities, and unexpected visible built-in Service Bus data roles on the dispatch queue block it. If another visible account has a built-in Service Bus data role, the inspection also lists distinct role and scope categories. A `sender` on the dispatch queue and a `receiver` on its namespace have different effects. `resource group or inherited` can affect other workloads. These are categories, not a count of assignments; no principal, assignment ID or resource path is printed. Check the actual assignment, owner and other consumers privately before proposing any removal. A stopped PoC publisher can retain a grant. Review that assignment separately with the role administrator. A failed or incomplete inspection gives no clearance.

#### Retain the owner’s existing TEST queue administration grant

The owner chose to keep the work account’s existing subscription-level `Azure Service Bus Data Owner` role. It is human TEST administration, not an app grant or a reason to stop the rollout. That role still lets the designated administrator read, send and manage TEST queue messages, including when the TEST worker runs. The owner accepts that access in TEST. `MATCHED` means the configured policy matched; it is not proof of workload-only access. Keep TEST routes and data limited to their approved TEST purpose. This is not an exception to PROD checks. This is a project check, not an Azure requirement. It changes no assignment or session and has no PROD effect. [Decision record](../06_Decisions_and_Conversation_Context.md#15-retain-existing-test-administration-without-blocking-rollout).

Record that one existing assignment in the protected GitHub **test** environment secret `TEST_QUEUE_ADMIN_GRANT`. The JSON contains only `principalId` (the owner's human object UUID in the selected TEST tenant) and `assignmentId` (the UUID, not the full resource path, of the actual subscription assignment). Verify both against the existing Azure record. Keep this setting out of repository-level, organisation-level and **prod** secrets, source, workflow inputs and logs. No access is granted or modified by setting it. For the local Azure administrator commands on this page and the Edge sign-in check, supply the same JSON privately from the operator shell (not on the command line); keep its file outside Git and do not print it. Leave it unset if there is no such owner designation.

Run `inspect-direct-access` on protected main first. `RETAINED` means Azure showed that exact unconditional User Data Owner grant on the TEST subscription. An absent setting leaves the old comparison unchanged; malformed values stop the check. Another principal (including a workload), assignment, role or scope never inherits the exception. The six app grants, legacy sender checks, both federation checks and the separate [issuer hosting checks](edge-pod.md#verify-the-hosted-test-issuer) still apply.

### Later TEST state preparation does not block Direct

The owner authorized independent reliability work before PROD configuration.
Later state-only templates prepare the existing TEST Edge storage or Dispatcher
identity's exact table roles for publication, target recovery, replay, notices,
dashboard and source-history evidence, plus Dispatcher Sender on the existing
dispatch queue for its own persisted recovery publication. Treating those
specific reviewed assignments as unexpected would block the old Direct path
even though the approved topology has merely added inert recovery state.
The management-plane comparison now accepts these exact optional TEST
scope/identity/role tuples when present. It does not require them for Direct
or create them, add a maintenance setting, initialize state, send or activate
a workload. The original six required grants and exact federation/legacy
checks stay mandatory. Other identities, parent-scope grants, conditional
grants, role mismatches, duplicate rows and cross-environment grants remain
unexpected. Keep future independently approved TEST state preparation aligned
with the actual contracts rather than turning it into an accidental gate.

This comparison covers named principals and the [visible role assignments](https://learn.microsoft.com/en-us/rest/api/authorization/role-assignments/list-for-resource-group?view=rest-authorization-2022-04-01) in and above the TEST group. It does not calculate effective access through group membership, custom roles or deny assignments. Verify actual workload sign-in, refresh, scoped data operations and delivery separately. No inspection authorizes a cutover or a live post.

On 19 December 2026 UTC the [TEST inventory](https://github.com/niobium-nz/intelliman/actions/runs/50487110170) reported **BLOCKED**. Dispatcher receive matched. Edge federation, queue publishing, the two Table grants, Edge media writes, Dispatcher media reads and the check for additional bus roles did not pass. Both snapshots found the attached resolver at zero, both PoC consumers stopped and both queues empty. Recheck the live assignments before a cutover.

At 20:14 UTC on 19 December the [next inspection](https://github.com/niobium-nz/intelliman/actions/runs/50534434931) matched all six assignments. The administrator preview identified exactly five creates. One incremental deployment applied only those five. Individual readbacks confirmed each resource, principal and role. The existing queue receiver remained in place. A second preview proposed no changes. Both queues remained empty and the resolver stayed at zero. The two federation checks and the check for other queue access still failed. Leave the original resolver attached.

### Check private Edge bindings

Before setting `EDGE_FEDERATION`, use the [local check](../../scripts/ci/check_edge_federation.py) with the same two issuer and subject pairs described above. Keep the file private and outside the repository. Use the reviewed TEST issuer and workload subjects from the host administrator. Never supply assertions, bearer tokens, client secrets or a destination file. The command has no write operation.

1. Use `validate` offline. This checks the JSON structure and the [Microsoft Entra limits](https://learn.microsoft.com/en-us/entra/workload-id/workload-identity-federation-create-trust-user-assigned-managed-identity) for issuer and subject. Preserve the original spelling, case and trailing slash. Successful validation cannot establish who controls the issuer.
2. Use `inventory` with the signed-in operator to check existing TEST identities without a settings file. For both Azure commands, set `EXPECTED_TENANT`, `EXPECTED_SUBSCRIPTION`, `RESOURCE_GROUP`, `LOCATION` and `AZURE_RESOURCE_PREFIX` as in the [role preview](#preview-the-missing-test-role-assignments).
3. Use `compare` before and after a separately authorized identity change. Only Azure management metadata is read. The issuer receives no request. The command compares principal IDs, client IDs and federation records before and after reading role assignments.

```sh
python3 -B -E -s scripts/ci/check_edge_federation.py validate < "$PRIVATE_BINDINGS"
python3 -B -E -s scripts/ci/check_edge_federation.py inventory
python3 -B -E -s scripts/ci/check_edge_federation.py compare < "$PRIVATE_BINDINGS"
```

`ABSENT` identifies a missing binding. `UNVERIFIED` means there is one binding with no private comparison. For `MULTIPLE`, `MISMATCH` or an unexpected Dispatcher binding, inspect existing access privately. Do not replace or delete a credential on the strength of this check.

Exit 0 confirms only the requested operation. For `inventory` this means the metadata was read successfully, even if access is missing. For `compare`, exit 1 means a role or binding needs review. Exit 2 means the check was inconclusive. No local result replaces the protected inspection, workload sign-in, renewal or [data checks](edge-pod.md#verify-test-edge-storage).

### Preview the two TEST Edge bindings

For [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17), AppHost exports a separate [federation template](../../src/Intelliman.AppHost/EdgeFederation.bicep) for the two existing TEST identities. The [credential names](https://learn.microsoft.com/en-us/azure/templates/microsoft.managedidentity/2024-11-30/userassignedidentities/federatedidentitycredentials), parent identities and audience are fixed. The export has no role assignment, Dispatcher credential or application. CI [checks the compiled model](../../scripts/ci/check_federation_model.py) without using Azure.

Use the [AppHost toolchain](apphost.md#toolchain), pinned Linux x64 Bicep 0.49.2, Python 3.11 or later and an administrator signed in to Azure CLI 2.76.0 or later. Supply the approved TEST tenant and subscription privately. `PRIVATE_BINDINGS` points to the same private file used by [the offline check](#check-private-edge-bindings). For a rehearsal use only synthetic subjects under an invalid example issuer. Keep rehearsal inputs out of GitHub settings and deployments.

```sh
(
  set -eu
  umask 077
  export RESOURCE_GROUP=rg-intelliman-test LOCATION=westus2 AZURE_RESOURCE_PREFIX=intelliman
  : "${EXPECTED_TENANT:?}" "${EXPECTED_SUBSCRIPTION:?}" "${PRIVATE_BINDINGS:?}"
  export EXPECTED_TENANT EXPECTED_SUBSCRIPTION
  dir=$(mktemp -d)
  trap 'rm -rf -- "$dir"' EXIT
  dotnet run --project src/Intelliman.AppHost --configuration Release --no-restore -- \
    --export-azure-model "$dir" --environment TEST --prefix intelliman \
    --location westus2 --include-edge-federation
  bicep build "$dir/intelliman-edge-federation.bicep" --no-restore
  python3 -B -E -s scripts/ci/azure_federation_plan.py "$dir" < "$PRIVATE_BINDINGS"
)
```

The [administrator preview](../../scripts/ci/azure_federation_plan.py) requires the pinned template, all six scoped assignments and no existing bindings. It verifies a private copy for both CLI calls and checks inventory before and after two [provider previews](https://learn.microsoft.com/en-us/azure/azure-resource-manager/bicep/deploy-what-if). Defaults must propose no changes. Opting in must propose exactly two creates. An [ignored credential](https://learn.microsoft.com/en-us/rest/api/resources/deployments/what-if?view=rest-resources-2025-04-01#changetype) on either Edge identity or Dispatcher contradicts the empty inventory and fails the check. ARM can return references to [secure parameters](https://learn.microsoft.com/en-us/azure/azure-resource-manager/bicep/parameters#secure-parameters). Each issuer and subject must match its exact reference or the submitted value. Review any partial result, potential change, replacement or other queue access before proceeding. The command cannot apply a change.

### Install the first TEST Edge trust pair

The [administrator command](../../scripts/ci/azure_federation_install.py) is for a single initial installation on the operator Mac. It uses the same pinned model and provider previews as above. It cannot create an issuer, assign a role or start an application. Use the signed-in human administrator and the five TEST environment settings from the preview. Keep `EDGE_FEDERATION` out of the shell.

The [optional local TEST issuer](edge-pod.md#optional-local-test-issuer) can prepare and check separate public key sets and supply short-lived assertions offline. After authorized publication, [verify the four hosted documents](edge-pod.md#verify-the-hosted-test-issuer) against the approved prefix and public keys. A successful comparison confers no authority to change Azure.

1. Independently verify control of the issuer, both exact subjects, public keys and the mechanism for refreshing each workload's assertion. Obtain authorization for those two trusts. Resolve other visible queue access with the role administrator before installation. Keep sources, both PoC consumers and the sender idle. Serialize administrator work through final readback.
2. Use the same Mac account and home directory throughout. Create `$HOME/.intelliman-test-federation` with mode `0700` on durable private storage. Place the approved `bindings.json` there, owned by the operator with mode `0400` or `0600`, without symlinks or additional hard links. Use the [private pair format](#check-private-edge-bindings). Keep assertions and signing keys out of this directory.
3. Export and compile the template as above into a private directory retained for the installation. Set `MODEL_DIR` to that directory. Use the following commands for inventory and preparation. Keep synthetic rehearsals on the preview-only path above.

```sh
python3 -B -E -s scripts/ci/azure_federation_install.py TEST inspect
python3 -B -E -s scripts/ci/azure_federation_install.py TEST prepare "$MODEL_DIR"
```

Require an absent initial inventory followed by a successful two-create preview. Inspect the local inputs privately against the approved pair. The private `preview.sha256` receipt binds those values to the administrator, tenant, group, identities, template and fixed deployment name. A preview grants no access. The installation repeats both previews and checks the operator, idle state, identity inventory, permissions and prior deployment history. Any existing attempt, changed input or extra dispatch grant prevents submission.

Only for the authorized pair, invoke the following command once.

```sh
python3 -B -E -s scripts/ci/azure_federation_install.py TEST install "$MODEL_DIR"
```

The command records and syncs `submitted.sha256` before a single [incremental deployment](https://learn.microsoft.com/en-us/rest/api/resources/deployments/create-or-update?view=rest-resources-2025-04-01). It passes the secure object in the request body. Confirmation requires a new deployment, [successful history](https://learn.microsoft.com/en-us/rest/api/resources/deployments/get?view=rest-resources-2025-04-01), exact [individual credential reads](https://learn.microsoft.com/en-us/rest/api/managedidentity/federated-identity-credentials/get?view=rest-managedidentity-2024-11-30) and matching access inventory. The two resources can succeed independently. If interrupted or uncertain, preserve the directory and both receipts. Run only `TEST inspect` on the same Mac. Review any partial result privately. Never remove a receipt, change home directories or submit again to resolve uncertainty.

After verified installation, set the separately controlled TEST environment binding from the same approved pair, repeat the [protected inspection](#inspect-access-before-the-first-direct-cutover) and verify [workload sign-in](edge-pod.md#check-test-edge-sign-in-on-the-operator-mac) and renewal before switching. Installation alone proves neither workload access nor message delivery.

### Preview the missing TEST role assignments

Use the [administrator template](../../src/Intelliman.AppHost/DirectAccess.bicep) separately from the worker and identity exports. It has six switches. Each fixes one principal, one built-in role and one resource in the table above. All default to false. It cannot create identities, federation, queues, storage or applications. The [verification job](../../.github/workflows/verify.yml) compiles and checks both environments offline.

For TEST, use the [AppHost toolchain](apphost.md#toolchain), the pinned Linux x64 Bicep 0.49.2 compiler, Python 3.11 or later and Azure CLI 2.76.0 or later signed in as the role administrator. Supply `EXPECTED_TENANT` and `EXPECTED_SUBSCRIPTION` privately from the approved TEST inventory. A provider-level [what-if](https://learn.microsoft.com/en-us/azure/azure-resource-manager/templates/deploy-what-if) needs deployment permissions. Keep this operation off the GitHub deployment identity.

```sh
(
  set -eu
  umask 077
  export RESOURCE_GROUP=rg-intelliman-test LOCATION=westus2 AZURE_RESOURCE_PREFIX=intelliman
  : "${EXPECTED_TENANT:?}" "${EXPECTED_SUBSCRIPTION:?}"
  export EXPECTED_TENANT EXPECTED_SUBSCRIPTION
  dir=$(mktemp -d)
  trap 'rm -rf -- "$dir"' EXIT
  dotnet run --project src/Intelliman.AppHost --configuration Release --no-restore -- \
    --export-azure-model "$dir" --environment TEST --prefix intelliman \
    --location westus2 --include-direct-access
  bicep build "$dir/intelliman-direct-access.bicep" --no-restore
  python3 -B -E -s scripts/ci/azure_access_plan.py "$dir"
)
```

The [preview](../../scripts/ci/azure_access_plan.py) checks the compiled TEST digest, group, services, identities and role inventory. It first requires zero changes with defaults. If any grants are missing, the second preview selects just those switches. It accepts only the expected creates and unrelated resources marked `Ignore`. A [`NoChange` entry](https://learn.microsoft.com/en-us/azure/azure-resource-manager/templates/deploy-what-if#change-types) would redeploy an existing assignment, so the check rejects it. Azure can leave an identity reference unresolved. The check requires the exact TEST reference or the observed principal. It repeats the inventory before reporting. A changed result, broader access for a named identity, extra change or incomplete preview stops the check.

`PRESENT` leaves an existing grant alone, including one created under a different assignment name. `PROPOSED` confers no permission. Additional Service Bus data grants still block cutover. Review inherited access and the legacy sender separately. Do not remove an assignment to make a preview pass. The tool has no apply operation. After any separately authorized access change, repeat the [protected inspection](#inspect-access-before-the-first-direct-cutover). Federation and live workload access still need verification.

Before detachment, [rehearse the original TEST destination handoff](direct-worker.md#rehearse-the-original-test-destination-handoff) with synthetic data. A live installation still needs a privately verified destination map.

After a verified detachment and fresh access checks, follow the [first TEST standby procedure](direct-worker.md#install-and-verify-the-first-test-standby). Installation is separate from operator access and delivery.

## 1. Confirmed choices

| Area | Confirmed choice | Evidence boundary |
| --- | --- | --- |
| Identity | `niobium-nz/intelliman`; `Intelliman.Contracts`, `Intelliman.Core`, `Intelliman.Server`, `Intelliman.AppHost`; configuration root `Intelliman` | The owner selected the product/repository and the accepted design defines these boundaries. |
| Azure region | West US 2 (`westus2`) for the planned TEST/PROD model | Confirmed by the owner on 14 December 2026 (New Zealand). No subscription, resource or access is inferred. |
| Resource prefix | `intelliman` | Confirmed by the owner on 14 December 2026 (New Zealand). Exported names are derived names, not proof of availability or existing resources. |
| TEST WhatsApp roles | First linked account = Sender A. Second linked account = Reader B. | The owner assigned the roles on 16 December 2026 (New Zealand) and selected the TEST operator on 17 December. The operator [linked Sender A and saved the TEST destination](../evidence/core-poc.md#linked-azure-sender-and-test-destination). Reader B remains paused. |
| Local scaffold | `Intelliman:Environment=LOCAL`; .NET host environment `ASPNETCORE_ENVIRONMENT=Development` | An isolated development profile, not an Azure TEST deployment. |
| Application roles | `Edge`, `Dispatcher`, and the separately hosted future `Preprocessor`; one Server build with role configuration | Selecting a role in the scaffold does not implement that role's provider jobs. |
| MVP pipeline | `Direct`; one logical post can map to several configured WhatsApp destinations | No AI transformation, target ledger or transactional fanout in this first release. |
| Sources | Optional read-only WhatsApp group watcher and configurable public third-party Facebook Pages; only Page-authored posts | An enabled Facebook source has no WhatsApp-reader credential dependency. |
| Facebook example | `https://www.facebook.com/CheckpointNZ/`; consider other configured public Pages too | The URL is supplied. The [provider experiment](../evidence/core-poc.md) verified the profile-to-author ID match. Bind the ID privately and confirm application access. |
| Facebook backend | `ScrapeCreatorsPublic` selected for MVP | The [live Page and local Edge check](../evidence/core-poc.md#live-page-and-local-publication) passed. No personal Facebook login or Meta Graph token was needed. |
| WhatsApp ownership | Edge reader and Azure sender own independent accounts, WAHA runtimes and authentication | No shared authentication or Azure-to-Edge sending RPC. NOWEB is preferred; a measured blocker may justify WEBJS. |
| State and media | Ordinary application records in Azure Table; images in Azure Blob; reuse the selected Niobium adapters | Separate Table, Blob and queue operations do not create an atomic handoff. |
| Edge authentication | Prefer WAHA vendor session files on a persistent local Podman volume. A minimal local authentication-only SQLite helper is allowed only if needed | No Niobium SQLite extension, ordinary local database, post journal or offline-media spool. |
| Transport | Service Bus Basic through Dapr. `DispatchPostCommand` maps to `dispatchpostcommand`; `preprocesspostcommand` belongs to later preprocessing | These are contract-derived names, not evidence that queues or a Dapr component exist. |
| Hosting and isolation | Podman Edge; independent Azure Dispatcher; optional Preprocessor in a different Container App; Aspire AppHost owns Azure composition | TEST and PROD use separate settings, resources/grants and session storage. Deployment is later work. |
| Destination administration | The operator manually assigns multiple owner-controlled administrators to destination groups | The operator confirmed at least two owner-controlled administrators in the private TEST inventory. No equivalent redundancy requirement is imposed on the read-only source account. |

## 2. Profile and setting names

The minimal scaffold profile uses the accepted configuration root and explicit local isolation:

```json
{
  "Intelliman": {
    "Environment": "LOCAL",
    "Role": "Edge",
    "PipelineMode": "Direct",
    "Watchers": {
      "WhatsApp": {
        "Enabled": false
      },
      "FacebookPage": {
        "Enabled": false,
        "AccessMode": "PublicThirdPartyPage",
        "ContentScope": "PageAuthoredOnly"
      }
    }
  }
}
```

`LOCAL`, `TEST` and `PROD` are application environment values. `Development` is the .NET host environment for the local scaffold; it is not a synonym for the deployed TEST environment. A role override changes the selected composition of the same Server build. It does not contact a provider or activate an unimplemented integration. The initial provider switches are off.

The independently disabled watcher flags and fixed Facebook content scope are the small compiled configuration surface for IM-101. The implementation must not make WhatsApp configuration globally mandatory. Validation/tests cover the configuration implemented by this scaffold; actual provider credential and endpoint validation arrives with the selected integration.

The table below records the original planning paths. Use the [Direct host settings](direct-storage.md), [Page polling](page-polling.md), [reader capture](reader-capture.md) and [Dispatcher](direct-dispatch.md) guides for the implemented switches. They are not a claim that queue publication, provider calls, storage access or operator authentication is wired in this scaffold. Full examples remain explicitly [illustrative](../examples/README.md).

| Setting path under `Intelliman` | Kind and intended consumer | Status |
| --- | --- | --- |
| `Environment`, `Role`, `PipelineMode` | Nonsecret selectors used by host composition | Local scaffold surface; `Direct` is the initial pipeline. |
| `Watchers:WhatsApp:Enabled`, `Watchers:FacebookPage:Enabled` | Nonsecret independent switches used by Edge composition | Local scaffold surface; neither requires unrelated provider credentials. |
| `Watchers:FacebookPage:AccessMode`, `Watchers:FacebookPage:ContentScope` | Fixed source/content scope | `PublicThirdPartyPage` and `PageAuthoredOnly`. |
| `Dapr:AppId`, `Dapr:PubSubName`, `PublishQueue`, `ConsumeQueue` | Nonsecret host/component identifiers, used by the later Dapr boundary | Resolve per deployment; do not treat illustrative component names as installed components. |
| `Storage:ApplicationState`, `Storage:Media` | Nonsecret endpoints and table/container identities; credentials belong to the selected identity/secret mechanism | TEST storage account and media container verified. Both TEST tables verified. Runtime data access and PROD resources pending. |
| `Watchers:WhatsApp:Waha`, `Watchers:WhatsApp:Sources` | Reader API/session configuration, credential reference and configured source groups | Applicable only when the reader is enabled. |
| `Watchers:FacebookPage:Backend`, `Backends`, `Sources` | Selected backend, credential references, source identities and first-read policy | `ScrapeCreatorsPublic` passed F07. Verify runtime access and set a first-read UTC boundary before enabling a Page. |
| `Routes` | Edge-owned source IDs to logical destination IDs | Actual pilot routing is pending; Edge does not own sender accounts or target group credentials. |
| `WhatsApp:AccountAlias`, `WhatsApp:Waha`, `Destinations` | Dispatcher-owned sender/session and destination allowlist | The operator selected one TEST destination for Sender A. The export leaves routing disabled. Verify the selection again against the live sender before any delivery. |
| `Operator:AuthenticationScheme` and its authorization-policy inputs | Operator identity boundary used by protected pairing/status endpoints | The isolated [TEST web client](build-and-run.md#test-sender-sign-in) uses Entra OpenID Connect and a selected user. The operator signed in and used the protected selector. |
| `SenderInitialization:ReadyWaitTimeout` | Dispatcher startup readiness bound | Must come from the joint cold-start PoC, not an invented timeout. |

The accepted examples use purpose names such as `WHATSAPP_READER_WAHA_API_KEY`, `WHATSAPP_SENDER_WAHA_API_KEY`, `SCRAPECREATORS_API_KEY` and `FACEBOOK_GRAPH_ACCESS_TOKEN`. These are credential-reference names, not supplied credentials or evidence of an installed secret resolver. Preserve the reference boundary when the hosting implementation selects its supported secret mechanism. Do not copy token values, QR data, cookies, session files or connection strings into this document.

## 3. Actual environment inventory

### GitHub Actions access to Azure TEST

[PR #36](https://github.com/niobium-nz/intelliman/pull/36) added the [manual access check](../../.github/workflows/azure-test-oidc.yml). On [`ee28935`](https://github.com/niobium-nz/intelliman/commit/ee289354ca8bd9e5be552e691047268991587e6f), [main CI](https://github.com/niobium-nz/intelliman/actions/runs/49483994818) passed and the [OIDC job](https://github.com/niobium-nz/intelliman/actions/runs/49484007154) signed in, matched the tenant and subscription, and checked the full resource group ID and location. The group is `rg-intelliman-test` in `westus2`. The owner reported an empty group at handoff.

- The GitHub `test` environment accepts the protected `main` branch only. Its federation uses the repository's immutable OIDC subject prefix and the suffix `:environment:test`. The job requests `id-token: write`.
- Environment secrets hold `AZURE_CLIENT_ID`, `AZURE_TENANT_ID` and `AZURE_SUBSCRIPTION_ID`. Environment variables supply `AZURE_RESOURCE_GROUP` and `AZURE_LOCATION`. The shared prefix `AZURE_RESOURCE_PREFIX=intelliman` belongs in workflow configuration. No client secret is required.
- The owner verified Contributor for the deployment principal at this group only. It can manage resources here. It cannot assign Azure roles. An authorized role administrator supplies data permissions separately. The [queue inspection](../evidence/core-poc.md#test-queue-permissions-and-resume) verified the grants for the synthetic trial. Storage permissions remain outstanding. No PROD access was tested.

### Production preview access

The [first infrastructure preview](direct-worker.md#preview-the-first-production-resources) for [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) is optional. No production environment, identity, binding or release is established by adding the workflow.

- After the release decision, the deployment owner must first confirm the proposed empty group `rg-intelliman-prod` in `westus2`. Verify the group is dedicated and initially empty. Its name alone is not evidence of an existing resource. If the approved binding differs, review the guard before use.
- Preconfigure the GitHub `prod` environment with only the literal `main` branch, required reviewers and administrator bypass disabled. Choose authorized production reviewers. Use the [environment protection settings](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments) before enabling any Azure trust. The preview and readback jobs reference the environment [without creating a deployment record](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idenvironment).
- Bind only the reviewed production workload identity to this repository's production environment subject. Check the actual issuer, subject and audience against the dedicated registration. Confirm the scope and [permissions for provider what-if](https://learn.microsoft.com/en-us/azure/azure-resource-manager/templates/deploy-what-if#required-permissions) at the group. Keep the identity separate from TEST and from runtime identities.
- Store the production deployment identifiers as lowercase UUIDs in environment secrets `AZURE_CLIENT_ID`, `AZURE_TENANT_ID` and `AZURE_SUBSCRIPTION_ID`. Set environment variables `AZURE_RESOURCE_GROUP` and `AZURE_LOCATION` for the approved group. Do not define repository or organization fallbacks for these names. The infrastructure stages use no client secret, sender settings or message authorization.

Before [initial installation](direct-worker.md#install-and-inspect-the-first-production-resources), require independent [deployment protection](https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments) with self-review prevention enabled. Confirm that the production identity can submit and inspect the scoped group deployment, export its template, and create and read the reviewed resources. Keep role assignment and trust changes separate. The installation job records a deployment. Only `install-foundation`, `install-tables`, `install-hosting` and `install-standby` with the approved main SHA can reach that job. All four require [installed TEST evidence](direct-worker.md#check-which-image-is-installed) for the release. The package check enforces this before requesting the environment and again after approval. Confirm the ability to list, create and read the two application tables in the dedicated storage account before the [table stage](direct-worker.md#install-and-inspect-the-two-production-tables). Default preparation stays offline with respect to Azure.

Before the [hosting stage](direct-worker.md#install-and-inspect-production-hosting), review the production identity's access to the managed environment, its registered storage, the Dispatcher identity and the dedicated sender storage account and share. The [hosting template](../../src/Intelliman.AppHost/ProdHosting.bicep) uses ARM's [listKeys function](https://learn.microsoft.com/en-us/azure/azure-resource-manager/templates/template-functions-resource#list) on the dedicated sender account to register the share. Treat that permission as sensitive. Never put the storage key in a workflow setting, output or review. Keep the separate application storage account on identity-based access.

For the [first standby](direct-worker.md#install-and-inspect-the-first-production-standby), confirm scoped application and component creation, identity assignment and management read access to revisions and replicas. Configure the following inputs only in the protected `prod` environment. Keep repository and organization fallbacks unset. Never copy TEST bindings into production.

| Names | Source and use |
| --- | --- |
| `SENDER_GUARD_KEY`, `SENDER_OPERATOR_KEY` | Independent environment secrets. Use 64 lowercase hexadecimal characters for the guard and 32 to 128 printable non-space ASCII characters for the operator. |

Only the approved standby installation step receives these two secrets. The preview and read-only inspection need neither. The first standby has no destinations: the model permits only an empty alias list, the installer always supplies an empty group map, and the application starts with Direct dispatch disabled. Do not add production group addresses or copy TEST values for this stage. Installing standby grants no data access and authorizes no messages. A separate pilot must approve and configure its actual destinations before any sending.

### Verify TEST after a feature push

This inventory also covers successful current-main push CI.

For [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17), the [feature verification workflow](../../.github/workflows/verify.yml) builds and tests the feature on Linux with no Azure credentials. After successful CI on a same-repository `feature/**` push or the exact current `main` push, a [separate workflow on protected main](../../.github/workflows/azure-test-feature.yml) verifies the existing TEST services.

1. The first job rechecks the [source run attempt](https://docs.github.com/en/rest/actions/workflow-runs#get-a-workflow-run-attempt) against GitHub. It requires the original repository, verification workflow path, event, successful conclusion and exact source commit. It has read-only Actions and contents access. The [receipt check](../../scripts/ci/ci_inventory_receipt.py) also verifies that the trusted checkout matches current protected main. A pull request run does not qualify.
2. Only the second job uses the main-only `test` environment and OIDC. GitHub's [workflow_run event](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run) identifies the protected default-branch commit separately from the feature commit. The job checks out that main commit. Keep [feature code, artifacts and caches](https://docs.github.com/en/actions/reference/security/secure-use) out of this job. The [environment setting](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idenvironment) suppresses deployment records for this read-only check.
3. The [inventory](../../scripts/ci/azure_feature.py) checks both Basic queues, dispatch lock and delivery settings, the private media container, both application tables, the sender identity and storage mount, and the scoped Dapr component. It uses Azure management reads. It does not contact the operator, data plane or live sources.

A successful protected main push can also produce the [notice and recovery assignment observation](session-notice-test-projection.md#read-only-test-notice-and-recovery-access) on the original CI and inventory attempts. It records the optional role model independently of the Direct checks.

Find `TEST inventory for CI run <run ID> attempt <number>` in Actions. Match the source run, attempt, branch and commit. Record the trusted main SHA and require both jobs to pass. This is a management-plane inventory. Data permissions, installed image, live delivery and production promotion require their own evidence.

### Public Docker Hub image

The owner selected `docker.io/niobiumnz/intelliman` for the shared Linux AMD64 Server image. The SDK uses `niobiumnz/intelliman` as its repository name. The [manual workflow](../../.github/workflows/server-image.yml) runs only on protected `main` in `niobium-nz/intelliman`. Its default `check` operation builds a local archive, then runs the non-root image as Edge, Dispatcher and Preprocessor with networking disabled. It checks liveness, readiness, role and watcher settings. These checks require no Docker Hub credentials or Azure access.

For [IM-103 (#9)](https://github.com/niobium-nz/intelliman/issues/9), start with a check-only run.

```sh
gh workflow run server-image.yml --repo niobium-nz/intelliman --ref main -f operation=check
```

The [first PoC publication and anonymous pull](../evidence/core-poc.md#published-server-image) passed on 15 December 2026. The workflow checks that [`niobiumnz/intelliman`](https://hub.docker.com/r/niobiumnz/intelliman) is public before signing in. It never creates a repository or changes its visibility.

Credential rotation requires separate authority. For a separately authorized rotation, create an expiring [Docker personal access token](https://docs.docker.com/security/access-tokens/personal-access-tokens/) with **Repo Read & Write**. Leave deletion and Cloud Sandboxes disabled. Docker applies personal token permissions [across accessible repositories](https://docs.docker.com/security/access-tokens/reference/#repository-permissions). Treat anyone who can change a workflow with repository secret access as trusted. Enter the token at the hidden prompt on a trusted machine.

```sh
gh secret set DOCKERHUB_TOKEN --repo niobium-nz/intelliman
```

GitHub has no workflow-only secret store. This shared publisher uses a repository Actions secret. Only the push step of this workflow receives it. Keep TEST and PROD settings in their respective environments. Never put a token in a command argument, image layer, issue or log.

For routine publication follow the [standing approval and checked receipt process](workflow-release-receipts.md). Verify the exact first-attempt protected-main CI receipt and check for an equivalent image. Choose the intended adapter profile and `publish` in [Actions](https://github.com/niobium-nz/intelliman/actions/workflows/server-image.yml) on the reviewed main revision. The run builds and checks the image again. A separate job loads that exact archive, checks its image ID and pushes one `poc-<commit>-<run>-<attempt>` tag. The job resolves the registry digest, pulls anonymously by digest and checks the resulting image ID. Use the `docker.io/niobiumnz/intelliman@sha256:…` reference from a successful summary across roles. A failed post-push check can leave a public tag. Reconcile the original run and tag without repeating the push. This workflow does not deploy the image.

- Anyone can download the image and inspect its layers, including files deleted in later layers. Publish only the release output. Keep accounts, provider data, tokens, session files and local configuration outside the build context.
- Docker Personal includes public repositories under [Docker Hub usage and fair use limits](https://docs.docker.com/docker-hub/usage/). Anonymous pulls share an address-based quota. Throttling or a Docker Hub outage can delay a new replica. A digest identifies the intended content even if a tag moves. It does not guarantee availability.
- Public pulls require no publisher credential. No Azure Container Registry is needed.

### Resource and account inventory

`Pending` means no actual value or verification has been supplied to this issue. `Deferred by owner` records the explicit 14 December 2026 decision to postpone that selection; it is not a new request to supply it now. Resource naming patterns in the accepted design are templates; they do not establish an existing resource. Azure identifiers may be recorded in the owner's environment configuration when supplied. This committed inventory should contain references and status, not credential values.

| Input | Owner / consumer | TEST | PROD | Needed before |
| --- | --- | --- | --- | --- |
| Tenant and subscription IDs | Deployment owner / AppHost deployment identity | Verified through environment secrets | Pending | Azure PoC and deployment |
| Azure region | Deployment owner / AppHost | Confirmed: West US 2 (`westus2`) | Confirmed: West US 2 (`westus2`) | Selected explicitly in the local export; access/availability belongs to Azure PoC |
| Resource prefix | Deployment owner / AppHost | Confirmed: `intelliman` | Confirmed: `intelliman` | Selected explicitly in the local export |
| New or existing resource bindings | Deployment owner / AppHost | Dedicated group, Basic queues and media storage verified | Pending | Azure PoC; [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) |
| Resource group and Container Apps environment | Deployment owner / AppHost | `rg-intelliman-test` verified. [Both apps provisioned](../evidence/core-poc.md#test-hosting-deployment) in `intelliman-aca-test`. [Both resumed with queue access](../evidence/core-poc.md#test-queue-permissions-and-resume) | Pending | Resource composition, without renaming existing resources implicitly |
| Service Bus Basic namespace identity/endpoint | Deployment owner / Dapr component and scaler | `intelliman-sb-test` verified with both queues active. [Managed Dapr and queue activation verified for F06](../evidence/core-poc.md#azure-queue-activation-with-edge-stopped) | Export name `intelliman-sb-prod`; actual resource/endpoint pending | [IM-103 (#9)](https://github.com/niobium-nz/intelliman/issues/9) transport PoC |
| Table/Blob storage account identities and actual tables/containers | Deployment owner / shared storage adapters | `intellimanstdtest` and private `intelliman-media` verified. [Both application tables verified](#direct-state-in-test) | Export account name `intellimanstdprod`; actual binding pending | Live source/media PoC and deployment |
| Image registry/repository and deployment identities | Deployment owner / build promotion and ACA | `docker.io/niobiumnz/intelliman` public push and anonymous pull verified. Container Apps startup verified with the pinned no-send image | No promotion. Deployment identity pending | [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) |
| Environment-scoped OIDC client/subject bindings and runtime grants | Deployment owner / GitHub workflow, ACA and Edge access | OIDC login, deployment and resource checks passed. [Queue permissions verified](../evidence/core-poc.md#test-queue-permissions-and-resume). Storage access pending | Pending | Reviewed workflow/bootstrap and live resource access |
| Edge host/runtime and persistent auth-volume location | Edge operator / Podman reader deployment | Local PoC container. [Reader B resumed and passed F08](../evidence/core-poc.md#live-group-capture-and-verification) | Pending | Reader PoC and [IM-108 (#14)](https://github.com/niobium-nz/intelliman/issues/14) |
| Independent Azure sender auth-storage arrangement | Application/deployment owner / sender WAHA | [Dedicated 1 GiB share](../evidence/core-poc.md#first-azure-test-sender-deployment) for ownership and NOWEB data. [Linked recovery and credential update verified](../evidence/core-poc.md#controlled-delivery-and-credential-update) | Pending PROD binding | [IM-102 (#8)](https://github.com/niobium-nz/intelliman/issues/8) |
| Reader account reference and allowed source groups | WhatsApp operator / enabled Edge watcher | Reader B. The operator selected one source privately for F08. No standing route was created. | Deferred by owner | Actual read-only capture |
| Sender account reference and destination group allowlist | WhatsApp operator / Dispatcher | Sender A linked in Azure. The receiving operator confirmed the earlier PoC posts, the separate queue trial and [both IM-106 client posts](apphost.md#verify-the-published-waha-client-with-sender-a) once each. The original local reader stays stopped. | Deferred by owner | Actual controlled sends |
| Operator authentication authority, scheme and allowed principal/group references | Operator-access owner / protected pairing/status | Operator selected. Owner confirmed Entra registration and federation. The [TEST host](../evidence/core-poc.md#first-azure-test-sender-deployment) issued the expected challenge. The operator [confirmed sign-in and QR access](../evidence/core-poc.md#first-azure-qr-attempt). | Deferred by owner | Real account pairing or operator endpoint exposure |
| Facebook backend service-account/API-credential reference | Source owner / selected shared reader adapter | Repository secret `SCRAPECREATOR_KEY` verified in the bounded workflow. Runtime binding pending | Pending | Actual backend access in [IM-103 (#9)](https://github.com/niobium-nz/intelliman/issues/9) |
| Verified Page identity, source list, first-read UTC boundary and route mapping | Source/pilot owner / Edge | CheckpointNZ provider match observed. Deployment mapping and start time pending | Pending | Source activation and scoped pilot |
| Approved destination set and observed success criteria for the first production pilot | Pilot owner / release verification | Controlled TEST text and captioned image received once each | Pending | [IM-112 (#18)](https://github.com/niobium-nz/intelliman/issues/18) |

The [TEST deployment and verification runs](../evidence/core-poc.md#azure-test-services) used the deployment identity. Application identities still need separate data access. No PROD resources were created or checked.

During [F05 closeout](../evidence/core-poc.md#f05-live-queue-delivery) the operator Mac removed the temporary workflow permission to publish to `dispatchpostcommand` and verified its absence. The earlier queue checks describe the tested permissions at the time. They grant no standing permission to publish.

TEST credentials/resources never fall back to PROD, and PROD never falls back to TEST or a local account. A shared tenant/subscription is not itself forbidden, but the actual environment bindings and required resource/account isolation must be explicit.

## 4. Manual destination-administrator inventory

Maintain actual account and group references in the operator’s private inventory. Sender A and Reader B are TEST aliases. The first account’s earlier local link stays inactive. Never import an Edge session into the Dispatcher. The source selected for F08 grants no permission to post there.

| Environment | Destination group reference | Sender account reference | Owner-controlled administrator references | Manual assignment/access evidence |
| --- | --- | --- | --- | --- |
| TEST | One approved private selection | Sender A | At least two, recorded privately by the operator | [Operator confirmation and inventory recheck](../evidence/core-poc.md#linked-azure-sender-and-test-destination) on 17 December 2026 UTC |
| PROD | Deferred by owner | Deferred by owner | Required for each pilot group; selection deferred with destination accounts/groups | Not supplied; not verified |

Before a live destination pilot, the operator supplies the actual group/account references and records that the additional administrators are assigned and retain access. The application does not assign administrators in MVP. The source reader has no administrator requirement, and the owner accepted the reader-account restriction risk separately.

## 5. Inputs to supply at later gates

None of these inputs is required to run the isolated scaffold restore/build/test. They become blocking inputs only at the named live PoC or deployment gate:

1. Provision the remaining TEST hosting and identity resources from AppHost. Verify each runtime identity’s grants with the operations it needs. Before any production deployment, confirm the separate PROD subscription, resource and identity bindings.
2. Keep the TEST selection private. Recheck the sender, group, posting permissions and administrators before a controlled trial. Keep production references and approvals separate.
3. A real application credential reference for the selected Facebook backend, verified Page list, first-read UTC boundary and destination mapping before source activation. No Facebook credential or additional access approval has been supplied by the region/prefix decision.

An owner's answer selects inputs; it does not prove access. Record actual access/permission results separately in the relevant PoC or feature evidence. Never request secret values in a GitHub issue or commit them to configuration examples.
