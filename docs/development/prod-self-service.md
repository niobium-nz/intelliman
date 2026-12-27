# Owner-operated PROD pilot configuration (#17, #18)

<a id="rule-prod"></a>

<!-- rule:prod -->
Verify current PROD authority, isolated resources, credentials and stopped ownership before any pilot work. Use the reviewed release, protected environment and bounded preview. Keep owner selection of account, sources, aliases and routes separate from platform setup. Require explicit scope for native installation, activation or real delivery. Never carry TEST credentials, bindings, grants or evidence into PROD acceptance.
<!-- /rule -->

**Implementation**  [prod_package.py](../../scripts/ci/prod_package.py), [prod_preview.py](../../scripts/ci/prod_preview.py), [azure-prod.yml](../../.github/workflows/azure-prod.yml), [prod-catalog.yml](../../.github/workflows/prod-catalog.yml)

**Checks**  [test_prod_package.py](../../scripts/ci/test_prod_package.py), [test_prod_preview.py](../../scripts/ci/test_prod_preview.py), [test_prod_owner.py](../../scripts/ci/test_prod_owner.py), [test_prod_standby.py](../../scripts/ci/test_prod_standby.py)

This is the **deployment operator's platform runbook**, not the owner's
installation checklist. The owner makes just the account/source/destination/route
choices using the [short owner quickstart](prod-owner-quickstart.md).
The deployment operator owns provisioning, identity setup, the local Edge host and the
deployment handoff. Do not use the old standby-only package to start a session
or copy TEST bindings into PROD. PROD stays in the Consumption profile and the
private operator stays at zero when not being used. No account, source,
recipient, provider selection or live activation is implied.

The purpose of the following low-level commands is to reproduce and maintain
the platform and to apply the owner's separately chosen route. They are not
extra tasks that the owner must perform. Owner configuration inputs and the
generated revision are private and remain on the authorized operator host.

## 1. Prepare immutable release and operator model

The self-service publication is recorded separately in `scripts/ci/catalog-release.json`.
The existing `direct-release.json` remains the immutable legacy standby/TEST
record, not the new PROD release. If the catalog record is absent, check the [publication receipt](workflow-release-receipts.md) and separately reviewed pin. Never substitute the older image. From a
checkout with that verified catalog record, confirm the exact successful publication
and the unchanged Server sources, then use the same digest for operator, selected
worker and PROD Edge:

```sh
bash scripts/ci/check_release.sh catalog
SERVER_IMAGE=$(jq -er .image scripts/ci/catalog-release.json)
SERVER_DIGEST=${SERVER_IMAGE##*:}
```

Before installing the PROD operator, the [same-image TEST handoff workflow](../../.github/workflows/test-catalog-smoke.yml)
can use one previously linked, privately confirmed TEST account and group alias.
It projects the same runtime models onto one stopped-off TEST app and existing
TEST auth share, without queue consumption, a new QR or a send. It checks
the prior TEST apps remain stopped, exports only the selected saved alias,
then verifies the named saved session through the published image,
and returns the isolated app to zero actual replicas.

The protected [stopped PROD operator workflow](../../.github/workflows/prod-catalog.yml) verifies
the once-prepared sender catalog table and its exact scoped role, then provisions
only one share and mount and the new private operator app. It generates the two private operator keys inside
the protected run, verifies the actual stopped state and zero replicas, and
checks the existing stopped Dispatcher and empty queue. No account or route
is provided. Once this installation is verified, skip the manual catalog and
operator installation steps below. In a fresh owner-private directory, compile
the catalog worker and operator models using the repository-pinned Bicep and
Node/Python tooling:

```sh
umask 077
mkdir -p /private/intelliman-prod/models
python3 -B scripts/ci/bundle_catalog_runtime.py /private/intelliman-prod/models
cp src/Intelliman.AppHost/{OnboardingHostProd,CatalogWorkerProd,OnboardingCatalogProd}.bicep \
  /private/intelliman-prod/models/
node --check /private/intelliman-prod/models/catalog-operator-bundle.cjs
node --check /private/intelliman-prod/models/catalog-worker-bundle.cjs
```

