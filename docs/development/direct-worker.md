# Direct worker model and release checks

**Current design:** see the [independent monitor and sender design](independent-roles.md). The old combined deployment/route-version preparation recorded below is historical, not the ordinary independent monitor/sender release. Existing isolated sender/hosted operator account, image, resource-scope and lifecycle guards remain separately applicable; no private deployment Blob or shared startup prerequisite.

<a id="rule-worker"></a>

<!-- rule:worker -->
Export the intended Direct worker and its access model with the pinned compiler. Compare the exact generated queue scope, identity grants, sender mount, image digest and power settings. Preserve standby until a separately authorized consumption step. Verify optional recovery, retry, history or notification overlays against the selected release. Keep model checks distinct from installed permissions and runtime readback.
<!-- /rule -->

**Implementation**  [DirectWorker.bicep](../../src/Intelliman.AppHost/DirectWorker.bicep), [check_direct_model.py](../../scripts/ci/check_direct_model.py), [azure_direct.py](../../scripts/ci/azure_direct.py)

**Checks**  [test_direct_model.py](../../scripts/ci/test_direct_model.py), [test_azure_direct.py](../../scripts/ci/test_azure_direct.py), [test_azure_direct_access.py](../../scripts/ci/test_azure_direct_access.py), [test_gated_dispatch_test_models.py](../../scripts/ci/test_gated_dispatch_test_models.py)

[IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) adds a private [Direct Dispatcher](direct-dispatch.md) export to [AppHost](apphost.md). This is an offline model. Building it does not sign in, grant access, change Azure or activate a sender.

## Reproduce the export

Use the [pinned tools](build-and-run.md) and separate empty directories. From the repository root on a Linux x64 runner with the repository-pinned Bicep 0.49.2 compiler on PATH, run the following after a locked Release build.

```bash
set -euo pipefail
umask 077
root=$(mktemp -d)
for stage in TEST PROD; do
  dotnet src/Intelliman.AppHost/bin/Release/net10.0/Intelliman.AppHost.dll \
    --export-azure-model "$root/$stage" --environment "$stage" \
    --prefix intelliman --location westus2 --include-direct-worker
  node --check "$root/$stage/direct-guard.cjs"
  for file in "$root/$stage"/*.bicep; do
    bicep build "$file" --no-restore
  done
done
dotnet src/Intelliman.AppHost/bin/Release/net10.0/Intelliman.AppHost.dll \
  --export-azure-model "$root/hosting" --environment PROD \
  --prefix intelliman --location westus2 --include-prod-hosting
bicep build "$root/hosting/intelliman-prod-hosting.bicep" --no-restore
for purpose in standby pairing; do
  dotnet src/Intelliman.AppHost/bin/Release/net10.0/Intelliman.AppHost.dll \
    --export-azure-model "$root/$purpose" --environment PROD \
    --prefix intelliman --location westus2 "--include-prod-$purpose"
  bicep build "$root/$purpose/intelliman-direct.bicep" --no-restore
done
python3 -B -E -s scripts/ci/standby_candidate.py "$root/TEST" "$root/standby"
python3 -I -B scripts/ci/check_direct_model.py "$root"
```

The export rejects the preprocessing and PoC switches. Each environment gets its own Basic namespace and `dispatchpostcommand` definition, private media container, scoped Dapr component and supervisor bundle. Use the compiled deployment definitions for inspection. The script checks the generated resources and the exact embedded supervisor bytes. It does not apply them.

## Compare both build profiles

