# Optional WhatsApp reader

<a id="rule-reader"></a>

<!-- rule:reader -->
Bind the Edge reader to one account, its own WAHA session volume and authorized source groups. Enable capture separately from watcher configuration. Preserve inbound filtering and source identity across reconnects. Keep reader credentials, session files and API keys isolated from cloud sending and other tiers. Stop and inspect unknown ownership or incomplete pairing privately. Real pairing, account changes and live capture require their own scope.
<!-- /rule -->

**Implementation**  [ReaderCapture.cs](../../src/Intelliman.Server/Direct/ReaderCapture.cs), [ReaderSources.cs](../../src/Intelliman.Server/Direct/ReaderSources.cs), [ReaderFlow.cs](../../src/Intelliman.Core/Direct/ReaderFlow.cs)

**Checks**  [ReaderCaptureTests.cs](../../tests/Intelliman.Server.Tests/ReaderCaptureTests.cs), [ReaderSessionCommandTests.cs](../../tests/Intelliman.Server.Tests/ReaderSessionCommandTests.cs), [test-reader-trial-gate.cjs](../../scripts/direct/edge/test-reader-trial-gate.cjs), [test_prepare_reader.py](../../scripts/ci/test_prepare_reader.py)

[IM-108 (#14)](https://github.com/niobium-nz/intelliman/issues/14) extends the [Direct Edge profile](direct-storage.md) with live, inbound group capture. The TEST roles remain [Reader B and Sender A](../06_Decisions_and_Conversation_Context.md#12-test-whatsapp-roles-on-16-december-2026). Where an account is separately approved for both roles, keep the runtime owners independent. The reader and cloud sender retain separate runtime sessions, API keys, session stores and networks. No sender client is registered on Edge. The ordinary profile and [Page-only watcher](page-polling.md) require no reader credentials.

## Edge settings

This illustrative fragment goes under `Intelliman` in a Direct Edge host with its own application state, media and configuration version. Replace synthetic values privately. Enable capture only with approved sources, routes, destinations and an authorized live window. Leave the whole WhatsApp watcher absent for Page-only installations.

```json
{
  "Dapr": { "PubSubName": "example-publisher" },
  "Watchers": {
    "WhatsApp": {
      "Enabled": true,
      "Capture": { "Enabled": true },
      "Waha": { "Port": 3000 },
      "Sources": {
        "inbox": { "AccountAlias": "reader", "GroupId": "111@g.us" }
      }
    }
  },
  "Routes": {
    "WhatsApp": {
      "source-group": { "SourceId": "inbox", "NextHop": { "Kind": "Destination", "Destinations": ["north"] } }
    }
  }
}
```

Give each source one distinct group address and one stable source alias. Set the account alias for each source. Keep both account aliases and route IDs non-identifying. See [routing configuration](routing-configuration.md#sources) for existing reader pods and the multi-account onboarding scope. Both watchers share the local Dapr publisher for `dispatchpostcommand`. Route keys must be unique across providers. The Dapr component and storage credentials belong to this environment only.

Inject three independent private credentials into the Edge server. Keep them outside configuration examples and source control. Use at least 32 random printable ASCII characters without spaces for each, up to 128.

| Edge secret | Use |
| --- | --- |
| `WHATSAPP_READER_WAHA_API_KEY` | Clear client key for the loopback reader API. Configure WAHA with the corresponding key hash. |
| `WHATSAPP_READER_WEBHOOK_KEY` | Raw shared signing key for the [WAHA webhook](https://waha.devlike.pro/docs/how-to/events/). |
| `WHATSAPP_READER_OPERATOR_KEY` | Bearer credential for local QR and status reads. Never give it to WAHA. |

## Reader runtime

Use a private Podman pod network with WAHA NOWEB 2026.11.1 and the Edge server. Keep ports unpublished, disable proxy forwarding and bind the server to loopback on port 8080 in this example. Exclude sensitive HTTP bodies, authentication headers, message IDs and QR bytes from logs and traces. Configure the following WAHA settings and inject the corresponding `WHATSAPP_HOOK_HMAC_KEY` and `WAHA_API_KEY` privately. Remove any per-session webhooks so there is one event path.

```dotenv
WHATSAPP_DEFAULT_ENGINE=NOWEB
WAHA_LOCAL_STORE_BASE_DIR=/app/.sessions
WAHA_NAMESPACE=metadata
WAHA_PRINT_QR=False
WAHA_DASHBOARD_ENABLED=False
WHATSAPP_SWAGGER_ENABLED=False
WHATSAPP_HOOK_URL=http://127.0.0.1:8080/events/whatsapp/reader
WHATSAPP_HOOK_EVENTS=message
WHATSAPP_HOOK_RETRIES_ATTEMPTS=0
```

Mount a dedicated, owner-only local Podman volume at `/app/.sessions` for the reader. Keep the NOWEB store disabled on the default session. Keep downloaded media ephemeral. Only one WAHA process may own the volume. Stop it before recreating the pod with the same volume. Never attach a sender volume or delete credentials to recover a failed health check. Session creation, start and pairing remain private operator actions outside the capture handler.

The server checks the runtime and session for readiness at `/health`. A stopped or unlinked reader fails readiness while `/alive` stays independent. From inside the pod use an authenticated GET on `/operator/whatsapp/reader/status` or `/operator/whatsapp/reader/qr`, substituting the configured account alias. Supply the operator credential in the Authorization header only. QR reads return a no-store PNG only when the reader requests a scan. Neither endpoint starts or changes a session.

## Prepare a new stopped reader

Skip this procedure for an existing reader, including the paired TEST account. A Pages-only pod needs no reader volume. For a new installation, the operator first verifies the [host, approved image and dedicated empty volume](edge-pod.md#before-staging). Use the matching rootless Linux amd64 Podman account before staging any containers. Keep other processes away from the volume throughout preparation. Never use this command to recover a session.

This example targets a new TEST installation. The only other argument is `PROD` for a separately approved production installation with its own host account and storage.

```sh
python3 -I -B scripts/direct/edge/prepare_reader.py TEST
```

The [preparation command](../../scripts/direct/edge/prepare_reader.py) requires an existing unused local named volume with no custom mount options. It runs the pinned WAHA image without networking, Edge, Dapr or operator secrets. The [initialization script](../../scripts/direct/edge/prepare-reader.cjs) creates a single stopped NOWEB configuration on temporary storage. It holds the original lock file open, checks its identity again before writing, and saves only the verified configuration. It never requests a start, QR or login.

Expect `New reader configuration verified stopped.` An occupied volume, existing lock file, timeout or uncertain result requires private inspection. Preserve every file and do not repeat the command. Follow the [activation order](edge-pod.md#activation-and-recovery) separately. Confirm `Stopped` with the private status command before the first authorized resume.

## Control an existing reader session

Use the [staged Edge pod](edge-pod.md) with the reader enabled. Only the local operator with permission to run commands inside the Server container can use this procedure. The command reads the pod's existing credentials. It does not start a second host, create or pair a session, log out, or expose a control endpoint. Use the exact environment of the pod. These examples apply to TEST.

Before using any command below, match the running Server image ID to the [reviewed release](../../scripts/ci/direct-release.json) and verify its Linux image checks include `--reader-session`. Older images can interpret these arguments as normal Server startup and launch another watcher. Never probe an unknown image with the command itself.

Check the session privately after starting the reader container and Server. This read does not require Dapr.

```sh
podman --remote=false exec intelliman-edge-test-server dotnet /app/Intelliman.Server.dll --reader-session TEST status
```

Exit 0 for `status` means the state was read. Require `Stopped` before resuming. For `Missing`, `ScanQrCode` or an unexpected state, stop and reconcile privately. Do not replace the session or scan a new code.

Only during a separately authorized live capture window, verify the sources, routes, destinations and downstream access first. With the listener ready, run once.

```sh
podman --remote=false exec intelliman-edge-test-server dotnet /app/Intelliman.Server.dll --reader-session TEST resume
```

Resume checks loopback liveness, the webhook route, Dapr outbound health, the environment's app ID and the Service Bus queues component. It checks the stopped state again before requesting a start. Confirm `Working` and check `/health` separately. These checks cannot establish cloud permissions or delivery.

For an independently authorized first pairing, a resume may instead report `ScanQrCode`. Check status privately without repeating resume. Only the authorized operator may read the private QR and scan it with the intended new reader account. Verify `Working` and `/health` before testing capture. If an existing account asks for a scan, stop and reconcile without pairing again.

Before shutdown, leave Server and WAHA running and pause the session. Pause is also available if Dapr is down.

```sh
podman --remote=false exec intelliman-edge-test-server dotnet /app/Intelliman.Server.dll --reader-session TEST pause
```

Resume and pause are serialized within the Server container. Exit 0 means the requested state was observed, including when it was already reached. Exit 2 means no change was requested. Exit 3, loss of the terminal or any uncertain outcome requires a private `status` read and reconciliation. Never repeat an uncertain command. Confirm `Stopped` and let outstanding webhook requests finish before stopping the containers.

## Verification and recovery

The receiver accepts only a loopback JSON POST with a bounded content length and a valid SHA-512 HMAC over the original bytes. Only supported incoming events from configured groups can proceed. An existing source observation skips the event before download. Concurrent events and ambiguous writes can still produce duplicates. The shared client validates the local runtime, media URL, type and caption. On the base Direct path Edge writes supported images to private Blob storage, publishes through Dapr and then records a Table observation. A 204 can mean an ignored event. It does not prove delivery.

Keep webhook retries at zero. Investigate a rejected payload (422), failed operation (503) or missing response privately. At publication the queue write can be uncertain. Check publication state independently of the source observation under durable capture. Inspect the queue, Blob and Table before deciding how to recover. Do not replay the event. [Durable publication](publication-outbox.md) and [explicit retained history](source-history-reconciliation.md) are separate opt-ins. Neither adds a local media spool.

The automated tests use synthetic events, an isolated HTTP transport and in-memory storage and queue substitutes. Live member-only capture, real queue and Blob verification and recreation with a still-linked account need separate controlled TEST evidence. Do not start a paused reader for the automated checks.


### Restart preflight for the existing TEST reader

Check the Docker data filesystem in the original workspace, not free space on the Mac, another runner, or the RAM mount. `docker system df --verbose` can identify unused images and build cache; it does not establish that a volume or image is safe to delete. Preserve the paired reader volume and any other workload's files. Reclaim only individually verified, disposable items; do not use a global prune or move the session to another workspace.

The [Reader B recovery check](https://github.com/niobium-nz/intelliman/issues/14#issuecomment-7937866720) restored the pinned public application and Node files to RAM, but the no-account container still hit a full persistent disk. [Docker VFS](https://docs.docker.com/engine/storage/drivers/vfs-driver/) copies container layers to disk even when the application is mounted from RAM. Before trying the paired session, run one network-disabled smoke container without the saved volume, verify cleanup and check that the data filesystem still has room for a replacement. If the smoke check fails, leave the reader paused. Missing runtime files or a Docker storage error do not establish that authentication expired.

### Check the local reader engine before setting up a new TEST host

The reader requires Podman's local engine, with the named-volume `nocreate` option. A newer remote client against an older local engine does not add the missing server-side mount check. For a dedicated Ubuntu 24.04 x64 TEST operator, the [Edge staging workflow](../../.github/workflows/edge-staging.yml) can build the same pinned Podman 6.2.1 engine as the fixture jobs. Select `operator_engine` on a GitHub-hosted run, download the checked artifact and validate its checksum. Use it only in the TEST operator's PATH; keep the system engine and existing Podman store unchanged.

Keep the operator's normal `XDG_RUNTIME_DIR` and rootless UID/GID mapping. Give the new engine its own graph, runroot and temporary directories; put the runroot under the existing operator runtime directory. Do not replace the system engine, its storage, or that runtime directory. Use a supported local OCI runtime. The stock crun 1.14.1 on the admitted Ubuntu 24.04 TEST host refused the newer OCI configuration; [crun 1.31](https://github.com/containers/crun/releases/tag/1.31) passed alongside the new Podman binary. Verify the official runtime artifact too and select it only in the local TEST engine wrapper. Do not change the host security policy to make a rehearsal pass.

Also check the selected `pasta` helper with the actual private network mode before pairing. The distribution binary on the admitted Ubuntu host rejected Podman’s `--map-guest-addr` option. The same workflow’s `operator_engine` run publishes a separate static `pasta` artifact from pinned passt `2026_12_04.a39d958`. Verify the archive and its `SHA256SUMS`. Select that executable only for the isolated TEST engine, for example by setting `CONTAINERS_HELPER_BINARY_DIR` to its dedicated directory for the TEST wrapper. Keep the stock binary and the explicit no-port-forwarding settings unchanged. The [private-network startup receipt](https://github.com/niobium-nz/intelliman/issues/14#issuecomment-7952182070) records both successful starts of the stopped, unlinked reader and teardown. This does not test sign-in or delivery.

Verify the build is usable in its own disposable rootless store before staging any reader:

1. Start a harmless container against an explicit disposable volume with networking disabled. Confirm a separate run with an absent volume and `nocreate` refuses the mount without creating that volume or leaving a container.
2. Run [offline session initialization](#prepare-a-new-stopped-reader) against a fresh disposable volume and the pinned WAHA image. Require `New reader configuration verified stopped.` Remove only the disposable fixtures and verify the isolated store again.
3. Record the compatible Podman and OCI runtime versions, the store used and the released WAHA image identity. The [TEST admission receipt](https://github.com/niobium-nz/intelliman/issues/14#issuecomment-7949773397) records a successful rehearsal on Ubuntu 24.04 x64.

A host admission pass leaves the original paired session untouched. It is not authority to copy authentication, pair a second device or enable routing. If the known reader cannot be reused on its original host, use the owner's private pairing path for the new volume, leave the earlier reader paused and verify the new device before enabling the approved source. Keep the source and receiving group distinct. Treat pairing, session recreation and the two controlled TEST capture events as separate checks.

### Limit one live TEST capture to the agreed pair

> **Historical live check.** The following procedure describes an earlier controlled trial. The recorded authorization cannot be reused.

Use the `reader-trial` profile only for [IM-108 (#14)](https://github.com/niobium-nz/intelliman/issues/14). It keeps the released Edge image and its normal reader webhook. A separate loopback-only filter forwards the original WAHA request bytes and signing header without changing either. It permits one plain text and one supported captioned photo from one matching source and ignores unrelated posts. The ordinary reader profile is unchanged. This check does not add a production filter or promote any image.

First verify the approved TEST source using the existing private ordinary-membership check, and confirm that its group ID differs from the verified TEST destination. Use one source and one route to that destination, with the installed Dispatcher configuration version. Do not publish group IDs, participant identities, message IDs or QR details.

Supply the private `intelliman-edge-test-reader-trial` Podman secret with one JSON object: `group` is the exact source ID already in the reader settings, `challenge` is twelve new lowercase hexadecimal characters, and `since` and `expires` are UTC Unix seconds. Set `since` up to one minute after staging and `expires` between 15 seconds and 30 minutes later. Mount only the checked, readable public helper scripts. Staging checks the private secret identity again after creating the containers. It does not start or link the reader.

Coordinate the posting window before arming the filter. The source poster must be available using a WhatsApp account other than the reader. Run the protected TEST worker activation first: Azure can take about five minutes to scale the startup replica to zero, and the workflow then verifies the settled revision. Do not start the reader or issue the challenge while that workflow is still checking the deployment. If no eligible test input arrives, close the reader, restore standby, and discard the challenge. Use a new challenge for a later attempt; an empty capture window verifies readiness only.

Use the [normal readiness checks](edge-pod.md#activation-and-recovery). For this profile start the `-reader-gate` container before resuming the reader. Its loopback port 8088 `/status` reports attempt and acknowledgement counts. The other roles keep their published ports disabled. Give the authorized human posting from a different account the text `Intelliman text <challenge>`, then wait for its acknowledgement before asking them to post one dummy photo captioned `Intelliman photo <challenge>`. Do not post from Reader B. The receiver still needs to compare both delivered samples with the originals. A loopback acknowledgement is not a destination receipt.

For a full-length posting window, refresh the two TEST workload assertions every three minutes using the existing independent signer and projection before and during the window. Use the 15-minute publisher assertion for the renewal session; the storage assertion stays at ten minutes. Keep the signing keys on their existing trusted host. The trial operator checks both projections' issuance times and pauses the reader if either is four minutes old or missing. This bounds the trial if the operator disconnects without extending the posting cutoff.

After both samples, expiry, or any unexpected result, pause and reconcile. Never retry an uncertain event. Within the same pod, the temporary `/receipt` endpoint requires the separate reader operator bearer key and returns only the selected provider IDs, media reference and acknowledgement flags. Keep that response in the private test workflow, not in a log or on GitHub. Verify the exact queue settlements and [private storage readback](#read-back-the-two-test-observations-and-image), then remove the temporary gate, scope secret and pod without removing the reader volume.

### Read back the two TEST observations and image

After the bounded live run, use the existing [TEST Edge storage projection](edge-pod.md#project-the-two-azure-identities) for an independent readback. The helper starts only a short-lived verification process. It does not mount the Reader B volume or have a broker identity. Keep the criteria on the operator host, outside the repository, with mode 0600. Use the configured logical WhatsApp source alias, the opaque provider IDs of the approved text and captioned photo, the UTC observation window (at most 31 minutes, including at most one minute for an in-flight observation to finish), and the SHA-256 and supported content type of the photo bytes returned by the reader. WhatsApp may transform the uploaded image; do not substitute a digest of the original upload.

Build and check the [storage helper](../../scripts/direct/edge/storage/Intelliman.EdgeStorageCheck.csproj) against the reviewed revision. Use its verified DLL digest as in the [existing TEST storage check](edge-pod.md#verify-test-edge-storage). This example assumes the private criteria path and that digest have already been assigned:

```sh
python3 -I -B scripts/direct/edge/check_storage.py reader-readback "$STORAGE_CHECK_SHA256" < "$PRIVATE_READER_CRITERIA"
```

The input is a JSON object with exactly the following case-sensitive fields. This is an example only, not a runnable sample:

```json
{
  "sourceAlias": "test-reader-source",
  "textId": "opaque-text-id",
  "photoId": "opaque-photo-id",
  "fromUtc": "2026-12-22T03:00:00Z",
  "throughUtc": "2026-12-22T03:10:00Z",
  "mediaSha256": "<lowercase digest of the received image>",
  "mediaContentType": "image/jpeg"
}
```

The helper point-reads the two observations using the released key rules, rejects skipped or out-of-window records, and reads the content-addressed image once against its Blob version. It verifies the received bytes against the image reference and prints only a fixed verdict. The observation follows the queue publisher's return; it is not proof of queue settlement, destination receipt, body/caption fidelity, or valid authentication after recreation. Record those separately. Never retry a publish based on this diagnostic.