Use the chosen Azure subscription UUID explicitly for every PROD command.
First preview the catalog with `workload=sender`: only `WhatsAppSenderOnboarding`
under `intellimanstdprod` and its exact Table Data Contributor grant to
`intelliman-dispatcher-prod-identity`. An administrator must own the scope for
that grant. Do not change existing unrelated role assignments. Execute it only
after verifying that preview; the ordinary GitHub PROD Contributor deliberately
does not have RBAC-write rights. The initial approved administrator pre-stage
`intelliman-prod-sender-catalog` created and verified exactly this table and
direct role. The protected stopped-operator workflow now independently reads
the existing table and exact grant rather than creating them. It rejects
missing, excess or mismatched direct permission and leaves inherited human
administrator grants unchanged. This is a one-time bootstrap, not an owner
maintenance task. Reader catalog provisioning is separate and only
needed if a WhatsApp source is selected.

For the private operator host, privately prepare an ARM parameter file with
`serverDigest` (64 hex, the verified newly released image without `sha256:`),
`operatorKey` and `runtimeKey` (independent random strings, never write to a
terminal or workflow log), and `openOperator=false`. Azure secure parameters
keep these values out of the ordinary template. Supply the local file using
`--parameters @/private/intelliman-prod/operator.parameters.json`. Do not paste
its values into a CLI command. Preview the model with **only** the new
`onboarding-sender-prod` share and mount and `intelliman-onboarding-prod` app;
there must be no ingress, Dapr or queue rule. Review the Azure result. The
existing `intelliman-sender-prod` remains stopped. The initial app should be
power-stopped with zero actual replicas, not merely a desired `minReplicas=0`.

Once the installed operator needs to be opened by its owner, use only the
existing private app; there is no need to regenerate or maintain its keys.
For an installed stopped app, run these commands with your actual PROD
subscription selected explicitly (the other Dispatcher stays stopped):

```sh
az containerapp update --subscription "$PROD_SUBSCRIPTION_ID" -g rg-intelliman-prod \
  -n intelliman-onboarding-prod --min-replicas 1 --output none
OPERATOR_ID=$(az containerapp show --subscription "$PROD_SUBSCRIPTION_ID" \
  -g rg-intelliman-prod -n intelliman-onboarding-prod --query id -o tsv)
az rest --method post --url "https://management.azure.com${OPERATOR_ID}/start?api-version=2025-07-01" --output none
```

