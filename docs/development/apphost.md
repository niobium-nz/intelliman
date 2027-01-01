# AppHost processes and Azure resource exports

<a id="rule-apphost"></a>

<!-- rule:apphost -->
Compose independent Server processes in AppHost. Keep resource definitions, identity scopes and explicit scale rules in the exported model. Server and WAHA own session lifecycle. Use a separate empty export directory per environment and compare compiled TEST and PROD models under their own configuration. Verify the selected options in AppHostOptions and AzureModelExporter before using an older command. Record export, deployment and installed readback separately.
<!-- /rule -->

**Implementation**  [AppHostOptions.cs](../../src/Intelliman.AppHost/AppHostOptions.cs), [AzureModelExporter.cs](../../src/Intelliman.AppHost/AzureModelExporter.cs), [AppHostComposition.cs](../../src/Intelliman.AppHost/AppHostComposition.cs)

**Checks**  [AppHostOptionsTests.cs](../../tests/Intelliman.AppHost.Tests/AppHostOptionsTests.cs), [AppHostModelTests.cs](../../tests/Intelliman.AppHost.Tests/AppHostModelTests.cs), [AppHostEntryPointTests.cs](../../tests/Intelliman.AppHost.Tests/AppHostEntryPointTests.cs)

This implements the AppHost portion of [IM-101 (#7)](https://github.com/niobium-nz/intelliman/issues/7). It starts configuration-selected local Server processes or exports Azure resource definitions. [IM-103 (#9)](https://github.com/niobium-nz/intelliman/issues/9) uses the exported definitions for TEST queues and storage. Full application deployment remains [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17).

The [Direct worker export](direct-worker.md) models the private Dispatcher separately from the PoC fixtures. The [administrator export](deployment-inputs.md#preview-the-missing-test-role-assignments) isolates scoped permissions from application deployments. All six assignments default to disabled.

## Toolchain

The solution targets .NET 10 and pins SDK `10.0.405`. AppHost uses `Microsoft.NET.Sdk` with `Aspire.Hosting.AppHost`, `Aspire.Hosting.Dotnet`, `Aspire.Hosting.Azure.ServiceBus` and `Aspire.Hosting.Azure.Storage`, all at `17.0.1`. Tests use `MSTest.Sdk/4.5.3`.

Put the .NET SDK and an explicitly installed Aspire CLI `17.0.1` on `PATH`, following the [verified bootstrap instructions](build-and-run.md). Aspire 17 requires its CLI bundle for AppHost builds. By default, its [resolver](https://github.com/microsoft/aspire/blob/81f56a6b6c58135826723e0e84426b2c42efcfe6/src/Aspire.Hosting.Tasks/ResolveAspireCliInvocation.cs) prefers a plain `aspire` executable on `PATH`, then falls back to the hosting package's paired CLI through `dnx`. Restoring a local tool does not add a global executable. Initial builds can initialize the runtime bundle automatically. The optional DNX bootstrap check was blocked by automatic approval review during an attempted instance-metadata request; it is not part of the successful build evidence.

The model uses `AddDotnetProject` with the Server project path; the deprecated `Aspire.AppHost.Sdk` and generated `Projects.*` references are not used. See the [official AppHost project guidance](https://aspire.dev/get-started/aspire-sdk/).

From the repository root:

```sh
dotnet tool restore
dotnet restore Intelliman.slnx --locked-mode
dotnet build Intelliman.slnx --no-restore
```

The AppHost project has one documented dependency override: `Microsoft.Bcl.Cryptography/10.0.16`. Aspire `17.0.1` brings `10.0.15` through its Service Bus and SQL Server hosting graph. The first restore detected [GHSA-jhxf-6qff-p2jg](https://github.com/advisories/GHSA-jhxf-6qff-p2jg); `10.0.16` is the published fix. Remove the override when the hosting dependency graph supplies the fixed version. Vulnerability auditing and warnings-as-errors remain enabled.

The shared build configuration references `Microsoft.SourceLink.GitHub/11.0.101` privately. The SDK-bundled SourceLink rejected the original scaffold's 64-character SHA-256 commit IDs; the [published update's source](https://github.com/dotnet/dotnet/blob/d203efbcc95e6e682202de9bfe890a1bfd20a3f9/src/sourcelink/src/Common/GitProvider/GetSourceLinkUrlGitTask.cs) explicitly accepts both 40-character SHA-1 and 64-character SHA-256 IDs. Source-control queries stay enabled; no permanent metadata-disable setting is needed.

## Local roles

```sh
dotnet run --project src/Intelliman.AppHost
```

The default model contains two independently configured processes, `intelliman-edge` and `intelliman-dispatcher`, both running `Intelliman.Server.csproj`. Each receives:

- Its own `Intelliman:Role` value.
- `Intelliman:Environment=LOCAL` and `PipelineMode=Direct`.
- Both watcher `Enabled` values set to `false`.
- `ASPNETCORE_ENVIRONMENT=Development`, allowing the scaffold metadata endpoint.
- A dynamically allocated HTTP endpoint. Standalone Server launch-profile ports are ignored.

No Azure resources, emulators, WAHA containers or Dapr sidecars are registered by this local model. No provider clients are implemented in this scaffold. The Aspire dashboard is disabled to keep the local composition bounded.

To inspect the separate future Preprocessor role:

```sh
dotnet run --project src/Intelliman.AppHost -- --include-preprocessor
```

This adds another process using the same Server project. It does not implement preprocessing or call OpenAI. Edge, Dispatcher and Preprocessor are separate process resources; they are not combined into a single running host.

## Export Azure definitions without deployment

Build first, then invoke the built AppHost directly for this finite command. In Aspire 17, `dotnet run` delegates to the CLI, which expects an orchestrated application lifecycle.

```sh
dotnet src/Intelliman.AppHost/bin/Debug/net10.0/Intelliman.AppHost.dll \
  --export-azure-model artifacts/azure-model/test \
  --environment TEST \
  --prefix intelliman \
  --location westus2
```

The owner confirmed resource prefix `intelliman` and West US 2 (`westus2`) on 14 December 2026 (New Zealand). Export still requires explicit `TEST` or `PROD`, `--prefix` and `--location`; there are no implicit Azure defaults. A prefix contains 3–15 lowercase letters or digits, starting with a letter. Location accepts the lowercase region-code shape, not a display name; this is a syntax check, not a subscription/region availability check.

Both top-level resources use the selected location as a Bicep literal. The export does not fall back to the resource group location or select a subscription, resource group or existing account. The [inventory](deployment-inputs.md) separates confirmed inputs, owner-deferred account/identity decisions and remaining access prerequisites.

The output directory contains:

| File | Contents |
| --- | --- |
| `intelliman-servicebus.bicep` | Basic namespace named `<prefix>-sb-<environment>` and `dispatchpostcommand` queue. |
| `intelliman-storage.bicep` | Standard LRS account named `<prefix>std<environment>`, private `intelliman-media` container and storage service endpoints. |
| `model.json` | Selected prefix, environment and concrete `azureLocation`, queue/container names, independent role list and deferred deployment work. |

For the approved inputs, the generated names and location are:

| Environment | Service Bus namespace | Storage account | Location |
| --- | --- | --- | --- |
| TEST | `intelliman-sb-test` | `intellimanstdtest` | `westus2` |
| PROD | `intelliman-sb-prod` | `intellimanstdprod` | `westus2` |

The [TEST services](../evidence/core-poc.md#azure-test-services) are deployed and verified through the Azure management API. The PROD names remain proposed.

The default export reserves `SourceObservations` and `FacebookPollProgress`. Use the [Direct application tables](#direct-application-tables) export to define both tables in a separate template.

Add `--include-preprocessor` to export the optional `preprocesspostcommand` queue and record the separate future role. The MVP model omits that queue. TEST and PROD inputs produce distinct physical namespace and storage names.

Use `--include-edge-trust` alone for the [paired Edge federation model](common-hosting-foundation.md#edge-federation-for-the-two-existing-identities). The standalone export is disabled by default and leaves the legacy TEST preview path unchanged.

Use `--include-preprocessor-host` alone in a separate empty export directory for the [shared Preprocessor host](preprocessor-worker.md#shared-preprocessor-export). It uses the existing queues. Provisioning and worker activation are independent and both default to disabled.

The exporter generates the Aspire Bicep resources locally, writes the definitions and returns. It never runs or starts the Azure model. The default export omits hosting resources and grants. The optional TEST model below adds the hosting definitions for the isolated transport experiment.

The implementation uses the verified [Service Bus hosting APIs](https://aspire.dev/integrations/cloud/azure/azure-service-bus/azure-service-bus-host/), [Azure infrastructure customization](https://aspire.dev/integrations/cloud/azure/customize-resources/), [Blob hosting APIs](https://aspire.dev/integrations/cloud/azure/azure-storage-blobs/azure-storage-blobs-host/) and [Table hosting APIs](https://aspire.dev/integrations/cloud/azure/azure-storage-tables/azure-storage-tables-host/).

## Direct application tables

[IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) uses a separate [state template](../../src/Intelliman.AppHost/DirectState.bicep) so preparing the tables cannot replace the existing sender or start a consumer. The two storage accounts are environment-specific. AppHost derives table names from the [observation](../../src/Intelliman.Contracts/Direct/SourceObservation.cs) and [Page checkpoint](../../src/Intelliman.Contracts/Direct/FacebookPollProgress.cs) contracts. Use a fresh directory for each export after the locked Release build.

```bash
set -euo pipefail
root=$(mktemp -d)
for stage in TEST PROD; do
  dotnet src/Intelliman.AppHost/bin/Release/net10.0/Intelliman.AppHost.dll \
    --export-azure-model "$root/$stage" --environment "$stage" \
    --prefix intelliman --location westus2 --include-direct-state
  bicep build "$root/$stage/intelliman-state.bicep" --no-restore
done
```

Inspect the compiled [Azure table resources](https://learn.microsoft.com/en-us/azure/templates/microsoft.storage/2024-01-01/storageaccounts/tableservices/tables) before a release. Only two child resources with empty properties may be present. The existing storage account and default table service are references. For Bicep 0.49.2 on Linux x64, the reviewed TEST hash is pinned in [the bootstrap script](../../scripts/ci/azure_state.py). PROD export is for inspection only.

Both ordinary and optional [verification CI](../../scripts/ci/verify_paired_exports.sh)
compile separate TEST and PROD Direct-state exports, retain the existing exact
TEST and PROD table hashes and [compare their complete compiled models](../../scripts/ci/check_direct_parity.py).
Only the owning storage account in the two table names and the derived compiler
hash may differ in the table template. The same-export bus/storage definitions
and manifest are checked for parity as well. This is an offline regression check,
not a claim that the configured environments contain those tables or that their
runtime permissions/behavior are equivalent. See the [source inventory](environment-parity-audit.md#source-model-inventory-on-1-january-2027-nzdt).

Use the [TEST services workflow](../../.github/workflows/azure-test-services.yml) on reviewed protected main with a blank queue run. The state operations use the same TEST environment and deployment concurrency group. They transfer only the compiled TEST state definition. No queue data access, role assignments, operator secrets or session actions are involved.

| Operation | Expected result |
| --- | --- |
| `check-state` | Read account security, the private media container and the table inventory. Succeed only when both exact table names exist. |
| `validate-state` | When both tables are absent, check the template hash and use provider validation and [ARM what-if](https://learn.microsoft.com/en-us/azure/azure-resource-manager/templates/deploy-what-if) to confirm exactly two creates. Review the completed run before provisioning. |
| `provision-state` | On a fresh run, repeat the same checks, reject earlier deployment history under the reserved name, recheck the inventory and submit one incremental deployment. Require a successful response and read back both resources. |

All three operations leave an existing complete table set alone. A partial set, case difference or unexpected change stops the workflow. After an uncertain result, use only `check-state` and inspect the existing `intelliman-test-state` deployment privately. Never repeat a write to resolve ambiguity. Keep the tables during rollback. No data-plane credential is granted here. Verify actual Edge access and [storage behavior](direct-storage.md) separately before activation.

> **Historical TEST operations.** The procedures from this point describe the bounded PoC and early TEST trials. Preserve the [original results](../evidence/core-poc.md) and one-use approvals. For a current deployment use [deployment inputs](deployment-inputs.md) and the [release workflow](workflow-release-receipts.md).

## Provision TEST PoC services

The [manual workflow](../../.github/workflows/azure-test-services.yml) runs only on protected `main` in the original repository, using the [test environment](deployment-inputs.md#github-actions-access-to-azure-test). The export job builds the locked AppHost and compiles its two TEST templates with `--include-preprocessor` and Bicep 0.49.2. Only the second job can request an OIDC token. Its [deployment script](../../scripts/ci/azure_test.py) checks both compiled files against reviewed SHA-256 digests and verifies the Azure cloud, tenant, subscription, group ID and location before accessing the services.

To check the pending resources without creating them, run the default operation.

```sh
gh workflow run azure-test-services.yml --repo niobium-nz/intelliman --ref main -f operation=validate
```

For the authorized TEST provisioning run, use the following command. It can incur Azure charges.

```sh
gh workflow run azure-test-services.yml --repo niobium-nz/intelliman --ref main -f operation=provision
```

Both operations check existing resources and run Azure provider validation for every missing service. Provisioning starts only after all checks pass. Incremental deployments target `rg-intelliman-test` in `westus2`. The script reads back Service Bus Basic, active `dispatchpostcommand` and `preprocesspostcommand` queues, the Standard LRS account and the private `intelliman-media` container. Review the job summary in [Actions](https://github.com/niobium-nz/intelliman/actions/workflows/azure-test-services.yml) for the actual result. The public network endpoints require authorization. No registry, application tables, identity grants, application hosts or delivery tests are included.

A failed run can leave one service deployed. Check the group and the failed operation before repeating. A repeat verifies existing services and can create a missing service. An existing service with missing children or unexpected security settings requires investigation. The workflow has no cleanup or repair operation. If AppHost or Bicep changes the digests, inspect the generated ARM resources, properties, dependencies and outputs before updating the two hashes through review.

## Validate TEST hosting

For [IM-103 (#9)](https://github.com/niobium-nz/intelliman/issues/9), AppHost registers a [Bicep template](../../src/Intelliman.AppHost/TestHosting.bicep) with Aspire only when you request `--include-test-hosting`. The option requires an export for `TEST`, `intelliman`, `westus2` and both queues. Keep this output separate. An export without the flag rejects a directory that still contains the TEST hosting template or its compiled JSON.

After the locked build above, use Bicep 0.49.2 to compile the three local templates.

```sh
model=artifacts/azure-model/test-hosting
dotnet src/Intelliman.AppHost/bin/Debug/net10.0/Intelliman.AppHost.dll \
  --export-azure-model "$model" --environment TEST --prefix intelliman --location westus2 \
  --include-preprocessor --include-test-hosting
for template in "$model"/intelliman-*.bicep; do
  bicep build "$template" --no-restore
done
```

The `intelliman-aca-test` environment uses the Consumption workload profile. An empty `appLogsConfiguration` leaves the log destination unset. Azure CLI maps `--logs-destination none` to a null destination. [Azure reports](https://github.com/Azure/terraform-azurerm-avm-res-app-managedenvironment/issues/135) show the provider rejecting the string `none`. Both apps use the [F06 Server digest](../evidence/core-poc.md#f06-public-image), a single active revision, disabled watchers and no ingress. Each has its own user-assigned identity, [scoped Dapr component](https://learn.microsoft.com/en-us/azure/container-apps/dapr-components) and [Service Bus scale rule](https://learn.microsoft.com/en-us/azure/container-apps/scale-app).

| App and Dapr ID | Role | Queue for activation | Replica range |
| --- | --- | --- | --- |
| `intelliman-dispatcher-test` | Dispatcher | `dispatchpostcommand` | 0–1 |
| `intelliman-preprocessor-test` | Preprocessor | `preprocesspostcommand` | 0–1 |

The [Dapr queues component](https://docs.dapr.io/reference/components-reference/supported-pubsub/setup-azure-servicebus-queues/) uses the namespace hostname and the corresponding identity's client ID. Entity management is disabled. The model requests one active message and one handler, a 20-second lock renewal interval and a 60-second handler timeout. KEDA uses the identity's Azure resource ID and the short namespace name. The managed runtime versions, effective timeouts and actual activation still require observation.

From a reviewed protected `main`, the [manual workflow](../../.github/workflows/azure-test-services.yml) can ask Azure Resource Manager to validate the hosting definitions.

```sh
gh workflow run azure-test-services.yml --repo niobium-nz/intelliman --ref main -f operation=validate-hosting
```

This operation checks all three compiled hashes and the TEST scope, reads the existing queues and media storage, then runs `az deployment group validate` with provider validation. A missing dependency stops the run. Only the queue and storage templates are eligible for the separate `provision` operation.

### Provision or check TEST hosting

Use the following operation once for the [deployed F06 image](../evidence/core-poc.md#test-hosting-deployment). It can incur Azure charges. It uses the protected TEST environment and the same pinned compiler and reviewed template checks as validation.

```sh
gh workflow run azure-test-services.yml --repo niobium-nz/intelliman --ref main -f operation=provision-hosting
```

The script checks the existing services, validates hosting with Azure and confirms both queues are empty and active using management metadata before creation. It targets only the reviewed hosting template. It checks the resource names again and never provisions missing queues or storage in this mode. If all five parent resources exist it reads them and both Dapr components without redeploying. A partial deployment stops automatic creation. Inspect the deployment operations and existing resources before recovery.

For a read-only comparison of the live configuration with the expected image, probe ID, role settings, identities, components and scalers, run the following command.

```sh
gh workflow run azure-test-services.yml --repo niobium-nz/intelliman --ref main -f operation=check-hosting
```

Both applications use `Intelliman__TransportProbeRunId=2f4699e8-bf28-4fa1-99ed-a7985b3b105b` and accept only the matching [synthetic fixture](../../src/Intelliman.Core/Poc/TransportFixtureFactory.cs). This public UUID identifies one experiment. It is not an access credential. Keep both queues dedicated to this experiment. Unrelated messages could be retried or dead-lettered. No hosting operation assigns roles or submits messages. The [completed F06 trial](../evidence/core-poc.md#azure-queue-activation-with-edge-stopped) verified the grants and both application receipts with Edge stopped. F05 still needs a paired sender and a controlled TEST group.

### F06 TEST message access

The [isolated transport probe](build-and-run.md#isolated-dapr-transport-probe) separates the first publication from the two application roles. The former warm test used the Preprocessor's own component to populate its input queue. That would require extra send access for Preprocessor. For a future Azure run, check the effective [queue-level permissions](https://learn.microsoft.com/en-us/azure/service-bus-messaging/authenticate-application#resource-scope) separately.

| Process and Dapr app ID | Send | Receive |
| --- | --- | --- |
| One-time publisher `intelliman-probe-test` | `preprocesspostcommand` | None |
| Preprocessor `intelliman-preprocessor-test` | `dispatchpostcommand` | `preprocesspostcommand` |
| Dispatcher `intelliman-dispatcher-test` | None | `dispatchpostcommand` |

The three application permissions leave the initial publication to a separate authorized TEST principal. Verify that principal has Azure Service Bus Data Sender on the preprocessing queue. Use a standalone Dapr publisher with component `intelliman-probe-test-bus` and entity management disabled. There is no need for a third Container App. The hosting template provides neither the initial publisher nor any grants. Local Dapr restrictions and CloudEvent fields cannot establish Azure access.

Before publishing, check for empty, isolated TEST queues and match the fixture UUID to the enabled probe on both roles. Record the two application receipts and queue metrics separately. Keep the local negative controls out of Azure. Manual startup in Docker does not establish KEDA activation or access for the scaler.

### Inspect TEST sender prerequisites

[IM-101 #7](https://github.com/niobium-nz/intelliman/issues/7) · [IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) · [IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9)

While the original F06 apps are deployed, use this read-only check on protected `main` to plan the Azure sender trial. Leave the trial ID blank.

```sh
gh workflow run azure-test-activation.yml --repo niobium-nz/intelliman --ref main -f operation=inspect-sender
```

The [workflow](../../.github/workflows/azure-test-activation.yml) passes a boolean for the availability of `AZURE_OPERATOR_OBJECT_ID` to the [inspection script](../../scripts/ci/azure_activation.py). Keep that secret in the GitHub `test` environment. A nonempty value says nothing about where it was defined, who owns it or whether the person is authenticated. Confirm the intended operator privately. Before exposing a pairing endpoint, validate the authenticated identity, tenant, audience, account alias and operation.

| Observation | Interpretation |
| --- | --- |
| Dispatcher media reader | Looks for the Dispatcher identity's unconditional Storage Blob Data Reader assignment directly on `intelliman-media`. Actual Blob access requires a data-plane test. |
| Workflow queue send permissions | Checks for the explicit Service Bus send data action separately on `dispatchpostcommand` for F05 and `preprocesspostcommand` for F06. A previous F06 publication cannot establish permission to publish directly to Dispatcher. |
| Dispatch timing | Reads the queue lock duration and delivery limit. Reports the verified F06 Dapr callback timeout and renewal interval. Recheck the deployed sender and observe actual renewal during the F05 run. |
| Queue and app state | Reports queue emptiness and Dispatcher power. A running app with zero replicas can wake on demand. A management stop cannot prove this. |

An inspection can succeed with missing inputs. An unconfirmed permission may have another scope or a condition. The check makes no grants, sends no queue or WhatsApp messages and reads no media. It does not enable pairing, select a group or count as a delivery trial.

### Isolated TEST sender host

> **TEST complete.** [Sender A is already linked](../evidence/core-poc.md#linked-azure-sender-and-test-destination). Preserve the private selection, keep Reader B paused and leave the operator page closed. Use synthetic data for offline checks.

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) · [Operator configuration](build-and-run.md#test-sender-sign-in) · [Evidence](../evidence/core-poc.md#isolated-test-sender-host)

Build the AppHost in Release. Use a separate empty directory for the [sender template](../../src/Intelliman.AppHost/TestSender.bicep) and the embedded [supervisor](../../scripts/poc/sender.cjs). Linux Bicep 0.49.2 compiles the pinned template. The local [container check](../../scripts/poc/sender-local.sh) needs Bash, GNU timeout, OpenSSL and Docker on Linux AMD64. It creates and removes its own new volume with networking disabled. It substitutes a mount report for the local filesystem. It never mounts a real session.

```sh
dotnet src/Intelliman.AppHost/bin/Release/net10.0/Intelliman.AppHost.dll \
  --export-azure-model /tmp/intelliman-sender --environment TEST \
  --prefix intelliman --location westus2 --include-test-sender
bicep build /tmp/intelliman-sender/intelliman-sender.bicep --no-restore
bicep build /tmp/intelliman-sender/intelliman-senderbus.bicep --no-restore
node --check /tmp/intelliman-sender/sender-consent.cjs
node --check /tmp/intelliman-sender/sender-direct.cjs
node --test scripts/poc/test-direct-consent.cjs scripts/poc/test-direct-attempt.cjs
bash scripts/poc/sender-local.sh owner
bash scripts/poc/sender-local.sh readonly
```

The [protected manual workflow](../../.github/workflows/azure-test-services.yml) uses the [sender checks](../../scripts/ci/azure_sender.py). Start a fresh run for each operation on verified main.

| Operation | Effect |
| --- | --- |
| `validate-sender` | Check TEST scope, the existing environment and Dispatcher identity, vacant resource names and the reviewed template hash. Validate with disposable identifiers and a random key. Only report whether the web client setting is available. |
| `provision-sender` | Use only after the dedicated Entra registration, operator selection and federation are configured. Validate again and create a separate Standard LRS account, 1 GiB SMB share, ACA storage binding and Consumption app. Refuse existing targets. A partial deployment needs inspection before any further write. |
| `refresh-sender` | Upgrade only the pinned [pairing revision](../evidence/core-poc.md#linked-azure-sender-and-test-destination) to the reviewed supervisor with the private destination resolver, once at observed zero replicas. Verify a new ready revision, storage, HTTPS access controls and Entra challenge. |
| `trial-sender` | At observed zero, upgrade only the pinned pairing revision to the [controlled delivery preview](build-and-run.md#operator-controlled-delivery-preview). Replace the supervisor script, Dispatcher image and mode as a matched set. No login or delivery occurs. |
| `retire-trial-sender` | At observed zero, replace the trial with the read-only destination resolver and original Dispatcher image. Preserve the share and reservation. |
| `check-sender` | Accept the pinned pairing, observation and delivery revisions, including the [deployed trial](../evidence/core-poc.md#test-delivery-mode-deployed). Read the deployed settings, then wake the HTTPS host to check health, anonymous denials and the initial Entra redirect. Never follow it. This check cannot measure cold queue activation. |
| `prepare-queue-sender` | At zero, switch only the current read-only observer to the [approval page](#prepare-the-queue-approval-page). Generate a fresh public UUID for one queued text. |
| `check-queue-sender` | Require the exact `queue_run` and check the HTTPS host. This wakes the web app. |
| `retire-queue-sender` | At zero, require the exact `queue_run` and restore the read-only observer. Keep the share intact. |

The sender uses the existing TEST Dispatcher managed identity. Keep that identity's federation exclusive to the approved web client. The app has one active revision, zero to one replicas and HTTPS ingress to the C# port only. The [destination chooser](build-and-run.md#offline-test-destination-selection) exports a private configuration reference. The default export has no send API. Neither mode subscribes to a queue. The existing F06 apps are unchanged. The new storage account uses shared keys only for the Azure Files binding. The application media account retains its separate access policy. Storage and transactions may continue to incur charges at zero replicas.

The operator and web client identifiers and a generated observer key are secure ARM parameters. Keep them out of command arguments, artifacts and logs. The observer accepts only keyed status, QR and inventory reads on loopback. Only a status request can start the runtime. After an exclusive directory claim and a checked write, the supervisor starts WAHA with a separate runtime key and suppressed output. The [version check](../../scripts/poc/sender-version.cjs) reads only the public WhatsApp Web revision at startup, using HTTPS without credentials or redirects. It accepts a single ten-digit revision within the supported range and falls back to the reviewed version after four seconds or an invalid response. The downloaded script is never executed. The two accounts use separate storage and credentials.

For any revision change, close the operator page and keep it closed through deployment. Use the [replica inspection](#check-sender-a-replicas-without-waking-the-app) first. The workflow repeats the check before issuing one ARM merge patch. It uses the compiled AppHost script, checks the old and new hashes and preserves both containers' other settings, secret references and mounts. It never recreates storage or opens a session. The zero check is a point-in-time observation. If an update is interrupted, inspect the revision and inventory before taking any further action. Never repeat an uncertain write or remove an owner claim automatically.

AppHost combines the [inventory module](../../scripts/poc/sender-destinations.cjs) with the Web version check and supervisor in one exported script. A single inventory operation at a time can make six fixed reads with a shared 17-second deadline. A read before startup or while another inventory is active fails without returning any rows. No request path from a browser is forwarded to WAHA. The local container check substitutes synthetic group responses only after real unpaired startup and denial checks.

The guard checks that the owner marker is intact and independently writes, syncs, reads and removes a temporary file in the active NOWEB session directory. The share holds NOWEB data, the owner claim and separate trial reservations. SQLite metadata stays local. A normal shutdown waits for WAHA exit and checks ownership before releasing the claim. A storage fault or uncertain exit can leave a claim. Never reclaim it automatically. Confirm all prior owners have exited and inspect privately before recovery.

The operator used the original Sender A phone independently of Reader B. Keep QR codes and session data private. Any future delivery needs fresh authorization and private checks of the group, members, administrators and posting rights.

### Verify the published WAHA client with Sender A

**Completed on 19 December 2026 UTC.** Preserve the reservation and both existing logins. Do not run `prepare-adapter-sender` again or replay either post. The [earlier PoC trial](#controlled-sender-a-trial) and its reservation are separate.

[IM-106 #12](https://github.com/niobium-nz/intelliman/issues/12) used [Niobium.WhatsApp.Waha 5.0.104](dependency-baseline.md#session-transitions-in-50104), WAHA NOWEB 2026.11.1 and the [reviewed supervisor](https://github.com/niobium-nz/intelliman/blob/bef77a4dd1a979f81e16ecda285fc5af3d568f96/scripts/poc/sender-adapter.cjs). The [protected main release record](https://github.com/niobium-nz/intelliman/blob/bef77a4dd1a979f81e16ecda285fc5af3d568f96/scripts/ci/direct-release.json) identifies the [tested image](https://github.com/niobium-nz/intelliman/actions/runs/50485661620) by digest.

| UTC | Evidence |
| --- | --- |
| 12:27 | The [management inspection](https://github.com/niobium-nz/intelliman/actions/runs/50487220297) confirmed the original resolver at zero replicas. |
| 12:30 | The [TEST transition](https://github.com/niobium-nz/intelliman/actions/runs/50487354717) verified the new revision and protected sign-in. Sender A resumed the existing login. Reader B remained paused. |
| 12:31 | A fresh [ten-minute preview](dependency-baseline.md#controlled-client-check) opened for the original selection. Earlier previews supplied no approval. |
| 12:33 | The operator checked the group, members, posting rights and two controlled administrators, then authorized both posts. Both requests were accepted after one submission at 12:33:24. The tab closed at 12:33:36. |
| 12:33 | The operator received one exact two-line text with its emoji followed by one exact image and caption on a receiving phone. |
| 12:41 | A management read confirmed the trial had scaled down to zero replicas. |
| 12:43 | The [retirement workflow](https://github.com/niobium-nz/intelliman/actions/runs/50488668182) verified the original resolver and its protected sign-in. |

This check exercised the published client directly. It did not publish a queue command, change group membership or enable a Direct worker. Keep the browser closed and use [management reads](#check-sender-a-replicas-without-waking-the-app) for replica checks.

### Controlled Sender A trial

> The [text and captioned photo](../evidence/core-poc.md#controlled-delivery-and-credential-update) were received once each. The steps below document the completed trial. Do not repeat either post.

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) · [Private supervisor](../../scripts/poc/sender-trial.cjs) · [Offline tests](../../scripts/poc/test-sender-trial.cjs) · [Image and lab evidence](../evidence/core-poc.md#controlled-sender-trial-preparation)

Use a fresh `trial-sender` run on protected main only after the paired login survived zero and the selected operator retained the destination file. Keep the operator page closed during the update. A second inventory check immediately precedes the patch. The workflow verifies the new revision, the absence of a group list, anonymous denials including empty preview and delivery requests, and the Entra challenge. Stop on an unexpected result. A successful deployment allows the operator to start a preview. It cannot submit a valid delivery request.

The separate trial script exposes status and two keyed operations on loopback. It has no QR or selector. The selected operator must [check the group and both fixtures](build-and-run.md#operator-controlled-delivery-preview). Keep the two local sessions stopped. Verify the audience and two owner-controlled administrators on the phone. The application can check group roles but cannot establish who controls the accounts. A preview binds the login and current group membership for up to two minutes. Membership can still change between an observation and a provider call.

The first valid delivery takes a persistent, exclusive directory reservation at `/mnt/sender/f02-v1`. Only the reviewed text and inline PNG with caption are accepted. Each request checks the group, membership, posting eligibility, credential file presence and ownership. An uncertain first result stops the image. Two distinct matching outbound receipts allow the accepted stage. Verify the actual text, image and caption independently on a receiving phone. Report the credential file indicator too. `updated` means its size or modification time changed since startup. `present` alone cannot establish a write. No credential contents are read by this check.

Close the page after the attempt. A timeout, lost response, stale claim or existing reservation requires investigation. Do not delete the reservation, retry the submission or replace the credentials. Observe zero before retiring this revision. Retirement preserves the reservation. Use a separate cold trial for F05.

### Queue trial templates

[IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [Local checks](../evidence/core-poc.md#exported-queue-supervisors) · [Private approval](build-and-run.md#separate-queue-approval-and-cold-delivery)

The export above includes four mutually exclusive modes. The workflow compiles both templates. Its only initial deployment mode is `observer`. It can inspect and retire the earlier two-post trial and prepare the queue approval page. These operations cannot activate the subscriber or publish a message. Never redeploy the whole template over a paired account. That would risk replacing the key used for the private selection.

| Mode | Access | Supervisor |
| --- | --- | --- |
| `observer` | Operator HTTPS | Pairing and group inventory |
| `delivery` | Operator HTTPS | Two fixed posts on confirmation |
| `consent` | Operator HTTPS | Preview and authorize one run. No message submission |
| `direct` | Dapr on port 8080 without public ingress | Read the approval and attempt one permitted text |

Both queue modes need the same nonempty lowercase run UUID, existing observer key and linked session share. The [role adapter](../../scripts/poc/sender-queue.cjs) checks the credential file metadata. Before starting WAHA the consumer also requires a complete, unexpired permit. It verifies the two signatures against the live group inventory after startup. Only the [consumer](../../scripts/poc/queue-consumer.cjs) can submit the queued text. Invalid commands, audience changes and ambiguous outcomes must never prompt a manual replay.

Before any live run, finish the operator trial, verify an idle sender and stop the separate F06 subscriber. Both subscribers would otherwise compete on `dispatchpostcommand`. Confirm empty queues, the scoped publisher permission and the existing Dispatcher receive permission. The [new component](../../src/Intelliman.AppHost/TestSenderBus.bicep) is scoped to `intelliman-sender-test` and creates no permissions. The scaler uses the existing Dispatcher identity with a one-message threshold. Inspect the ready revision and zero replicas through the management API. No HTTP check may intervene before queue publication.

### Stage the paired Dapr component

[IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [Control-plane checks](../../scripts/ci/azure_direct.py) · [Offline tests](../../scripts/ci/test_azure_direct.py) · [Scope and evidence](../evidence/core-poc.md#paired-component-isolation)

Finish the two-post trial and return Sender A to the pinned read-only observer at zero. Stop other publishers, check the queues, and [pause both F06 apps](#observe-the-f06-trial-in-azure) with the F06 UUID. A scaled-to-zero F06 Dispatcher could wake and consume the paired trial message. An administratively stopped app cannot auto-activate.

Use the protected TEST services workflow with `queue_run` blank. Dispatch one operation at a time and inspect its result before continuing.

| Operation | Result |
| --- | --- |
| `inspect-paired-bus` | Read the TEST inventory, broker settings, direct receive role, caller's send permission, empty queues, F06 stopped states, sender at zero and Dapr component status. No writes or application requests. |
| `stage-paired-bus` | If absent, validate the pinned AppHost component, repeat the checks and submit one incremental deployment. Verify the result. An existing component must already match the reviewed definition. |
| `prepare-queue-sender` | Repeat the read-only checks and require the paired component before the separate web revision change. |

Staging adds no permissions. It can run before the temporary publishing window. It leaves the sender's Dapr integration disabled. The component may remain in place with no subscriber. Inspect after an uncertain write and never replay automatically. These checks cover the managed TEST apps and explicit queue assignments. They cannot rule out other clients holding inherited or conditional permissions. Keep unrelated publishers and consumers stopped throughout the trial.

The F06 workflow checks the paired app before resuming either role and before publishing. Leave it paused during approval and queue delivery. The shared workflow concurrency group serializes these operations. Manual changes outside the workflows can invalidate an observation.

### Prepare the queue approval page

> [F05 is complete](../evidence/core-poc.md#f05-live-queue-delivery). The preparation, worker and publication procedures below are for reference. Do not reopen the approval page or reuse any trial ID or permit.

[IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [Preparation evidence](../evidence/core-poc.md#queue-approval-host-checks) · [Policy tests](../../scripts/ci/test_azure_sender.py)

1. Finish the two-post check and record what actually arrived. Close the operator tab. Observe zero, retire the delivery trial with `retire-trial-sender` and verify the read-only revision. Let its HTTPS checks scale down. Never retire an unresolved submission to start a new trial.
2. [Stage the paired Dapr component](#stage-the-paired-dapr-component) and prepare the rest of the live experiment before asking the operator to approve anything. The 30-minute window starts on private confirmation. Allow time for scale-down, replacement, a new zero observation and activation. The publisher must never receive the selection, approval record or sender key.
3. At [observed zero](#check-sender-a-replicas-without-waking-the-app), dispatch `prepare-queue-sender` on protected main with `queue_run` blank. The workflow generates a new UUID and checks it on both containers. It retains the secret references and storage binding. Anonymous checks require empty uncached denials and the absence of the immediate delivery route. A successful operation leaves the page ready for private sign-in.
4. Only the public UUID belongs in the workflow summary. After an interrupted operation, recover the run ID with `inspect-sender-replicas` without waking the host. Before a cold baseline, `check-queue-sender` with that UUID can verify the web configuration. Never use an HTTP check between the cold baseline and queue publication.
5. During the authorized window follow the [private phone checks](#check-the-test-group-on-the-phone). Stop for any discrepancy or expired preview. A confirmation is permission for one queued text. It cannot prove publication, activation or receipt.
6. To cancel during the approval stage, close the page, wait for zero and use `retire-queue-sender` with the same public UUID. This removes the run settings from the active web deployment. It leaves any previously written permit on the share until it expires. Never reactivate that run or reuse the UUID.

#### Check the TEST group on the phone

Before granting temporary send access, check that the operator browser can render a local page and that the operator can see the details needed for comparison. If the operator is remote, test the private viewing method with synthetic data. Keep the sender endpoint closed during this check.

If the browser fails before a preview, close the failed tab and cancel the window. Remove the temporary grant promptly and verify its absence with that window's receipt. Use [management reads](#check-sender-a-replicas-without-waking-the-app) until the matching approval revision reaches zero, then retire it as described above. If confirmation might already have been submitted, reconcile the outcome before any new attempt.

Before the two-minute preview starts, have the selected operator open the intended group in WhatsApp and tap its name. Keep a receiving phone available. No test post, membership change or new pairing is needed.

1. Review the entire participant list. Everyone must be an intended recipient. Check that at least two accounts the owner controls are marked as administrators. A badge shows the role. Only the owner can confirm control.
2. Check who can send messages in the group permissions. If posting is limited to administrators, confirm that Sender A is one. Leave all settings unchanged.
3. Keep the group information visible. When the Mac shows the preview, compare the group name, member count and creation date if displayed. The preview uses a UTC date. Resolve any difference before proceeding. A matching count alone cannot establish membership.
4. Verify both lines of text, including the newly prepared public run ID and emoji. Obtain the operator's decision for this exact message and audience. Designate one person or agent to use the confirmation control once. Wait for the saved result, record the click time in UTC and close the tab immediately.

If the operator cannot see the preview, arrange a private way to compare it before starting the timer. Never put the group, member list, screenshot, destination file or approval record in a GitHub issue or workflow. If the page expires, close it and follow the cancellation procedure above. Remove and verify the temporary queue grant promptly. Never reuse the run or infer a new approval from a late reply.

### Switch the approved run to the private worker

[IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [Handoff policy](../../scripts/ci/azure_worker.py) · [Offline rehearsal](../evidence/core-poc.md#paired-worker-handoff)

HTTPS restoration uses the original AppHost defaults. Stop before detaching any endpoint with IP restrictions, client certificate checks, a CORS policy, sticky routing, extra ports or custom traffic labels. A run must never silently drop those settings.

Use the protected TEST services workflow. Activation and publication require a live trial window. Inspection and cancellation remain available after expiry. Keep Reader B paused. For activation the selected operator must already have confirmed the exact queued text and the destination on the private page. Close the tab, retain the public UUID from preparation and wait for zero. Do not put group data, the saved file, signatures or credentials into any workflow input. Time the 30-minute permit from the operator's confirmation. Leave enough time for rollout, scale-down and one delivery.

| Operation | Required starting state and result |
| --- | --- |
| `activate-paired-worker` | Start with the exact approval run at zero. Verify stopped F06 roles, queue and grant checks and the scoped component. Remove web ingress and verify it is absent. Recheck the guards and zero replicas before switching to Direct with the Service Bus scaler and Dapr. |
| `detach-approval-worker` | For a fresh, privately approved run at zero, use this instead of `activate-paired-worker` when detachment can wake a replica. Remove ingress, recheck the run, both templates, isolation, component and permission, then stop the detached approval only if one replica remains. Leave it running if already at zero. This operation cannot install a worker. |
| `resume-offline-worker` | Only after inspection confirms **offline approval** at zero for the same privately approved UUID, run the second transition alone. It repeats the isolation, access, version and zero checks without detaching again. This cannot renew a permit or publish. |
| `stop-offline-worker` | If the detached intermediate retains one replica, stop that app and verify zero without changing the revision. Use the UUID for **offline approval**, or a blank value for **offline observer**. Both must lack ingress, Dapr and scale rules. Never use this as a worker cold baseline. |
| `start-verified-worker` | Recovery only. After inspecting a stopped final target, start the verified **observer** with a blank value, or a **paired worker** with the same unexpired approved UUID and all publication guards satisfied. Never use this to start an intermediate. |
| `inspect-paired-worker` | Read the active and desired templates and the replica count for the handoff. No application request. This also works during an interrupted change or after grant removal. |
| `retire-paired-worker` | After settlement and scale-down, remove Dapr and the queue rule and restore the read-only observer without ingress. Recheck that revision at zero before restoring the original HTTPS settings. |
| `cancel-offline-worker` | Only after inspection confirms **offline approval**. Abandon the run by replacing the detached approval with the offline observer, then restoring HTTPS. |
| `restore-offline-worker` | Only after inspection confirms **offline observer** at zero. Restore HTTPS to the verified read-only observer with a blank `queue_run`. |

All other worker operations require the public `queue_run` from preparation. The workflow checks both the desired app template and the ready revision before a change. An inspection of a restored observer cannot associate it with an old run because the observer has no queue settings. An unknown result requires inspection. Never repeat a write to learn whether it succeeded. If no documented recovery operation matches, stop and investigate privately.

After a verified intermediate stop, inspect again. No revision may be draining. From stopped offline approval, use cancellation unless the original approval is still valid and enough time remains to resume. If restoration stopped at an offline observer with one replica, stop that intermediate, inspect, then restore. A transition from a stopped intermediate starts its final target only after checking the new state. Record the start separately and require an enabled worker that scales to zero automatically for F05. Remove the temporary publishing permission on cancellation. A stopped intermediate grants no authority to send.

The linked [TEST handoff](https://github.com/niobium-nz/intelliman/actions/runs/50253951457/job/154996175110) observed zero before detaching ingress and an active replica at the next check. For the next window, use `detach-approval-worker`, then `inspect-paired-worker`. A stop can appear complete before the replica disappears. The workflow waits for the list to clear and verifies zero independently. It never repeats a power request. After any uncertain result inspect separately. Use `resume-offline-worker` only for the matching offline approval at verified zero with enough of the original 30 minutes left for rollout, automatic scale-down and delivery. Otherwise cancel at verified zero. Never resume a cancelled, expired or uncertain approval.

An activated worker may initially have a replica because a new revision was deployed. Let it scale down automatically. Confirm the exact private worker at zero without an HTTP wake and recheck the broker before any authorized publication. The management workflow cannot verify a permit on disk or send a command. Only the private supervisor can check the permit against fresh group membership. Do not infer a successful cold start or delivery from a configuration check.

### Observe a single Direct publication

> The [single F05 publication](../evidence/core-poc.md#f05-live-queue-delivery) settled and its temporary grant was removed. Never replay it. A new trial would need a new operator decision.

[IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) F05 · [Manual workflow](../../.github/workflows/azure-test-direct.yml) · [Verification policy](../../scripts/ci/azure_publish.py) · [Offline evidence](../evidence/core-poc.md#direct-publisher-rehearsal)

1. Finish the [private approval and handoff](#switch-the-approved-run-to-the-private-worker). Keep Reader B paused and other clients stopped. Use protected `main`, the `test` environment and only the public UUID as `queue_run`. The run title is public. Never supply group data, a credential, an approval file or message text. Check the remaining time on the 30-minute permit before proceeding.
2. Choose `inspect` to verify isolation, the scoped component, queue permissions, empty queues and the exact worker at zero. It sends no HTTP request to the app and starts no publisher. Leave the operator page closed. Stop for any discrepancy or insufficient time.
3. Only after the selected operator confirms private approval for that UUID, dispatch `publish` **once**. The pinned [Dapr publisher](../../scripts/poc/activation/direct.yaml) has no subscription. The workflow rechecks zero and the same revision after publisher startup and submits one fixed synthetic text command to `dispatchpostcommand`. The worker independently checks the signed permit, expiry, current membership and single-use claim before handoff. The publisher cannot inspect the permit.
4. Preserve the run link, cold observations, publisher response, reported delivery and initial lock time, readiness wait, handoff and callback decision. First observation times are upper bounds. Verify managed runtime versions, broker settlement and exactly one matching recipient copy separately. An empty queue alone cannot prove settlement. If processing approaches the initial expiry, check renewal independently. A configured renewal interval cannot prove it occurred.
5. Never rerun a publish job or dispatch the same UUID again, even after cancellation, missing logs, a CLI timeout or a failed check. Inspect and reconcile privately before considering a fresh approval. The workflow refuses ambiguous retained Actions history or another publish run with the same title. Deleted history and broker retries prevent any exactly-once guarantee from this check. Keep the worker isolated until work is accounted for. Remove the temporary publisher grant, verify its absence and use the [retirement procedure](#switch-the-approved-run-to-the-private-worker) only after settlement and scale-down.

### Check broker completion independently

[IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [Read-only check](../../scripts/ci/azure_broker.py) · [Service Bus counters](https://learn.microsoft.com/en-us/azure/azure-monitor/reference/supported-metrics/microsoft-servicebus-namespaces-metrics)

Keep the original publication job and its UTC timestamps. Use the [activation workflow](../../.github/workflows/azure-test-activation.yml) on protected main with `operation=inspect-broker`, a blank trial and `window_start` set to the UTC minute before submission. Wait until the entire ten-minute interval has elapsed. This example covers the earlier F06 handoff on 15 December 2026.

```sh
gh workflow run azure-test-activation.yml --repo niobium-nz/intelliman --ref main \
  -f operation=inspect-broker -f window_start=2026-12-15T13:37Z
```

The check reads management resources and one-minute Azure Monitor totals for `dispatchpostcommand`. It never contacts a running app or the queue data plane. The hosting checks also report the current managed environment's Dapr version when Azure supplies it. Capture that version during the cold baseline and the callback checks. A later reading cannot establish an earlier runtime version.

Correlate a single incoming, outgoing and completed message with the isolated publication, first-delivery receipt, time bounds, empty queues and independent phone confirmation. Check for abandonments and other traffic. These totals have no message identifiers. A dash means the sample was unavailable. Allow for telemetry delay and repeat only this read for the same window. Leave settlement unresolved if the evidence is missing or inconsistent. Never publish again to obtain metrics.

### Check Sender A replicas without waking the app

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) F03 · [Deployment evidence](../evidence/core-poc.md#first-azure-test-sender-deployment) · [Management reads](../../scripts/ci/azure_activation.py)

After the operator closes the page, leave the trial ID blank and run this inspection from protected `main`. Keep the browser closed. The separate `check-sender` operation would wake the app.

```sh
gh workflow run azure-test-activation.yml --repo niobium-nz/intelliman --ref main -f operation=inspect-sender-replicas
```

The workflow checks the deployed configuration, dispatcher identity and dedicated storage. It reads the running app and its active revision before and after listing replicas. The revision and count must agree across the three observations. A stopped app, incomplete inventory or conflicting reads cannot establish zero. If one replica remains, allow idle scale-down and inspect again. No application request, queue operation or session file read is involved.

Record the run link and observed count. In the [completed F03 check](../evidence/core-poc.md#sender-a-recovery-after-automatic-scale-to-zero) the operator opened a fresh login after observing zero and verified that the linked session recovered. Leave the page closed. [F05](../evidence/core-poc.md#f05-live-queue-delivery) required a separate zero observation with no intervening HTTP request.

The [IM-111 inventory reader](../../scripts/ci/azure_test.py) follows revision pages only for the TEST sender, Dispatcher, Preprocessor and onboarding operator. The sender first crossed the 20-entry page boundary during IM-106 retirement. A single page can omit an active or draining revision. Every continuation must use the same management endpoint, resource, API version and page size. Duplicate revisions, repeated cursors, incomplete responses or more than 100 pages stop the check. A list or row with an explicit `error` member cannot establish completeness, even when it also contains plausible data. Other inventories, including replica lists and permissions, still require a single page.

If inspection fails, keep the operator page closed. Investigate with management reads and repeat only the inspection after the cause is clear. Never repeat a deployment to resolve an incomplete count.

### Observe the F06 trial in Azure

> [F06 passed](../evidence/core-poc.md#azure-queue-activation-with-edge-stopped). Both synthetic applications were stopped at [F05 closeout](../evidence/core-poc.md#f05-live-queue-delivery). Do not resume them or resend the fixture to verify the historical result.

[IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [manual workflow](../../.github/workflows/azure-test-activation.yml) · [activation check](../../scripts/ci/azure_activation.py) · [publisher component](../../scripts/poc/activation/publisher.yaml)

Run the read-only inspection on protected main. The Azure login uses the GitHub `test` environment. The inspection makes no changes. No operation deploys a new app or changes grants.

```sh
gh workflow run azure-test-activation.yml --repo niobium-nz/intelliman --ref main -f operation=inspect
```

Inspect the job output. An inspection can succeed while reporting unconfirmed grants. Check both empty queues, both zero replica counts and all four permissions. The first three are direct queue assignments on the managed identities. The fourth is the caller's send permission on `preprocesspostcommand`. The deployment principal's group Contributor permission cannot grant these roles. A role administrator supplies the queue assignments separately. Limit the TEST publisher to the preprocessing queue and retire its temporary send grant after the trial.

When queue access or operator inputs are pending, use `pause` to stop the dedicated TEST apps and avoid keeping replicas running. Leave both queues empty and stop all publishers. The command rechecks the pinned workload and empty queues before each change. After each power request it polls the Container Apps management API for both the requested running status and successful provisioning in the same read. The workflow rechecks the hosting configuration and both power states before reporting completion. It preserves the app definitions, identities, storage and queue resources. These resources can still incur charges. A partial operation is possible. Inspect both apps before continuing.

```sh
gh workflow run azure-test-activation.yml --repo niobium-nz/intelliman --ref main \
  -f operation=pause -f trial=2f4699e8-bf28-4fa1-99ed-a7985b3b105b
```

After resolving access, replace `pause` with `resume` in this command. Resume verifies the four permissions before starting the apps. Allow startup and idle cooldown to finish. Repeat `inspect` until both apps report `Running` with zero replicas and empty queues. A management stop cannot establish scale from zero. Recent system log markers are diagnostic hints only.

**The current trial ID has already been published.** [Run 49553056604](https://github.com/niobium-nz/intelliman/actions/runs/49553056604) confirmed both callbacks. Do not repeat that publication. The UUID provides correlation, and Service Bus Basic can accept a duplicate. For another independent trial, use a new ID consistently across the deployed fixture and its checks. Verify empty queues and enabled apps at zero, keep Edge stopped and exclude other publishers. The [original command](https://github.com/niobium-nz/intelliman/blob/1d4b32aaa80d636eedaf1101f016d3536ff28162/docs/development/apphost.md#observe-the-f06-trial-in-azure) is retained for audit.

After checking the TEST scope, both workloads, active revisions, access and empty queues, the job starts a pinned Dapr 1.19.3 publisher on runner loopback using Azure CLI authentication. It checks the cold baseline again, submits one synthetic pass-through command to Dapr and stops the publisher. The workflow has no application retry loop, accepts only the first run attempt and never calls either app's HTTP endpoints. Infrastructure retries remain possible.

Require the same revisions, separate observed replica transitions, the exact job ID and role in both live application logs and empty queues at the end. Only aggregate observations and the public test marker appear in the job log. Timings include management polling and are upper bounds. F06 cannot prove F05 sender startup, delivery counts or WhatsApp delivery. If a publish outcome is uncertain, inspect the queue counters and available logs before considering a new trial. Do not replay automatically.

## Verification and limits

The initial 24-test AppHost baseline covered role separation and disabled watchers; explicit export inputs; TEST/PROD naming; Basic-only queues without sessions, duplicate detection or forwarding; private media configuration; optional preprocessing; generated files; and command exit behavior. The checks construct models and export files without starting resources. The confirmed-input update adds explicit-location validation and generated-location assertions; current verification status is recorded in the [verification record](verification.md).

Normal test invocation:

```sh
dotnet test --project tests/Intelliman.AppHost.Tests/Intelliman.AppHost.Tests.csproj
```

The initial implementation environment prohibited Unix sockets. That blocked `dotnet test`'s IPC transport before tests started. The same compiled tests passed through supported direct Microsoft.Testing.Platform execution:

```sh
dotnet tests/Intelliman.AppHost.Tests/bin/Debug/net10.0/Intelliman.AppHost.Tests.dll
```

The original host also blocked Aspire orchestration. The [IM-101 follow-up](verification.md) verified all three processes with Aspire CLI 17.0.1 on a host that permits local sockets. The checks used local HTTP only and did not deploy Azure resources.
