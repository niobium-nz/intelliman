# Direct worker model and release checks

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
python3 -I -B scripts/ci/check_direct_model.py "$root"
```

The export rejects the preprocessing and PoC switches. Each environment gets its own Basic namespace and `dispatchpostcommand` definition, private media container, scoped Dapr component and supervisor bundle. Use the compiled deployment definitions for inspection. The script checks the generated resources and the exact embedded supervisor bytes. It does not apply them.

## Check one release image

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

TEST uses the existing `im102-sender` registration. Leave it and the original NOWEB data in place. The PROD model expects a separate `direct-sender-prod` registration on the PROD environment. Provision and verify that binding as part of the production infrastructure bootstrap before applying the worker. No production resources have been verified by the TEST checks.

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

## Remove TEST ingress before the first deployment

Use the [TEST services workflow](../../.github/workflows/azure-test-services.yml) on protected main for these steps. Leave the queue run blank. Keep the operator browser closed. The [resolver check](../../scripts/ci/azure_resolver.py) uses management reads without waking the application or opening the session store.

1. Run `inspect-resolver`. It checks the dedicated account and share, the original resolver image, supervisor, secret references and the template of the active revision. It reports ingress and the replica count. A successful inspection can still show an attached endpoint or one replica. Wait for automatic scale-down before a change.
2. Review the completed [account trial](apphost.md#verify-the-published-waha-client-with-sender-a) and the [Direct foundation evidence](direct-storage.md#verified-test-image). Confirm [TEST access](deployment-inputs.md#inspect-access-before-the-first-direct-cutover), including actual workload access. For an authorized switch, choose `detach-resolver` once. Both [#12](https://github.com/niobium-nz/intelliman/issues/12) and [#13](https://github.com/niobium-nz/intelliman/issues/13) must be completed on GitHub. The job checks the published image, all three plans, scoped grants and federation, the paused consumers and empty queues. It checks current main and the idle attached resolver again before requesting only the removal of ingress.
3. Run `inspect-resolver` independently after the change. Require **ingress absent** and **Replicas 0**. A failed or interrupted change requires the same read-only inspection. Never repeat the write to find out whether it worked. Before replacing the detached resolver, repeat the [read-only access inventory](deployment-inputs.md#inspect-access-before-the-first-direct-cutover). Require absent ingress, zero replicas and `MATCHED` in that run too. Keep the worker undeployed if any result is unclear.
4. To cancel before replacing the resolver, verify that the original resolver is detached and idle. The existing `restore-offline-worker` operation restores the resolver's HTTPS endpoint with the queue run blank. Check for attached ingress and zero replicas again. This recovery applies only to the original resolver. It cannot roll back an installed Direct worker.

Neither resolver operation installs a worker, starts a session, changes permissions or publishes a command.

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

## Install and verify the first TEST standby

[IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) adds two manual operations to the [TEST services workflow](../../.github/workflows/azure-test-services.yml). Both use the reviewed Server release and the compiled TEST worker model. Use protected main and leave the queue run blank. Keep Edge publishers paused. Neither operation starts a session or publishes a command.

**Before installation** run `inspect-standby`. With no deployment history it checks the original resolver, both queues and both previous consumers. `NOT INSTALLED` confirms the old state only. The check accepts attached or detached ingress and requires zero replicas. It needs no destination addresses or operator keys. Deployment history alone cannot resolve an interrupted request.

**Prepare the TEST environment** only for an authorized cutover. Verify the exact private inputs offline and confirm the member list, posting rights, intended destinations and administrator control privately. Use nonidentifying aliases. The following settings belong only in the protected GitHub `test` environment.

| Name | Kind | Purpose |
| --- | --- | --- |
| `DIRECT_CONFIGURATION_VERSION` | Variable | Exact configuration version shared with Edge |
| `DIRECT_DESTINATION_ALIASES` | Variable | Ordered JSON array of logical destination IDs |
| `DIRECT_DESTINATION_GROUPS` | Secret | Private JSON object mapping each alias to its approved group address |
| `DIRECT_GUARD_KEY` and `DIRECT_OPERATOR_KEY` | Separate secrets | Independent credentials validated against the worker contract |
| `EDGE_FEDERATION` | Secret | The reviewed [two-workload issuer bindings](deployment-inputs.md#inspect-access-before-the-first-direct-cutover) |

Never upload an operator destination file or ARM parameter file. The [deployment helper](../../scripts/ci/azure_direct_standby.py) constructs the private parameters only inside the install step. It takes the digest from the checked release and fixes mode to `standby`. The group map and both keys use [secure ARM parameters](https://learn.microsoft.com/en-us/azure/azure-resource-manager/templates/parameters#secure-parameters). Keep diagnostics and deployment history private.

1. Require successful main verification, the approved deployment window, actual workload access, completed account and foundation checks, and the [detachment checks](#remove-test-ingress-before-the-first-deployment). Confirm absent ingress, zero replicas and a fresh `MATCHED` access result. Stop if any check is incomplete.
2. Run `install-standby` **once**. It verifies protected main, the detached resolver, both Edge trusts, the scoped grants and the existing Dapr component. It checks the actual proposed settings using provider validation and what-if, repeats the checks and submits one incremental deployment named `intelliman-test-direct-standby`. A previous attempt under that name blocks installation. The helper makes one direct [ARM deployment request](https://learn.microsoft.com/en-us/rest/api/resources/deployments/create-or-update?view=rest-resources-2025-04-01) without redirects or retries. Only HTTP 201 permits [read-only polling](https://learn.microsoft.com/en-us/rest/api/resources/deployments/get?view=rest-resources-2025-04-01) of that deployment. Treat HTTP 200 (update), a lost response or a timeout as uncertain. The only planned changes are the existing sender app and its scoped Dapr component.
3. Independently run `inspect-standby`. For a successful deployment it checks the desired application and active revision against the release, identity, storage endpoint, mounted share, ordered alias references and supervisor. It requires one active revision, no replicas or draining revisions, no ingress, no Dapr activation or queue rule, and both queues empty. It never retrieves secret values. [Standby deliberately has no activation source](https://learn.microsoft.com/en-us/azure/container-apps/scale-app).
4. If installation or readback is uncertain, keep publishers stopped. Use only the inspection and private [deployment history](https://learn.microsoft.com/en-us/azure/azure-resource-manager/templates/deployment-history) to reconcile. Do not rerun installation, delete its history, start another owner or use the old resolver restore operation after replacement. Preserve the sender share and credentials.

The first install replaces the original resolver configuration. A successful standby check establishes neither a working WhatsApp session nor delivery. Operator activation, queue consumption, real TEST messages and the production pilot remain separate.

## Activation boundary

Standby is the default. It has no ingress, subscription, queue rule or minimum replica. Operator mode requests one private replica and keeps consumption disabled. Use protected local session access inside the replica. Worker mode enables private Dapr and queue activation from zero with one nominal replica, the reviewed supervisor and the shared key. Keep the Dapr callback inaccessible through HTTP ingress and external proxies. Check health, storage, queue state and ownership separately. An empty queue does not establish a successful send.

For a stop, pause the intended Edge publisher, inspect pending and in-flight work privately and return the dedicated sender to standby after safe drain. Verify zero replicas and no competing owners before changing revisions. Keep the auth volume, application data and queue intact. Investigate uncertain sends privately. A rollback uses the previous verified image and its matching configuration with delivery disabled until reconciled.

Operator and worker activation, protected environment bindings, deployment grants, live TEST verification and the production release decision remain open. Neither the template nor the offline CI check is a pilot release.