Check that the selected app has one active private replica. Open the private operator
page using the procedure in [WhatsApp onboarding](whatsapp-onboarding.md#prepare-the-private-prod-sender-operator-offline-model).
No public endpoint is needed. Enter the existing `onboarding-operator` key from
that app's private Azure secret. For a Mac, an authorized owner can copy only
that secret directly from Azure to the local clipboard, with no terminal output:

```sh
az containerapp secret show --subscription "$PROD_SUBSCRIPTION_ID" -g rg-intelliman-prod \
  -n intelliman-onboarding-prod --secret-name onboarding-operator --query value -o tsv | tr -d '\r\n' | pbcopy
```

Paste it into the private page, unlock, then clear the clipboard (`pbcopy </dev/null`).
Do not send the key in chat or expose the internal runtime key. If the CLI does
not return a value, retrieve that single named secret in the owner-only Azure
portal. Add the chosen account, link from its intended phone, use Check groups,
then save the chosen aliases. Select only the aliases
intended for the current pilot and export their private sender bindings JSON.
That file contains the PROD environment, selected logical account, generated
slot, identity fingerprint and private destination map. It is not a route
activation. Keep it private; don't copy session files or expose group addresses.

## 2. Transition only the selected saved account

All other accounts stay stopped when the provider runtime starts; no default
session is created. The catalog and worker use the **same** named auth share,
with one exclusive whole-share owner and a named slot. Each operator operation
is private, and the selected worker checks the same account fingerprint before
sending. The legacy default-session model remains unchanged.

Before closing the private operator page, **Pause** the selected saved account
and wait until its displayed status is **Stopped**. Export or group lookup can
resume the selected account; pause is not logout and preserves its saved link.
This lets the provider close cleanly before the host releases the exclusive
mount. Close the operator page and stop only `intelliman-onboarding-prod`:

```sh
az rest --method post --url "https://management.azure.com${OPERATOR_ID}/stop?api-version=2025-07-01" --output none
```

These ARM start/stop operations also work with CLI versions that lack the
`az containerapp start/stop` convenience commands. After it
is stopped, return its desired minimum to zero (`az containerapp update` with
`--min-replicas 0`) and verify actual power; if that creates a new running
revision, stop the same app again. Verify the
power state and actual replicas for every active revision; also verify the
existing Dispatcher stopped at zero. Keep the publisher stopped and reconcile
any previous outstanding queue jobs. The runtime's exclusive claim prevents a
second owner from opening the same share; it must never be removed to work
around an unknown active process. If Azure reports an interrupted shutdown,
inspect both hosts privately before another operation. The session pause above is a normal handoff step; it is not a substitute for
exclusive ownership. A stopped app alone does not prove an interrupted
supervisor released its ownership marker. Diagnose that fault using the
sanitized startup stage and error classification; never replace a saved slot
or unlink a phone because the ownership directory already exists. The
incident-specific TEST recovery verifies the stopped mount users, starts an
inert provider-free inspection of the existing mount, and removes only a
single positively identified stale witness. This is not an automated PROD
recovery and does not remove any session file.

Create an independent private JSON file containing `guardKey` (64 lowercase
hex) and `operatorKey` (random printable 32–128-character secret). You can
create these once without printing or typing either secret:

```sh
python3 - /private/intelliman-prod/sender-keys.json <<'PYKEYS'
import json, os, secrets, sys
with os.fdopen(os.open(sys.argv[1], os.O_WRONLY|os.O_CREAT|os.O_EXCL, 0o600), 'w') as output:
    json.dump({'guardKey':secrets.token_hex(32),'operatorKey':secrets.token_hex(32)}, output)
PYKEYS
```

Preserve and reuse the pair across later mode changes. Choose a routing revision, e.g. `r1`,
and the *tested* Server digest. Produce a private ARM parameter file and an
Edge-safe generated reference file from the exported selection:

```sh
python3 -B scripts/ci/catalog_worker_inputs.py /private/intelliman-prod/bindings.json r1 \
  --digest "$SERVER_DIGEST" --mode standby --keys /private/intelliman-prod/sender-keys.json \
  --output /private/intelliman-prod/worker-standby.parameters.json
python3 -B scripts/ci/catalog_worker_inputs.py /private/intelliman-prod/bindings.json r1 \
  --references-only > /private/intelliman-prod/routing-references.json
```

The helper creates the private parameter file with mode 0600, never prints
its values, rejects TEST or missing/duplicate/invalid destinations, and refuses
to overwrite a previous file. It also produces the account's logical alias,
selected group aliases and revision for the source configuration, without
exporting addresses to Edge. No owner needs to hand-maintain an alias list.

Preview `/private/intelliman-prod/models/CatalogWorkerProd.bicep` and its
private parameters. The model writes **only** the existing
`intelliman-sender-prod` app, uses the existing scoped queue component, private
catalog mount, same reviewed image and Consumption profile. No ingress, queue
consumer or starting account in `standby`. Do not permit the existing
unbound standby deployment workflow to overwrite the subsequently bound model.
After verified standby, generate a **separate** `--mode operator` parameter
file using the exact same selection/revision/keys/digest. Preview and apply
only that operation; its one replica exposes the local operator status,
with no Dapr subscription. In the private `dispatcher` container console run:

```sh
dotnet /app/Intelliman.Server.dll --sender-session PROD status
```

`Working` is a read-only receipt of the selected saved account and exclusive
runtime, not delivery. If it requests pairing, is unavailable, or identifies
a different account, return to stopped standby and reconcile without scanning
or linking a new account. It never displays a QR for a selected catalog sender.
Stop the operator-only Dispatcher, verify zero and both hosts stopped again;
keep the saved shared auth volume.

## 3. Prepare the two separate PROD Edge workload identities

The source host should use its own rootless Linux operator and the existing
`intelliman-edge-storage-prod-identity` and `intelliman-edge-publisher-prod-identity`.
A trusted standard OIDC issuer can be used. For the same self-managed local
issuer option verified in TEST, [PROD issuer model](../../src/Intelliman.AppHost/ProdIssuer.bicep)
creates only one dedicated storage account and one anonymous-read metadata
container (no application data and no shared-key access). With the correct
subscription and group, preview `provision=true` and check exactly those two
creates. Do not expose the main storage account or reuse TEST's public issuer.
Provision only after that preview, if using this issuer option:

```sh
az deployment group what-if --subscription "$PROD_SUBSCRIPTION_ID" -g rg-intelliman-prod \
  --template-file src/Intelliman.AppHost/ProdIssuer.bicep --parameters provision=true --mode Incremental
# Apply the exact reviewed two creates only.
az deployment group create --subscription "$PROD_SUBSCRIPTION_ID" -g rg-intelliman-prod \
  --template-file src/Intelliman.AppHost/ProdIssuer.bicep --parameters provision=true --mode Incremental --output none
META_ACCOUNT=$(az storage account list --subscription "$PROD_SUBSCRIPTION_ID" -g rg-intelliman-prod \
  --query "[?tags.purpose=='intelliman-prod-public-issuer-only'].name" -o tsv)
# Confirm exactly one account name before proceeding.
ISSUER_ROOT="https://$META_ACCOUNT.blob.core.windows.net/intelliman-edge-prod/"
```

Export that issuer URL to the selected Edge operator; it is public metadata, not a secret.

On the chosen non-root Linux Edge operator's own private local filesystem,
set `INTELLIMAN_EDGE_IDENTITY_ROOT` to an existing mode-0700 absolute directory.
Use the new initialization helper once on an empty PROD identity setup:

```sh
python3 -I -B scripts/direct/edge/initialize_local_issuer.py PROD "$ISSUER_ROOT"
mkdir -m 700 /private/intelliman-prod/public-issuer
python3 -I -B scripts/direct/edge/local_issuer.py PROD prepare /private/intelliman-prod/public-issuer
python3 -I -B scripts/direct/edge/local_issuer.py PROD compare /private/intelliman-prod/public-issuer
```

It generates independent private keys under `~/.intelliman-prod-issuer`,
public verification pins and the two subjects under the dedicated runtime
root. No signing key, assertion or application data belongs in the exported
public files. Never use an issuer key from TEST. Upload only the four checked
files from the export tree (two role-specific discovery documents and two
JWKS documents) to the dedicated metadata container, as the authorized
operator with its container-scoped Blob Data Contributor grant. For example,
use the owner-chosen principal's actual object ID and appropriate principal type
in the scoped grant (skip if it already exists):

```sh
META_ID=$(az storage account show --subscription "$PROD_SUBSCRIPTION_ID" -g rg-intelliman-prod \
  -n "$META_ACCOUNT" --query id -o tsv)
az role assignment create --subscription "$PROD_SUBSCRIPTION_ID" \
  --assignee-object-id "$ISSUER_OPERATOR_OBJECT_ID" --assignee-principal-type "$ISSUER_OPERATOR_PRINCIPAL_TYPE" \
  --role 'Storage Blob Data Contributor' --scope "$META_ID/blobServices/default/containers/intelliman-edge-prod" --output none
```

`ISSUER_OPERATOR_OBJECT_ID` identifies the uploader you selected, and
`ISSUER_OPERATOR_PRINCIPAL_TYPE` is its actual Azure principal type (e.g. `User` or
`ServicePrincipal`), not a client ID or a guessed identity. From the private export
root, these are the four documents, not the signer directory:

```sh
PUBLIC_TREE=/private/intelliman-prod/public-issuer/intelliman-edge-prod
for ROLE in storage publisher; do
  for DOC in .well-known/openid-configuration openid/v1/jwks; do
    az storage blob upload --subscription "$PROD_SUBSCRIPTION_ID" --auth-mode login \
      --account-name "$META_ACCOUNT" --container-name intelliman-edge-prod \
      --name "$ROLE/$DOC" --file "$PUBLIC_TREE/$ROLE/$DOC" --overwrite false --output none
  done
done
```

Use [the CLI's documented secret-free login upload](https://learn.microsoft.com/cli/azure/storage/blob#az-storage-blob-upload) rather than the account keys. Then verify:

```sh
python3 -I -B scripts/direct/edge/check_issuer_host.py PROD "$ISSUER_ROOT"
```

The [PROD federation model](../../src/Intelliman.AppHost/EdgeFederationProd.bicep)
and the previously checked AppHost PROD `--include-direct-access` export
are separate opt-in administrative operations. Use the actual `bindings.json`
pair from the PROD runtime root in the secure federation parameter and preview
exactly two workload trust creates. With the matching `bindings.json` created
on the selected Edge (public issuer/subject metadata only), this is the
parameter-file construction and exact provider preview:

```sh
jq -n --slurpfile bindings "$INTELLIMAN_EDGE_IDENTITY_ROOT/intelliman-edge-prod/bindings.json" \
  '{"$schema":"https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#",
    contentVersion:"1.0.0.0",parameters:{provision:{value:true},bindings:{value:$bindings[0]}}}' \
  > /private/intelliman-prod/federation.parameters.json
az deployment group what-if --subscription "$PROD_SUBSCRIPTION_ID" -g rg-intelliman-prod \
  --template-file src/Intelliman.AppHost/EdgeFederationProd.bicep \
  --parameters @/private/intelliman-prod/federation.parameters.json --mode Incremental
```

After the exact preview, use the same `az deployment group create` options.
For the data-role template, export the PROD version (rather than deploying
`DirectAccess.bicep` with unresolved placeholders):

```sh
dotnet run --project src/Intelliman.AppHost --configuration Release -- \
  --export-azure-model /private/intelliman-prod/access --environment PROD --prefix intelliman \
  --location westus2 --include-direct-access
az deployment group what-if --subscription "$PROD_SUBSCRIPTION_ID" -g rg-intelliman-prod \
  --template-file /private/intelliman-prod/access/intelliman-direct-access.bicep --mode Incremental \
  --parameters edgePublish=true dispatcherReceive=true dispatcherMedia=true \
    edgeMedia=true edgeObservations=true edgeProgress=true
```

These are the six exact workload resource roles, not subscription-wide grants;
if any assignment is already present, omit its switch from the actual create.
Use the same reviewed options with `az deployment group create`. The project
does not remove or narrow unrelated roles. Identity grants need an authorized Azure role
administrator. No recipient/WhatsApp/provider action occurs during this setup.
Do not use the historical Apple-only TEST sign-in helper for production.

Create the four PROD Podman tenant/client identity secrets (two distinct
client IDs from the Azure identity records, the matching tenant). Use their
private values on stdin, not shell arguments. Project and maintain the two
assertions on this same Podman account:

```sh
python3 -I -B scripts/direct/edge/local_issuer.py PROD project storage install
python3 -I -B scripts/direct/edge/local_issuer.py PROD project publisher install
python3 -I -B scripts/direct/edge/local_issuer.py PROD maintain
```

The final command runs in the foreground independently and renews both token
files on the same schedule; keep it running while the source runs. If it
stops or the clock changes, keep Edge stopped until both projections are
reconciled. To verify the actual workload identities before starting Edge, use
the tested new image and the two standalone checks in separate disposable
containers; neither starts a watcher, calls a Page API or publishes:

```sh
python3 -I -B scripts/direct/edge/check_edge_identity.py PROD storage
python3 -I -B scripts/direct/edge/check_edge_identity.py PROD publisher
```

A successful credential exchange confirms the selected identity can obtain
the resource's OAuth token. It is not evidence of data access or delivery.
Retain the actual resource-scoped role readback and test the intended pilot
under the selected account separately.

## 4. Configure the Edge and activate only the chosen route

Use [routing configuration](routing-configuration.md) and [Edge staging](edge-pod.md).
The private source JSON uses `Intelliman.Environment=PROD`, the same
`RoutingRevision`, PROD storage/broker, actual selected Facebook Page ID and
`WatchStartUtc` or the intended reader account and its verified source group.
One route may use a single destination or fan out to several aliases for the
same selected sender. The account/group composite emitted by Show route
reference is accepted, e.g.:

```json
{"SourceId":"my-page","NextHop":{"Kind":"Destination","Destinations":[{"AccountAlias":"sender-a","GroupAlias":"news"}]}}
```

The Edge's `ROUTING_REFERENCES` is the contents of the generated logical
reference file; it rejects account or alias mismatches before Podman creates
anything. For a Facebook source choose the intended provider and per-Page
interval; no paid provider calls are made by the offline configuration helper.
Do not activate a Page without the owner's chosen costs/interval and cutoff.
The optional AI queue next hop still requires the Preprocessor (#26).

For a real Edge deployment provision/verify the distinct PROD workload grants
and exact issuer bindings before any poll or queue publication (see
[deployment inputs](deployment-inputs.md)). Use the local issuer only from its
approved isolated environment; never reuse TEST signer keys or assertions.
Stage Edge with the exact released image, selected profile (`pages`, `reader`
or `both`) and private settings. The starter leaves it stopped. For WhatsApp
sources separately prepare/link the intended reader in its own auth volume.

Generate the same catalog worker parameters using `--mode worker`; compare all
other private inputs, preview the only app change and verify the worker's
Dapr `dispatchpostcommand` subscription and scale-from-zero policy before
starting the user-selected Edge source. Confirm one intended post and receiver
phone receipt before broadening; do not assume queue settlement is receipt.
For a stopped pilot, stop Edge first, reconcile the queue, return the worker
to `standby` and verify both private apps actually stopped at zero. Keep all
linked sessions and application observations. Do not repost uncertain messages.

All model compilation, input checks and simulated worker transport tests are
offline. The actual owner account/route and first PROD receipt remain #17/#18
acceptance, not implied by these commands.
