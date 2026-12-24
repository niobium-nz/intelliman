# #26 coordinated one-shot management runbook (source-only, NOT executed)

Keep runtime pin `98a56b0ebbae2a4775deabe4314bb3c6357fb493` and static model head `3e0404e4e077648c978f3e55bf32cce9df0f6f54` frozen. Compiled JSON SHA256 `8272bd851aeb10590fa7affaab3d7b9f9000e86fbd9efbab728e2a68e551f41f` and startup `021dad6284d87b119b6d6c2353f236739e55385918b35238f5eab52a542b593f`. [Fixture source/model](../README.md) or the exact remote draft. All instructions below are future runbook, not performed. Await #23 terminal scheduled test, verified complete cleanup, and parent coordination; no #31 overlap. Mac only for briefly reusing authorized administrative context, cloud otherwise; no physical Linux. No actual Azure read/write, data query, provider or paid call performed in this preparation.

## 1. Before write: exact context, public asset and capacity

Use private disposable working directory and exact compiled JSON, `collect-management.py`, `verify-management.py`. Compare SHA256 of template with above. `python3 verify-management.py model job.compiled.json` and `... selftest ...`; source-only tests passed. Explicit expected TEST subscription and tenant from private prior authorized management context; compare with `az account show --query '{id:id,tenantId:tenantId,state:state}'`. Do not change defaults or choose another subscription. Set `SUB` and `TENANT` only after exact independent check. Verify provider registration states read-only (`az provider show --namespace ... --query registrationState` for Microsoft.App, Microsoft.Storage, Microsoft.ServiceBus, Microsoft.ManagedIdentity, Microsoft.Authorization); no provider registration or permission changes outside fixture.

