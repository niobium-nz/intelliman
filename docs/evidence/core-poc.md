# Core PoC decision record

> **Dated evidence.** Use the [current engineering guide](../development/im-101-scope.md) and [acceptance record](../development/current-engineering-status.md) for subsequent work. Any live action needs its own applicable authority.

Initial review 14 December 2026, New Zealand · [IM-E10 #1](https://github.com/niobium-nz/intelliman/issues/1) · [IM-104 #10](https://github.com/niobium-nz/intelliman/issues/10)

**All eight bounded checks passed.** On 18 December 2026 UTC the [live F05 trial](#f05-live-queue-delivery) connected one Basic queue publication to a cold Dispatcher, a successful callback, broker completion and one exact copy on a receiving phone. The [release owner approved the functional Direct MVP](#release-owner-decision).

## Results against the [eight required checks](../05_Feature_Development_Plan.md#4-bounded-poc-and-mvp-acceptance)

| Check and issue | Required check | Evidence and remaining work |
| --- | --- | --- |
| F01 · [IM-101 #7](https://github.com/niobium-nz/intelliman/issues/7) | **PASS** at scaffold scope | Release build, disabled-provider isolation, Facebook-only role selection and separate TEST/PROD Basic declarations passed. The [deployment inventory](../development/deployment-inputs.md) records the TEST resources, operator and [completed account inventory](#linked-azure-sender-and-test-destination). IM-101 is complete at this scope. |
| F02 · [IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) | **PASS** for the approved TEST group | The operator [linked Sender A](#linked-azure-sender-and-test-destination) and [verified one matching text and one correct captioned image](#controlled-delivery-and-credential-update) on a receiving phone. Both local sessions stayed stopped. |
| F03 · IM-102 | **PASS** for valid NOWEB credentials | [Login reuse after zero](#sender-a-recovery-after-automatic-scale-to-zero), delivery on a replacement revision and the [credential file update](#controlled-delivery-and-credential-update) confirm the selective mount worked for this trial. |
| F04 · IM-102 | **PASS** for the bounded ownership check | [Linked replacement and supervised handoff](#runtime-ownership-during-replacement) plus [Dispatcher failure on a disposable Azure share](#dispatcher-failure-with-an-unpaired-waha-process) demonstrate single ownership. No live account was deliberately crashed. |
| F05 · [IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) | **PASS** for one approved text | [Queue activation from zero](#f05-live-queue-delivery) delivered on the first attempt without an HTTP wake, new pairing or replay. The callback finished within the initial lock. No renewal was needed or demonstrated. |
| F06 · IM-103 | **PASS** for the isolated Azure trial | [Both cloud roles woke from zero](#azure-queue-activation-with-edge-stopped) on Basic queues and acknowledged the same synthetic command with Edge stopped. Both queues finished empty. WhatsApp delivery belongs to F05. |
| F07 · IM-103 | **PASS** for the configured Page | [Direct keyed observation and local publication](#live-page-and-local-publication) verified author identity, paging, a repeated read, photo retrieval and one normalized CloudEvent. Selected **ScrapeCreatorsPublic**. No Edge WAHA or Facebook login. |
| F08 · IM-103 | **PASS** for the local reader | [Reader B](#live-group-capture-and-verification) resumed from its own authentication volume, received an ordinary group's text and captioned photo, verified the stored bytes and published two matching Direct commands in the isolated lab. |

An incomplete check blocks acceptance. Each result applies only to the tested environment and operation.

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

On 15 December 2026 the [first provider validation](https://github.com/niobium-nz/intelliman/actions/runs/49512468300) verified both Basic queues and the private media container, then Azure rejected the [hosting model](../development/apphost.md#validate-test-hosting) with `InvalidTemplateDeployment`, `ValidationForResourceFailed` and `InvalidRequestParameterWithDetails`. The public log recorded no field name. The model used the string `none` for its log destination. No hosting deployment was requested.

**PASS for provider validation on 15 December 2026.** [PR #43](https://github.com/niobium-nz/intelliman/pull/43) merged as [`ec1b173`](https://github.com/niobium-nz/intelliman/commit/ec1b17328027ca319fab5560d70d3281d7b8c8ee). [Main CI](https://github.com/niobium-nz/intelliman/actions/runs/49513970277) passed 23 policy tests and 94 application tests with 98.65% authored line coverage. The only change to the compiled resource settings left the log destination unset. The [second provider run](https://github.com/niobium-nz/intelliman/actions/runs/49514177594) verified both services and accepted the hosting template. The model pins the public scaffold digest, with no runtime grants. This result does not establish provisioning, an image pull, a working scaler or a managed Dapr subscription.

### TEST hosting deployment

**PASS for Azure provisioning and readback on 16 December 2026 (New Zealand).** [PR #47](https://github.com/niobium-nz/intelliman/pull/47) merged as [`09d7f41`](https://github.com/niobium-nz/intelliman/commit/09d7f41d27c654bf0ff1644992edce2a3b2dcf40). [Main CI](https://github.com/niobium-nz/intelliman/actions/runs/49534662031) passed 27 policy and 123 application tests with 423/427 authored lines covered (99.06%).

The [probe publication](https://github.com/niobium-nz/intelliman/actions/runs/49532597039) used [`23430a9`](https://github.com/niobium-nz/intelliman/commit/23430a9af59908b954e50e57f646e3731bd12559). An independent anonymous Docker pull, all three role checks and [local staged delivery](#queued-handoff-with-the-upstream-processes-stopped) passed with this image. Both receiving processes accepted run `1ab7d57f-5c4b-4c5d-9680-807dc184cd84` after their upstream processes stopped.

```text
docker.io/niobiumnz/intelliman@sha256:bac2eec4977957499b04f30eb48cb430aea084302ddffdbd7d317bf7ed3cfbcc
```

The [hosting run](https://github.com/niobium-nz/intelliman/actions/runs/49534838432) checked the Basic queues and private media container, then provisioned and read back the following settings in `intelliman-aca-test` in West US 2.

| Consumption app | Scoped Dapr component | Queue scaler |
| --- | --- | --- |
| `intelliman-preprocessor-test` | `intelliman-preprocessor-test-bus` | `preprocesspostcommand` |
| `intelliman-dispatcher-test` | `intelliman-dispatcher-test-bus` | `dispatchpostcommand` |

Each app has a distinct user-assigned identity, one active revision mode, zero to one replicas, a threshold of one message and no ingress. Both use the pinned image, TEST profile, disabled watchers and synthetic run `2f4699e8-bf28-4fa1-99ed-a7985b3b105b`. Each Dapr component uses `pubsub.azure.servicebus.queues` v1, disabled entity management, one active message and handler, a 60-second handler timeout and 20-second lock renewal interval.

The image cannot send to WhatsApp. [Queue access](../development/apphost.md#f06-test-message-access), callbacks and cold-start timing require separate checks.

### First inspection of TEST activation

[PR #51](https://github.com/niobium-nz/intelliman/pull/51) merged as [`aee1590`](https://github.com/niobium-nz/intelliman/commit/aee15902e7c50634f7c41041f4781c80f626bf6d). [Main CI](https://github.com/niobium-nz/intelliman/actions/runs/49542777756) passed 35 policy and 125 application tests with 446/450 authored lines covered (99.11%).

On 16 December 2026 (New Zealand), the [first read-only inspection](https://github.com/niobium-nz/intelliman/actions/runs/49542988339) verified both apps, both empty queues and the configured scalers. It could not confirm the three application grants or the publisher's send permission. It failed its cold-state check at **one Dispatcher replica** and returned before recording the Preprocessor count. The inspection did not establish why Dispatcher was active. No message was published. F06 remains unexecuted.

The [workflow guide](../development/apphost.md#observe-the-f06-trial-in-azure) separates an administrative stop from a measured cold baseline. Require both apps enabled with zero replicas before publishing.

### TEST activation and pause

[PR #52](https://github.com/niobium-nz/intelliman/pull/52) merged as [`efad29a`](https://github.com/niobium-nz/intelliman/commit/efad29a39438592924b93e743773f21ea050edb8). [Main CI](https://github.com/niobium-nz/intelliman/actions/runs/49545665709) passed 39 policy and 125 application tests with 446/450 authored lines covered (99.11%).

On 16 December 2026 (New Zealand) the [read-only inspection](https://github.com/niobium-nz/intelliman/actions/runs/49545883800) found both queues empty. Dispatcher had one replica with no recognized system markers. Preprocessor had zero with `KEDAScalerFailed`, `KEDAScaleTargetDeactivated` and `Unauthorized` in recent logs. The evidence does not identify why Dispatcher remained active. None of the four queue permissions could be confirmed.

To limit idle compute, the [first pause](https://github.com/niobium-nz/intelliman/actions/runs/49546122688) stopped Dispatcher. The next hosting or identity check failed and prevented further changes. A [fresh inspection](https://github.com/niobium-nz/intelliman/actions/runs/49546400789) passed the hosting checks and confirmed Preprocessor was still enabled at zero. The [second pause](https://github.com/niobium-nz/intelliman/actions/runs/49546608758) skipped Dispatcher and stopped Preprocessor. A [final inspection](https://github.com/niobium-nz/intelliman/actions/runs/49546793229) confirmed both stopped, both queues empty and access still unconfirmed.

No message was published during these checks.

### TEST queue permissions and resume

[PR #54](https://github.com/niobium-nz/intelliman/pull/54) merged as [`1d4b32a`](https://github.com/niobium-nz/intelliman/commit/1d4b32aaa80d636eedaf1101f016d3536ff28162). [Main CI](https://github.com/niobium-nz/intelliman/actions/runs/49550877075) passed 42 policy tests and 135 application tests with 524/528 authored lines covered (99.24%). Power checks now require successful provisioning and the target running status in the same read. The original failed hosting check did not identify which field had changed.

On 16 December 2026 (New Zealand), the [updated inspection](https://github.com/niobium-nz/intelliman/actions/runs/49551078640) found the three direct managed-identity grants and the temporary publisher's effective send permission described in [TEST queue access](../development/apphost.md#f06-test-message-access). Both queues were empty. Both applications were still stopped.

The [guarded resume](https://github.com/niobium-nz/intelliman/actions/runs/49551523097) confirmed successful provisioning and `Running` status for each app and rechecked both workloads. The [first post-resume inspection](https://github.com/niobium-nz/intelliman/actions/runs/49551841511) found one replica per app with empty queues. No recognized system markers were reported. Neither operation published a message. Only automatic activation from zero can establish F06.

### Azure queue activation with Edge stopped

**F06 passed on 16 December 2026 (New Zealand).** [IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [trial job](https://github.com/niobium-nz/intelliman/actions/runs/49553056604/job/152572220203) · [workflow revision](https://github.com/niobium-nz/intelliman/blob/1d4b32aaa80d636eedaf1101f016d3536ff28162/.github/workflows/azure-test-activation.yml) · [deployed image and configuration](#test-hosting-deployment)

The [cold inspection](https://github.com/niobium-nz/intelliman/actions/runs/49552633775) observed both enabled apps at zero replicas, empty queues and all four permissions. A [first workflow invocation](https://github.com/niobium-nz/intelliman/actions/runs/49552863503/job/152571532648) failed at Azure sign-in. GitHub marked the entire publication step skipped. We confirmed this before starting a fresh run.

[Run 49553056604](https://github.com/niobium-nz/intelliman/actions/runs/49553056604) used Dapr 1.19.3 stable components on the runner. The dedicated publisher had no subscriptions. It confirmed the cold baseline twice, including after publisher startup. There was no Edge server, WhatsApp sender, operator wake or manual message replay. The separate cloud apps retained their original revisions throughout the observation.

| Elapsed from submission | Observed result |
| ---: | --- |
| 0 s | Submitted one `PreprocessPostCommand` to `preprocesspostcommand` via Dapr. The synthetic dispatch ID was `2f4699e8-bf28-4fa1-99ed-a7985b3b105b` with destination `no-send`. |
| 3.0 s | Dapr returned HTTP 204. |
| 34.2 s | Observed one Preprocessor replica. |
| 75.4 s | Preprocessor logged acceptance of the exact ID after publishing the nested dispatch to `dispatchpostcommand`. |
| 81.9 s | Observed one Dispatcher replica. |
| 108.2 s | Dispatcher logged acceptance of the same ID. Both queues were then confirmed empty, including dead-letter counters. |

A [read-only follow-up](https://github.com/niobium-nz/intelliman/actions/runs/49554431734/job/152577078767) at 13:45:42 UTC on 15 December confirmed both enabled apps back at zero replicas and both queues empty without a manual stop. This was about five minutes after the final receipt. The check ran at [`fdaf1b8`](https://github.com/niobium-nz/intelliman/commit/fdaf1b871210e617ffd567b3023327e7b5c52a50) after [PR #55](https://github.com/niobium-nz/intelliman/pull/55) added the offline storage experiment and documented the resume. [Main CI](https://github.com/niobium-nz/intelliman/actions/runs/49553335174) passed 42 policy tests and 135 application tests at 99.24% authored line coverage. The deployed image and activation workflow were unchanged.

Polling and log retrieval make these upper bounds on observation time. The trial shows both independent scalers, managed Dapr callbacks and the pass-through handoff working with Service Bus Basic. It cannot establish exactly-once delivery, a measured lock renewal, sender readiness timing or a WhatsApp group result. See the [paired delivery experiment](#f05-live-queue-delivery) for the separate F05 result.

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

This scaffold image check did not exercise Container Apps startup, queue activation from zero, runtime access or live delivery. No PROD deployment or live send was performed.

### F06 public image

**PASS for publication, anonymous retrieval and local transport on 16 December 2026, New Zealand.** The [publication run](https://github.com/niobium-nz/intelliman/actions/runs/49532597039) used [protected main `23430a9`](https://github.com/niobium-nz/intelliman/commit/23430a9af59908b954e50e57f646e3731bd12559) after [PR #46](https://github.com/niobium-nz/intelliman/pull/46) and [main verification](https://github.com/niobium-nz/intelliman/actions/runs/49524311769). All 123 application tests and 23 policy tests passed with 423/427 authored lines covered (99.06%).

- Docker Hub tag `poc-23430a9af59908b954e50e57f646e3731bd12559-49532597039-1`
- Deployment reference `docker.io/niobiumnz/intelliman@sha256:bac2eec4977957499b04f30eb48cb430aea084302ddffdbd7d317bf7ed3cfbcc`
- Linux AMD64 image ID `sha256:7ec5c1bbabe48cdb05739af87a6a16b9a397466d92e03b5e957ec0e8e871baba`, UID 1654

Actions verified an anonymous pull against the tested image ID. A separate Docker host with an empty credential configuration pulled the digest, passed all three isolated role checks and ran the [staged handoff](#queued-handoff-with-the-upstream-processes-stopped) with job `1ab7d57f-5c4b-4c5d-9680-807dc184cd84`. All four disallowed publications returned HTTP 403. Each event waited for the next stage and both receivers acknowledged with zero pending entries or lag. This image supports the synthetic subscriber. The [hosting procedure](../development/apphost.md#provision-or-check-test-hosting) still needs live access and activation evidence.

## Isolated Dapr transport

**PASS for two local callbacks on 15 December 2026.** [Server source `4ee0deb`](https://github.com/niobium-nz/intelliman/commit/4ee0debd38640a9f53006706d356a283b445df89) · [original warm harness](https://github.com/niobium-nz/intelliman/blob/ac6fef6a04770ee2fa80c333ce6204f1c3c2d3be/scripts/poc/transport-local.sh)

The Linux AMD64 image ID was `sha256:fc7101770bf358116d058fc737af8fd5434ad88f91cf0774d78cf50221dcd41f`, based on ASP.NET digest `sha256:de062816ad71665f1ae3704818c92a0cdd49278c5764658f669ec04e3e3202fc`. It ran as UID 1654 with Docker 29.9.2. The three default role checks passed before the opt-in probe. The image stayed local.

We ran two Server containers, each with its own Dapr 1.19.3 stable-components process, and a disposable Redis 7.4.12 instance. Only loopback was available. Dapr's multicast name resolver reported no supported network interface. This test used the pub/sub API and no service invocation. There was no Edge or WAHA process.

1. Dapr discovered the role-specific subscriptions to `preprocesspostcommand` and `dispatchpostcommand` on separate app-scoped components.
2. The harness published once through the Preprocessor sidecar. Preprocessor checked the synthetic fixture, published its unchanged dispatch body, and acknowledged only after receiving HTTP 204. Dispatcher matched the same business ID and recorded receipt without sending.
3. The first Dispatcher callback failed because the check expected the subscriber's component. The CloudEvent named the publisher's component. The corrected check requires the expected publisher. The stream inspection also needed to find the Redis `data` field by name because field order varied.
4. Two fresh runs of the corrected harness passed. Each role logged the matching run ID. Each stream held one CloudEvent with a transport ID different from the job ID, and each consumer group showed zero pending entries and zero lag at inspection. The containers were removed.

This demonstrates the synthetic application handoff with warm processes. It does not establish exactly-once delivery, live Service Bus access, managed Dapr compatibility, scale from zero or a WhatsApp send. **F06 remains open.** The earlier [Azure validation](#test-hosting-validation) used the scaffold digest. The [deployment](#test-hosting-deployment) used the revised image.

### Queued handoff with the upstream processes stopped

**PASS for local staged delivery on 15 December 2026.** [IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [revised harness](../../scripts/poc/transport-local.sh) · [reproduction](../development/build-and-run.md#isolated-dapr-transport-probe) · [Azure permissions still needed](../development/apphost.md#f06-test-message-access)

The warm test above required the Preprocessor to publish to its own input. Its planned TEST grants allow sending only to Dispatcher. We separated the initial publication and repeated the handoff with no overlapping application processes. Run `ddb1bb3e-3ce0-4f09-b03f-3c01170fc521` used Dapr 1.19.3 stable components, Redis 7.4.12, the Linux AMD64 Server image and no Edge or WAHA.

1. The standalone publisher received HTTP 204 and stopped. Redis held one complete `preprocesspostcommand` CloudEvent with no consumer group. Preprocessor started afterwards, matched the publisher and payload, and passed the embedded command through Dapr.
2. After Preprocessor and its sidecar stopped, Redis held one matching `dispatchpostcommand` CloudEvent with no consumer group. Dispatcher started afterwards and recorded the correct job. Both receivers acknowledged their own event with zero pending entries and zero lag at inspection.
3. Local Dapr returned HTTP 403 for direct dispatch by the initial publisher, publication by Preprocessor to its own input and both Dispatcher publication attempts. Each stream ended with one event.

The harness manually started each process. The Redis instance stayed up throughout. This test establishes that each application could process a message after the upstream process exited. The [subsequent Azure trial](#azure-queue-activation-with-edge-stopped) separately verified real Basic queue access, managed Dapr and automatic activation.

### TEST sender prerequisites

[PR #66](https://github.com/niobium-nz/intelliman/pull/66) · [Main 94870a8](https://github.com/niobium-nz/intelliman/commit/94870a8fd9bbbbb0f9096647a086b484a3019e8e) · [CI](https://github.com/niobium-nz/intelliman/actions/runs/49781075689) · [Read-only inspection](https://github.com/niobium-nz/intelliman/actions/runs/49781293637/job/153364946132)

On 17 December 2026 (New Zealand), the protected TEST job reported the operator setting unavailable. Both Basic queues were empty, the F06 Dispatcher was running at zero replicas and the three application queue assignments were present. The job could not confirm an explicit workflow send action on either queue or a direct Dispatcher Storage Blob Data Reader assignment on the private media container. These observations do not establish effective data access. The inspection changed no permissions or power state.

The dispatch queue had a 60-second lock and a maximum delivery count of 10. The F06 Dapr components had `handlerTimeoutInSec=60` and `lockRenewalInSec=20`. Verify these values again on the sender revision. The settings alone cannot show that renewal occurred.

After the owner selected the operator, the [second protected inspection](https://github.com/niobium-nz/intelliman/actions/runs/49792699736/job/153404099471) on [main 7ce5fc3](https://github.com/niobium-nz/intelliman/commit/7ce5fc3261676c9a4caadbb935aecc62f9984683) confirmed the setting was available. It used only the presence flag. Queue state, replica count, permission observations and timing settings were unchanged. Human sign-in, media access and direct queue publication remain unverified.

### TEST sender sign-in

On 17 December 2026 (New Zealand), the [local browser protocol tests](../development/build-and-run.md#test-sender-sign-in) exercised the ASP.NET Core 10.0.16 OpenID Connect handler with a simulated identity provider and local signing keys. The code exchange checked PKCE and a simulated managed identity assertion. Only the selected user received a protected sender session. Wrong user, tenant, audience, issuer, version, app identity, expiry, signature, nonce, state, assertion failure and callback replay were denied. The authenticated client read a minimal status and a synthetic PNG. Other aliases, missing operation headers and anonymous requests had no access to WAHA.

A separate Chromium 156 check at 360 and 1024 pixels used simulated browser responses. It requested only status before the button press, removed the image when the session became ready and offered sign-in again after denial. These tests used no live account, QR data or Azure login. F02 through F05 were still open at this point.

### Isolated TEST sender host

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) · [Host and lab instructions](../development/apphost.md#isolated-test-sender-host)

The [sign-in change](https://github.com/niobium-nz/intelliman/pull/68) merged as [3e81a81](https://github.com/niobium-nz/intelliman/commit/3e81a817b518129586be3f9dcebc0ff7d35f5002). [Main CI](https://github.com/niobium-nz/intelliman/actions/runs/49795888354) passed 61 policy checks and 177 application tests at 839/843 authored lines. [Docker Hub publication](https://github.com/niobium-nz/intelliman/actions/runs/49796105683) checked all three roles and the anonymous digest pull. The initial observer pinned `docker.io/niobiumnz/intelliman@sha256:24252ffd3fae7be71930adaa8b8bc9c0b2524ee21c24c739b2fb0f2cb051cdad`.

On 17 December 2026 (New Zealand), isolated Docker runs exercised the supervisor with WAHA NOWEB 2026.11.1 and Node 24.22.3. To fit the local VFS driver the pinned vendor application, dependencies and binary were mounted read-only on a smaller Linux base. Networking was disabled. A substitute mount report let the real supervisor exercise local filesystem operations. Invalid requests left the share unclaimed. The holder created one stopped configuration and requested startup. A waiting peer issued no vendor requests while the holder was active. After the holder exited cleanly, the peer reused the configuration and requested startup without recreating it. No SQLite files appeared in the shared tree. Removing the ownership directory caused the peer to terminate with failure.

During independent review, the first supervisor failed a local control where only the vendor session directory became read-only. Its owner directory remained writable. The corrected guard checks the owner marker and also writes, syncs, reads and removes a temporary file in the actual session directory after creation. In separate fresh runs, changing that directory to read-only and removing the ownership directory each caused a nonzero supervisor exit. These controls cover local failures only.

The offline runtime remained unlinked. This covers local ownership and configuration handoff only. Real SMB behavior, sign-in, pairing, authenticated credential updates, group selection and delivery require separate checks.

### Offline TEST destination selection

[IM-101 #7](https://github.com/niobium-nz/intelliman/issues/7) · [IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) · [Procedure](../development/build-and-run.md#offline-test-destination-selection)

On 17 December 2026 (New Zealand), six Node 24 tests exercised 753 synthetic groups, duplicate names, announcement restrictions, membership and administrator aliases. A count mismatch or change of sender stopped the read. The signed-in ASP.NET tests denied anonymous, cross-origin, malformed, stale and cross-login choices. Review found that zero-width characters could hide a title or distinguish otherwise identical group names. The revised inventory blocks visually blank names. It ignores default-ignorable characters when comparing labels with the same size and creation time and retains the exact original title in the keyed reference. A successful export contained only a versioned, keyed reference.

Chromium 156 at 360 and 1024 pixels used simulated responses. The page waited for an explicit request, showed all 753 entries, filtered duplicate names, reset confirmation on a new selection and required a fresh list after conflict. It downloaded only after a successful second check. With selection off, it offered no inventory. No live credentials, group details, approvals to post or delivery were involved. F02 through F05 were still open at this point.

### TEST supervisor inventory integration

The [chooser](https://github.com/niobium-nz/intelliman/pull/70) merged as [94d6b0c](https://github.com/niobium-nz/intelliman/commit/94d6b0c8fca4b98aa7dc5b206ff159def30df054). [Main CI](https://github.com/niobium-nz/intelliman/actions/runs/49805429312) passed 73 policy checks, six inventory tests and 179 application tests with 1076/1080 authored lines covered. [Docker Hub publication](https://github.com/niobium-nz/intelliman/actions/runs/49805658269) verified all three roles and an anonymous pull of `docker.io/niobiumnz/intelliman@sha256:9e75e1f1be345ee9158ae3df3867376d91ba4d8b749eb2d0c9076facb2f00f82`. The [TEST host](../development/apphost.md#isolated-test-sender-host) uses that digest.

On 17 December 2026 (New Zealand), the network-isolated Docker lab used the same pinned WAHA application and read-only mounts as the [original handoff check](#isolated-test-sender-host). The supervisor requested Web revision `2.3000.1059190106` from the [first account's local link](#live-test-reader-and-local-volume-reuse). That account is now Sender A. [Reader B](#live-group-capture-and-verification) used `2.3000.1059312063`. The [first Azure attempt](#first-azure-qr-attempt) used that earlier revision.

Private inventory requests could not start WAHA. Wrong keys, query strings, raw groups and POST were denied. After real unpaired startup the supervisor refused the inventory. The lab then substituted linked responses for the six fixed vendor reads. Two simultaneous requests produced one minimal result and one empty refusal. The peer repeated the checks after handoff. Losing the owner marker or session directory write access still terminated the supervisor.

The local Bicep 0.49.2 output changed only the Server digest, combined supervisor, choice flag and generator hash. A Kestrel check with simulated settings confirmed anonymous denial on both list and confirmation paths. The [previous Azure validation](https://github.com/niobium-nz/intelliman/actions/runs/49800325022) used disposable inputs and reported the separate web client unavailable. Neither local checks nor template validation prove a live login, pairing, destination authorization or delivery.

The [supervisor integration](https://github.com/niobium-nz/intelliman/pull/71) merged as [8f48200](https://github.com/niobium-nz/intelliman/commit/8f48200e7b10c8ae584a84af87be597933325c69). [Main CI](https://github.com/niobium-nz/intelliman/actions/runs/49807502194) passed 73 policy checks, six inventory tests and 179 application tests at 1078/1082 authored lines. The [protected TEST run](https://github.com/niobium-nz/intelliman/actions/runs/49807730871/job/153456805044) validated the revised template in West US 2 with synthetic inputs. The separate web client setting remained unavailable. The run created no sender resources. The earlier [operator selection](https://github.com/niobium-nz/intelliman/actions/runs/49792699736/job/153404099471) remains a separate prerequisite.

### First Azure TEST sender deployment

[IM-101 #7](https://github.com/niobium-nz/intelliman/issues/7) · [IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) · [Deployment job](https://github.com/niobium-nz/intelliman/actions/runs/49996866061/job/154113829153) · [Replica inspection](../development/apphost.md#check-sender-a-replicas-without-waking-the-app)

On 17 December 2026 (New Zealand), the [validation run](https://github.com/niobium-nz/intelliman/actions/runs/49993774976/job/154103718754) found no web client setting. The owner then confirmed the dedicated single-tenant registration, enterprise application and Dispatcher identity federation. The first deployment from [main 5770d3a](https://github.com/niobium-nz/intelliman/commit/5770d3a0eb0c73ada184a2494c895bbe5c6b627f) found the web client setting and validated the isolated [sender template](../../src/Intelliman.AppHost/TestSender.bicep) in West US 2.

Azure reported a ready Consumption revision with the pinned Dispatcher and WAHA supervisor, HTTPS ingress to C# only, zero to one replicas and a dedicated 1 GiB SMB share mounted only by the supervisor. The health endpoint returned 200. Anonymous requests to the page, status, QR and group inventory returned empty 403 responses with caching disabled. The login challenge targeted the expected tenant, web client and HTTPS callback with PKCE S256.

The check stopped before following the redirect. It did not verify a human login, pair WhatsApp, read the group list or enable delivery. The deployment has no queue subscription. The configured minimum of zero alone cannot prove a scale-down, a durable session or an exclusive owner.

### First Azure QR attempt

[IM-101 #7](https://github.com/niobium-nz/intelliman/issues/7) · [IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) · [TEST host procedure](../development/apphost.md#isolated-test-sender-host)

On 17 December 2026 (UTC), the operator confirmed Microsoft sign-in and QR access on the protected TEST sender. WhatsApp reported a connection failure after scanning, including on retry. Management reads observed [one running replica](https://github.com/niobium-nz/intelliman/actions/runs/50029123427/job/154221997699) and later [zero](https://github.com/niobium-nz/intelliman/actions/runs/50030536335/job/154226845745). This establishes neither successful pairing nor credential recovery. The first account's previous local link remained separate and stopped. No session was transferred.

The first supervisor requested WhatsApp Web `2.3000.1059190106`. Both the public Web page and its service worker reported `2.3000.1059572155` during investigation. The packaged library returned the same revision and the WAHA 2026.11.1 NOWEB configuration service accepted it. The version difference is a possible cause. The phone error alone cannot identify the cause.

The revised supervisor checks the current public revision and uses the observed version as a fallback. It also uses the same two-second Node network family attempt setting as the successful Reader B trial. Two isolated container runs with the pinned vendor application and Node on a lightweight Linux base exercised startup, configuration reuse and rejection of conflicting ownership. The supervisors stopped on ownership loss or loss of write access. Those runs used synthetic group responses, disposable storage, a simulated mount report and no network. Confirm any linked state before asking for another QR. F02 through F05 were still open at this point.

### Linked Azure sender and TEST destination

[IM-101 #7](https://github.com/niobium-nz/intelliman/issues/7) · [IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) · [Inventory](../development/deployment-inputs.md#4-manual-destination-administrator-inventory)

On 17 December 2026 UTC, [PR #74](https://github.com/niobium-nz/intelliman/pull/74) merged as [ca09c2a](https://github.com/niobium-nz/intelliman/commit/ca09c2a49b724207bd78e99319cacc75e8548b8d). [CI](https://github.com/niobium-nz/intelliman/actions/runs/50033646017) passed 84 policy, nine Node and 179 application tests with 1,079/1,083 authored lines covered. The [TEST update](https://github.com/niobium-nz/intelliman/actions/runs/50033868105/job/154238704783) observed zero before replacing the supervisor script and checked the new revision, storage and protected ingress. It retained the pinned containers, deployment key and dedicated share. The [management check](https://github.com/niobium-nz/intelliman/actions/runs/50034284302/job/154239743378) confirmed the refreshed supervisor. The earlier phone failure has no confirmed cause.

The operator then confirmed linking Sender A and saving one approved TEST destination. The protected export requires two inventory reads with a working sender and confirmation of at least two owner-controlled administrators in the operator's private inventory. WhatsApp can supply roles. Only the operator can confirm ownership. Neither local session was used by Azure. No route, membership change or message resulted.

A [separate queue inspection](https://github.com/niobium-nz/intelliman/actions/runs/50035696180/job/154244612432) found both queues empty and the synthetic Dispatcher at zero. It verified the three application queue assignments. The check could not confirm an explicit workflow send grant on either queue or a direct Dispatcher media reader grant. It made no grants and published nothing. The dispatch queue has a 60-second lock and a ten-delivery limit. The [paired run](#what-the-worker-processed) checked its own callback timeout and renewal settings.

After the operator's report, management reads found [one replica at 10:49:09 UTC](https://github.com/niobium-nz/intelliman/actions/runs/50035274690/job/154243158443) and [one at 10:53:32](https://github.com/niobium-nz/intelliman/actions/runs/50036044014/job/154245816159). At 10:54:45 the [replica inventory and revision disagreed](https://github.com/niobium-nz/intelliman/actions/runs/50036250781/job/154246522841). That sample was inconclusive. At 10:55:29 a [fresh inspection](https://github.com/niobium-nz/intelliman/actions/runs/50036387788/job/154246995754) confirmed **zero replicas** with the refreshed supervisor and one active revision. The app remained enabled. These management reads did not wake the sender, inspect session files or publish a message.

### Sender A recovery after automatic scale-to-zero

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) · [Paired revision](#linked-azure-sender-and-test-destination) · [Recovery procedure](../development/apphost.md#check-sender-a-replicas-without-waking-the-app)

[Zero at 11:48:05 UTC](https://github.com/niobium-nz/intelliman/actions/runs/50045621152/job/154278775026) · [One at 11:55:12 UTC](https://github.com/niobium-nz/intelliman/actions/runs/50046845597/job/154282985652) · [One at 12:00:20](https://github.com/niobium-nz/intelliman/actions/runs/50047708032/job/154285945279) · [Zero at 12:02:25](https://github.com/niobium-nz/intelliman/actions/runs/50048098135/job/154287222702)

On 17 December 2026 UTC the selected operator signed in again after the zero reading. They reported Sender A reconnected without another QR and the approved TEST group was visible in the fresh inventory. All four management checks on [`d15bd6a`](https://github.com/niobium-nz/intelliman/commit/d15bd6ab98fa2aa1f3b0d221e56409c688db0f90) identified the same pairing supervisor from #74, app enabled and one active revision. None called the application or opened any session files. Both local accounts remained paused.

**Login reuse passed at this restart.** The operator woke the service over HTTP. The sampled replica counts cannot measure exact startup time or establish queue-only activation. The [later operator trial](#controlled-delivery-and-credential-update) supplied the credential update and delivery evidence for F03. A controlled [operator preview](../development/build-and-run.md#operator-controlled-delivery-preview) was tested separately with an offline identity provider and a simulated supervisor. No post resulted from this recovery check.

The first in-process test sent a streamed preview without a content length and received HTTP 400. Using the browser's fixed-size JSON body passed with the original request limit intact. Six additional browser simulations at widths of 390 and 1,140 pixels exercised acceptance, lost response, stale group, expired preview, invalid file and QR request. Instant double clicks produced a single delivery request in the simulations. True exclusion through replacement still requires the private sender behind the page.

### Controlled sender trial preparation

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) · [Operator page #78](https://github.com/niobium-nz/intelliman/pull/78) · [Protected main verification](https://github.com/niobium-nz/intelliman/actions/runs/50049721265) · [Public image verification](https://github.com/niobium-nz/intelliman/actions/runs/50049970876) · [Runbook](../development/apphost.md#controlled-sender-a-trial)

On 17 December 2026 UTC the workflow built all three Server roles from `fe2d1ddc21e0dc377d61a006140de1d94469ea52`. A public Docker Hub pull by digest matched the checked Linux AMD64 image. The opt-in TEST Dispatcher uses `docker.io/niobiumnz/intelliman@sha256:39ca94b3c292e214df39c43c7753fbcbe72aac45e5b7f593e9c79a5e7555cd47`. The default observer retains its older image. The AppHost exports separate scripts for the two modes.

A local network-isolated container ran the compiled trial script on loopback with the pinned WAHA 2026.11.1 controllers and NOWEB engine methods. The lab substituted the mount report, session startup, inventory source and socket. It used a temporary credential fixture. Four group snapshots covered the original selection, preview and both requests. The synthetic socket received the exact two payloads. Repeating the request returned a prior reservation. Separate tests covered competing attempts, invalid payloads, stale membership, ownership loss, cancellation, a lost response and an unrelated receipt. The observer also passed both local ownership and read-only fault scenarios using the extracted pinned runtime on a minimal base.

These tests establish the request shape, checks and reservation behavior locally. They used no signed-in account or real delivery. A successful preview or workflow cannot count as a recipient observation.

### TEST delivery mode deployed

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) · [Private supervisor #79](https://github.com/niobium-nz/intelliman/pull/79) · [Main CI](https://github.com/niobium-nz/intelliman/actions/runs/50052258675) · [Management check](https://github.com/niobium-nz/intelliman/actions/runs/50052479184/job/154302193091) · [TEST deployment](https://github.com/niobium-nz/intelliman/actions/runs/50052591821/job/154302968500)

On 17 December 2026 at 12:26:33 UTC the management check on `99e4dd095f6312bf8ccaff4d9cff9c804674306a` identified the pairing revision with one active revision and zero replicas. The workflow rechecked zero, updated the two containers in place and verified a new ready revision at 12:28:38 UTC. It checked the dedicated share, pinned container pair, C# ingress, health, empty uncached anonymous denials and tenant-specific PKCE challenge. It did not follow the sign-in redirect or submit a message. These checks woke the HTTPS host. The [later F05 check](#f05-live-queue-delivery) measured zero separately.

### Controlled delivery and credential update

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) · [Deployed trial](#test-delivery-mode-deployed) · [Trial checks at the deployed commit](https://github.com/niobium-nz/intelliman/blob/99e4dd095f6312bf8ccaff4d9cff9c804674306a/scripts/poc/sender-trial.cjs) · [Runbook](../development/apphost.md#controlled-sender-a-trial)

**F02 passed.** On 18 December 2026 UTC the selected operator reported “Both requests accepted” and independently confirmed one correct text and one correct image with its exact caption on a receiving phone in the approved TEST group. No duplicate appeared. The trial sent a fixed inline PNG. It exercised neither Blob retrieval nor a standing route. Reader B and the earlier local account stayed paused. Only the observation on that one phone is recorded.

**F03 passed for still-valid credentials.** The [zero and recovery sequence](#sender-a-recovery-after-automatic-scale-to-zero) established login reuse without another QR. The delivery revision then replaced the pairing revision at zero. It requires a pre-existing configuration and credential file and exposes no pairing route. Both requests succeeded on the linked account. The operator saw `updated`. The supervisor compares the nonempty credential file's size and modification time before WAHA startup and at the outcome. At least one changed. This gives evidence of a write without disclosing credential bytes or attributing it to a particular post.

WAHA Core 2026.11.1 NOWEB uses `/mnt/sender/noweb/default` on the dedicated 1 GiB Azure Files SMB share. The session configuration and vendor key files persist. The supervisor links only `noweb` into a fresh local runtime directory. SQLite metadata stays local and optional message history is disabled. The [synthetic share tests](#synthetic-noweb-on-azure-files) cover cross-process updates and the earlier failed file-lock approach. No credential, group name or message identifier belongs in this record.

After the receipt, the [00:46:56 UTC sample](https://github.com/niobium-nz/intelliman/actions/runs/50195385671/job/154802939732) showed one delivery replica. [00:51:52](https://github.com/niobium-nz/intelliman/actions/runs/50196112330/job/154805454392) caught conflicting replica and revision counts. The [next workflow](https://github.com/niobium-nz/intelliman/actions/runs/50196273295/job/154805995723) failed during Azure sign-in. Neither establishes zero. At [00:53:43](https://github.com/niobium-nz/intelliman/actions/runs/50196384204/job/154806376599) management reads confirmed the delivery app still enabled with one active revision and zero replicas. These reads sent no application requests.

[Retirement](https://github.com/niobium-nz/intelliman/actions/runs/50196470708/job/154807776300) rechecked zero and confirmed a new read-only revision at 00:57:15 UTC. Storage stayed bound to the supervisor. HTTPS health, anonymous denials and the sign-in challenge passed at 00:57:22. The operation preserved the trial reservation. The HTTPS checks woke the host. The private worker required its own zero observation.

### Runtime ownership during replacement

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) F04 · [Deployed supervisor](https://github.com/niobium-nz/intelliman/blob/99e4dd095f6312bf8ccaff4d9cff9c804674306a/scripts/poc/sender.cjs) · [Current supervisor](../../scripts/poc/sender.cjs)

**F04 passed for a controlled idle replacement and independent process failure.** The following checks cover separate parts of the ownership requirement.

| Scenario | Evidence and boundary |
| --- | --- |
| Linked sender in TEST | The [operator accessed the protected QR and status](#linked-azure-sender-and-test-destination). The [revision switch](#test-delivery-mode-deployed) verified zero old replicas and the new ready revision. The replacement could only start WAHA after creating the exclusive owner directory, checking its witness and verifying writes. [Successful delivery](#controlled-delivery-and-credential-update) confirms it acquired the existing session. This was a planned replacement at zero. |
| Contention and crash on Azure Files | The [exclusive directory test](#synthetic-noweb-on-azure-files) refused a second owner. In the [two-job failure test](#dispatcher-failure-with-an-unpaired-waha-process), C# exited with code 137 while real unpaired WAHA stayed alive. A competitor could not take the claim. The disposable jobs also covered path and witness loss. |
| Overlapping supervisor processes locally | Two isolated Docker tests on 18 December 2026 UTC loaded the original delivery script from #79 against the observer and then against the approval script from #82. Each used its own real .NET 10.0.16 Dispatcher process and Node 24.22.3 supervisor. The lab substituted the mount report, a local directory with disposable files and a loopback child simulating WAHA. |

For each local test the successor served health, denied anonymous status and QR access and returned STARTING to an authorized status read. The first Dispatcher exited with code 137 and its HTTP port refused connections. The supervised child process survived. The first Dispatcher restarted against the same ownership record. The successor still had no child. After normal supervisor shutdown and child exit the successor acquired a different claim and reported WORKING. Moving the witness directory aside in one run and denying session writes in the other stopped the successor with exit code 1. Neither test accessed a linked account.

These results address the minimum [runtime ownership requirement](../03_Delivery_Plan.md). The live account was never deliberately crashed or started twice. They establish no fencing guarantee under network partition or forced removal of a live claim. Loss of storage or uncertain exit can require manual intervention. Never clear an abandoned claim until the previous runtime is confirmed gone.

### F05 queue isolation in TEST

On 18 December 2026 UTC the [first inspection](https://github.com/niobium-nz/intelliman/actions/runs/50195477876/job/154803272807) saw empty queues and two enabled F06 apps with zero replicas. The [first pause](https://github.com/niobium-nz/intelliman/actions/runs/50195625436/job/154803783470) failed on a management read. A [fresh inspection](https://github.com/niobium-nz/intelliman/actions/runs/50195755694/job/154804248134) confirmed empty queues and both apps still running at zero. The [verified pause](https://github.com/niobium-nz/intelliman/actions/runs/50195892447/job/154804716406) then reported the synthetic Dispatcher stopped at 00:50:58 and the Preprocessor stopped at 00:51:11. No message was published. Leave both stopped during the paired experiment.

### Private destination resolution in the offline lab

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) · [Reproduction](../development/build-and-run.md#offline-noweb-payload-check) · [Resolver](../../scripts/poc/sender-destinations.cjs)

On 17 December 2026 UTC two network-isolated Docker runs used WAHA Core 2026.11.1 and Node 24.22.3. To fit local disk space, the pinned vendor modules and runtime were mounted read-only on a smaller Linux base. No session, operator file or account was mounted. A simulated socket supplied group data through the actual NOWEB store, group controller and count method. The harness generated a synthetic private selection and resolved it again before each original text and captioned image request. After the text, removing one administrator stopped the next attempt before the chat controller. Restoring the same administrator allowed the inline PNG and its caption through to the stub. Missing media and simulated socket failures remained failures.

Two separate unpaired container runs with the revised supervisor and a simulated mount report passed startup, handoff and shutdown after losing the owner marker or write access. The public selector still exposes no raw address. The deployed pairing revision was left unchanged. No credential recovery, live reference match or WhatsApp delivery is inferred from the synthetic tests.

### Offline NOWEB payload check

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) F02 · [Local procedure](../development/build-and-run.md#offline-noweb-payload-check)

On 17 December 2026 (New Zealand), three isolated Docker runs exercised WAHA Core 2026.11.1 with Node 24.22.3. To fit local storage, the pinned application, dependencies and Node binary were mounted read-only on a smaller Linux base. No account or session directory was mounted. The test called the vendor chat controller directly with a simulated working session, identity hooks and socket.

| Synthetic input | Observed at the method or simulated socket |
| --- | --- |
| Multiline original text | Exact whitespace, Unicode and line breaks arrived with link preview disabled. |
| Inline PNG and caption | Image bytes, MIME type, filename and original caption matched. No external media fetch occurred. |
| File without data or URL | The method raised a 422 exception without invoking the socket. |
| Socket refusal | The text and image methods each propagated the simulated error after one call. |

A separate negative control substituted a different caption at the socket and the check failed as expected. These are local method results. They do not establish access to an HTTP endpoint, actual transport retries, image encoding by WhatsApp or delivery. The [subsequent live trial](#controlled-delivery-and-credential-update) supplied the F02 result.

### Local Direct dispatch rehearsal

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) · [IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [Procedure](../development/build-and-run.md#local-direct-dispatch-rehearsal)

On 17 December 2026 UTC the first isolated integration run failed before the simulated socket because the vendor test double lacked an activity hook. After supplying the synthetic hooks, three independent runs passed. We added a socket invocation count before any simulated outcome and ran the final build three more times. Each used the Release Server, ASP.NET 10.0.16, Dapr 1.19.3 stable components, Redis 7.4.12, Node 24.22.3 and the pinned WAHA Core 2026.11.1 modules. Read-only runtime mounts on a smaller Linux base kept the experiment within local disk space. The containers shared a loopback-only network with no real login or live files.

| Observation | Result |
| --- | --- |
| Before Dispatcher started | The publisher had exited. One Direct command waited with no subscriber. |
| Initial readiness wait | First runs took 1,550, 1,547 and 1,551 ms. Final runs took 1,610, 1,557 and 1,558 ms. These measure simulated startup inside the callback, excluding container activation. |
| Private handoff | The actual group and chat controllers used an in-memory socket. Exactly one submission carried the expected original text to the synthetic group. |
| Callback and queues | A matching receipt allowed acknowledgement. Redis showed zero pending and zero lag. The preprocessing stream stayed empty. |
| Replays | A duplicate loopback callback returned `RETRY`. A fresh Node process reusing the temporary reservation refused a second submission. Neither control was enqueued. The final runs each recorded one socket invocation in total. |

The separate [attempt tests](../../scripts/poc/test-direct-attempt.cjs) exercised concurrent callers, a stale selection, loss of ownership, cancellation and a lost response. The attempt directory is local to this experiment. It does not prove exclusive ownership or duplicate handling on Azure Files. The application tests also rejected altered commands, incomplete authentication and mismatched receipts. The deployed TEST observer has no Direct route. See the [live Azure trial](#f05-live-queue-delivery) for the paired account and receiving phone.

### Direct approval across processes

[IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [Procedure](../development/build-and-run.md#local-direct-dispatch-rehearsal) · [Approval checks](../../scripts/poc/test-direct-attempt.cjs)

On 17 December 2026 UTC a local control replaced a non-administrator while preserving group size and administrator roles. The original group selection still resolved. The audience check detected the substitution. The Direct lab now carries a time-limited record of the approved membership across startup without copying the selection or raw addresses into the command. The private sender rejects a changed audience, a different run, tampering and expiration, including expiration immediately after reservation. Reordering unchanged participants is allowed.

The approval process exited before publication. After the publisher exited, one event waited without a subscriber. A new sender and Dispatcher then started. Three runs used the Release Server from #79 with the same isolated runtimes described above. Each reached the simulated socket exactly once, acknowledged the command with no Redis lag or pending entry, left preprocessing empty and refused both replay controls.

| Local run | Simulated readiness | Private handoff | Callback decision |
| --- | --- | --- | --- |
| 1 | 1,558 ms | 13 ms | 1,573 ms |
| 2 | 1,563 ms | 51 ms | 1,617 ms |
| 3 | 1,637 ms | 16 ms | 1,656 ms |

The simulated operator and receiver used the same temporary secret. The simulated 30-minute permit supplied no authority for the [live run](#f05-live-queue-delivery). The Direct lab does not change the deployed delivery page or grant queue access.

### Queue consent and dedicated sender subscription

[IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [Procedure](../development/build-and-run.md#separate-queue-approval-and-cold-delivery) · [Operator tests](../../tests/Intelliman.Server.Tests/DeliveryFixture.cs)

On 17 December 2026 UTC the protected Server middleware ran with a synthetic Entra issuer and a local HTTP handler. The queue approval page displayed the exact single text from the command fixture. It rejected anonymous requests, mixed modes, an altered run, the two-post confirmation and a false confirmation. Immediate delivery, QR access and Dapr subscription were unavailable in this mode. A simulated delivery receipt could not be mistaken for approval. Twelve isolated browser checks across the two rendered pages covered narrow and wide layouts, double clicks, a changed group, a lost response, invalid file, expired preview and a QR-required state.

The private issuer ran separately with a simulated identity and inventory. It bound the preview to a login, checked the audience again, saved a time-limited approval and exited before publication. Tests included concurrent issuers, missing or incomplete records, an ownership failure during persistence, cancellation and restart. The approval record does not carry a group name, address or operator selection.

With the pinned local runtimes above, three Dapr and Redis runs used the dedicated `intelliman-sender-test` subscriber. The publisher stopped before the subscriber started. Each run reached the in-memory socket exactly once and left zero pending entries or lag. Both replay controls failed closed. The readiness waits were 1,701, 1,557 and 1,554 ms. Time to callback decision was 1,740, 1,589 and 1,569 ms respectively. These timings exclude actual Azure startup and WhatsApp delivery.

In this rehearsal the browser, private issuer and consumer checks used synthetic boundaries. No live grant, queue publication, role assignment, hosted component change or WhatsApp delivery resulted from this lab.

### Exported queue supervisors

[IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [Queue approval #81](https://github.com/niobium-nz/intelliman/pull/81) · [Main CI](https://github.com/niobium-nz/intelliman/actions/runs/50059164093) · [Docker Hub verification](https://github.com/niobium-nz/intelliman/actions/runs/50059560304) · [Template checks](../development/apphost.md#queue-trial-templates)

On 17 December 2026 UTC the protected image workflow built commit `a80df7b9b2cf17ebb6d6f3a28baa2107cf3cbed2`, checked all three roles and verified an anonymous pull of `docker.io/niobiumnz/intelliman@sha256:46aa10ca41d6f68a214e63b65e612ddc0bd650ddd78f5e0ed373e938869f5f31`. Both queue modes reference that Linux AMD64 image. They keep the same pinned WAHA Core 2026.11.1 runtime. Linux Bicep 0.49.2 compiled the sender and its dedicated Dapr component. All four embedded Node programs matched their AppHost exports byte for byte.

An offline container exercised the compiled approval and consumer programs on loopback. It used pinned WAHA controllers and NOWEB engine methods on a minimal base. The lab substituted the mount report, credential file, child startup, group inventory and WhatsApp socket. An absent permit blocked startup. The issuer could not submit a message. Normal shutdown released the claim before the consumer started. A changed member list and altered text both prevented submission. Exactly one matching text reached the simulated socket. Replay failed before and after another restart. The two-post lab, owner loss and read-only storage checks also passed.

The Dapr component is scoped to the paired app with entity management disabled. It configures one active message and handler, a 60-second handler timeout and a 20-second renewal interval. Those are template values. No live permit, role assignment, Azure revision, Basic queue event or WhatsApp message resulted from these checks. F02 through F05 were still open at this point.

### Queue approval host checks

[IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [Web revision handoff](../development/apphost.md#prepare-the-queue-approval-page) · [Management checks](../../scripts/ci/azure_sender.py)

On 17 December 2026 UTC an isolated control-plane simulation used the compiled AppHost sender template to move an idle observer to a new run, inspect it and restore the observer. Only the container array changed. The policy tests rejected a switch from the deployed two-post trial, caller-selected run IDs, mismatched settings, retirement of another run and an active replica.

The published C# Server ran with the resulting synthetic operator settings on isolated loopback. Anonymous page, status, QR, preview and authorization requests returned 403. The inventory and immediate delivery routes returned 404. All seven responses were empty and marked `no-store`. The Dapr subscription route was absent. The lab used synthetic identities and no live issuer, session or Azure resource.

This local check preceded the [two-post result](#controlled-delivery-and-credential-update). The [single-text test](#f05-live-queue-delivery) required separate approval.

### Paired component isolation

[IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [AppHost component](../../src/Intelliman.AppHost/TestSenderBus.bicep) · [Staging procedure](../development/apphost.md#stage-the-paired-dapr-component)

On 17 December 2026 UTC, a local simulation loaded the signed-off Linux Bicep 0.49.2 output from the [queue templates](#exported-queue-supervisors). It supplied a synthetic identity for the ARM reference. Inspection, first staging, repeated staging, another inspection and the approval preflight together made one simulated validation and one simulated incremental deployment request. The template had one scoped Dapr component and no role assignment. Switching its scope to the earlier F06 consumer blocked approval preparation.

Offline tests also rejected active or draining F06 apps, an unexpected app or component, an active sender, delayed or dead-lettered messages, changed queue limits, a second direct receiver assignment and a component appearing during validation. F06 resume and publication refused the paired queue window. A missing publisher permission was reported separately. The tests did not grant it.

This simulation left the deployed sender, F06 hosts and access assignments unchanged. The [live trial](#f05-live-queue-delivery) records management, publisher, callback and recipient observations separately.

### Paired worker handoff

[IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [Handoff and recovery](../development/apphost.md#switch-the-approved-run-to-the-private-worker) · [Offline tests](../../scripts/ci/test_azure_worker.py)

On 17 December 2026 UTC the handoff lab used the reviewed AppHost template, synthetic TEST settings, a simulated ARM API and a simulated CLI. A clean run detached HTTPS before installing the worker. Only the private worker had Dapr, one managed-identity Service Bus rule and the run-bound Direct configuration. Retirement removed the subscription and run settings before the observer regained HTTPS. No case published to a queue or opened WAHA.

Timeouts at the worker update and at HTTPS restoration halted the operation. After inspection the two recovery paths restored the observer. Offline tests covered a lost response after a worker update, a wrong active revision, a stale UUID, active replicas, missing privileges, lost isolation, the wrong scaler and unexpected ingress. The workflow reads the control plane. It cannot attest to private consent or recipient observations.

The simulator cannot establish how Azure applies the patches, whether the linked session survives replacement or whether a broker event alone wakes the worker. See the [subsequent live trial](#f05-live-queue-delivery) for the Azure result.

### First live queue handoff

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) · [IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [Recovery procedure](../development/apphost.md#switch-the-approved-run-to-the-private-worker)

On 18 December 2026 UTC the [publisher access check](https://github.com/niobium-nz/intelliman/actions/runs/50248323190/job/154977306886) confirmed an explicit send action on `dispatchpostcommand`. The operator reported a successful fresh sign-in and preview, approval saved at 07:59:07 UTC and the tab closed. The [first read](https://github.com/niobium-nz/intelliman/actions/runs/50252883211/job/154992312630) saw one replica. A [conflicting sample](https://github.com/niobium-nz/intelliman/actions/runs/50253713185/job/154995011621) halted inspection until [both counters reached zero](https://github.com/niobium-nz/intelliman/actions/runs/50253856969/job/154995472665) at 08:07:36.

The [protected workflow](https://github.com/niobium-nz/intelliman/actions/runs/50253951457/job/154996175110) on `ae69d84b5187c3532327e367bdcef3e88b0fba36` verified stopped F06 consumers, empty queues, a single receiver and the scoped component. Azure reported managed Dapr `1.16.4-msft.18`, a 60-second handler timeout, a 20-second renewal setting, a 60-second broker lock and ten maximum deliveries. It detached HTTPS by 08:09:37. At 08:09:56 the next guard refused to change the containers because a replica was active.

Inspections of the detached approval at [08:11:24](https://github.com/niobium-nz/intelliman/actions/runs/50254310754/job/154997354490), [08:20:36](https://github.com/niobium-nz/intelliman/actions/runs/50255687364/job/155001934055) and [08:22:57](https://github.com/niobium-nz/intelliman/actions/runs/50256087503/job/155003231113) each found one replica. [PR #89](https://github.com/niobium-nz/intelliman/pull/89) added a separate guarded transition after zero. It was never used for this run. With insufficient time left to verify an idle worker and deliver safely, the trial was cancelled and permission removal requested. Do not reuse this approval. No worker was installed and no command was published. The failure concerns the change of hosting mode. It says nothing about delivery, settlement or lock renewal.

#### First F05 window recovery

On 18 December 2026 UTC, [PR #90](https://github.com/niobium-nz/intelliman/pull/90) merged as [`bf3fea9`](https://github.com/niobium-nz/intelliman/commit/bf3fea97655c0d483beb67404b968850d347352c). [Main CI](https://github.com/niobium-nz/intelliman/actions/runs/50258497268) passed 150 Python, 33 Node and 217 application tests. The [08:39 inspection](https://github.com/niobium-nz/intelliman/actions/runs/50258667300/job/155011892593) still found one detached approval replica. The [stop job](https://github.com/niobium-nz/intelliman/actions/runs/50258887597/job/155012623220) halted when the revision count and replica list differed. A [separate inspection](https://github.com/niobium-nz/intelliman/actions/runs/50259139650/job/155013436844) confirmed a manual stop at zero at 08:42:55. No power request was repeated.

The [cancellation](https://github.com/niobium-nz/intelliman/actions/runs/50259315127/job/155014060485) verified zero before replacing the approval and again before restoring HTTPS. Both F06 apps stayed stopped and both queues were empty at each check. The [08:46 inspection](https://github.com/niobium-nz/intelliman/actions/runs/50259731553/job/155015446219) verified the running observer with one replica. The [last publisher check](https://github.com/niobium-nz/intelliman/actions/runs/50257111042/job/155006378328) before recovery found the temporary permission. The [second window](#second-f05-window-before-authorization) records the separate removal check. This recovery established only that the app configuration could be restored.

Offline tests simulate a replica left after detachment, zero without a wake, delayed and persistent replica listings, permission loss and revision drift. The [fourth window](#from-approval-to-an-idle-worker) exercised detachment and the conditional stop in TEST.

#### Second F05 window before authorization

On 18 December 2026 UTC the operator Mac verified the first temporary publisher assignment was absent using the original receipt. The first approval remains cancelled. On protected [main at cf7d3db](https://github.com/niobium-nz/intelliman/commit/cf7d3db7f92d8fcdfb4354546851f9ec886753b7), a [management read](https://github.com/niobium-nz/intelliman/actions/runs/50265635026/job/155034845410) at 09:23:26 found the second approval app running with one active revision and zero replicas. That observation applies to the approval page. The private worker still needs its own automatic scale-down measurement.

The [09:24 inspection](https://github.com/niobium-nz/intelliman/actions/runs/50265817699/job/155035452913) found both Basic queues empty, a 60-second dispatch lock, a ten-delivery limit and managed Dapr `1.16.4-msft.18`. The workflow could no longer confirm publisher access. Separate management reads showed both synthetic consumers stopped. Neither inspection contacted the operator endpoint or submitted a command. A new trial requires a separate temporary grant, current private authorization and independent settlement and phone checks.

#### Second F05 preview

On 18 December 2026 UTC, protected [main at 57c020a](https://github.com/niobium-nz/intelliman/commit/57c020a4404ea3f0a4a9c30777bb332ed1b3998e) [verified the prepared approval page at zero](https://github.com/niobium-nz/intelliman/actions/runs/50270087490/job/155049945298) at 09:51:03. The second temporary grant was limited to the dispatch queue. The [workflow permission check](https://github.com/niobium-nz/intelliman/actions/runs/50270269324/job/155050567947) found the explicit send action at 09:52:19 and empty queues at 09:52:21.

Sender A reconnected without pairing. The saved destination produced a preview with the expected two lines. The operator could not see the Mac display in time to compare the destination privately. The two-minute preview expired with no submission, so the 30-minute permit never started. The tab was closed, the second grant was removed and both receipt checks confirmed absence. A [management read](https://github.com/niobium-nz/intelliman/actions/runs/50271021037/job/155053134368) observed one approval replica at 09:56:55. No worker was installed and no command was published. Follow the [private phone checks](../development/apphost.md#check-the-test-group-on-the-phone) before starting another preview.

At 10:02:06 UTC the [management check](https://github.com/niobium-nz/intelliman/actions/runs/50271862537/job/155055991600) confirmed the same approval run at zero. [Retirement](https://github.com/niobium-nz/intelliman/actions/runs/50271981896/job/155056750146) rechecked zero before the revision change and verified the read-only observer, dedicated storage, HTTPS access controls and Microsoft challenge by 10:04:10. Neither expired window can supply a permit for a future run.

#### Third F05 window before preview

On 18 December 2026 UTC, [preparation](https://github.com/niobium-nz/intelliman/actions/runs/50273690402/job/155062460220) on protected [main at 1d3e1aa](https://github.com/niobium-nz/intelliman/commit/1d3e1aae111c35ef7e089a6957e30a63c2da5c46) created a fresh approval run after the [observer reached zero](https://github.com/niobium-nz/intelliman/actions/runs/50273579770). The [permission check](https://github.com/niobium-nz/intelliman/actions/runs/50275126293/job/155066986479) confirmed dispatch send access at 10:21:48 and empty queues at 10:21:50.

The browser stopped responding before operator sign-in completed. The tab was closed before preview. No approval was requested, no worker was installed and no queue command was published. The operator Mac removed the third temporary grant and verified all three assignments absent using their separate receipts.

The [management check](https://github.com/niobium-nz/intelliman/actions/runs/50276567207/job/155071915347) observed the matching approval revision at zero at 10:30:48. [Retirement](https://github.com/niobium-nz/intelliman/actions/runs/50276691211/job/155072717600) rechecked zero and restored the read-only observer with its access controls by 10:33:06. A local page with synthetic data also stalled before a normal browser restart and rendered successfully afterwards. That check established browser readiness only. The [next window](#f05-live-queue-delivery) used a fresh run.

### F05 live queue delivery

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) · [IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [Protected main](https://github.com/niobium-nz/intelliman/commit/cf80f7684ba7d801ab0560778ffc84273b547906) · [Publication](https://github.com/niobium-nz/intelliman/actions/runs/50283161193/job/155094292319)

On 18 December 2026 UTC, the operator confirmed **one exact copy** on a receiving phone, including both lines, the public run ID and the emoji. The approved run was `c175711c-62d7-4d8d-826f-ea5191075e93`. Never publish it again. The three earlier windows ended without publication.

#### From approval to an idle worker

The [observer reached zero](https://github.com/niobium-nz/intelliman/actions/runs/50278272029/job/155077699146) before [preparation](https://github.com/niobium-nz/intelliman/actions/runs/50278391350/job/155078479302). [Management](https://github.com/niobium-nz/intelliman/actions/runs/50278810343/job/155079529043) matched the new approval run. The Mac verified all three prior grants absent before creating a separate dispatch-only grant. The [access check](https://github.com/niobium-nz/intelliman/actions/runs/50279079709/job/155080431886) found send permission and empty queues. The operator checked the current group and text privately, authorized one delivery and confirmed the result afterwards. The approval page closed immediately after it saved the permit.

| UTC | Observation |
| --- | --- |
| 10:56:54 | [Approval revision](https://github.com/niobium-nz/intelliman/actions/runs/50280738979/job/155086111136) running at zero. |
| 10:58:47 to 11:00:55 | [Detaching web ingress](https://github.com/niobium-nz/intelliman/actions/runs/50280853630/job/155086828847) woke a replica. The guarded stop and [separate inspection](https://github.com/niobium-nz/intelliman/actions/runs/50281206882/job/155088150516) confirmed offline approval at zero. This manual stop applied only to the intermediate revision. |
| 11:03:19 | [Private worker](https://github.com/niobium-nz/intelliman/actions/runs/50281477886/job/155089042929) running with one replica. |
| 11:08:42 to 11:10:58 | The Mac observed automatic scale-down to zero. [Independent inspection](https://github.com/niobium-nz/intelliman/actions/runs/50282728158/job/155093193771) confirmed the paired worker at zero at 11:09:55. [Direct inspection](https://github.com/niobium-nz/intelliman/actions/runs/50282962365/job/155093623893) confirmed zero without ingress, the sole expected direct receiver, empty queues and both F06 roles stopped without draining replicas. Reader B stayed paused. |

#### What the worker processed

The deployed containers matched `docker.io/niobiumnz/intelliman@sha256:46aa10ca41d6f68a214e63b65e612ddc0bd650ddd78f5e0ed373e938869f5f31` and `devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf` (WAHA Core 2026.11.1, NOWEB). The [sender supervisor](../../scripts/poc/sender.cjs) checks its Azure Files ownership witness and linked session. The [one-use handoff](../../scripts/poc/direct-attempt.cjs) requires those checks, fresh destination verification and the exclusive claim. The single worker reconnected using persisted credentials without pairing. No separate duration was measured for acquiring ownership.

Azure reported managed Dapr `1.16.4-msft.18` before and after publication. The scoped component had one handler, `handlerTimeoutInSec=60` and `lockRenewalInSec=20`. The Service Bus Basic queue used a 60-second lock and a ten-delivery limit. The managed-identity scaler watched `dispatchpostcommand` with a one-message threshold and zero to one replicas.

The [single publisher](../../scripts/ci/azure_publish.py) used Dapr 1.19.3 without subscriptions. Its checks observed zero before and after publisher startup at 11:12:18 and 11:12:34. It submitted one `DispatchPostCommand` as a Dapr CloudEvent at 11:12:34.852 during the original permit. No operator HTTP request, other publisher or manual replay intervened. The publisher returned HTTP 204 after 1.9 seconds. The runner first saw a replica by +9.3 seconds and verified the unchanged worker and empty queues by +80.1 seconds. These polling times are upper bounds.

| Worker observation | UTC | Measured result |
| --- | --- | --- |
| [Callback entry](../../src/Intelliman.Server/Poc/TransportProbe.cs) | 11:13:24.656 | Delivery 1 with 59,344 ms left on the reported initial lock |
| [Session readiness](../../src/Intelliman.Server/Poc/SenderStartup.cs) | 11:13:31.605 | `WORKING` after 6,948 ms within the 30-second startup budget |
| Private handoff | 11:13:34.619 | Confirmed after 3,012 ms |
| Callback decision | 11:13:34.619 | `SUCCESS` after 9,963 ms from callback entry |

Times come from the matching dispatcher observations. The workflow verified the same ordered receipt twice. The callback finished within both the handler budget and the reported initial lock. It did not require an extension. The configured interval gives no evidence of an actual renewal. Callback duration excludes queue activation and settlement.

The operator Mac removed the temporary sender assignment promptly after the publication checks and independently verified its absence using the fourth receipt.

#### Settlement and cleanup

[Azure Monitor](https://github.com/niobium-nz/intelliman/actions/runs/50284696211/job/155099537703) returned all ten one-minute samples for the dispatch queue from 11:11 inclusive to 11:21 exclusive UTC. The 11:13 sample recorded one incoming message. The 11:14 sample recorded one outgoing message and one completion. All other counts were zero, including all abandonment counts. The buckets are aggregate observations without message identifiers. The single publication, isolated consumer, matching first-delivery receipt, empty queues and phone check connect that completion to this trial.

The worker automatically returned to zero at the 11:18:42 management observation. [Protected inspection](https://github.com/niobium-nz/intelliman/actions/runs/50284344610/job/155098759402) confirmed zero at 11:20:03 before retirement.

[Retirement](https://github.com/niobium-nz/intelliman/actions/runs/50284806962/job/155100335744) removed Dapr and the queue rule after rechecking zero. It stopped before restoring HTTPS because the revision check could not confirm that only the ready revision was active. No publication or retirement command was repeated. [Inspection](https://github.com/niobium-nz/intelliman/actions/runs/50285272916/job/155101839548) found one isolated offline observer replica. The [guarded stop](https://github.com/niobium-nz/intelliman/actions/runs/50285493925/job/155102641454) and [separate check](https://github.com/niobium-nz/intelliman/actions/runs/50285843676/job/155103832666) confirmed zero without re-enabling the approval. [Restoration](https://github.com/niobium-nz/intelliman/actions/runs/50286067712/job/155104668877) verified the observer configuration at 11:31:31 and started the read-only revision at 11:31:53 with both F06 apps stopped and both queues empty. The Mac confirmed the active revision had web ingress, no Dapr and no queue rule. A [management-only check](https://github.com/niobium-nz/intelliman/actions/runs/50287263060/job/155108236026) at 11:37:36 verified the read-only destination resolver running with one active revision and zero replicas.

### Direct publisher rehearsal

[IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [Run procedure](../development/apphost.md#observe-a-single-direct-publication) · [Offline checks](../../scripts/ci/test_azure_publish.py)

On 17 December 2026 UTC, the local lab supplied the exact Python command to an isolated Dapr 1.19.3 and Redis publisher. The approval process exited before publication. One event was waiting with no subscriber when the publisher exited. The Dispatcher and the pinned WAHA controller with a simulated socket then started. With synthetic delivery count 1, the receipt parser observed 58,750 ms of initial lock time, 2,115 ms waiting for WORKING, 43 ms for the private handoff and 2,164 ms to SUCCESS.

Redis had no pending event or lag and no preprocessing input. The separate loopback duplicate returned RETRY. The parser rejected the combined records and a new worker could not repeat the simulated submission. Offline checks also covered incomplete run history, a changed baseline, unconfirmed publication, a competing role, subsequent receipt changes, lock ambiguity and an unsettled queue.

The lab injected the metadata and used a local Redis component. The [live F05 run](#f05-live-queue-delivery) used Service Bus Basic and the paired sender.

### Direct delivery metadata

[IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [Protocol and interpretation](../development/build-and-run.md#read-the-direct-callback-diagnostics)

On 17 December 2026 UTC the isolated lab above supplied synthetic metadata through the Dapr 1.19.3 publisher and Redis 7.4.12. Each run queued a single event with a reported delivery count of **2** and a synthetic GMT expiry. This tests that the receiver reads the count independently of the number of callbacks. The local binary's build information identified Dapr components-contrib 1.19.3 and Azure Service Bus Go SDK 1.7.1. Redis handled the input. No Service Bus connection was made.

| Final run | Reported delivery | Initial time left, synthetic | Readiness wait | Private handoff | Time to decision |
| --- | --- | --- | --- | --- | --- |
| 1 | 2 | 58,569 ms | 1,592 ms | 12 ms | 1,607 ms |
| 2 | 2 | 58,939 ms | 1,547 ms | 11 ms | 1,560 ms |
| 3 | 2 | 58,424 ms | 1,545 ms | 11 ms | 1,559 ms |

Each command reached the simulated socket once. The separate loopback duplicate reported both fields as unknown and returned `RETRY`. A fresh sender process could not repeat the submission. The application tests covered duplicate, absent, malformed and out-of-range fields, clock offsets, redaction and both callback decisions. The separate startup test returned `RETRY` for a QR request, failed session and stalled request. The stalled request was cancelled at 30,018 ms.

These local timings exclude queue activation and settlement. The [paired run](#what-the-worker-processed) records the managed runtime, delivery count and measured lock budget.

### Local Dispatcher startup wait

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) · [IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [Reproduce the local test](../development/build-and-run.md#local-dispatcher-startup-wait)

On 17 December 2026 (New Zealand), three isolated Linux runs used the Release Server with ASP.NET 10.0.16, Dapr 1.19.3 stable components, Redis 7.4.12 and a Node 24.22.3 status stub. Each standalone Dapr publisher stopped after one Direct input. Redis held one event with no consumer group before Dispatcher started. The callback observed HTTP 503 and then `STARTING`. Health and authorized status remained available while anonymous QR access was denied. Once the stub returned `WORKING`, the single callback acknowledged the exact `no-send` fixture. Each run ended with zero pending entries and lag and no preprocessing input.

| Callback observation | Run 1 | Run 2 | Run 3 |
| --- | --- | --- | --- |
| Startup wait until simulated readiness | 1,545 ms | 1,539 ms | 1,544 ms |
| QR required and failed controls | Both returned `RETRY` after one read each | Same | Same |
| Deadline during initialization | `RETRY` at 29,997 ms | `RETRY` at 30,010 ms | `RETRY` at 30,013 ms |

The second and third runs deliberately stalled the last HTTP read and verified that the deadline cancelled it. Run 3 used the final clock implementation. A separate automated test advanced the clock past the deadline before the timeout timer fired. A late `WORKING` result returned `RETRY`.

Times measure the in-handler wait. Failure controls used separate loopback requests without queue delivery. The test allows 30 seconds for initialization inside one callback, leaving a nominal 30 seconds of the observed F06 timeout for the rest of the work. This is a candidate budget. While the sidecar is unavailable, starting or stopped during handoff, the handler waits 500 ms between status reads. The deadline includes the reads. Tests also verified caller cancellation and rejection of an incorrect session, publisher, run or destination.

Only the status response was simulated in the callback. No live WAHA instance, authenticated owner, Azure queue, managed scale or send was exercised here. A working status alone cannot authorize a send. The [live F05 run](#f05-live-queue-delivery) measured the real reconnect and delivery.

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

### Offline NOWEB file updates

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) F03/F04 · [Run the offline check](../development/build-and-run.md#offline-noweb-storage-check)

On 16 December 2026 (New Zealand) the [storage test](../../scripts/poc/waha-auth.cjs) exercised the pinned NOWEB 2026.11.1 local store and authentication factory using synthetic, unregistered records. Docker VFS lacked room for four full vendor containers. For this run we mounted the pinned vendor application files, dependencies and Node 24.22.3 executable read-only on a smaller Linux base. Four fresh network-isolated containers used one new local Docker volume for the NOWEB directory. No reader files or real account credentials were mounted.

| Observation | Scope |
| --- | --- |
| Replacing a record | An open file descriptor still read the old revision while a new read saw the replacement. A second write and later reread retained the new synthetic record and key. |
| Local metadata | Each process created its own SQLite database. A disposable table write produced WAL and shared-memory files outside the volume. Only the NOWEB directory was reused. |
| Loss of write access | Credential and key writes both rejected a read-only mount. A key removal returned without error while readback still found the key. The writable update later removed it. |
| Diagnostic exposure | During recovery of a malformed synthetic fixture, the vendor error stream included its marker. The test intercepted the output in memory and recorded only the finding. |

This early test left the storage and ownership questions open. The [Azure share tests](#synthetic-noweb-on-azure-files), [live update](#controlled-delivery-and-credential-update) and [runtime ownership checks](#runtime-ownership-during-replacement) document the subsequent findings. A successful key-store call alone cannot establish durable removal.

### Synthetic NOWEB on Azure Files

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) F03/F04 · 16 December 2026, New Zealand · [Procedure](../development/build-and-run.md#synthetic-azure-files-check)

[PR #62](https://github.com/niobium-nz/intelliman/pull/62) merged at [2492b8e](https://github.com/niobium-nz/intelliman/commit/2492b8e596aef7f8b86677767ce8a20a75235d66). [Main CI](https://github.com/niobium-nz/intelliman/actions/runs/49767348932) passed 49 policy and 136 application tests with 542/546 authored lines covered (99.27%). The separate [Azure run](https://github.com/niobium-nz/intelliman/actions/runs/49767531846/job/153318068895) **failed overall**. Trial `8996f7ad-eeca-4b56-af25-77533848d992` used a dedicated Standard LRS account, a 1 GiB SMB quota and manual jobs in the TEST Consumption environment. Azure validated the template and the runner verified the account, mount and pinned job definitions.

| Phase | Observed outcome |
| --- | --- |
| Seed, update, verify | Three fresh jobs succeeded. The runner first observed success after 40.1, 39.8 and 34.1 seconds respectively. The [pinned script](https://github.com/niobium-nz/intelliman/blob/2492b8e596aef7f8b86677767ce8a20a75235d66/scripts/poc/waha-auth.cjs) exercised NOWEB 2026.11.1 with Node 24.22.3. The vendor repositories wrote and reopened synthetic configuration, credentials and keys, including deletion of a retired key. Each job used fresh SQLite metadata off the share. |
| Owner and peer | Both jobs failed. The runner observed those failures after 211.6 and 210.8 seconds. It started both before waiting for the owner, then checked the peer. These are polling observations, not individual execution times. The file-lock experiment did not establish exclusion and handoff. The statuses alone cannot distinguish overlapping ownership from a failed marker exchange. |

The first trial exercised vendor storage modules and a separate `flock` experiment. A [later check](https://github.com/niobium-nz/intelliman/actions/runs/49770739785/job/153328984865) found the original `held` marker. The `refused`, `releasing` and `acquired` markers were absent. We cannot confirm that the peer was refused or identify why it never recorded refusal.

**Directory handoff passed on the synthetic share.** [PR #63](https://github.com/niobium-nz/intelliman/pull/63) merged at [d4db5e3](https://github.com/niobium-nz/intelliman/commit/d4db5e3c838f8946b8b36ab64612f10b5a08c170). [Main CI](https://github.com/niobium-nz/intelliman/actions/runs/49770553215) passed 51 policy and 136 application tests with 542/546 lines covered. [Trial f980a614-08fe-49b7-9112-1d85892a4ef4](https://github.com/niobium-nz/intelliman/actions/runs/49770739785) ran five fresh manual jobs against the same SMB binding with a new directory.

| Phase | Runner observation |
| --- | --- |
| Seed, update, verify | All succeeded after 32.9, 41.1 and 46.7 seconds of observation respectively. The vendor storage checks passed again. Both fresh processes refused a separate abandoned directory claim. |
| Owner and peer | Both succeeded after 41.6 and 40.8 seconds of observation. Exclusive directory creation refused the peer while the first claim was held. Only after a clean release could the peer claim and release the same path. |

The two trials used synthetic records only. Neither started a WAHA server or used a linked session. An abandoned claim prevents automatic replacement. Never clear it while an earlier runtime could still operate.

### Unpaired runtime on Azure Files

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) F04 · 16 December 2026, New Zealand · [Procedure](../development/build-and-run.md#unpaired-runtime-on-the-synthetic-share)

[PR #64](https://github.com/niobium-nz/intelliman/pull/64) merged at [68e408a](https://github.com/niobium-nz/intelliman/commit/68e408a9458ee5735d8076571648720c7427fec9). [Main CI](https://github.com/niobium-nz/intelliman/actions/runs/49773814151) passed 54 policy and 136 application tests with 545/549 lines covered. [Azure trial 5510a470-de73-4105-a412-018391ef9421](https://github.com/niobium-nz/intelliman/actions/runs/49774025425/job/153340178382) passed both manual jobs on the synthetic share. The [original supervisor](https://github.com/niobium-nz/intelliman/blob/68e408a9458ee5735d8076571648720c7427fec9/scripts/poc/waha-runtime.cjs) ran WAHA NOWEB 2026.11.1 and Node 24.22.3 without a C# process.

The holder refused overlap, detected loss of its synthetic storage path and confirmed WAHA exit. After storage returned, it checked the witness and released ownership. The successor recovered the updated stopped configuration with fresh metadata. It detected a lost witness, stopped WAHA and left the claim intact. Both jobs refused another claim. The runner observed success after 55.2 and 53.8 seconds respectively. Those intervals cover observation of each whole job. No duration for WAHA shutdown alone was measured. The share stayed online.

### Dispatcher failure with an unpaired WAHA process

The [public image workflow](https://github.com/niobium-nz/intelliman/actions/runs/49775768165) built the Server at `68e408a`, checked all three isolated roles and compared the anonymously pulled image with the tested image ID. A second anonymous Docker pull confirmed the same ID and passed the three role checks.

- Image `docker.io/niobiumnz/intelliman@sha256:99ad9d0309a35392849e5c8db7413f5b9dc41db6b676db383a0ae8d65ff102b5`
- Linux AMD64 image ID `sha256:378041329bb095f010bb21a9b5ac107d35404cfab000f714d436f21b2b0304d6`

Two network-isolated local rehearsals passed with opposite startup orders. Docker VFS ran out of space during an earlier setup. The successful runs mounted the published Server files, its .NET runtime and the vendor application files read-only in four lightweight containers. Each Dispatcher shared loopback with its own WAHA supervisor. The successor-first run used the scripts extracted from the compiled AppHost template.

While the first Dispatcher was down, the second job still could not take the claim. The restarted Dispatcher observed the same stopped session. Before and after WAHA availability, HTTP health was available and the protected status and QR routes reported unavailable. While stopped, the session returned `STOPPED` and QR requests returned 409. The observer denied anonymous QR access. No QR was issued. The lab used private random test credentials only. A third local run used the published Docker image directly for the first Dispatcher and read-only mounted files for the other three containers. It also passed.

[PR #65](https://github.com/niobium-nz/intelliman/pull/65) · [Main d6717d5](https://github.com/niobium-nz/intelliman/commit/d6717d5c68b93381ef1ccf7f8377572f8a9f3fbb) · [CI](https://github.com/niobium-nz/intelliman/actions/runs/49778469955) · [Azure TEST run](https://github.com/niobium-nz/intelliman/actions/runs/49778696458/job/153356385073)

On 16 December 2026 (New Zealand), both manual Container Apps jobs passed trial `d21e595e-7738-46cb-b81b-c4a394f9b255`. The runner observed completion after 59.8 and 59.1 seconds respectively. These timings cover entire jobs. The first supervisor confirmed C# exit 137 and a refused HTTP connection. The same unpaired WAHA process survived. The competing job was refused twice, including while C# was down. After restart the Dispatcher observed `STOPPED`. Health checks passed during WAHA handoff. Anonymous QR requests were denied and no QR was issued.

The first WAHA exited on loss of its disposable path and the successor exited on loss of its ownership record. Both jobs refused the abandoned claim. Azure Files remained online. The test killed a process inside a job. It did not evict a replica or roll out a revision. The [linked replacement](#runtime-ownership-during-replacement) was checked separately.

### Local storage loss and runtime exit

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) F04 · [Run the isolated lab](../development/build-and-run.md#local-waha-storage-loss)

On 16 December 2026 (New Zealand), two independent Linux containers ran the [fault experiment](../../scripts/poc/test-waha-guard.mjs). Docker VFS could not accommodate another full vendor image copy. These runs used the pinned NOWEB 2026.11.1 application, dependencies, Node 24.22.3 and `flock` mounted read-only on the smaller ASP.NET Linux base. Each container had no external network and used fresh temporary storage. The experiment rejected separate attempts to run as root and without the temporary mount.

The supervisor held an exclusive local file lock through child exit. It checked the lock path and wrote, synced, read and deleted a unique marker before startup and at roughly half-second intervals. NOWEB discovered an empty pre-created session directory as an existing session in the initial setup. The measured runs let NOWEB create the directory and then checked writes there. No real credential, QR or chat was used.

| Injected fault | Run 1 | Run 2 | Observation |
| --- | ---: | ---: | --- |
| Remove write permission on the session directory | 69 ms | 52 ms | The probe saw `EACCES`. WAHA stopped and a new owner could not start it until permissions returned. |
| Rename the lock file after restart | 210 ms | 74 ms | The new runtime read the previous stopped configuration. The missing path produced `ENOENT` and WAHA stopped. |

Times run from fault injection through confirmed process exit. Both runtimes in each run refused a competing owner and had stdout and stderr connected to `/dev/null`. This keeps the vendor diagnostic from reaching either stream in the test. The supervisor used `SIGKILL`. No credential was being updated at termination.

**Earlier file-lock experiment.** These timings depend on the polling phase. Renaming a lock can allow a different inode to be opened before the old process exits. This test detects path loss and does not prove mutual exclusion across that interval, on Azure Files or during a network partition. See the [later directory claim tests](#runtime-ownership-during-replacement). The lab has no deployment effect.

### Protected session observation in the local lab

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) F02/F04 · [IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) F08 · [private operator check](../development/build-and-run.md#private-operator-probe)

On 16 December 2026 (New Zealand) an unpaired NOWEB 2026.11.1 instance and a C# TEST Edge ran in a shared Docker network namespace. No ports were published. The reader's status route returned only `STOPPED`. Requests without the operator credential were denied, the sender alias was absent and the QR route returned HTTP 409 while stopped. After a local session start the protected route returned an uncached PNG in `SCAN_QR_CODE`. The test checked the response in memory and stopped the session without displaying or saving a QR.

The second WAHA container could not take the same volume lock while the first process was alive. It exited with code 73. After the original stopped, the replacement loaded the stopped configuration with new temporary metadata and reached QR readiness. The first instance then loaded the stopped configuration again. No account was linked in this check.

A separate network-isolated TEST Dispatcher experiment used ASP.NET 10.0.16, the same NOWEB and Node binaries, fresh temporary storage and no reader data. Docker VFS could not fit another full image copy. The test ran the vendor code and C# as separate processes in one non-root container. It exercised a local file lock and a stopped session only.

1. With WAHA absent, health returned 200. Authenticated sender status and QR returned 503. Once WAHA started, status returned only `STOPPED` and QR returned 409. The reader alias was absent and anonymous QR access returned 403.
2. Competing WAHA startup exited with 73 before and after forced termination of Dispatcher. WAHA kept the updated stopped configuration. A fresh Dispatcher observed that session.
3. During WAHA replacement, health stayed available and authenticated requests returned 503. With new metadata and the previous local NOWEB directory, the replacement loaded the updated configuration and the protected routes returned to the stopped state.

[PR #50](https://github.com/niobium-nz/intelliman/pull/50) merged the [local incoming group check](../development/build-and-run.md#local-whatsapp-reader-check) as [`9e28986`](https://github.com/niobium-nz/intelliman/commit/9e289860baeab0934cbe09e145fbfd79668b9c2a). [Main CI](https://github.com/niobium-nz/intelliman/actions/runs/49540322354) passed 27 policy and 125 application tests with 446/450 authored lines covered (99.11%). An offline server simulated WAHA HTTP and WebSocket events. The reader ignored messages from another group and its own account. Run `0c55aba8-a54b-46d5-b416-f3a2a3dda78b` produced two direct no-send events on local Dapr and Redis. The independent Azurite read matched the simulated photo.

The simulated pair exercised the local pipeline without an authenticated group. See the [later live sender trial](#controlled-delivery-and-credential-update) for the separate Azure account.

### Live TEST reader and local volume reuse

[IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) F08 · [Local reader procedure](../development/build-and-run.md#local-whatsapp-reader-check)

On 16 December 2026 (New Zealand) the operator linked a dedicated TEST reader in local Linux Docker. The lab used the NOWEB 2026.11.1 application from the [pinned image](../../scripts/poc/waha-local.sh) with no published ports or Docker logs. A private loopback controller handled the QR and session status. Only `/app/.sessions/noweb` persisted on the reader volume. The SQLite metadata and temporary media directories were separate memory-backed mounts. History storage, full sync, presence and automatic session starts were disabled.

1. The first QR attempt ended before verification. No linked identity or session keys were found. The vendor default used WhatsApp Web `2.3000.1056179073`. For the new attempt, both containers used `WAHA_NOWEB_WA_VERSION=2.3000.1059190106`, the revision observed from WhatsApp Web that day. The controller also handled transient QR and connection changes. The new attempt succeeded. The evidence does not isolate the cause of the earlier failure.
2. After the scan, WAHA reported `WORKING`. The controller checked the identity in memory, verified local credential and key files and confirmed that no SQLite files appeared under the shared directory. It stopped the first session and container before starting a replacement on the same volume. The replacement returned to `WORKING` with the same identity and no second QR.
3. The initial capture stopped before the listener opened. The same replacement container reconnected again with the saved authentication. A private selector offered only uniquely named groups where the reader was an ordinary member. The [reader](../../scripts/poc/whatsapp-reader.cjs) checks the selected name and membership again before accepting events.

The [reader harness](../../scripts/poc/edge-local.sh) and Release assemblies came from [`ee99895`](https://github.com/niobium-nz/intelliman/commit/ee998952f575fafc077081fc997181a3287e8d73), with the same Git tree as [PR #50](https://github.com/niobium-nz/intelliman/pull/50) on main. The private controller and group selector were local test tools. They are outside the deployed application.

The account and group details, QR, session files and sample contents stay out of the repository. This experiment concerns local reader authentication. It cannot establish delivery, Azure Files semantics or exclusive ownership for the independent Azure sender.

### Live group capture and verification

[IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) F08 · 16 December 2026, New Zealand · [Procedure](../development/build-and-run.md#local-whatsapp-reader-check)

The second TEST account, **Reader B**, linked with WhatsApp Web `2.3000.1059312063`. The lab ran NOWEB 2026.11.1 and Node from the pinned WAHA image as read-only mounts in lightweight containers. The replacement used the same isolated authentication volume and returned to the same identity. It later reconnected again without a QR after the original setup container was removed.

The [reader at 8941b2c](https://github.com/niobium-nz/intelliman/blob/8941b2cc15aec90f6d05ba293f3e0f2408517ebf/scripts/poc/whatsapp-reader.cjs) checked ordinary membership and matched two distinct incoming messages in the selected group. It downloaded the captioned photo before passing the pair to the local lab. Docker started Redis, Azurite and Dapr. The Edge runner was destroyed before it started. No Blob readback or event verification was established for this pair. Cleanup discarded the samples.

Storage pressure is the likely cause. The Docker 29.9.2 VFS host had about 1,179 MiB free after the failure. A successful synthetic run with the original layout used about 1,646 MiB at peak. The controller did not retain the original Docker error. With the smaller Dapr base and advance runner allocation, a synthetic run used about 1,260 MiB. The simulated reader and the input fixture both passed independent Blob readback and two no-send event checks. The live result below uses a fresh pair.

**F08 PASS on 16 December 2026 at 21:37 NZDT.** Run `d5ced06f-8041-45d0-91ab-d4f1d8bb755b` completed after the operator selected the TEST source again. The private controller reserved the verification container before opening the listener. The operator saw the success result and the controller recorded the verified run ID followed by `complete`.

| Check | Live observation |
| --- | --- |
| Reader | Reader B resumed from its dedicated local volume. The reader rechecked the selected group ID, name and ordinary membership before listening. Two distinct incoming messages matched the fresh challenge. |
| Media | The lab decoded the captioned photo. Edge checked the media reference and SHA-256 digest. An independent consumer read the Blob from TLS Azurite and matched its bytes to the received image. |
| Events | Dapr 1.19.3 published two distinct `dispatchpostcommand` CloudEvents to local Redis. The verifier compared the original IDs, text, caption, timestamps and media references against the inputs. Both destinations were `no-send`. The preprocessing stream was empty. |
| Cleanup | The verifier exited successfully. The temporary services and private sample files were removed. Reader B stopped with its authentication volume retained. No WhatsApp send, membership change or Azure publication occurred. |

The live run used the private controller, the [reader from #59](https://github.com/niobium-nz/intelliman/pull/59), the Release test assemblies described [above](#live-test-reader-and-local-volume-reuse) and the [handoff verifier](../../scripts/poc/whatsapp_handoff.py). Its local launcher used the preparation order and smaller Dapr base reproduced in [#60](https://github.com/niobium-nz/intelliman/pull/60). The repository CLI was tested separately with synthetic input.

The owner assigned the first linked TEST account to **Sender A** and the second to **Reader B**. The initial reader session on A is retired from reading. Sender A [later linked independently in Azure](#linked-azure-sender-and-test-destination). The operator selected one TEST destination separately. The [role assignment](../development/deployment-inputs.md#4-manual-destination-administrator-inventory) grants no posting access.

## CheckpointNZ public provider experiment

[IM-103 probe](../../scripts/poc/facebook.py) at the same harness revision · [earlier discovery](facebook-public-read.md) · [provider endpoint](https://docs.scrapecreators.com/v1/facebook/profile/posts/)

This initial experiment identified **ScrapeCreatorsPublic** as the candidate. The [subsequent live check](#live-page-and-local-publication) selected it for the MVP. Facebook remains required. No personal Facebook login, Page administrator token, Meta Graph or browser session was used. PPCA applies only if a later decision selects Graph.

| Observation | Result |
| --- | --- |
| Access | Four connected-service requests, one credit each. One public profile lookup for [CheckpointNZ](https://www.facebook.com/CheckpointNZ/), one initial posts request by URL, one continuation by profile ID and returned cursor, then one fresh first page by profile ID. |
| Identity | The active business profile URL matched the requested Page. The returned numeric profile ID differed from the ad library Page ID. All nine post observations matched the profile ID in `author.id`. Use exact equality against that provider identity. No independent Graph identity claim. |
| Paging and repeat | Three posts per read. The continuation returned three additional IDs and a different cursor. All three original IDs reappeared on the fresh read. Six distinct posts had text, publication time and a permalink. |
| Media | Three non-video image references returned HTTP 200 and decoded fully as 1080 × 1080 JPEGs (194634, 85460 and 121180 bytes). A fourth record included video metadata and an image. The probe skipped that ambiguous record for image retrieval. |
| Limits | No real mismatched author occurred. Offline tests reject absent and unrelated authors and skip link/video previews. Mixed media, album completeness, sustained access, polling progress, initial read policy and integration with the Edge are open. |

The connected service supplied the provider responses. We passed the relevant fields in memory to `--stdin` and fetched the CDN images separately without service credentials. Only aggregate observations are retained here. The direct keyed HTTP path was still untested at this stage. The probe never uploads, queues or sends a post.

Python 3.12.14 and Pillow 13.0.0 were used. The first command ran six offline tests at this revision and nine at the live check below. The optional second command makes four service requests plus photo reads. Use it only with an approved request budget and `SCRAPECREATORS_API_KEY` supplied through the secret environment. Do not save response bodies, post content, author IDs, cursors, signed URLs or tokens as evidence.

```sh
python3 -B -m unittest discover -s scripts/poc
python3 scripts/poc/facebook.py --live
```

## Isolated Facebook media

[IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [capture probe](../../src/Intelliman.Core/Poc/FacebookCaptureProbe.cs) · [Docker harness](../../scripts/poc/facebook-local.sh) · [reproduction](../development/build-and-run.md#isolated-facebook-media-probe)

**PASS for synthetic media and local publication on 15 December 2026.** A test started the Server in process as a TEST Edge in Direct mode, with only the Facebook watcher configured. It explicitly passed the probe a fictitious Page, matching author, caption, publication time, permalink and two distinct 1 × 1 PNGs. No provider, WAHA or Azure connection was available.

1. The first Blob upload returned HTTP 400. With the account in the hostname on port 10000, Azure.Storage.Blobs 12.29.2 generated a container URL without a Blob name. A local URI check reproduced this and preserved the object path on port 10443. The harness uses that port and an ephemeral TLS certificate.
2. Niobium.File and Niobium.File.Blob 5.0.0 wrote the photos through `IFileService` to a precreated private `intelliman-media` container in Azurite 3.35.0. The probe refused replacement and container creation. It read back both files and matched their SHA-256 hashes before publication.
3. Dapr 1.19.3 stable components returned HTTP 204. Redis 7.4.12 recorded exactly one `dispatchpostcommand` CloudEvent from the Edge and zero `preprocesspostcommand` entries. The complete command matched the expected job ID, Page and post identity, caption, timestamps, permalink, ordered Blob names, content types, hashes and single `no-send` destination. The event carried no image bytes, CDN URL or storage credential.
4. On repeat run `c09abbee-678a-451f-8adf-4bfec3426ef4` a separate SDK client with a read-only SAS retrieved each object by its logical name. Both downloads matched the original PNGs byte for byte. The harness checked the serialized command against the same names and digests and removed the containers.

The [offline tests](../../tests/Intelliman.Server.Tests/FacebookCaptureTests.cs) reject mismatched or missing authors and invalid inputs before writing. A failed second write or missing or altered second photo prevents publication. A rejected text-only publication propagates after one attempt. There is no compensation for a partial write.

This synthetic experiment began with decoded fixtures and used temporary SAS access on loopback with emulator API version enforcement disabled. The live observation below connected the public reader to the C# probe using the same isolated services.

## Live Page and local publication

**F07 PASS on 16 December 2026 (New Zealand).** [PR #48](https://github.com/niobium-nz/intelliman/pull/48) merged as [`005ad33`](https://github.com/niobium-nz/intelliman/commit/005ad332853ff7e588c0d6628ce1d35a2f811dd8). [Main CI](https://github.com/niobium-nz/intelliman/actions/runs/49536442868) passed 27 policy and 123 application tests with 423/427 authored lines covered (99.06%).

The [protected TEST workflow](https://github.com/niobium-nz/intelliman/actions/runs/49536639271) passed nine offline checks and the synthetic media test before reading the configured [CheckpointNZ Page](https://www.facebook.com/CheckpointNZ/). Only the public reader received the repository secret `SCRAPECREATOR_KEY`. The [harness](../../.github/workflows/facebook-poc.yml) made four direct ScrapeCreators requests and downloaded a photo separately from the CDN.

| Check | Observed result |
| --- | --- |
| Page and authorship | The returned public active Page URL matched the configured URL. The reader matched each post's author ID to its numeric Page ID. Each of the three post reads yielded three matches. |
| Paging and repeat | Three new IDs on continuation. All three original IDs reappeared on a fresh read by Page ID. All six distinct posts had text. |
| Original photo | One captioned post supplied a 208,844-byte JPEG. Pillow decoded it at 1080 × 1080. The TEST Edge verified the Blob hash through Niobium and the independent consumer read matched the bytes. |
| Direct publication | Run `c748d73a-eab4-40fa-a1bd-c41f3ef3ebd3` produced one `dispatchpostcommand` CloudEvent. The Page/post IDs, text, permalink, publication time, media reference and digest matched the observation. The only destination was `no-send`. |

Select **ScrapeCreatorsPublic** for the functional MVP. This proves the bounded source check through local Dapr, Redis and TLS Azurite on a disposable runner, with no Edge WAHA. The reader retained no sample artifact. Four earlier connected-service requests and four direct requests are recorded across the two experiments. No further provider calls are required for this result.

Azure data access, continuous polling, other Pages and WhatsApp delivery are outside this result. A deployment still needs its own Page mapping, first-read boundary and allowed destinations. See [IM-109 #15](https://github.com/niobium-nz/intelliman/issues/15).

## Release owner decision

**Go for the functional Direct MVP · 18 December 2026 UTC · [IM-104 #10](https://github.com/niobium-nz/intelliman/issues/10)**

The release owner approved the [eight functional MVP items](../backlog/ISSUE_INDEX.md#m1---small-production-mvp) and their scoped Niobium package releases. F01 through F08 passed at the scopes above. No required check failed or remained unexecuted. Production rollout, new live messages and membership changes each need separate authorization.

- Release the shared adapters through the Niobium review and publication process. Verify the published versions before pinning them in Intelliman. Keep TEST and PROD isolated.
- Keep WAHA Core NOWEB in the Azure Dispatcher. Persist the [selected authentication files](#controlled-delivery-and-credential-update) on its dedicated Azure Files share. Keep SQLite metadata local. Preserve both logins, the original destination and the single-use reservations. Reader B stays paused.
- Keep the Facebook-only Edge independent of WhatsApp. Use ScrapeCreatorsPublic for configured, approved Pages. Each activation needs verified access, a Page mapping, the first-read boundary and destination selection. Verify Blob access for stored media separately from the inline image trial.
- IM-105 and IM-106 cover the shared Dapr and WAHA adapters. IM-107 supplies contracts, storage and composition. IM-108 through IM-110 cover the optional reader, Facebook capture and original-content dispatch. IM-111 and IM-112 cover deployment and pilot verification. A production pilot still requires its own approval.
- Separate writes can lose work. Partial fanout can duplicate posts and require manual intervention. A single successful trial cannot guarantee exactly-once delivery, prolonged lock renewal or recovery from arbitrary failures. [M2](https://github.com/niobium-nz/intelliman/issues/3) tracks reliability work. The later performance, AI and administration work stays outside the MVP gate.
