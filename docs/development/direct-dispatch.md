# Direct Dispatcher

<a id="rule-dispatch"></a>

<!-- rule:dispatch -->
Enable consumption only for the owning Dispatcher with a verified WAHA runtime and destination allowlist. Validate the Dapr publisher and component pair, command revision, account, aliases and media before sending. Keep the private sender operator separate from active consumption. Report partial failure truthfully. Treat a provider acceptance as submission evidence only. Use the durable coordinator when durable dispatch is enabled.
<!-- /rule -->

**Implementation**  [DirectDispatch.cs](../../src/Intelliman.Server/Direct/DirectDispatch.cs), [SenderRuntime.cs](../../src/Intelliman.Server/Direct/SenderRuntime.cs), [DispatchFlow.cs](../../src/Intelliman.Core/Direct/DispatchFlow.cs)

**Checks**  [DirectDispatchTests.cs](../../tests/Intelliman.Server.Tests/DirectDispatchTests.cs), [DaprAdapterTests.cs](../../tests/Intelliman.Server.Tests/DaprAdapterTests.cs), [SenderStatusCommandTests.cs](../../tests/Intelliman.Server.Tests/SenderStatusCommandTests.cs), [test-guard.cjs](../../scripts/direct/test-guard.cjs)

[IM-110 (#16)](https://github.com/niobium-nz/intelliman/issues/16) adds an opt-in queue consumer to the [Direct Dispatcher profile](direct-storage.md). No watcher credentials or running Edge are required. Use an independent sender account, private storage and environment-specific secrets. Keep the [operator-only profile](#operator-access) separate from the live subscription.

## Configuration

This illustrative fragment extends the Dispatcher example under `Intelliman`. The default configuration leaves the sender and its queue subscription off. Enable the runtime for a private operator window. Set `Dispatch:Enabled` to true only for a reviewed and authorized route set with a working, verified sender. The local Dapr subscription uses the contract-derived queue `dispatchpostcommand`. The ordinary subscription requires the permitted Edge publisher and component. [Publication recovery](publication-recovery-runtime.md) and [preprocessing](preprocessor-worker.md) add independent exact publisher pairs only when enabled. Give both ends the same routing revision and change it whenever a binding changes.

```json
{
  "RoutingRevision": "synthetic-v1",
  "WhatsApp": {
    "AccountAlias": "sender",
    "Runtime": { "Enabled": true }
  },
  "Dispatch": { "Enabled": false },
  "Dapr": {
    "PubSubName": "receiver",
    "PublisherAppId": "edge",
    "PublisherComponent": "publisher"
  }
}
```

Give the C# service and its private supervisor a fresh shared `WHATSAPP_SENDER_GUARD_KEY` of 32 random bytes encoded as 64 lowercase hex digits. Only C# gets `WHATSAPP_SENDER_OPERATOR_KEY`, an independent random secret of 32 to 128 printable ASCII characters without spaces. Keep both out of the shell history, browser URLs and logs. WAHA gets a separate ephemeral credential from its supervisor.

## Supervisor

Run [the supervisor](../../scripts/direct/guard.cjs) as the parent process of the pinned WAHA NOWEB 2026.11.1 runtime. Keep [the version selector](../../scripts/poc/sender-version.cjs) at its relative path in the runtime bundle. Only the supervisor and WAHA share a filesystem. The application uses loopback port 3000 with a guard response marker. The child uses port 3001. Keep both ports and the Dapr callback off external ingress. The operator and Dapr requests must come from trusted local processes. Reject untrusted forwarded headers and keep the app channel private.

Choose exactly one `INTELLIMAN_SENDER_MODE` in the supervisor environment.

| Mode | Session policy | Sends |
| --- | --- | --- |
| `bootstrap` | [First pairing](direct-worker.md#model-the-first-production-pairing) on an approved empty share only | Denied |
| `operator` | Requires the existing session configuration | Denied |
| `worker` | Requires the existing configuration and nonempty credentials | Allowed only after ownership and working status |

Use the [proven storage layout](../evidence/core-poc.md) with one dedicated Azure Files CIFS mount at `/mnt/sender`. Only the NOWEB directory links into the temporary WAHA root. Metadata stays local to the replica. Use a single active revision and zero to one replicas. An exclusive owner directory and checked witness protect against overlap during replacement. The supervisor checks writable storage and ownership during runtime and before each submit. In worker mode every ownership check also requires a regular nonempty credential file. On loss it stops the child and leaves the claim for private investigation. Normal shutdown waits for the child to exit before releasing the claim. Never take over an unknown claim, wipe the session or start a second owner to recover.

## Operator access

Use a private local connection to the C# service. Supply the operator token as a Bearer credential. Read `/operator/whatsapp/sender/status` and substitute the configured account alias where appropriate. The first authenticated request can initiate ownership acquisition. A 503 can indicate initialization. Only a linked working session may send. An authorized operator can read a no-store PNG at `/operator/whatsapp/sender/qr` when the session requests a scan. Treat the QR as a credential. Never scan to replace a valid login. Pairing, membership and live messages need the appropriate private operator actions.

Application readiness at `/health` remains independent of sender state. Operator-only mode advertises no subscription. On a private worker the released Dapr adapter validates the CloudEvent at `/dapr/receive`. The host rejects Forwarded and X-Forwarded-For headers on discovery and callback routes. Keep ingress disabled even if a proxy removes these headers. Restrict queue writers and Dapr components to the intended environment. Producer metadata provides a routing check only.

### Check an existing private operator replica

For [IM-110 (#16)](https://github.com/niobium-nz/intelliman/issues/16), first verify the [release](../../scripts/ci/direct-release.json), stage and running revision. Check the matching Linux image verification included `--sender-session`. Older images can start a second Server on an unknown command. Never use this command to identify a release. Use the private console of the existing `dispatcher` container in operator mode. Keep ingress disabled and publishers stopped. Only run this check in an authorized sender window. An authenticated request can start the supervisor, claim the mounted session and reconnect the existing account.

```sh
dotnet /app/Intelliman.Server.dll --sender-session TEST status
```

Use the matching stage argument on a separately approved production deployment. The [command](../../src/Intelliman.Server/Direct/SenderStatusCommand.cs) uses the existing operator credential in memory. It requests only the fixed loopback status URL, with proxies, cookies and redirects disabled. It never requests a QR or submits a post. Do not paste credentials into the console.

| Exit | Result |
| --- | --- |
| 0 | The existing operator endpoint reported `Working`. This establishes the observed session state only. |
| 3 | The endpoint reported another recognized state. Stop and reconcile privately. Preserve the pairing. |
| 2 | The command or profile was rejected, or the status was unavailable. Check the stage, replica and ownership privately. |

Standby, queue workers and Edge cannot use this command. Do not start a second Server, enable ingress or change mode just to run a status check.

## Delivery and recovery

In the base Direct profile the dispatcher validates the routing revision and resolves the complete list of destination aliases against its own group allowlist. It allows 30 seconds for normal startup within the callback and waits 500 ms between observations. A QR request, failed state, late result, cancellation or missing ownership prevents success. The handler checks working status before each operation and verifies media references against Blob contents. For each group, a text-only post becomes one text. An album becomes individual photos in source order with the original text on the first photo only.

The handler returns success only after all required provider receipts match. Failures or uncertainty return the Dapr failure result where possible. A timeout or partial fanout can leave messages accepted at some destinations. The platform can redeliver the job. The base profile has no per-target application retry or ledger. With `Relay:DurableDispatch:Enabled`, the [durable coordinator](durable-dispatch-coordinator.md) instead uses frozen targets, operation receipts and [bounded retry](target-retry-policy.md). The callback still fails if any operation lacks provider acceptance. Inspect the queue and receiving phones privately before recovery. Do not replay any PoC approval or uncertain attempt.

The offline checks use synthetic CloudEvents and media, a simulated WAHA transport and disposable ownership fixtures. [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) owns packaging, access, queue scaling and deployed verification. A local pass does not demonstrate real login persistence, callback timing for a particular album, group delivery or production release.

## Offline relay rehearsal

After the [Release build](build-and-run.md#tests-and-coverage), run the three [IM-112 (#18)](https://github.com/niobium-nz/intelliman/issues/18) scenarios from the repository root.

```sh
dotnet tests/Intelliman.Server.Tests/bin/Release/net10.0/Intelliman.Server.Tests.dll --filter 'FullyQualifiedName~PublishedEdgePayloadReachesASeparateColdDispatcher'
```

The [relay test](../../tests/Intelliman.Server.Tests/DirectDispatchTests.cs) captures the published JSON on loopback, closes Edge, then starts a separate Dispatcher host. It wraps each captured payload in a synthetic CloudEvent using the TEST publisher component and sends it to the route discovered from the worker's subscription.

- Signed reader events produce a text and a captioned photo. The duplicate event produces no second photo.
- A Facebook-only Edge polls twice. A two-image album reaches the synthetic sender once, in order, with the caption on the first image.
- A different worker configuration version returns `RETRY` before any sender access. The rehearsal never resubmits that command.

The tests use the published Niobium clients and adapters. HTTP handlers stand in for the providers and the sender supervisor. Table and Blob state stay in memory. No credentials, account, broker or Azure deployment are needed. Real queue settlement, workload access, restart behavior and receipt on a phone still need deployment evidence.

## Check the Direct relay on Linux

For [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) and [IM-112 (#18)](https://github.com/niobium-nz/intelliman/issues/18), the [Linux runner](../../scripts/ci/check_relay.sh) uses the local image ID that passed all 14 startup profiles. Every feature push, PR to main and main push checks the locally built candidate. The protected image workflow checks the candidate before transferring its archive for publication. The [TEST inspection](direct-worker.md#inspect-a-published-test-candidate) repeats the rehearsal on the anonymously pulled release before the Azure job can start.

To reproduce it, use the [Linux build instructions](build-and-run.md#local-linux-image) on an x86-64 Docker host. The runner downloads pinned Node and Dapr archives, verifies both archives and executables, and pulls Redis and Azurite by digest. Node matches the executable in the pinned WAHA image. Azurite runs in memory with a temporary certificate and key. Docker gives it loopback only. The Server joins that network namespace and checks that loopback is the sole interface before starting the test.

## Rehearse the released worker on an Apple Silicon Mac

[IM-112 (#18)](https://github.com/niobium-nz/intelliman/issues/18) also has an opt-in [Mac runner](../../scripts/direct/local/mac.sh). Use Apple Container with Rosetta, the repository .NET SDK and package feed, Python 3, jq and OpenSSL 3. Have the [recorded Direct image](../../scripts/ci/direct-release.json), the Linux amd64 Redis and WAHA images pinned in the runner and the arm64 Azurite 3.37.0 image in the local cache. The runner checks the local image identities and the SHA-256 of the Linux amd64 Dapr 1.19.3 stablecomponents binary. It verifies the resolved image digest and Linux arm64 platform of the stopped Azurite guest before startup.

From the repository root, pass the path to that binary.

```sh
/bin/bash scripts/direct/local/mac.sh /path/to/daprd
```

The Mac uses two guests on an internal network with no exposed ports. It extracts only the Node executable from the WAHA image.

## What both runners verify

Both runners exercise the release's Azure.Identity library with synthetic assertions for storage and publishing. An in-process HTTP handler checks the tenant, client, scope and assertion on one successful and one declined request per role. Invalid or expired input must result in zero requests. The storage inspection fixture checks both Table reads and one Blob metadata read with the same synthetic storage token. A short-lived assertion or a request for a different service fails. The fixture also returns a synthetic HTTP 401 challenge for a Blob upload and deletion and counts one request for each. These fixtures never contact Azure. For live sign-in use the separate [TEST Mac check](edge-pod.md#check-test-edge-sign-in-on-the-operator-mac) after access inspection.

The [shared setup](../../scripts/direct/local/prepare.sh) compiles the standalone [Edge storage check](edge-pod.md#verify-test-edge-storage) and seven extra [test methods](../../scripts/direct/local/DirectRelayLab.cs) in a private directory. Inside the Server image the [guest](../../scripts/direct/local/guest.sh) replaces application assemblies with copies from the image and compares the product and Niobium assemblies byte for byte. It drops privileges before running the test host. The normal WAHA entrypoint stays off. No session volume, provider key, group file, Azure login or cloud grant is used. The runners clean up their guests, build output and per-run storage credentials on exit.

Before starting Redis, the runner checks that the standalone command rejects a missing identity. It runs the same storage logic against disposable TLS Azurite. It verifies both tables and the private media container, tests collisions, loses an insert response and changes a row immediately before conditional deletion. Read-only inspection must find the surviving records. Only the fixture clears them and confirms the store is empty. A loopback listener also closes each connection after accepting a delete. Both the Table and Blob clients must put exactly one request on the wire. This uses a synthetic key and cannot verify Azure federation or permissions.

1. The [controller](../../scripts/direct/local/relay.cjs) starts empty Redis and a Dapr publisher. Separate WhatsApp and Facebook-only Edge processes exercise the synthetic inputs above against TLS Azurite. Expect four observation rows, one poll progress row and three private blobs.
2. Both Edge processes and the publisher exit. The controller checks three distinct CloudEvents in the stream and verifies that no consumer group exists.
3. Dispatcher starts with its own Dapr subscription. Its published client calls the [supervisor HTTP handler](../../scripts/direct/guard.cjs) over loopback. A [separate process](../../scripts/direct/local/relay-guard.cjs) uses the shipped ownership and session configuration functions. It creates an exclusive claim and checks its witness on real temporary files. The mount description and WAHA responses are synthetic. The client must wait through an unavailable supervisor and a starting session before sending. Two simulated destinations each receive one text, one photo and a two-image album. The test checks bytes, captions and album order.
4. After Redis reports no pending entries and zero lag, the receiver sidecar stops. The guard releases ownership on shutdown. The controller verifies the original synthetic session files by inode and content. All application and sidecar processes exit before the next cycle. Redis and Azurite retain the first cycle's data.
5. A fresh Facebook-only Edge sees the same album and a new captioned photo. It must skip the album without downloading it, fetch one image and advance the existing poll checkpoint. Expect five observation rows, one progress row and four blobs. After Edge exits, the original three stream entries must be unchanged with one new job waiting.
6. A second Dispatcher, Dapr sidecar and guard start with the same storage. The guard must acquire a different ownership witness. Only the fresh photo and caption may reach each destination. Expect ten simulated calls across both cycles, no pending entries, zero lag, no preprocessing stream and no ownership directory after shutdown.

A failed stage exits nonzero. Both runners require the [complete ordered report](../../scripts/ci/check_relay_report.py). This checks process restarts, local Dapr delivery and Redis settlement. It does not exercise an Azure Files mount, Service Bus settlement, Container Apps scaling, a live WhatsApp session, real provider input or phone receipt.