Current immutable Dapr v1.19.3 official release expanded assets confirms `daprd_linux_amd64-stablecomponents.tar.gz`, 39 MB, archive SHA256 `9ed36fcfae7af236d8a1a2903f53008cf88f50781669d72877882478e1feceb6` ([official asset list](https://github.com/dapr/dapr/releases/expanded_assets/v1.19.3)). Prior actual #22 run and fixture startup check extracted binary SHA256 `a568d820d42c80964759af9857a40549e2f573aaab4db53a71c9a25b12f05a35`; no download/run in this preparation. Official MCR immutable SDK manifest and config independently verified at 18:02 UTC during prior #24 notice trial: digest `cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17`, config digest `e57cb344eee8f79f4c10201e8cc50651ab7877d1986378c200127e07ca30b229`, Linux amd64 SDK 10.0.405. Fresh cloud anonymous MCR check timed out; repeat exact anonymous registry reads on authorized management Mac before actual trial. Do not substitute image or Dapr version.

```bash
curl -fsS --max-time 25 -H 'Accept: application/vnd.docker.distribution.manifest.v2+json' 'https://mcr.microsoft.com/v2/dotnet/sdk/manifests/sha256:cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17' -o mcr-manifest.json
curl -fsSL --proto '=https' --proto-redir '=https' --max-time 25 'https://mcr.microsoft.com/v2/dotnet/sdk/blobs/sha256:e57cb344eee8f79f4c10201e8cc50651ab7877d1986378c200127e07ca30b229' -o mcr-config.json
shasum -a 256 mcr-manifest.json mcr-config.json
# Require exact digests above; manifest config digest matches, config architecture=amd64, os=linux, Env includes SDK10.0.405.
```

Capacity: `az containerapp env list-usages -g rg-intelliman-test -n intelliman-aca-test -o json` ([official quotas](https://learn.microsoft.com/en-us/azure/container-apps/quotas)); if CLI unavailable, read exact ARM managed environment `/usages?api-version=2025-01-01` GET. Require at least 2 available Consumption cores and a single new manual job/replica supported. Do not request increased quota. `az servicebus namespace list --query '[].{location:location,sku:sku.name}' -o json` normalize region, confirm less than 1000 current namespaces in exact region/subscription ([official Service Bus quotas](https://learn.microsoft.com/en-us/azure/service-bus-messaging/service-bus-quotas)). New Basic only, 2 canonical queue children, each configured 1024MB / 30min TTL / 1min lock / maxDelivery3; own text events under 256KiB cap. Zero current queue data reads. Existing StorageV2 Standard_LRS shared-key disabled, check public network policies read-only; `az monitor metrics list --resource <exact selected storage account ID> --metric UsedCapacity --interval PT1H --aggregation Average -o json` verify aggregate capacity headroom, no actual entity/blob reads ([Storage capacity targets](https://learn.microsoft.com/en-us/azure/storage/common/scalability-targets-standard-account), [metrics](https://learn.microsoft.com/en-us/azure/azure-monitor/reference/supported-metrics/microsoft-storage-storageaccounts-metrics)). Fixture 4 tiny text payload blobs, 4 Table rows, no media. If quota/metrics access unavailable or policy differs, report before write; no broad data grant or network-policy modifications.

## 2. Baseline, What-if exact only-Create, absence

Private working directory permissions 0700, no secret output. Capture group baseline only, including five stopped existing apps, original queue counts via ARM, existing role IDs/scopes/principals, old jobs, storage/ACA config, existing Basic namespace; any unexpected fixture residue or other active trial stop. `collect-management.py` is read-only and refuses account mismatch. It does not read actual messages, tables, blobs, keys/credentials, or secrets.

```bash
python3 collect-management.py baseline --subscription "$SUB" --tenant "$TENANT" --out baseline.json
nonce=$(openssl rand -hex 8); test ${#nonce} = 16; printf '%s' "$nonce" > nonce
az deployment group what-if -g rg-intelliman-test -n "im126-$nonce" --template-file job.compiled.json --parameters nonce="$nonce" --mode Incremental --result-format FullResourcePayloads --no-pretty-print -o json > whatif.json
python3 verify-management.py plan job.compiled.json whatif.json --subscription "$SUB" --tenant "$TENANT" --nonce "$nonce" --out plan.json
python3 collect-management.py absent --plan plan.json --out precreate-absence.json
```

Require exactly 25 Create, no Modify/Delete/Unsupported (Ignore/NoChange only original objects), exact 11 non-RBAC IDs and 14 scope/role/principal-reference tuples: Edge 3 roles (input queue Sender, input table Contributor, private container Contributor); Worker 6 (input queue Receiver/output queue Sender, input/result/dispatch Table Contributor, private container Contributor); Dispatcher 5 (output queue Receiver, input/result/dispatch Table Reader, private container Reader). No grant on whole namespace/storage account/RG/subscription. All 25 exact ARM IDs confirmed absent, never interpret authorization errors as absence. Role scope definition current independently via `az role definition list --name <exact role>`; confirm correct IDs/actions (see model). No admin data role added. Status after #23 cleanup and #31 coordination is required before the deployment gate.

## 3. Authorized deployment then independent readback (future, gated)

After parent coordinates actual slot and all read-only gates pass, one incremental deployment only. Persist exact outputs and check against plan; if command result ambiguous read management state, never retry a create blindly. If partial creation, identify exact owned IDs only and remove those after terminal state. `collect-management.py before` validates each 11 resource raw ARM record, 14 exact grants, effective assignments direct/all/inherited/group; captures deployment outputs and confirms exact plan IDs; original projections compare excluding only recorded fixture IDs. `verify-management.py before` validates image/script pins, manifest, IDs, exact one container, three Main identities, Manual one parallel/one completion retry0 timeout1200, no env/secrets/volume/other identity/trigger, exact Basic queue initial zero counts. Confirm role propagation before one start. If a shape differs, inspect raw management evidence independently and update verifier only with precise documented shape correction; never weaken scope or rerun uncertain operation.

```bash
az deployment group create -g rg-intelliman-test -n "im126-$nonce" --template-file job.compiled.json --parameters nonce="$nonce" --mode Incremental --query '{state:properties.provisioningState,outputs:properties.outputs}' -o json > deployment.json
python3 collect-management.py before --plan plan.json --baseline baseline.json --out before.json
python3 verify-management.py before plan.json before.json
```

## 4. Exactly one manual execution, no retry/overrides

Retain single private start marker, recheck account/nonce/empty execution list; one `az containerapp job start` only. If transport result unknown, read execution list, no retry. Bound monitor to configured 1200s plus small ARM lag, stop exact execution if still running past bound using documented `az containerapp job stop -g ... -n ... --execution ...` after exact ownership and one execution readback. Do not stop any existing job. No real notification/provider/client, real account/recipient, current app or queue.

```bash
test ! -e start-attempted; test "$(az containerapp job execution list -g rg-intelliman-test -n "im126-$nonce" --query 'length(@)' -o tsv)" = 0
date -u +%FT%TZ > start-attempted
az containerapp job start -g rg-intelliman-test -n "im126-$nonce" --query '{name:name,id:id}' -o json > start.json
# poll only this exact job execution, capture exact replica and sanitized console
az containerapp job execution list -g rg-intelliman-test -n "im126-$nonce" --query '[].{name:name,status:properties.status,start:properties.startTime,end:properties.endTime}' -o json
az containerapp job replica list -g rg-intelliman-test -n "im126-$nonce" --execution "$EXECUTION" --query '[].{name:name,phase:properties.runningState}' -o json
az containerapp job logs show -g rg-intelliman-test -n "im126-$nonce" --execution "$EXECUTION" --replica "$REPLICA" --container proof --tail 100 --format text > console-private.txt
```

Retain only sanitized stage evidence/restore/build/PASS/EVIDENCE, no untrusted text, identity values or credentials. Fresh local feed/source manifests and offline/real builds run before actual branch. Job startup `SECONDS<=950` reserves four-minute harness deadline + ten seconds cleanup within 1200s; 2 vCPU /4GiB at most 2400 vCPU-s and 4800 GiB-s configured, plus small ops, 112MB public packages, Dapr39MB, log/transfer. No recurring workload, current offer rates/allowance not verified. Terminal Succeeded, exactly one execution/replica; final ARM counts input active/scheduled/transfer=0, DLQ=1, output all five counters zero. ARM counters may lag: bounded read-only polling of exact fixture queues, no rerun. Actual direct SDK proof requires literal EVIDENCE and PASS recorded once. `collect-management.py after` plus `verify-management.py after` independently validate management status/config/grants/baselines and expected final counts, and only then compare direct in-job SDK proof. No administrator data query: same trusted fixture job direct SDK readback using Dispatcher read-only Table/Blob identity and explicit queue receivers, distinct from product adapter writes. One failed/uncertain run is not acceptance.

```bash
python3 collect-management.py after --plan plan.json --baseline baseline.json --logs console-sanitized.txt --out after.json
python3 verify-management.py after plan.json after.json
```

## 5. Cleanup exact owned scope; independent absence

After terminal status (success or failure), record private exact IDs from verified plan, deployment outputs, resource readback/tag/nonce/role scope/principal. Compare raw owned resources before deletion (job config and attached identities unchanged; namespace sku/tags, exactly two canonical child queues, table/container/identity/role same). Require no foreign additional role/queue or other owner. Delete in order, explicit full recorded IDs from `plan.json` only, API versions exact: job `2025-07-01`, all 14 grant IDs `az role assignment delete --ids <id>`, two queues then namespace `2024-01-01`, 3 Tables `2024-01-01`, private container `2024-01-01`, three identities `2024-11-30`. `az resource delete --ids <exact-id> --api-version <version>` for each. No broad command, wildcard, resource-group/storage/env delete, nor any currently existing role. Capture only deletion receipts, independently verify 404/not-found for all 25 and zero assignments for all three principals. Queue can return ParentResourceNotFound after separately verified namespace removal; auth errors never absence. If cleanup partial, record survivors and stop/report. Do not hide failed execution.

```bash
python3 collect-management.py cleanup --plan plan.json --baseline baseline.json --prestart before.json --out cleanup.json
python3 verify-management.py cleanup plan.json cleanup.json
```

## 6. #26 acceptance distinction and genuine next step

[Issue #26](https://github.com/niobium-nz/intelliman/issues/26) explicitly requires distinct Preprocessor and Dispatcher ACA resources, role identities, queue subscriptions and scaling. The exact application `PreprocessorTest.bicep` statically models separate `intelliman-preprocessor-test` / dedicated UAMI / scoped Dapr component, min0/max1, queue scale and recovery cron hourly 0–15 UTC **when enabled**, default `enableWorker=false`. Existing separate app names previously observed stopped only. Offline typed tests prove gating/profile and mixed Direct route selection and unchanged media references; proposed actual fixture text-only selected-route custody and invalid output rejection. Three fixture MIs on one trusted job prove scoped data access, not runtime process/resource isolation, not managed ACA Dapr receive/queue scaling/cron activation, not live Direct bypass, media-bearing real custody, or actual OpenAI and model quality. Hosted recovery registered in source, removed explicitly in this fixture; virtual lease advance and actual restarted Host/outbox recovery are not real KEDA cron scheduling. No provider call authorized now. After bounded actual storage/queue fixture succeeds, genuine remaining criterion is independent separate deployed signed runtime/app/role/Dapr/scaling/configuration readback and a specifically authorized controlled provider acceptance if required by issue, without implicit live account/group activation. Keep #26 open until actual scope evidence resolves those criteria; do not equate this one fixture to full issue completion.
