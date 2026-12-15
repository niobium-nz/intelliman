# Core PoC decision record

Initial review 14 December 2026, New Zealand · [IM-E10 #1](https://github.com/niobium-nz/intelliman/issues/1) · [IM-104 #10](https://github.com/niobium-nz/intelliman/issues/10)

**No-Go for MVP implementation or release on the available evidence.** F01 passes at its defined scaffold scope. GitHub Actions [provisioned and verified TEST queues and storage](#azure-test-services). The live hosting and WhatsApp checks remain open. The local WAHA and public Facebook experiments below reduce uncertainty but leave mandatory steps open. This is a technical assessment pending release-owner review. No narrower pilot has been approved.

## Results against the [eight required checks](../05_Feature_Development_Plan.md#4-bounded-poc-and-mvp-acceptance)

| Check and issue | Required check | Evidence and remaining work |
| --- | --- | --- |
| F01 · [IM-101 #7](https://github.com/niobium-nz/intelliman/issues/7) | **PASS** at scaffold scope | Release build, disabled-provider isolation, Facebook-only role selection and separate TEST/PROD Basic declarations passed. The [deployment inventory](../development/deployment-inputs.md) records the TEST resources and outstanding runtime, operator and account assignments. Keep #7 open. |
| F02 · [IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) | **NOT EXECUTED** | Pair the Azure-owned sender through authorized QR access. Verify controlled text and an image with caption in the approved TEST group without any Edge session. |
| F03 · IM-102 | **NOT EXECUTED** | Local stopped configuration survived recreation. Still need actual credential and key updates on the proposed share, zero ACA replicas, fresh metadata and a successful send using valid credentials without another scan. |
| F04 · IM-102 | **NOT EXECUTED** | Local runtime exclusion survived C# failure. Demonstrate exclusive authenticated ownership during ACA replacement, loss of storage or ownership, and surviving WAHA. Verify availability of protected status/QR and HTTP readiness during handoff. |
| F05 · [IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) | **NOT EXECUTED** | Both Basic queues are active. Dapr publication, scale from zero and observed WhatsApp delivery still require the joint cold-start test below. |
| F06 · IM-103 | **NOT EXECUTED** | All three roles started locally from the [published image](#published-server-image). Run pass-through Preprocessor and Dispatcher in different Container Apps with distinct identities, configuration and scalers. Stop Edge and consume a supplied command without any Edge RPC. |
| F07 · IM-103 | **NOT EXECUTED** end to end | ScrapeCreators passed the public provider checks below. The configured Edge still needs its own service access, verified Page mapping, normalized content, Blob retrieval and Dapr publication without WAHA. |
| F08 · IM-103 | **NOT EXECUTED** | Use a separate ordinary read-only group member on Podman. Capture actual text and image/caption into the same contract, verify its Blob reference and retain valid auth across local volume reuse. |

No mandatory check produced an observed **FAIL**. An unrun check blocks acceptance. The following subtests passed only within their stated limits.

## Scaffold and infrastructure definitions

Application baseline [706981b](https://github.com/niobium-nz/intelliman/commit/706981b3d040d3c5f61bc30ea3d35307b6f73326) · [main CI](https://github.com/niobium-nz/intelliman/actions/runs/49254171007) · [reproduction](../development/build-and-run.md)

- .NET SDK 10.0.405, Aspire CLI 17.0.1, Niobium.Platform 5.0.94 and Coverlet 10.1.1. Locked restore and Release build passed with zero warnings or errors. Seven policy tests and 89 application tests passed locally. Coverage was 276/280 authored lines (98.57%), at least 97.81% in each module.
- Both offline exports declared `westus2`, Service Bus Basic and only `dispatchpostcommand`. TEST used `intelliman-sb-test` and `intellimanstdtest`. PROD used `intelliman-sb-prod` and `intellimanstdprod`. No topics, sessions, duplicate detection or forwarding. The exported templates do not provision ACA, Dapr, KEDA, WAHA or role assignments.
- The Facebook-only startup test requires no WhatsApp settings. The scaffold reports zero active integrations. No deployment, queue, polling or provider runtime follows from these tests.

### TEST access and template checks on 15 December 2026

The [manual OIDC run](https://github.com/niobium-nz/intelliman/actions/runs/49484007154) on [`ee28935`](https://github.com/niobium-nz/intelliman/commit/ee289354ca8bd9e5be552e691047268991587e6f) read the expected TEST group in `westus2`. The [deployment inventory](../development/deployment-inputs.md#github-actions-access-to-azure-test) records the permission scope.

For F05–F07, the [AppHost export](../development/apphost.md#export-azure-definitions-without-deployment) with `--include-preprocessor` produced both `dispatchpostcommand` and `preprocesspostcommand` in one Basic namespace. Both templates compiled locally with Bicep 0.49.2 using `bicep build <file>.bicep --no-restore`. The compiled definitions disable local Service Bus authentication, Storage shared keys and anonymous Blob access. Network endpoints remain public. The export declares the `intelliman-media` container and reserves names for two application tables without creating those tables.

### Azure TEST services

**PASS for resource provisioning and management checks on 15 December 2026.** [PR #38](https://github.com/niobium-nz/intelliman/pull/38) merged as [`7d5535c`](https://github.com/niobium-nz/intelliman/commit/7d5535ce95cef4449c334b5ab39a1a0a2b44a10f). [Main CI](https://github.com/niobium-nz/intelliman/actions/runs/49493973553) passed 17 policy tests and 89 application tests with 98.57% authored line coverage.

The [provisioning run](https://github.com/niobium-nz/intelliman/actions/runs/49494148013) compiled the pass-through AppHost model, checked both template digests, and validated both templates with Azure before deployment. It created the following resources in `rg-intelliman-test` in `westus2`.

| Resource | Verified by the management API |
| --- | --- |
| `intelliman-sb-test` | Service Bus Basic with local authentication disabled. Both `dispatchpostcommand` and `preprocesspostcommand` were active. |
| `intellimanstdtest` | StorageV2 Standard LRS, HTTPS only, minimum TLS 1.2, anonymous Blob access and shared keys disabled. The `intelliman-media` container was private. |

A separate [validation run](https://github.com/niobium-nz/intelliman/actions/runs/49494580763) on the same commit read both existing services and their children without redeploying. See the [workflow guide](../development/apphost.md#provision-test-poc-services) to reproduce the checks.

Network endpoints remain public. Both runs used the deployment identity for management operations. No application identity sent or received a message or accessed a blob. No application tables, Container Apps, Dapr components, scalers, role assignments or Azure registry were provisioned.

### TEST hosting validation

[PR #42](https://github.com/niobium-nz/intelliman/pull/42) merged as [`674f90a`](https://github.com/niobium-nz/intelliman/commit/674f90af74eaa5a1d359516f990ac9987942a31f). [Main CI](https://github.com/niobium-nz/intelliman/actions/runs/49512258735) passed 22 policy tests and 94 application tests with 98.65% authored line coverage.

On 15 December 2026 the [first provider validation](https://github.com/niobium-nz/intelliman/actions/runs/49512468300) verified both Basic queues and the private media container, then Azure rejected the [hosting model](../development/apphost.md#validate-test-hosting) with `InvalidTemplateDeployment`, `ValidationForResourceFailed` and `InvalidRequestParameterWithDetails`. The public log recorded no field name. The model used the string `none` for its log destination. The next check removes that value to match Azure CLI behavior. No hosting deployment was requested.

### Local Server image

On 15 December 2026 the [local archive build](../development/build-and-run.md#local-linux-image) used the Server sources from [`7d5535c`](https://github.com/niobium-nz/intelliman/commit/7d5535ce95cef4449c334b5ab39a1a0a2b44a10f) with the documentation-only revision `3c63331`. The Linux x64 image used ASP.NET 10.0.16, base digest `sha256:de062816ad71665f1ae3704818c92a0cdd49278c5764658f669ec04e3e3202fc` and local image ID `sha256:bc43b8672c16927864a684c4d8d8439265d4737254adb992efdd779f0e63bada`. The application layer contained DLL, JSON and configuration files. The image ran as UID 1654.

Docker 29.9.2 started the same image three times, once per role, with network isolation, a read-only root, a writable temporary directory and no Linux capabilities. With the TEST profile in Development, each returned HTTP 200 at `/health`, `/alive` and `/scaffold` on loopback port 8080. The reported roles matched Edge, Dispatcher and Preprocessor respectively. Edge had only the Facebook watcher configured. All three reported an empty list of active integrations.

This first test used the local archive only.

### Published Server image

**PASS for public distribution and isolated startup on 15 December 2026.** The [publication run](https://github.com/niobium-nz/intelliman/actions/runs/49507432204) built the Linux AMD64 Server from [`f3298ed`](https://github.com/niobium-nz/intelliman/commit/f3298edda0cb3e745a81ee8a4ad29bda2e15e531) after [main CI](https://github.com/niobium-nz/intelliman/actions/runs/49501706538) passed. The workflow checked all three roles, pushed `poc-f3298edda0cb3e745a81ee8a4ad29bda2e15e531-49507432204-1` to [Docker Hub](https://hub.docker.com/r/niobiumnz/intelliman/tags) and verified an anonymous pull by digest.

On a separate Docker host with an empty credential configuration, the pull downloaded all seven layers. The image ID matched the one checked before publication (`sha256:3a7c9cfd99b78dbda995ce292e05fd3900f70184376912abc88bac710bd26276`). The [role checks](../../scripts/ci/check_image.sh) passed again for Edge, Dispatcher and Preprocessor as UID 1654 with networking disabled.

To repeat the check from the repository root on Linux AMD64 with Docker and jq, use the registry digest below.

```sh
image='docker.io/niobiumnz/intelliman@sha256:6ffa9b505cc5c1a75adefc020dc5d1ef4b783ad3110262385403d6102df0a6d0'
docker pull --platform linux/amd64 "$image"
bash scripts/ci/check_image.sh "$image"
```

This is the scaffold image. Container Apps startup, queue activation from zero, runtime access and live delivery remain unverified. No PROD deployment or live send was performed.

## Local NOWEB experiment

[Harness revision e279619](https://github.com/niobium-nz/intelliman/commit/e27961956e233b17f29706a4606a8c0c507c7d23) · [launcher](../../scripts/poc/waha-local.sh) · [in-container assertions](../../scripts/poc/waha-session.mjs)

WAHA Core 2026.11.1, NOWEB, Linux x64, Node 24.22.3, util-linux flock 2.38.1, Docker 29.9.2. The pinned source is `devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf`. The cloud runner's Docker VFS driver exhausted space unpacking the layered image. We used crane 0.20.6 to export that digest and imported the flattened filesystem with the vendor environment, working directory, entry point and command. Local image ID `sha256:5cb3b1d84584076ab61171e151a1b611fabd9c6c730d70dc37e4ff4a2cd076fb`. Repeat with the original image and actual Azure storage before accepting the topology.

1. Two network-isolated containers used one new local volume mounted only at `/app/.sessions/noweb`. No real accounts, keys or QR codes were used. Both automatic startup settings were disabled. WAHA created and updated a stopped `default` session with `noweb.store.enabled=false`.
2. Configuration appeared at `noweb/default/.waha.session.config.json` under `/app/.sessions`. The database `metadata/waha.sqlite3` and its WAL and SHM files stayed outside the volume. The persistent directory contained no observed SQLite files.
3. The launcher held an advisory file lock across execution of the WAHA process. A replacement exited with the designated conflict code 73. The independent C# Dispatcher served healthy readiness while unpaired. After forcibly terminating this test child, the live vendor process still served the stopped configuration and excluded the replacement again.
4. After the owner stopped, the replacement started and returned the updated stopped configuration. A marker in the first ephemeral metadata directory was absent. The script removed its test containers and volume.

This demonstrates local mutual exclusion and configuration persistence only. No credential writes, authenticated session, network filesystem semantics, fencing after share interruption, QR access or ACA lifecycle were tested. Keep NOWEB as the candidate. There is no measured engine failure justifying a WEBJS switch.

After the Release build, run on Linux with Docker, OpenSSL, curl and GNU timeout. The default uses the pinned vendor image. Only for a verified local import, set `WAHA_POC_LOCAL_IMAGE_ID` to its full image ID. The script creates disposable resources, kills its own local Dispatcher child and never mounts an existing account.

```sh
bash scripts/poc/waha-local.sh
```

## CheckpointNZ public provider experiment

[IM-103 probe](../../scripts/poc/facebook.py) at the same harness revision · [earlier discovery](facebook-public-read.md) · [provider endpoint](https://docs.scrapecreators.com/v1/facebook/profile/posts/)

Select **ScrapeCreatorsPublic** for the remaining F07 test. This choice is provisional until the application's service credentials and publishing path work. Facebook remains required. No personal Facebook login, Page administrator token, Meta Graph or browser session was used. PPCA applies only if a later decision selects Graph.

| Observation | Result |
| --- | --- |
| Access | Four connected-service requests, one credit each. One public profile lookup for [CheckpointNZ](https://www.facebook.com/CheckpointNZ/), one initial posts request by URL, one continuation by profile ID and returned cursor, then one fresh first page by profile ID. |
| Identity | The active business profile URL matched the requested Page. The returned numeric profile ID differed from the ad library Page ID. All nine post observations matched the profile ID in `author.id`. Use exact equality against that provider identity. No independent Graph identity claim. |
| Paging and repeat | Three posts per read. The continuation returned three additional IDs and a different cursor. All three original IDs reappeared on the fresh read. Six distinct posts had text, publication time and a permalink. |
| Media | Three non-video image references returned HTTP 200 and decoded fully as 1080 × 1080 JPEGs (194634, 85460 and 121180 bytes). A fourth record included video metadata and an image. The probe skipped that ambiguous record for image retrieval. |
| Limits | No real mismatched author occurred. Offline tests reject absent and unrelated authors and skip link/video previews. Mixed media, album completeness, sustained access, polling progress, initial read policy and integration with the Edge are open. |

The connected service supplied the provider responses. We passed the relevant fields in memory to `--stdin` and fetched the CDN images separately without service credentials. Only aggregate observations are retained here. The direct keyed HTTP path has offline test coverage only. The probe never uploads, queues or sends a post.

Python 3.12.14 and Pillow 13.0.0 were used. Run the six offline tests with the first command. The optional second command makes four service requests plus photo reads. Use it only with an approved request budget and `SCRAPECREATORS_API_KEY` supplied through the secret environment. Do not save response bodies, post content, author IDs, cursors, signed URLs or tokens as evidence.

```sh
python3 -B -m unittest discover -s scripts/poc
python3 scripts/poc/facebook.py --live
```

## Remaining TEST run and decision

1. Verify runtime access to the provisioned queues and media container, then complete the hosting and source prerequisites. Confirm operator access, distinct reader and sender, source and approved TEST destination, manually assigned owner administrators and the application's provider credential reference. Preserve the [owner's deferrals](../06_Decisions_and_Conversation_Context.md#11-decision-recorded-on-14-december-2026-deployment-inputs-and-container-defaults) until those inputs are available.
2. Complete F02–F04 and F06–F08. For the joint F03/F05 run, record the actual image/configuration, engine and runtime versions, Dapr component and scaler settings, broker lock duration, delivery limit, readiness wait, `handlerTimeoutInSec` and `lockRenewalInSec`. Distinguish normal initialization from a failed or QR-required state. Observe renewal if processing outlasts a lock.
3. Verify zero Dispatcher replicas without an HTTP wake. Publish one `DispatchPostCommand` via Dapr as a normal CloudEvent on `dispatchpostcommand` in real Basic. Record activation, ownership, reconnect, callback and send timings, delivery count and the observed TEST group result. Require no manual replay or additional scan. A successful API response alone cannot confirm group receipt.
4. Review sanitized results with the release owner in IM-104. The eight MVP items [IM-105 through IM-112](../backlog/ISSUE_INDEX.md#m1---small-production-mvp) stay within the functional Direct scope. Their dependencies are acyclic and do not require later recovery, AI, administration or performance work. Partial fanout can duplicate messages, and separate storage and queue writes can lose work or require manual intervention. [M2](https://github.com/niobium-nz/intelliman/issues/3) tracks recovery. Keep the gate closed until the evidence supports Go or the owner explicitly approves a revised scope.