For [#185](https://github.com/niobium-nz/intelliman/issues/185), both verification jobs run
[the same offline exports](../../scripts/ci/verify_paired_exports.sh) after their respective Release builds.
To reproduce the checks, run the following from the repository root with the pinned Linux Bicep compiler on PATH.
Use a fresh directory for each build.

```bash
bash scripts/ci/verify_paired_exports.sh "$(command -v bicep)" "$(mktemp -d)"
```

The [Direct comparison](../../scripts/ci/check_direct_parity.py) checks the complete compiled
PROD worker against the pinned TEST worker. Only the owner, existing sender mount and
generated template hash can differ. For Service Bus and storage it compares TEST with
the pinned PROD prerequisites after substituting the owning resource names.
It checks both export manifests. The separate [access check](../../scripts/ci/check_access_model.py)
verifies the six resource-scoped assignments, each disabled by default.

The same run checks the fictional hosting foundation, onboarding catalog, Edge issuer
and trust, notice and control state, recovery state and Preprocessor bindings.
These checks use no deployment credentials. Installed identity, configuration, image
and runtime behavior still require independent observation.

## Review the production hosting model

The separate [hosting template](../../src/Intelliman.AppHost/ProdHosting.bicep) defines the prerequisites for a new production installation. Use `--include-prod-hosting` alone with PROD in a new empty directory. The export contains the template and a scope manifest. It has no workload, queue, data grant, federation, deployment identity or application settings. The existing TEST environment, Dispatcher identity and linked sender storage stay in place.

All five resources are conditional on `provision`, which defaults to false. The model pairs the Consumption environment and Dispatcher identity with the names referenced by the production worker. The dedicated `intellimansendprod` account holds one 1 GiB SMB share called `sender`. The environment exposes it as `direct-sender-prod`. Only the [Azure Files registration](https://learn.microsoft.com/en-us/azure/templates/microsoft.app/2025-07-01/managedenvironments/storages) consumes the shared key. The [conditional lookup](https://learn.microsoft.com/en-us/azure/azure-resource-manager/bicep/conditional-resource-deployment) stays inside Resource Manager with no key parameter or output. The media account remains separate.

The offline check compares the compiled names and mount with the production worker. It verifies the sender's environment and identity bindings, including the identity used by Server, Dapr and the queue scaler. It also checks resource conditions, the storage policy and the key expression. A clean export does not establish name availability, access, mount readiness or approval to deploy. Before any production change, confirm the isolated scope, existing resources and sender storage privately. Preserve existing data. Use a separately reviewed incremental deployment plan and stop on any unexpected replacement or removal.

## Check one release image

Under the [standing publication approval](../06_Decisions_and_Conversation_Context.md#16-standing-approval-for-public-docker-hub-images-on-27-december-2026-nzdt), [the automated release-receipt path](workflow-release-receipts.md) prepares a checked deployment record automatically after the successful image workflow. It does not change an installed release or select any deployment mode. Historical pre-receipt releases retain their original validated record; the low-level instructions below remain fallback and for current stopped promotion until #175 is complete.

Use the [local Linux image check](build-and-run.md#local-linux-image) or the protected [image workflow](../../.github/workflows/server-image.yml) with `check`. Alongside the five development and three [isolated Edge profiles](build-and-run.md#isolated-startup-checks), the script runs each Dispatcher mode with both environment names in the non-development host. It checks health, liveness and the private subscription descriptor using synthetic settings. Only worker mode may declare a subscription, and it must use its own environment's bus. The unauthenticated operator route and development scaffold must stay hidden. All probes use loopback in containers with networking disabled. The [private status command](direct-dispatch.md#check-an-existing-private-operator-replica) must reject standby and queue workers and report unavailable in an empty operator profile. These startup probes run without a supervisor, external account, Dapr process or scaler.

A separate [Direct relay check](direct-dispatch.md#check-the-direct-relay-on-linux) starts Dapr and exercises the supervisor HTTP handler with simulated providers. It checks the same image ID before the workflow can pass the archive to the publication job.

## Before deployment

Confirm the subscription, resource group, environment and service identities against the [deployment inventory](deployment-inputs.md). Use separate account credentials, application storage, Azure Files shares, queue access and Edge volumes per environment. Do not apply a PROD definition to TEST or vice versa. Preserve existing storage and account bindings. The direct template uses the existing dedicated sender application name. A deployment can replace its active revision. Finish all earlier account checks and retire other consumers before making that change.

| Input | Binding |
| --- | --- |
| Environment | Existing `intelliman-aca-<stage>` and `intelliman-dispatcher-<stage>-identity` in westus2. Names use the lowercase stage. |
| Authentication | The dedicated `intellimansend<stage>` account and `sender` SMB share must already be registered with the matching Container Apps environment. Only the supervisor mounts this share at `/mnt/sender`. |
| Application data | Verify both application tables and the private media container under `intellimanstd<stage>` separately. Worker deployment never creates or updates application tables. The Edge needs Table and Blob access. The Dispatcher needs media read access. |
| Service Bus | Scope receiver and scale access to the Dispatcher. Grant publishing only to the intended Edge. Confirm the Basic queue and that no other consumer is running. |
| Edge publisher | App ID `intelliman-edge-<stage>`, publishing component `intelliman-edge-queues` and the exact shared configuration version. Restrict publisher credentials to the environment. |
| Server image | Supply only the reviewed 64-character lowercase SHA-256 digest from the verified image record. Promotion keeps the tested digest. |
| Sender settings | Supply a unique configuration version, ordered logical destination aliases and a private object keyed by those aliases. Only administrator-approved groups belong in the map. Use secret inputs for destination addresses, a dedicated supervisor key and a separate operator key. Never log deployment inputs or share raw deployment history. |

TEST uses the existing `im102-sender` registration. Leave it and the original NOWEB data in place. The PROD model expects a [separate sender registration](#review-the-production-hosting-model) on the PROD environment. Provision and verify that binding as part of the production infrastructure bootstrap before applying the worker. No production resources have been verified by the TEST checks.

The worker template only references the environment mount. It never requests storage account keys, creates a second registration or changes the share. Reconcile the dedicated sender storage, environment, identity, quota and grants independently. The model references existing resources and does not create role assignments. The initial operator bootstrap is separate. An existing account must never be paired again as a deployment step.

## Validate the first TEST change

Run the [protected services workflow](../../.github/workflows/azure-test-services.yml) on reviewed main with `validate-direct` and no queue run. It checks a pinned AppHost template, the TEST storage and queues, an empty dispatch queue and a single active sender revision at zero replicas. It performs [provider validation](https://learn.microsoft.com/en-us/azure/azure-resource-manager/templates/deploy-what-if) on the three modes using synthetic inputs and a placeholder digest. It previews the worker change and checks the sender and queue again. No real destination, operator credential or registry access is required.

The TEST checks inspect the existing storage account, share and mount metadata before and after each operation. The sole active revision must match the ready deployment and use the expected supervisor volume. The first deployment preview must change only the existing scoped Dapr component and sender app. If the baseline has changed, review the differences privately before planning any deployment. This operation has no deployment step. It cannot prove data access, image availability, ownership or delivery.

## Inspect a published TEST candidate

On protected main, choose `inspect-release` in the same workflow and leave the queue run blank. The [release record](../../scripts/ci/direct-release.json) is shared with [native Edge staging](edge-pod.md). The current pin comes from [the TEST publication](https://github.com/niobium-nz/intelliman/actions/runs/50498338672). It includes the [private sender status command](direct-dispatch.md#check-an-existing-private-operator-replica) and the [separate Edge reader command](reader-capture.md#control-an-existing-reader-session). Change it by reviewed PR after each replacement publication. Record the exact source commit, workflow run and attempt, manifest reference and local image ID. A successful inspection of an earlier image does not cover a new publication.

1. A runner without Azure access checks [the publication job](../../scripts/ci/check_release.sh) and matches the Server projects, lockfiles and shared build inputs against that ancestor. It checks that the publication tag still resolves to the reviewed digest, pulls anonymously by digest, compares the local image ID and runs both the [profile checks](../../scripts/ci/check_image.sh) and the [Direct relay](direct-dispatch.md#check-the-direct-relay-on-linux) with external networking disabled. The test harness builds separately. The release image remains unchanged and the job has no registry write step.
2. The TEST job signs in with OIDC, matches the image to its protected checkout and validates all three modes with Azure. Each mode also gets a separate [change preview](../../scripts/ci/azure_direct_preview.py). The preview uses the published image digest, one synthetic destination and disposable keys. It checks the Dispatcher identity, supervisor command and mount, secret references, Dapr component scope, images and activation settings. The reviewed model has no [identity lifecycle override](https://learn.microsoft.com/en-us/azure/container-apps/managed-identity). Worker mode allows only the custom Service Bus [scale rule](https://learn.microsoft.com/en-us/azure/templates/microsoft.app/2025-07-01/containerapps#scalerule). Only the existing Dapr component and sender application may change.
3. Compare the results with the table below. ARM can return expressions for the identity client ID and Blob endpoint. The inspection checks that those expressions target the expected TEST resources. Verify actual workload access separately using the [access inventory](deployment-inputs.md#inspect-access-before-the-first-direct-cutover) and data operations.
4. Keep the commit, run link, digest and Edge result together. Before replacing the resolver, verify access, detach the existing HTTPS ingress separately and confirm on the live resource that ingress is absent and the sender remains at zero. ARM can expand null ingress into default fields in a preview. A successful inspection cannot establish that the endpoint was removed.

| Proposed mode | Minimum replicas | Sender runtime | Supervisor mode | Dapr and queue activation |
| --- | --- | --- | --- | --- |
| Standby | 0 | Off | Operator | Off |
| Operator | 1 | On | Operator | Off |
| Worker | 0 | On | Worker | TEST dispatch queue with the Dispatcher identity |

All three modes have a maximum of one replica. The inspection makes no deployment, starts no session and submits no messages.

#### Check which image is installed

The [release inspection](../../scripts/ci/azure_release_inspection.py) reads the history of the first TEST standby deployment. It records one of two results in the archive step and the candidate receipt.

| TEST evidence | What the inspector verified | Permitted use |
| --- | --- | --- |
| `preview` | No standby installation attempt. The original resolver stayed idle through the three synthetic previews. | Prepare a package, preview resources or inspect an earlier deployment. |
| `installed` | Successful standby deployment. Both desired and active TEST templates matched the pinned release at zero replicas before and after all three previews. | The same checks plus eligibility for a separately approved production installation. |

After a live TEST window, return the private Dispatcher to [standby](#change-the-installed-test-mode) before requesting `inspect-release`. Keep the reviewed TEST configuration version and ordered destination aliases available. The inspection checks the secret references without requesting their values. For an installed standby, Azure can report an unchanged Dapr component. The inspector checks its live identity, metadata and scope before and after the previews. Every proposed mode still requires a sender change with the expected settings.

A previous failed or pending installation, a different installed image or a changed component stops the release inspection. Use [read-only standby inspection](#install-and-verify-the-first-test-standby) to reconcile the deployment. A successful installation check alone cannot prove a working session or delivery.

### Prepare the PROD standby candidate

[IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) uses the same `inspect-release` run for both the TEST preview and the candidate. Wait for the protected main push to pass verification first. Use a new dispatch on that revision, leave the queue run blank and check that the image, template export and TEST services jobs all passed. The [packaging job](../../.github/workflows/azure-test-services.yml) runs only on the first attempt. It has no deployment environment, Azure login or repository write access.

AppHost reads the [release record](../../scripts/ci/direct-release.json) at build time. The `--include-prod-standby` export requires PROD, `intelliman`, `westus2` and a new empty directory. Its worker uses [allowed values](https://learn.microsoft.com/en-us/azure/azure-resource-manager/bicep/parameters#allowed-values) to restrict the mode to `standby` and the image to that digest. The dedicated PROD standby export also restricts destination aliases to an empty array and disables Direct startup. The regular worker export remains available for modelling all three modes.

The [comparison](../../scripts/ci/standby_candidate.py) starts from the exact compiled TEST worker that passed Azure inspection in this run. It verifies the pinned TEST file hash, changes the stage and the two sender mount references, and constrains the mode and digest. It compares the entire result with the compiled standby worker, excluding only Bicep’s generated template hash. This includes the embedded supervisor, image expressions, secure inputs, scaling configuration and all resources. The [verification workflow](../../.github/workflows/verify.yml) also exercises the comparison offline.

Download `standby-candidate-<main SHA>-1` from that successful run within seven days. Verify the [GitHub artifact digest](https://docs.github.com/en/actions/how-tos/writing-workflows/choosing-what-your-workflow-does/storing-and-sharing-data-from-a-workflow#validating-artifacts) against the ZIP before extraction. Expect just two files.

- `candidate.json` records `testEvidence`, the revision, inspection run, release image, publication details and both template digests. Check them against the trusted run and checkout.
- `intelliman-direct.json` is the standby worker and scoped Dapr component. Compare its SHA-256 with `standbyTemplateSha256`. Reject any mismatch.

The package supplies no credentials or destinations. Keep it separate from deployment settings. The TEST previews use synthetic values. Production approval still requires live TEST evidence for this digest, isolated infrastructure and grants, private production settings, provider validation and a separate release decision. The package cannot establish pairing, delivery or production readiness.

### Prepare the production package from an inspection

The [protected packaging workflow](../../.github/workflows/azure-prod.yml) for [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) is the first stage of promotion. The default `prepare` job can read GitHub Actions and repository contents. It runs without a deployment environment or Azure identity. Preview, inspection and installation each require a separate dispatch and production environment review.

1. Wait for the protected main push verification to pass. Run [TEST release inspection](#inspect-a-published-test-candidate) once on that same commit. Require all four jobs to succeed, including the Azure checks and candidate packaging.
2. In **Prepare Direct PROD package**, select `main`, leave the operation at `prepare` and supply the numeric TEST workflow run ID as `inspection_run`. Use the original successful inspection and its unexpired candidate. A job ID or artifact ID cannot identify the inspection.
3. Check the [package builder](../../scripts/ci/prod_package.py) result against the [source run](https://docs.github.com/en/rest/actions/workflow-runs) and its [artifact metadata](https://docs.github.com/en/rest/actions/artifacts). The workflow checks that main is still protected and unchanged, the verification and inspection ran in this repository, and the expected steps passed. It checks the source ZIP size and digest before reading the two permitted members. It repeats the source checks after comparing the candidate with a fresh copy of the pinned TEST model.
4. Require the final readback step to pass. It downloads the uploaded archive by ID, checks its digest, origin and exact file set and compares every byte with the build. A failed run can leave an artifact behind. Discard it.
5. Download `prod-standby-<main SHA>-<package run ID>` within seven days. Verify the downloaded ZIP against GitHub's digest for that package artifact. Then check the seven file hashes in `manifest.json`. Its `source.digest` refers to the original TEST candidate archive. The manifest also identifies the verification run, inspection, package run and image. Check that `source.testEvidence` matches both the TEST archive step and `candidate.json`.

| Packaged file | Reviewed scope |
| --- | --- |
| `intelliman-servicebus.json` | Basic namespace and the single dispatch queue |
| `intelliman-storage.json` and `intelliman-state.json` | Application storage, private media container and both application tables |
| `intelliman-edge-identities.json` | Two distinct Edge identities with no federation or grants |
| `intelliman-prod-hosting.json` | Disabled hosting, Dispatcher identity and dedicated sender share registration |
| `intelliman-direct.json` and `candidate.json` | Exact standby worker and receipt from the TEST inspection |

Both CI and packaging [compile the five prerequisites](../../scripts/ci/compile_prod.sh) with the pinned Linux Bicep tool. Review a changed template against the accepted topology before updating its digest. Ignore unrelated model output when selecting package files. Never use the general three-mode worker in this package.

A failed run produces no verified package. If main advances or the candidate expires, use a fresh inspection on the verified revision. Keep all templates offline until the separate production bootstrap, access, live TEST and owner release decisions are in place. The templates do not include credentials, role grants, routes or a live sender configuration.

### Preview the first production resources

This optional [preview](../../scripts/ci/prod_preview.py) is inactive until the [production access prerequisites](deployment-inputs.md#production-preview-access) are in place. It does not deploy anything. Run it only after live TEST acceptance and the owner's decision to inspect the proposed production infrastructure.

1. Use the same protected main revision and successful TEST inspection as for packaging. Select `preview-foundation` on a fresh dispatch. The first job builds a new package and checks the existing [environment](https://docs.github.com/en/rest/deployments/environments#get-an-environment) and [branch policy](https://docs.github.com/en/rest/deployments/branch-policies#list-deployment-branch-policies) before scheduling the second job.
2. Before approving that job, compare the source inspection, release digest, package and intended empty resource group with the private rollout inventory. Reject unexpected values. After approval the job checks the same protection rules, current main, unexpired TEST candidate and exact uploaded package again before requesting an Azure login.
3. Require the preview job to pass. It checks the signed-in service principal, tenant, subscription, group and region. The group must be empty both before and after three [ARM what-if operations](https://learn.microsoft.com/en-us/azure/azure-resource-manager/templates/deploy-what-if). The only expected changes are creates for the Basic namespace and dispatch queue, storage account and default Blob service with the private media container, and two Edge identities.
4. Stop on missing, extra or unsupported changes. Inspect failures privately and start a new dispatch after reconciliation. A skipped job gives no provider evidence. The two tables depend on the storage account. They, hosting, sender storage, trust, grants and the worker are outside this preview. Record the run and inspection links separately from any deployment decision.

### Install and inspect the first production resources

The [foundation installer](../../scripts/ci/prod_foundation.py) covers the same seven resources as the preview. CI combines their literal AppHost resource definitions and dependencies into one template and checks its digest. The source files stay in the package. The combined template omits diagnostic outputs and compiler metadata.

1. Complete live TEST acceptance. Return TEST to standby and obtain a fresh `installed` [inspection](#check-which-image-is-installed) for the same image on current main. Complete the [production access checks](deployment-inputs.md#production-preview-access). Record the successful preview, the approved target, the owner's release decision and the full main commit in the private rollout record. Confirm exclusive access to the empty group for this change. Stop if main, the package inputs or the target change.
2. In **Prepare Direct PROD package**, select `install-foundation` once on protected `main`. Enter the successful `inspection_run` and the exact 40-character approved commit as `release_revision`. The independent reviewer checks that decision against the preview, the target and the newly built package before approving the installation job.
3. The job checks the source and protection before sign-in. It checks the empty group and deployment history on both sides of a combined provider preview. Only seven creates are allowed. Any previous attempt named `intelliman-prod-direct-foundation`, including a failed one, stops submission.
4. The job submits one [incremental deployment](https://learn.microsoft.com/en-us/rest/api/resources/deployments/create-or-update?view=rest-resources-2025-04-01) with no redirect or retry. Only HTTP 201 starts polling. A lost response, HTTP 200, cancellation, timeout or failed read leaves the result unconfirmed. **Do not rerun the installation or delete the history.**
5. For independent readback or any uncertainty, dispatch `inspect-foundation` on verified main with a current successful TEST inspection and leave `release_revision` empty. If the candidate expired, refresh the TEST inspection first. This operation only reads the deployment and its resources. It checks the [reported resources](https://learn.microsoft.com/en-us/rest/api/resources/deployments/get?view=rest-resources-2025-04-01) and [exported template](https://learn.microsoft.com/en-us/rest/api/resources/deployments/export-template?view=rest-resources-2025-04-01), group inventory, private media, storage protections, Basic namespace and two distinct Edge identities without federation. The only queue must have the reviewed lock and delivery limit. The total and all counters, including scheduled and dead-letter work, must be integer zeros. It rereads the deployment to detect changes during inspection.

Keep the original run, deployment history and inspection evidence together. A failed inspection leaves the outcome unresolved. Reconcile it privately before proceeding. Even a successful inspection covers only the initial resources. Tables, hosting, sender storage, permissions, trust, pairing and traffic remain separate work.

### Install and inspect the two production tables

After [initial inspection](#install-and-inspect-the-first-production-resources), use a separate stage for `SourceObservations` and `FacebookPollProgress`. Keep the group reserved for this change. Use the same verified release, inspection and [production access controls](deployment-inputs.md#production-preview-access). Record the release decision for this stage before installing.

1. Dispatch `preview-tables` with the successful TEST inspection. The job checks the existing foundation deployment, its seven outputs, exported template and live settings. It [lists the tables](https://learn.microsoft.com/en-us/rest/api/storagerp/table/list?view=rest-storagerp-2024-01-01) through the storage provider. A resource group listing alone cannot confirm that the account has no tables. Require an empty list and no previous deployment named `intelliman-prod-direct-tables`.
2. Review the two proposed table creates. Azure may mark resources already in the foundation as `Ignore`. Only those seven resource IDs can be ignored. Stop for any other result, including a partial table set or an update.
3. Dispatch `install-tables` once with the full approved `release_revision`. The independent reviewer checks the preview, target, package and approval for both tables. The job checks the foundation and empty table inventory again around its own preview, then submits the pinned two-table template as one incremental deployment. It compares creation times for storage, the namespace and the queue, plus the client and principal IDs of each Edge identity, across the preview and readback. These values stay in memory. Exclusive access remains necessary between checks.
4. Dispatch `inspect-tables` for independent verification or after any uncertain result. Leave `release_revision` blank and use a current verified TEST inspection. Never repeat the installation to resolve uncertainty. Require both deployment records and templates to match, a complete list of exactly two tables, and [individual reads](https://learn.microsoft.com/en-us/rest/api/storagerp/table/get?view=rest-storagerp-2024-01-01) showing the exact names and no stored access policies.

Record both deployment histories and the verification run. This check uses management metadata only. Edge data access, grants, hosting, pairing and delivery remain separate.

### Install and inspect production hosting

After [table verification](#install-and-inspect-the-two-production-tables), use the [protected workflow](../../.github/workflows/azure-prod.yml) only for an approved production bootstrap. Keep the group reserved for this stage. Use the same protected main revision, successful TEST inspection and [production access controls](deployment-inputs.md#production-preview-access). No worker, queue activation, access grant or WhatsApp session is part of this change.

1. Request `preview-hosting` with an empty `release_revision`. Verify the foundation and table deployment histories, exported templates, empty queue and unbound identities. The [pinned hosting template](../../scripts/ci/prod_hosting.py) defaults to disabled. The preview passes `provision=true` and must propose exactly five creates. Stop for any update, previous hosting attempt, missing prerequisite or unrelated change.
2. Confirm the proposed West US 2 Consumption environment, distinct Dispatcher identity, dedicated `intellimansendprod` storage account, 1 GiB SMB `sender` share and `direct-sender-prod` registration. Review the [storage key boundary](deployment-inputs.md#production-preview-access) privately. Never copy the raw preview into a ticket.
3. Only after release approval, request `install-hosting` once with the full approved main SHA as `release_revision`. The independent reviewer checks the package, target and preview. The job repeats the preview, checks the prerequisites again, and submits one incremental deployment named `intelliman-prod-direct-hosting`. Preserve its history. A timeout can leave a deployment in progress.
4. For verification or any uncertainty, use only `inspect-hosting` with an empty `release_revision`. Do not repeat an install. Azure ARM export returns the reviewed hosting parameter type as `Bool`, while the compiled template uses `bool`. Readback accepts only this one spelling difference for the hosting deployment's `provision.type`; its default, submitted value, resources, and remaining template must still match. This checks all three deployments, the [managed environment](https://learn.microsoft.com/en-us/rest/api/resource-manager/containerapps/managed-environments/get?view=rest-resource-manager-containerapps-2025-07-01), absence of Dapr components and workers, the unbound Dispatcher identity, [share settings](https://learn.microsoft.com/en-us/rest/api/storagerp/file-shares/get?view=rest-storagerp-2024-01-01) and the single [storage registration](https://learn.microsoft.com/en-us/rest/api/resource-manager/containerapps/managed-environments-storages/list?view=rest-resource-manager-containerapps-2025-07-01). Reconcile a partial or unexpected result privately.

Compare both reads of the environment timestamps, storage creation time, share modification time and share ETag. The registration API can omit its ETag and timestamps. In that case an identical registration replaced under the same name cannot be distinguished by these reads. Keep other writers out of the group during the operation. Record the verified hosting run before moving on. The management checks do not open the share or prove that a replica can mount it. Confirm actual ownership, startup and session persistence separately in the approved rollout.

### Install and inspect the first production standby

Use [the standby installer](../../scripts/ci/prod_standby.py) for the first deployment only, after [hosting verification](#install-and-inspect-production-hosting) and before adding federation, pairing or enabling any consumers. This initial standby has no source, account or recipients, including no dummy group; it runs the same tested Server image with Direct disabled. Reserve the resource group for this operation. The owner must approve the production rollout separately. Use the protected main commit and [installed TEST evidence](#check-which-image-is-installed) for that image. Review the compiled worker hash in CI whenever the image or model changes.

1. Run `preview-standby` without a release revision. The synthetic provider preview must create only the dedicated Container App and its scoped queue component. Azure what-if can mask both secret rows and the three corresponding references as `*******`. The preview accepts only this exact pattern with the pinned declarations, the two expected secret names and no destinations; any other change fails. Live readback never substitutes placeholders and checks the actual names and references. It checks the three preceding deployments, resource inventories, unbound identities and empty queue on both sides of the preview. Any existing app, component or deployment named `intelliman-prod-direct-standby` stops the install.
2. Check the [private PROD inputs](deployment-inputs.md#production-preview-access) against the approved rollout inventory. Verify the target group, environment, deployment revision and prior preview independently. Only after approval, request `install-standby` once with the full approved main SHA as `release_revision`. The job validates the protected inputs, repeats the provider preview with those bindings, rechecks prerequisites and submits one incremental deployment. Azure can briefly run an inert replica even when the requested minimum is zero. After the first create succeeds, the job requests power stop once for only that app and waits until it is stopped and the replica list is empty. Keep the deployment history.
3. On any uncertainty, use only `inspect-standby` with an empty release revision. Never replay the write. ARM export spells the seven pinned parameter types as `String`, `Array`, `SecureString` or `SecureObject`, spells the nested destination array item type as `String`, and omits Bicep's standalone `_generator` metadata. Readback accepts only those observed formatting differences. The pinned archive still includes the original compiler metadata, and every other template field, security type, constraint, default and resource must match. Require two stable reads of the exact deployment, sender, component and single ready revision. Both desired and active templates must match the reviewed image, supervisor, storage and identity. There must be no destination references or secrets. Compare both assigned identity IDs against the hosting identity. Check the app reports power `Stopped` and the [revision details](https://learn.microsoft.com/en-us/rest/api/resource-manager/containerapps/container-apps-revisions/get-revision?view=rest-resource-manager-containerapps-2025-07-01) and revision list show `Provisioned`, no provisioning error, `Stopped` and either `Healthy` or `None`. Azure's logical `active` revision flag is retained while the app is power-stopped. This read-only operation never stops, starts or redeploys anything. Require zero replicas, disabled runtime, disabled dispatch, no ingress, no Dapr activation and no scale rule.
4. Record the run and image digest without private values. An unsuccessful or incomplete readback requires private reconciliation. The checks verify secret references. Their contents require private verification. Verify account ownership, mount access, runtime permissions and end-to-end delivery separately under the release plan.

## Model the first production pairing

Use `--include-prod-pairing` separately for `intelliman` in PROD, West US 2. This offline export is outside the standby package and has no deployment workflow. It pins the same release image as standby. Verification compares the compiled templates and permits only the additional `bootstrap` mode, disabled consumption, the minimum replica count and the supervisor mode to differ, apart from the generated hash.

The default `standby` stays at zero. Only an explicit `bootstrap` requests one replica. Neither mode enables ingress, Dapr consumption, queue scaling or sending. Keep both destination inputs empty for first pairing. The sender's new account can only enumerate its actual groups after linking; do not invent a private group address to get the QR. Before any future use, obtain the production release decision and separate operator authorization for a new account. Verify the dedicated PROD mount, exclusive ownership and zero replicas of any previous revision. Never use the TEST share or re-pair an existing account.

The [private operator connection](direct-dispatch.md#operator-access) can initiate setup. Keep the QR and credentials private. The supervisor requires an empty share before claiming it, then checks that only its claim is present before creating the session directory. After the child starts, it checks for an empty session directory again immediately before requesting a new session. An existing session, abandoned claim or interrupted setup stops first pairing. Preserve the contents and reconcile privately. Never clear the directory to repeat an attempt. After pairing, return to standby and verify zero replicas before switching revisions. Inspect a reconciled existing configuration in `operator` mode.

### Validate first-pairing inputs offline

Before requesting any PROD worker operation, check the separate compiled pairing model against the exact pinned standby package and the private selection. Use the verified standby ARM JSON as the first argument and the separately exported PROD pairing ARM JSON as the second. Use the owner-approved configuration version as the third. Supply the private ARM input JSON only through stdin.

```sh
python3 -B -E -s scripts/ci/check_prod_pairing.py \
  /private/verification/intelliman-standby.json \
  /private/verification/intelliman-pairing.json prod-pairing-version \
  < /private/inputs/pairing-parameters.json
```

This checks the exact tested image, unbound `bootstrap` mode with both `destinationAliases: []` and `destinationGroups: {}`, and the absence of queue consumption and ingress changes in the model. The release image must include the operator-only unbound-host support; the older previously pinned worker image is not proof of it. Select actual receiving aliases and bind a separately verified worker configuration after the account is linked. The output contains the image and template digests, not keys, account identifiers or group addresses. It makes no Azure or WhatsApp request and does not prove any group is safe or selected. The existing operator must still confirm the account and the destination privately before an authorized pilot. Do not pass a TEST account or copy TEST keys into PROD.

## Remove TEST ingress before the first deployment

Use the [TEST services workflow](../../.github/workflows/azure-test-services.yml) on protected main for these steps. Leave the queue run blank. Keep the operator browser closed. The [resolver check](../../scripts/ci/azure_resolver.py) uses management reads without waking the application or opening the session store.

1. Run `inspect-resolver`. It checks the dedicated account and share, the original resolver image, supervisor, secret references and the template of the active revision. It reports ingress and the replica count. A successful inspection can still show an attached endpoint or one replica. Wait for automatic scale-down before a change.
2. Review the completed [account trial](apphost.md#verify-the-published-waha-client-with-sender-a) and the [Direct foundation evidence](direct-storage.md#verified-test-image). Confirm [TEST access](deployment-inputs.md#inspect-access-before-the-first-direct-cutover), including actual workload access. For an authorized switch, choose `detach-resolver` once. Both [#12](https://github.com/niobium-nz/intelliman/issues/12) and [#13](https://github.com/niobium-nz/intelliman/issues/13) must be completed on GitHub. The job checks the published image, all three plans, scoped grants and federation, the paused consumers and empty queues. It checks current main and the idle attached resolver again before requesting only the removal of ingress.
3. Run `inspect-resolver` independently after the change. Require **ingress absent** and **Replicas 0**. A failed or interrupted change requires the same read-only inspection. Never repeat the write to find out whether it worked. Before replacing the detached resolver, repeat the [read-only access inventory](deployment-inputs.md#inspect-access-before-the-first-direct-cutover). Require absent ingress, zero replicas and `MATCHED` in that run too. Keep the worker undeployed if any result is unclear.
4. To cancel before replacing the resolver, verify that the original resolver is detached and idle. The existing `restore-offline-worker` operation restores the resolver's HTTPS endpoint with the queue run blank. Check for attached ingress and zero replicas again. This recovery applies only to the original resolver. It cannot roll back an installed Direct worker.

Neither resolver operation installs a worker, starts a session, changes permissions or publishes a command.

Removing ingress can briefly leave one live replica during the provider's scale-down window. The detachment job waits up to 12 minutes for stable zero readback without replaying the update. This allows for both documented Azure scale-down windows. If it stops before verification, use the read-only inspection to reconcile the actual ingress and replica count before taking another action.

## Check real inputs offline

Use the [local validator](../../scripts/ci/check_worker_parameters.py) on the private deployment host. Supply the desired mode, independently verified image reference and matching Edge configuration version. Feed a private JSON object through standard input. It must contain exactly the seven [worker template](../../src/Intelliman.AppHost/DirectWorker.bicep) parameters listed below. Use a single `value` field per entry, as in `{"mode":{"value":"standby"}}`. Supply no outer template envelope. Keep the input below 64 KiB and out of logs, command arguments, CI and source control.

- Set `mode`, `serverDigest` and `configurationVersion` to the intended release values.
- Set `destinationAliases` to an ordered array and `destinationGroups` to the exact alias-to-group map. The generated environment keys must remain distinct when compared without regard to case. Avoid double underscores and trailing underscores because the environment provider interprets double underscores as path separators.
- Set independent `guardKey` and `operatorKey` values. Keep the group map and credentials private.

For example, run the following locally with an already protected parameter file. Select standby for the first check. Recheck the exact inputs whenever the mode or bindings change.

```bash
python3 -I -B scripts/ci/check_worker_parameters.py standby "$SERVER_IMAGE" "$CONFIGURATION_VERSION" < "$PRIVATE_PARAMETERS"
```

This checks structure and agreement with the supplied release references. Verify the destination, intended members, administrator control and posting rights separately. Nothing is saved, signed in or sent by this check.

## Rehearse the original TEST destination handoff

[IM-110 (#16)](https://github.com/niobium-nz/intelliman/issues/16) needs the private group address for one Direct destination alias. The original Sender A file identifies a selection without recording the address. Keep the original file on the operator Mac. Never paste it into chat, upload it to a workflow or enter it as a GitHub secret.

Use the following commands from the repository root. Both use synthetic fixtures only.

```bash
node --test scripts/direct/test-selection.cjs
node scripts/direct/rehearse-selection.cjs --github-no-store
```

The first command runs offline. The second uses the signed-in [GitHub CLI](https://cli.github.com/manual/gh_secret_set) to read the public key for this repository's `test` environment. It feeds a single synthetic map through standard input to `gh secret set` with `--no-store`, checks the encrypted response in memory and discards it. It accepts no destination, file, repository or environment arguments. Success proves that the synthetic map reached the encryption step. It leaves `DESTINATION_GROUPS` unchanged.

The [transfer library](../../scripts/direct/selection.cjs) separates the Mac from the existing [Sender A inventory](../../scripts/poc/sender-destinations.cjs). Its host must authenticate the operator, issue a fresh private grant, verify exclusive sender ownership and restrict the reader to the fixed inventory GETs. The original selection by itself grants no access.

1. The Mac derives a one-use lookup proof bound to a fresh public key. The sender checks for one unambiguous eligible match and records a private snapshot. The operator compares only the verified name, member count and creation date when available.
2. In a live window the operator must compare Group Info on the receiving phone, check every member, confirm control of two administrators and verify Sender A can post. The rehearsal simulates this decision. The initial lookup has its own ten-minute limit. The sender gives the operator ten minutes from preview creation. The Mac also expires its copy ten minutes after verification. Each side checks elapsed time and wall time independently. Expiry on either clock, a backward jump, an invalid reading or a missing or declined decision ends the attempt.
3. The sender consumes the decision before reading the inventory again. A changed sender, group, title, restrictions, administrators, membership or creation date stops release. The sender encrypts the result for this Mac using [Node RSA-OAEP with SHA-256](https://nodejs.org/api/crypto.html#cryptopublicencryptkey-buffer). The Mac verifies the response against the preview and hands one alias map to its private consumer at most once. Treat a consumer failure as uncertain and reconcile privately before any further action.

This rehearsal adds no operator route, file reader or secret writer. Use the [separate private TEST transfer](selection-transfer.md) with the authenticated sender and verified linked account before detaching the old resolver. Keep private proofs, group information, keys and responses out of logs and artifacts. The rehearsal cannot start a session, change membership or authorize delivery.

## Install and verify the first TEST standby

Use the [routing settings and reference generator](routing-configuration.md#routing-revision-and-destination-references).
Previous environment names remain migration fallbacks. The format change does
not rename an already installed secret or change a recipient.

[IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) adds two manual operations to the [TEST services workflow](../../.github/workflows/azure-test-services.yml). Both use the reviewed Server release and the compiled TEST worker model. Use protected main and leave the queue run blank. Keep Edge publishers paused. Neither operation starts a session or publishes a command.

Use the normal protected `main` workflow after the independent PR review and required CI. The temporary direct-push TEST candidate input is retired (#199); it cannot be used for inspection, detach, install, refresh or rollback. The native TEST environment, immutable image/release, existing first-attempt and scoped account/standby checks remain. The shared TEST service job checks actual current GitHub main protection and exact checkout/source SHA using a read-only branch request before obtaining any Azure OIDC token. The resolver and standby entrypoints also refuse an unprotected source before contacting Azure; before a write they independently recheck the current protected main SHA and existing closed account/foundation evidence. A previous source or unknown outcome is reconciled read-only through the appropriate protected workflow, not by relaxing source protection. No live operation is implied by this source change.

**Before installation** run `inspect-standby`. With no deployment history it checks the original resolver, both queues and both previous consumers. `NOT INSTALLED` confirms the old state only. The check accepts attached or detached ingress and requires zero replicas. It needs no destination addresses or operator keys. Deployment history alone cannot resolve an interrupted request.

**Prepare the TEST environment** only for an authorized cutover. Verify the exact private inputs offline and confirm the member list, posting rights, intended destinations and administrator control privately. Use nonidentifying aliases. The following settings belong only in the protected GitHub `test` environment.

| Name | Kind | Purpose |
| --- | --- | --- |
| `ROUTING_REVISION` | Variable | Exact configuration version shared with Edge |
| `ROUTING_REFERENCES` | Generated variable | Exact revision and ordered destination alias inventory, produced without the group addresses |
| `DESTINATION_GROUPS` | Secret | Private JSON object mapping each alias to its approved group address |
| `SENDER_GUARD_KEY` and `SENDER_OPERATOR_KEY` | Separate secrets | Independent credentials validated against the worker contract |
| `EDGE_FEDERATION` | Secret | The reviewed [two-workload issuer bindings](deployment-inputs.md#inspect-access-before-the-first-direct-cutover) |

Never upload an operator destination file or ARM parameter file. The [deployment helper](../../scripts/ci/azure_direct_standby.py) constructs the private parameters only inside the install step. It takes the digest from the checked release and fixes mode to `standby`. The group map and both keys use [secure ARM parameters](https://learn.microsoft.com/en-us/azure/azure-resource-manager/templates/parameters#secure-parameters). Keep diagnostics and deployment history private.

1. Require successful main verification, the approved deployment window, actual workload access, completed account and foundation checks, and the [detachment checks](#remove-test-ingress-before-the-first-deployment). Confirm absent ingress, zero replicas and a fresh `MATCHED` access result. Stop if any check is incomplete.
2. Run `install-standby` **once**. It verifies protected main, the detached resolver, both Edge trusts, the scoped grants and the existing Dapr component. It checks the actual proposed settings using provider validation and what-if, repeats the checks and submits one incremental deployment named `intelliman-test-direct-standby`. A previous attempt under that name blocks installation. The helper makes one direct [ARM deployment request](https://learn.microsoft.com/en-us/rest/api/resources/deployments/create-or-update?view=rest-resources-2025-04-01) without redirects or retries. Only HTTP 201 permits [read-only polling](https://learn.microsoft.com/en-us/rest/api/resources/deployments/get?view=rest-resources-2025-04-01) of that deployment. Treat HTTP 200 (update), a lost response or a timeout as uncertain. The only planned changes are the existing sender app and its scoped Dapr component.
3. Independently run `inspect-standby`. For a successful deployment it checks the desired application and active revision against the release, identity, storage endpoint, mounted share, ordered alias references and supervisor. It requires the intended ready revision, no replicas or draining revisions, no ingress, no Dapr activation or queue rule, and both queues empty. A standby can be Running at zero or explicitly Stopped at zero. It never retrieves secret values. [Standby deliberately has no activation source](https://learn.microsoft.com/en-us/azure/container-apps/scale-app).
4. If installation or readback is uncertain, keep publishers stopped. Use only the inspection and private [deployment history](https://learn.microsoft.com/en-us/azure/azure-resource-manager/templates/deployment-history) to reconcile. Do not rerun installation, delete its history, start another owner or use the old resolver restore operation after replacement. Preserve the sender share and credentials.

If Azure retains a replica on the **original detached resolver** after the scale-down window, do not detach again or start the old app just to wait for zero. Stop only that app after confirming the original template, no ingress or queue scaler, empty TEST queues and stopped legacy consumers. Confirm zero actual replicas and no deployment attempt. `inspect-standby` and the first install then admit the exact stopped, detached resolver. The install repeats the normal access and deployment checks. It never starts an already stopped standby. If Azure keeps one replica on the new standby, the same run rechecks the exact inert desired and ready templates, the queues and deployment history, then requests power down once. Read back zero independently. An unclear outcome requires inspection, not another install or power request. This applies only to inert TEST and never stops a paired operator, an active worker or PROD.

The first install replaces the original resolver configuration. A successful standby check establishes neither a working WhatsApp session nor delivery. Operator activation, queue consumption, real TEST messages and the production pilot remain separate.

## Refresh an already-stopped TEST standby

Run the protected TEST services workflow with `operation=refresh-standby` only after the new published image is pinned and verification passes on main. Leave the queue run empty. This operation uses the preceding image recorded in main history, and applies only when that exact image is the verified installed standby, stopped with no replicas or queued work. Do not rerun the first installation to upgrade an existing sender.

The refresh submits one image-only update to the existing Dispatcher container and gives it a deterministic revision name. It retains the supervisor, private settings, storage, identity, networking and inactive scale configuration. It does not enable a worker or operator, publish to a queue, start WhatsApp, or touch PROD. Require the new exact revision to be stopped at zero. Compare the before and after revision records, not the app-level representations, which add provider defaults. The checker permits only the refresh name derived from the reviewed TEST image; ordinary mode changes clear that suffix. If Azure does not confirm the result, inspect the app and queues before deciding what to do; do not repeat the update or assume the old image is still active.

### Roll back a stopped TEST standby to a previously installed image

The ordinary refresh deliberately refuses to reuse a revision name. Do not re-enable an old revision, remove revision history or repin an old digest against newer Server source. To roll back after a confirmed image refresh, keep publishers paused, reconcile pending delivery, and verify the installed TEST sender stopped at zero with both queues empty. Prepare a separate, verified protected-main commit that restores the previous release record, its matching Server build inputs and the corresponding package lockfiles. Keep the current release tooling and private TEST configuration. The normal release gate must still match the published image to the source. Test the code and image before dispatch.

Run `rollback-standby` once from that protected main commit, with no queue run or temporary SHA. It requires the saved destination image's former deterministic TEST revision to still exist, inactive at zero replicas and with the exact verified image. The workflow does not restore that revision's settings. Instead it uses the current stopped template, changes only the image and creates a new revision named for this image transition. It retains the current identities, secrets, share, destinations and inactive scale policy. A previous attempt at this same transition is not repeated even if the provider response was uncertain. Run `inspect-standby` for independent readback; never start a worker to verify rollback. This procedure is only for the TEST sender and does not establish that the older program can handle newly encountered provider data.

## Change the installed TEST mode

Use the [TEST services workflow](../../.github/workflows/azure-test-services.yml) on verified, protected main with the queue run blank. Use one operation per fresh run. Keep Edge publishers and other writers paused for the entire change. Never go directly from operator to worker or worker to operator. Verify standby between them.

| Operation | Required state | Result to verify |
| --- | --- | --- |
| `inspect-direct-mode` | No cutover yet, or an installed idle worker, standby or ready operator | Read-only. Before installation, verifies the original resolver at zero. After installation, reports the mode and replica count. |
| `open-operator-mode` | Verified standby at zero | One private replica with both containers ready. No Dapr subscription, scaler or send permission in the supervisor. |
| `close-operator-mode` | One ready operator with private work finished | Standby at zero. No ingress or activation source. |
| `enable-worker-mode` | Verified standby at zero and an approved delivery window | Private worker at zero with Dapr and the managed identity scaler on `dispatchpostcommand`. A queued command can now wake the sender and deliver a post. |
| `disable-worker-mode` | Drained worker at zero | Standby at zero with Dapr and the queue rule removed. |

1. Run `inspect-direct-mode` independently before and after each change. Require the expected result each time. `NOT INSTALLED` means stop and use the [first installation procedure](#install-and-verify-the-first-test-standby). An inspection checks management state. It does not establish access, WhatsApp ownership, account health or delivery.
2. Open the operator only for an authorized private check. Use the [status command](direct-dispatch.md#check-an-existing-private-operator-replica) inside the verified replica. A status request can start the existing session. Stop on a pairing prompt, an unexpected account or uncertain ownership. Close the operator after the check and confirm the old revision drained.
3. Before enabling the worker, verify the sender, intended routes, configuration version, exact authorized posts, group members, posting rights and control of at least two administrators privately. Verify actual workload access separately. Keep publishers paused until the worker verification and independent inspection pass. Only release the approved work. Never reuse an expired decision.
4. To stop, pause publishing, reconcile pending and in-flight deliveries privately and wait for both queues to empty and the worker to scale to zero. Disable the worker and inspect standby. Preserve the sender share and queue. Do not clear a claim, force a replica to stop or start another owner to resolve an uncertain send.

The [mode helper](../../scripts/ci/azure_direct_mode.py) checks the successful first installation, pinned release, active and desired templates, mounted share, secret references, stopped legacy consumers, empty queues and [replicas](https://learn.microsoft.com/en-us/rest/api/resource-manager/containerapps/container-apps-revision-replicas/list-replicas?view=rest-resource-manager-containerapps-2025-07-01). Opening the operator and enabling the worker also require both Edge trusts and the scoped access inventory before and after the change. Returning to standby still works if those permissions drift. The helper takes no destination addresses or operator keys.

Both templates must allow the supervisor the reviewed [30 seconds for shutdown](https://learn.microsoft.com/en-us/rest/api/resource-manager/containerapps/container-apps/update?view=rest-resource-manager-containerapps-2025-07-01#template) and keep the sender share free of custom mount options. The workflow rejects API logging and enabled [Dapr health probes](https://docs.dapr.io/operations/resiliency/health-checks/app-health/). A probe left in a nested setting can suspend the queue subscription.

The helper issues one [Container Apps PATCH](https://learn.microsoft.com/en-us/rest/api/resource-manager/containerapps/container-apps/update?view=rest-resource-manager-containerapps-2025-07-01). It includes the existing region, the containers with the same release and secret references, the scale changes and, for worker transitions, the Dapr change. It supplies `If-Match` when an ETag is present. Repeated reads cannot exclude a concurrent write. HTTP 200 or 202 only permits polling for a new ready [revision](https://learn.microsoft.com/en-us/azure/container-apps/revisions) and a full readback. When leaving a stopped standby, the same authorized transition rechecks both templates, no other replicas, isolation, access and release before restoring power once to the **new** operator or worker revision, only if Azure did not already start it. When returning to an inert standby, it can stop an unwanted replica only after verifying the new template and empty queues. If the response, access or readback is uncertain, keep publishers paused and use **only** `inspect-direct-mode` to reconcile. Do not rerun the change, publish a test command or automatically roll back.

The read-only readiness wait checks both the revision summary and its replica list. The operator must report both containers ready; an idle worker must report zero in both places. Azure's [default scale-to-zero cooldown](https://learn.microsoft.com/azure/container-apps/scale-app#scale-behavior) is five minutes, so the worker gets up to 84 five-second polls (seven minutes of waits plus read time). Other modes keep the original 60-poll limit. These are inspection waits, not additional writes or sends.

## Activation boundary

Keep the Dapr callback private. An empty queue does not prove delivery. Live TEST activation, protected environment bindings, deployment grants, real workload verification and the production pilot require separate evidence. A rollback needs a reviewed image and matching configuration with delivery disabled until reconciled.
