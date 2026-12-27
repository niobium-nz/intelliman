# Build and run intelliman

<a id="rule-build"></a>

<!-- rule:build -->
Restore the locked solution, build Release and run the matching tests with the pinned SDK and Aspire CLI. Keep each launch profile on the shared Server entry point. Bind watcher details only on Edge. Preserve /health, /alive and Development-only diagnostics without exposing private values. Check authored line coverage across Contracts, Core, Server and AppHost at 80% per module and 90% combined. Verify both ordinary and optional CI profiles before claiming source acceptance.
<!-- /rule -->

**Implementation**  [Program.cs](../../src/Intelliman.Server/Program.cs), [HostProfile.cs](../../src/Intelliman.Core/Hosting/HostProfile.cs), [verify.sh](../../scripts/ci/verify.sh), [verify.yml](../../.github/workflows/verify.yml)

**Checks**  [HostProfileTests.cs](../../tests/Intelliman.Core.Tests/HostProfileTests.cs), [ScaffoldServerTests.cs](../../tests/Intelliman.Server.Tests/ScaffoldServerTests.cs), [test_coverage_gate.py](../../scripts/ci/test_coverage_gate.py), [test-telemetry.cjs](../../scripts/ci/test-telemetry.cjs)

Start with the disabled local profiles below. For a configured worker see [Direct routing and storage](direct-storage.md), [private onboarding](whatsapp-onboarding.md) or [preprocessing](preprocessor-worker.md). [IM-101 (#7)](https://github.com/niobium-nz/intelliman/issues/7) records the [original scaffold scope](im-101-scope.md). The [synthetic Dapr](#isolated-dapr-transport-probe) and [Facebook media](#isolated-facebook-media-probe) probes exercise narrower configurations.

## Prerequisites and restore

Use the .NET 10 SDK baseline in `global.json` (`10.0.405`) and Aspire CLI `17.0.1` on `PATH`. The verified build path uses an explicitly installed CLI. Install it with `dotnet tool install --global Aspire.Cli --version 17.0.1` and ensure the .NET global-tool directory is on `PATH`; if it is already installed, check its version before changing it. A private `--tool-path` installation is also supported. The repository tool manifest pins the same CLI version for local tool commands.

```sh
dotnet --version
aspire --version
dotnet tool restore
dotnet restore Intelliman.slnx --locked-mode
dotnet build Intelliman.slnx --configuration Release --no-restore
```

Restoring a local tool does not create a plain `aspire` executable on `PATH`. Aspire's resolver also has a DNX fallback, but that bootstrap path was not verified in this execution environment: automatic approval review blocked an attempted instance-metadata request during that check. Use the explicitly installed CLI path above for the recorded reproduction. The [AppHost guide](apphost.md) links the resolver behavior and explains local composition and Azure export.

Commit package lock files when an intentional dependency update changes the graph. Normal verification uses `--locked-mode` so an unreviewed transitive change fails restore. Warnings are errors and NuGet vulnerability auditing remains enabled. Do not suppress a security warning merely to finish a scaffold build.

## Project ownership

| Project | Implemented responsibility |
| --- | --- |
| `Intelliman.Contracts` | Role settings, post and command types, durable state identities and media references. |
| `Intelliman.Core` | Routing, capture and delivery rules, retry, recovery, rewrite, administration and invitation policy. |
| `Intelliman.Server` | Shared entry point, profile validation, provider and storage adapters, worker subscriptions and private operators. |
| `Intelliman.AppHost` | Independent local roles, Azure export, infrastructure and identity models. |
| Three `*.Tests` projects | Core rules, Server integration, AppHost composition and export. |

## Run a single role

```sh
dotnet run --project src/Intelliman.Server --launch-profile Edge
```

The checked-in profiles are:

| Launch profile | Local URL | Role |
| --- | --- | --- |
| `Edge` | `http://localhost:5181` | Edge |
| `Dispatcher` | `http://localhost:5182` | Dispatcher |
| `Preprocessor` | `http://localhost:5183` | Preprocessor |

Each profile uses `Intelliman:Environment=LOCAL` and `ASPNETCORE_ENVIRONMENT=Development`. All run the same Server project. Both watchers are disabled by default; no provider or Azure credentials are required. Configuration can use JSON, command-line values or standard double-underscore environment keys such as `Intelliman__Role`.

The Niobium probes return only a status in every environment.

- `GET /health` checks readiness, including the application lifecycle and all registered checks. A degraded or unhealthy result returns HTTP 503.
- `GET /alive` checks only registrations tagged `live`. A failing readiness-only dependency leaves this probe healthy.

With all integrations disabled the probes cover host health only. In Development, `GET /scaffold` reports the selected role, environment, watcher switches and empty `activeIntegrations` array. The default `AllowedHosts` permits local hostnames only. Deployment must set the host policy and restrict network access to the anonymous probes.

Only the Edge role binds watcher settings. A disabled Facebook watcher does not parse its detailed scope, and cloud roles ignore the Edge watcher section. Malformed active settings fail startup. When enabled for configuration inspection, Facebook scope is restricted to `PublicThirdPartyPage` and `PageAuthoredOnly`; the relay and active polling require their own explicit settings. An enabled Facebook-only Edge does not require WhatsApp settings or credentials.

## Run independent local processes

```sh
dotnet run --project src/Intelliman.AppHost
```

AppHost selects Edge and Dispatcher as separate processes from the same Server project, with independent dynamic endpoints and no external resources. Use `-- --include-preprocessor` to add the separate Preprocessor process. These switches demonstrate composition only. AppHost orchestration needs a host that permits Aspire's local IPC sockets; the Server can also be run directly as above.

## Tests and coverage

These are local checks. Full CI also exercises the private browser paths, compiled infrastructure contracts, isolated fixtures and Linux images. Use separate clean workspaces for ordinary and optional builds to keep outputs distinct. For the optional profile, run the same Release verification script with the three CI settings below. The script builds and tests the solution and measures coverage.

```sh
NiobiumWahaHistory=true NiobiumWahaInvitation=true NiobiumAI=true bash scripts/ci/verify.sh
```

For the [verification workflow](../../.github/workflows/verify.yml), use Python 3.11 or later for the policy tests (`unittest.TestCase.enterContext`), Node.js for the offline sender tests, and Coverlet console 10.1.1 on `PATH` alongside the pinned Aspire CLI. Run these commands from the repository root. On macOS the coverage script supports the system Bash 3.2.

```sh
python3 -B -m unittest discover -s scripts/ci
node --test scripts/direct/test-guard.cjs scripts/poc/test-sender-destinations.cjs scripts/poc/test-sender-version.cjs scripts/poc/test-sender-trial.cjs scripts/poc/test-direct-attempt.cjs scripts/poc/test-direct-consent.cjs
bash scripts/ci/verify.sh
node --test scripts/ci/test-telemetry.cjs
```

The solution uses MSTest with Microsoft.Testing.Platform, selected in `global.json`. On a normal development host:

```sh
dotnet test --solution Intelliman.slnx --configuration Release --no-build
```

If a restricted host blocks the CLI's IPC transport before test execution, invoke the supported MTP test executables directly:

```sh
dotnet tests/Intelliman.Core.Tests/bin/Release/net10.0/Intelliman.Core.Tests.dll
dotnet tests/Intelliman.Server.Tests/bin/Release/net10.0/Intelliman.Server.Tests.dll
dotnet tests/Intelliman.AppHost.Tests/bin/Release/net10.0/Intelliman.AppHost.Tests.dll
```

The [verification record](verification.md) reports the actual commands, scope and results for this scaffold. The accepted gate is at least 90% combined authored-line coverage and 80% for each application module. Tests and third-party assemblies are outside that denominator; generated `obj` sources are excluded. Authored top-level entry points remain included.

[IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) adds a [loopback telemetry check](../../scripts/ci/test-telemetry.cjs) after the Release build. Use Node 22 or later. The check starts the built Server as Direct Edge and Dispatcher with TEST settings, the development diagnostics route and all provider workers disabled. Each child gets a clean environment and its own temporary working directory, service name, synthetic data and local OTLP HTTP receiver.

The receiver checks uncompressed protobuf payloads for a startup log, a request duration metric and a control trace for the role. It rejects health and liveness traces. The test also checks console output and the three telemetry streams for the literal synthetic bearer value, API key and group address. These are targeted regression checks. They do not decode arbitrary telemetry, attest to all possible secret formats or verify an Azure exporter. The receiver retains no payloads after the test.

GitHub also runs the [Linux image checks](#local-linux-image) on each feature push, pull request into main and main push. The [shared build step](../../scripts/ci/ci_image.sh) uses the same locked restore and publish settings in verification and in the manual image workflow. Verification loads a temporary local archive and records its configuration ID in the job summary. It cannot publish a release or deploy to Azure.

The TEST and PROD rollout workflow is still pending. [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) owns its installation, environment authentication and deployment. Local terminal tests and resource-model exports do not constitute a passing GitHub check or a functional TEST deployment. Live TEST acceptance and the controlled production pilot belong to [IM-112 (#18)](https://github.com/niobium-nz/intelliman/issues/18).

## Azure definition export and next inputs

After the Release build:

```sh
dotnet src/Intelliman.AppHost/bin/Release/net10.0/Intelliman.AppHost.dll \
  --export-azure-model artifacts/azure-model/test \
  --environment TEST \
  --prefix intelliman \
  --location westus2
```

The owner confirmed `intelliman` and `westus2` on 14 December 2026 (New Zealand). Environment, prefix and location remain explicit command inputs. The command writes Basic Service Bus and private storage Bicep with literal `westus2` locations plus a scope manifest; it does not deploy anything. The [AppHost guide](apphost.md) describes the output and [optional TEST hosting validation](apphost.md#validate-test-hosting).

The [deployment input inventory](deployment-inputs.md) records the confirmed region/prefix and independent TEST/PROD bindings. Sender A and Reader B have separate TEST roles. The operator has been selected. The operator confirmed TEST sign-in and QR access. WhatsApp pairing and the destination remain pending. The [TEST OIDC check](deployment-inputs.md#github-actions-access-to-azure-test) verified tenant, subscription and group access. Runtime permissions and application Facebook access remain pending.

## Local Linux image

The Server project uses the .NET SDK container target. To build a Linux x64 archive from a clean checkout and load it into local Docker, run the following in Bash at the repository root. Use Docker with Linux AMD64 support and enough space for the unpacked layers. The local role checks also use jq. For the [Direct relay](direct-dispatch.md#check-the-direct-relay-on-linux) use Linux x86-64 with OpenSSL 3, curl, tar, xz, shasum and sha256sum.

```bash
set -euo pipefail
out="$PWD/artifacts/poc/server-image"
tag="poc-$(git rev-parse --short HEAD)"
mkdir -p "$out"
dotnet restore src/Intelliman.Server --locked-mode --artifacts-path "$out/build"
dotnet publish src/Intelliman.Server --configuration Release --no-restore \
  --artifacts-path "$out/build" -t:PublishContainer -p:ContainerRuntimeIdentifier=linux-x64 \
  -p:DebugSymbols=false -p:DebugType=None -p:UseAppHost=false \
  -p:ContainerImageTag="$tag" -p:ContainerArchiveOutputPath="$out/intelliman.tar"
docker load --input "$out/intelliman.tar"
image="docker.io/niobiumnz/intelliman:$tag"
image_id=$(docker image inspect "$image" --format '{{.Id}}')
bash scripts/ci/check_image.sh "$image_id"
bash scripts/ci/check_relay.sh "$image_id"
```

The command downloads the ASP.NET base image and writes a local archive. It has no registry push step. The base tag can move, so record its digest and the resulting image ID for each experiment. See the [three-role startup check](../evidence/core-poc.md#local-server-image) and [public image guidance](deployment-inputs.md#public-docker-hub-image). The local Docker image ID and the eventual Docker Hub manifest digest identify different objects.

### Isolated startup checks

The [image probes](../../scripts/ci/check_image.sh) run 14 configurations against the same immutable local image ID. Docker disables external networking for each container. There are five development profiles, six [Dispatcher profiles](direct-worker.md#check-one-release-image) and three non-development [Edge](edge-pod.md) profiles in TEST. For the last three, only Server runs with disposable settings. There is no WAHA, Dapr, Azure or provider connection.

| Edge profile | Expected health | Reader event path |
| --- | --- | --- |
| Pages only | 200 without reader credentials | GET returns 404 |
| Reader only | 503 with the reader disconnected | GET returns 405 and allows POST. An unsigned JSON POST returns 404. |
| Both | 503 with the reader disconnected | Same checks as reader only |

All three must respond to liveness, hide the development and unauthenticated operator endpoints and omit Dapr subscriptions. A healthy Pages process does not establish a successful poll. The disconnected reader check cannot prove live capture or delivery.

> **Probe reference.** The following sections retain historical test procedures. Confirm the selected feature, approved environment and current workflow before use. Never repeat an old consent, QR flow or send. For delivery evidence see the [original trials](../evidence/core-poc.md) and [current checkpoint](current-engineering-status.md).

## Isolated Dapr transport probe

This opt-in experiment for [IM-103 F06](https://github.com/niobium-nz/intelliman/issues/9) uses the Server image just built, three successive Dapr processes and a disposable Redis instance on one isolated Linux Docker network namespace. It requires Bash, jq, curl, tar, GNU coreutils and a local Linux AMD64 Docker daemon. Run the [local image build](#local-linux-image) first. The [F06 public release](../evidence/core-poc.md#f06-public-image) also supports this harness. The initial scaffold digest predates the callbacks.

Download the pinned tools before starting the isolated test. From the repository root, run the following in Bash.

```bash
set -euo pipefail
tools="$PWD/artifacts/poc/dapr-1.19.3"
mkdir -p "$tools"
curl -fsSL --retry 3 -o "$tools/daprd.tar.gz" \
  https://github.com/dapr/dapr/releases/download/v1.19.3/daprd_linux_amd64-stablecomponents.tar.gz
echo "9ed36fcfae7af236d8a1a2903f53008cf88f50781669d72877882478e1feceb6  $tools/daprd.tar.gz" | sha256sum --check
tar -xzf "$tools/daprd.tar.gz" -C "$tools" daprd
docker pull --platform linux/amd64 redis@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe
image="docker.io/niobiumnz/intelliman:poc-$(git rev-parse --short HEAD)"
bash scripts/poc/transport-local.sh "$image" "$tools/daprd"
```

The [harness](../../scripts/poc/transport-local.sh) checks the Dapr binary, generates a fresh UUID and starts Redis with persistence disabled. Only loopback is available. There are no host ports, Edge or WAHA processes. Only Redis stays up while the three stages run in order.

1. A standalone Dapr publisher with app ID `intelliman-probe-test` submits one synthetic command to `preprocesspostcommand` and stops. It has no application or subscriptions.
2. The Preprocessor starts with its own Dapr sidecar, checks the fixture and passes the embedded dispatch command to `dispatchpostcommand`. It acknowledges after the publish API returns HTTP 204. Both processes stop.
3. The Dispatcher and its sidecar start, verify the expected command and record receipt without sending. The harness stops them and removes the disposable resources.

The harness inspects each complete CloudEvent before its subscriber starts and checks that no consumer group exists yet. It then requires the right subscription, a matching application receipt, zero pending entries and zero lag. Each stream must end with one event. It also checks that the local Dapr publish scopes reject four disallowed sends with HTTP 403. These negative controls use only the disposable Redis setup. See the [result and limits](../evidence/core-poc.md#isolated-dapr-transport).

The [Server probe](../../src/Intelliman.Server/Poc/TransportProbe.cs) is off unless `Intelliman__TransportProbeRunId` specifies a nonempty UUID in dashed form. It requires `Intelliman__Environment=TEST` with either Preprocessor or Dispatcher. It accepts callbacks only from loopback and uses `DAPR_HTTP_PORT` on 127.0.0.1 for publication. Preprocessor expects the standalone publisher and Dispatcher expects Preprocessor. Each CloudEvent must carry the upstream app ID and its matching `-bus` component name. These checks and the run ID correlate synthetic traffic. They provide no authentication. See the [TEST access requirements](apphost.md#f06-test-message-access). Keep this experiment isolated. Enabling it on a queue containing ordinary messages could cause redelivery and eventual dead-lettering.

The fixture uses a fixed text post and a single `no-send` destination. The F07 probe also uses the PoC dispatch type with additional post metadata. Redis is a temporary test transport. Service Bus Basic, managed Dapr, scale from zero and WhatsApp delivery still require separate Azure tests.

## Local Dispatcher startup wait

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) · [IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [Callback wait](../../src/Intelliman.Server/Poc/SenderStartup.cs) · [Results](../evidence/core-poc.md#local-dispatcher-startup-wait)

Use the Dapr binary and Redis image from the [isolated Dapr experiment](#isolated-dapr-transport-probe), the pinned ASP.NET runtime below and a Linux AMD64 Node 24 binary. Run from the repo root with local Linux Docker, Bash, GNU coreutils, jq and the pinned .NET SDK. Supply a clean, dedicated Server publish directory. Keep credentials, operator files and live volumes outside it.

```bash
set -euo pipefail
docker pull --platform linux/amd64 mcr.microsoft.com/dotnet/aspnet@sha256:de062816ad71665f1ae3704818c92a0cdd49278c5764658f669ec04e3e3202fc
app=$(mktemp -d)
dotnet restore Intelliman.slnx --locked-mode
dotnet publish src/Intelliman.Server -c Release --no-restore -o "$app"
bash scripts/poc/startup-local.sh "$app" "$PWD/artifacts/poc/dapr-1.19.3/daprd" "$(command -v node)"
```

The [launcher](../../scripts/poc/startup-local.sh) uses a fresh, loopback-only network namespace and disposable Redis. The [driver](../../scripts/poc/startup-local.mjs) starts a Dapr publisher, queues one synthetic `DispatchPostCommand` and stops the publisher before starting Dispatcher. Only this isolated TEST Dispatcher sets `Intelliman__StartupProbeRunId`, with a fresh nonempty UUID and the [private observer](#private-operator-probe) enabled. Leave `Intelliman__TransportProbeRunId` unset. The direct callback requires the standalone publisher's app and component names, the exact startup fixture and a single `no-send` destination. These fixture checks provide correlation only. Never connect this lab to a shared queue or a real session.

An HTTP stub supplies only the local status response. While the command waits, test health and private status. Require a denied anonymous QR request, one successful callback, zero Redis lag and pending entries, and an empty preprocessing stream. The driver posts synthetic failure cases to the loopback callback directly so Dapr cannot requeue them. It also stalls the final status read to verify cancellation within the startup budget.

## Local Direct dispatch rehearsal

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) · [IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [Results](../evidence/core-poc.md#local-direct-dispatch-rehearsal)

Use the same clean Server publish directory, Dapr binary and prerequisites as the [startup wait](#local-dispatcher-startup-wait), plus OpenSSL and the pinned vendor image. Keep all real operator files, session storage and credentials outside the lab.

```bash
docker pull --platform linux/amd64 docker.io/devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf
node --test scripts/poc/test-direct-attempt.cjs
bash scripts/poc/startup-local.sh "$app" "$PWD/artifacts/poc/dapr-1.19.3/daprd" "$(command -v node)" direct
```

A disposable process first simulates a [private approval](../../scripts/poc/direct-approval.cjs) and exits. Only the issue time and two HMACs cross to the private sender. They bind the experiment UUID, fixed text, selected destination and observed membership. Neither the temporary key nor this approval is passed to the publisher. The local experiment uses a provisional 30-minute window to allow for scale-down and startup. It assumes synchronized clocks. A future or expired approval stops the attempt.

The publisher exits with a single [fixed Direct command](../../src/Intelliman.Core/Poc/TransportFixtureFactory.cs) waiting on disposable Redis. The [driver](../../scripts/poc/startup-local.mjs) starts a separate TEST Dispatcher with a fresh `Intelliman__DirectProbe__RunId` and random `Intelliman__DirectProbe__Key`. This mode excludes operator endpoints and the startup and F06 probes. Keep the key in the isolated processes. No AppHost definition enables this mode.

The [loopback callback](../../src/Intelliman.Server/Poc/TransportProbe.cs) checks the expected Dapr source, component, topic, run, post and logical destination. It waits up to 30 seconds for readiness. The private handoff has a separate 23-second HTTP timeout. It transmits only the run ID and approved text to a fixed address and requires HTTP 204 and one matching trial receipt. These limits are lab settings. Verify the actual callback deadline and lock renewal independently in Azure.

The [isolated sender](../../scripts/poc/direct-local.cjs) uses a synthetic selection with the pinned NOWEB controllers and an in-memory socket. The [attempt check](../../scripts/poc/direct-attempt.cjs) reads the current inventory, requires ownership and reserves an empty directory for this run before submission. It never deletes the reservation on an uncertain response. A later attempt with the same ID must fail, including from another process. The entire temporary filesystem is discarded after the experiment. This is a single-use test precaution. It does not implement a general delivery ledger.

Require the approval process to exit before the publisher starts. The new sender must match a single eligible destination and check the audience again before reserving. An equal-sized group with a different participant must fail. Require one accepted text with exact Unicode content, no pending Redis entry or lag, no preprocessing input and refusal of both the loopback duplicate and the fresh process replay. No real account, group or publisher permission is exercised. See the [three local runs](../evidence/core-poc.md#direct-approval-across-processes).

### Separate queue approval and cold delivery

> [F05 is complete](../evidence/core-poc.md#f05-live-queue-delivery). Use the offline checks below. Leave the approval page closed and never replay a queued attempt.

[IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [Private consent](../../scripts/poc/direct-consent.cjs) · [Offline checks](../../scripts/poc/test-direct-consent.cjs) · [Results](../evidence/core-poc.md#queue-consent-and-dedicated-sender-subscription)

The two-post TEST page and the queued text need separate operator decisions. The following modes describe application behavior. The local rehearsal uses synthetic inputs. A real trial requires the matched private supervisor, a separate reviewed deployment and live operator confirmation.

| TEST Dispatcher mode | Inputs and scope |
| --- | --- |
| Consent | Enable the existing protected sign-in with `Intelliman__SenderSignIn__QueueTrialRunId` set to one canonical lowercase nonempty UUID. Disable destination export and immediate delivery. The browser can preview the saved selection and authorize only the displayed text. The login, run, two-minute ticket, membership and current ownership must still match. The page cannot call a delivery or Dapr route. |
| Cold consumer | Disable the operator page. Use the matching `Intelliman__DirectProbe__RunId` and private key. The Direct callback subscribes to `dispatchpostcommand` via `intelliman-sender-test-bus`. The local Dapr app ID is `intelliman-sender-test`. The earlier F06 no-send role keeps its separate component. Both would read the same queue, so isolate the consumer before any real publication. |

The queue page includes its displayed run UUID in the `X-Intelliman-Queue-Run` header on preview and confirmation. The Server compares it with its configured run before any private request. An old tab cannot approve a different text after another tab signs in on a new revision. The header can only restrict an already authenticated operation.

After explicit consent the private issuer creates a new per-run directory, writes and syncs the time and two HMACs, reads them back and checks ownership again before creating a ready marker. Any existing directory blocks a replacement. A missing marker, expired record or changed audience blocks use. The later sender independently verifies the HMACs before taking its one-attempt reservation. The approval and the reservation serve different purposes. Neither constitutes delivery evidence.

The [local lab](../../scripts/poc/startup-local.sh) starts the synthetic issuer without network access. It transfers the synthetic record to a read-only test mount before starting the publisher. It verifies exactly one Redis subscriber with the expected app ID for each mode. Never copy real operator files into this lab or pass the permit, session or selection through GitHub.

### Read the Direct callback diagnostics

[IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) · [Local observations](../evidence/core-poc.md#direct-delivery-metadata)

Only the isolated TEST Direct callback records these fields, after loopback and command validation. Compare entries for the same public experiment UUID. Leave broker metadata unset in a real publisher.

| Log entry | Meaning |
| --- | --- |
| `F05 Direct callback` | The reported delivery count and initial lock time remaining at callback entry. The count must be a single canonical integer from 1 through 10 for this queue. The deadline must be one RFC 1123 GMT date within 60 seconds of the receiver clock. A missing, malformed, repeated or out-of-range value becomes `unknown` independently. |
| `F05 Direct startup` | Readiness outcome and elapsed wait. |
| `F05 Direct handoff` | Confirmation and elapsed time for the private HTTP request. This entry is absent if readiness fails. |
| `F05 Direct decision` | `SUCCESS` or `RETRY` and elapsed processing time from the validated callback to its decision. This includes the wait and any handoff. It excludes container activation, response transmission and broker settlement. |

The pinned [Go SDK](https://github.com/Azure/azure-sdk-for-go/blob/246ab6cc71f454bbc4277fafdd31e9b6e763e320/sdk/messaging/azservicebus/message.go#L340) adds one to the AMQP prior-delivery count. The [Service Bus component](https://github.com/dapr/components-contrib/blob/19e249c945dbbbd187a86ff7b23cd214ba1e1258/common/component/azure/servicebus/message_pubsub.go#L95-L113) projects `metadata.DeliveryCount` and `metadata.LockedUntilUtc`. The [HTTP subscriber](https://github.com/dapr/dapr/blob/e2d5bfdff0ae1fc04be0ec72a96a195b6564dc70/pkg/runtime/subscription/postman/http/http.go#L83) passes message metadata to the [HTTP channel](https://github.com/dapr/dapr/blob/e2d5bfdff0ae1fc04be0ec72a96a195b6564dc70/pkg/channel/http/http_channel.go#L636). Check the deployed sidecar version separately. The isolated Redis experiment supplies both values synthetically through Dapr. One event deliberately reports delivery 2. Its loopback duplicate carries neither field.

These values are diagnostic. A publisher or other local process can supply metadata. The callback never uses these fields for routing, authorization, deduplication or acknowledgement. It never logs the raw deadline, lock token, arbitrary headers or message ID. A nonpositive remainder can reflect clock skew or second-level timestamp precision. Elapsed times use a monotonic clock. The initial remainder cannot show subsequent renewal.

The [component renewal loop](https://github.com/dapr/components-contrib/blob/19e249c945dbbbd187a86ff7b23cd214ba1e1258/common/component/azure/servicebus/subscription.go#L290-L379) runs on its own interval. A decision before the first deadline does not establish whether a renewal occurred. Compare observed callback attempts, elapsed times, queue state and any sanitized sidecar renewal result in the dedicated Azure trial. If the callback crosses the initial deadline without positive renewal evidence, record renewal as unverified. Do not infer a renewal from the configured interval, a short callback or an empty queue.

## Operator-controlled delivery preview

> The [two-post trial](../evidence/core-poc.md#controlled-delivery-and-credential-update) is complete. The following describes the tested protocol. Do not repeat the posts.

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) · [Web handler](../../src/Intelliman.Server/Poc/DeliveryTrial.cs) · [Operator page](../../src/Intelliman.Server/Poc/TrialPage.cs)

The TEST Dispatcher can run the isolated sign-in client with `Intelliman__SenderSignIn__DeliveryTrial=true` in place of `ChooseDestination`. It still requires the selected Entra identity and exact sender host. The two modes cannot run together. The delivery page offers no QR or group export. Use the existing private file on the operator machine. Do not put the file or group details in chat, CI, logs or a public URL.

1. The signed-in operator checks the saved login and chooses the existing `intelliman-test-destination.txt`. Preview posts the opaque reference to the same host. It submits no message. The supervisor must resolve the original selection and issue an expiring preview ticket for this login.
2. Verify the group name, size, creation date when available, current membership, posting permissions and two owner-controlled administrators. The page shows the exact Unicode text, inline 240 × 144 color pattern and caption. Close the page to cancel. The preview expires after two minutes.
3. Only an explicit checkbox and **Send both TEST posts** submit the two-post request. The browser can supply only the ticket and confirmation. The Dispatcher supplies the fixed content to the private local host. The browser never receives a send credential or raw WhatsApp address. The private host must validate freshness, current membership and ownership, then reserve the trial before submission.
4. Check actual receipt on a receiving phone. Report only the stage, credential file indicator and whether the text and image with caption arrived. A timeout, uncertain request, lost reply or prior reservation requires inspection. Never repeat the submission automatically. The callback does not use Service Bus and cannot establish F05.

The isolated [sign-in test](../../tests/Intelliman.Server.Tests/SenderSignInTests.cs) uses a simulated identity provider and [local HTTP test double](../../tests/Intelliman.Server.Tests/DeliveryFixture.cs). It checks login scope, origin, operation, input bounds, payload digest and redacted responses. A checked Server image alone cannot enable live delivery. The AppHost and private supervisor require a separate reviewed deployment.

## Isolated Facebook media probe

[IM-103 F07](https://github.com/niobium-nz/intelliman/issues/9) uses a fictitious Page and two tiny PNGs. The [test](../../tests/Intelliman.Server.Tests/FacebookCaptureTests.cs) starts the Server in process with the TEST Edge profile. Only the Facebook watcher is configured. The harness calls the [capture probe](../../src/Intelliman.Core/Poc/FacebookCaptureProbe.cs) explicitly. There is no polling, new route, real account or automatic publication on Server startup.

Normal solution tests use an in-memory file service and record the command in process. For the additional [Docker experiment](../../scripts/poc/facebook-local.sh), prepare the pinned Dapr executable and Redis image using the download steps in the [Dapr transport instructions](#isolated-dapr-transport-probe). Stop before the F06 image and script lines. Use the same Linux AMD64 prerequisites plus OpenSSL with `-addext`. From the repository root run the following commands.

```bash
set -euo pipefail
tools="$PWD/artifacts/poc/dapr-1.19.3"
dotnet restore Intelliman.slnx --locked-mode
dotnet build tests/Intelliman.Server.Tests --configuration Release --no-restore
docker pull --platform linux/amd64 mcr.microsoft.com/azure-storage/azurite@sha256:647c63a91102a9d8e8000aab803436e1fc85fbb285e7ce830a82ee5d6661cf37
docker pull --platform linux/amd64 mcr.microsoft.com/dotnet/aspnet@sha256:de062816ad71665f1ae3704818c92a0cdd49278c5764658f669ec04e3e3202fc
bash scripts/poc/facebook-local.sh "$tools/daprd"
```

The harness sets `INTELLIMAN_F07_LOCAL_RUN` only in the test container, creates a fresh Azurite key and TLS certificate, and shares a disposable loopback network with Redis, Azurite and Dapr. The test creates the private container before the capture, then Niobium uses a five-minute container SAS for reads and writes. A second SDK client gets a read-only SAS to resolve the same paths independently. Azurite skips API version enforcement for the SDK. Never substitute Azure credentials. The exit trap stops the services and removes the temporary files.

### CheckpointNZ through a local TEST Edge

The [manual observation workflow](../../.github/workflows/facebook-poc.yml) uses the repository secret `SCRAPECREATOR_KEY` as the reader's `SCRAPECREATORS_API_KEY` only for the live step. The job is restricted to the original repository, protected `main`, the `test` environment and the first attempt of a manual run. A new dispatch can cost four provider credits. There is no schedule or automatic retry. Review the last result before dispatching again.

```sh
gh workflow run facebook-poc.yml --repo niobium-nz/intelliman --ref main
```

The workflow first runs the offline reader tests and synthetic Docker harness. Once the isolated services are ready, the [reader](../../scripts/poc/facebook.py) checks the public Page identity, two pages of posts and a repeated read. The [handoff](../../scripts/poc/facebook_handoff.py) selects the first matching captioned photo post, excludes ambiguous previews and decodes all its supported photos. The limits are 8 MiB per image and 16 MiB in total for this sample.

The Linux runner acts as the on-premises host. A temporary file in a private directory on `/dev/shm` carries the sample to the in-process C# TEST Edge. It contains the verified identity, post fields and photo bytes. It omits the API key, signed media URLs and pagination cursors. The Edge, Azurite, Dapr and Redis containers have only loopback networking. The check compares the complete serialized command with the captured post and each photo digest. The only destination is `no-send`.

Only aggregate results, counts and test status belong in the job log. Live test output is suppressed, Docker logging is off, and the exit trap removes the temporary files and services. The workflow uploads no artifact, requests no Azure token and contacts no WhatsApp account. It exercises one live public read and local publication without installing anything on a customer's host. Sustained polling, history completeness, cloud queue activation and delivery are separate checks.

## Local WhatsApp reader check

[IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9), F08 · [reader](../../scripts/poc/whatsapp-reader.cjs) · [Edge](../../src/Intelliman.Core/Poc/WhatsAppCaptureProbe.cs) · [event check](../../scripts/poc/whatsapp_handoff.py)

Use the same Linux Docker lab, Release build, pinned Dapr binary and Pillow version as the [Facebook check](#isolated-facebook-media-probe). The shared [Edge harness](../../scripts/poc/edge-local.sh) has no published ports and creates a new private Blob container and broker on each run. No home server or Azure deployment is required. These commands use a synthetic pair. They do not contact WhatsApp.

```bash
set -euo pipefail
node --test scripts/poc/test-whatsapp-reader.cjs
python3 -B -m unittest discover -s scripts/poc
python3 -B scripts/poc/test_whatsapp_handoff.py |
  bash scripts/poc/edge-local.sh /path/to/daprd --whatsapp
```

For a live trial, the operator pairs a dedicated TEST reader through a private session controller. Keep it separate from the Azure sender. Use the [pinned NOWEB image and selective volume](../../scripts/poc/waha-local.sh) with a fresh API key, no published ports, Docker logging disabled and an exclusive lock for the lifetime of WAHA. The stopped-session script is disposable and must never run against a paired volume.

Keep session metadata and temporary media on separate tmpfs mounts at `/app/.sessions/metadata` and `/tmp`. Disable the NOWEB store, full sync, online presence, automatic restarts, QR printing, dashboard and Swagger. Limit event media to JPEG and PNG, keep the local file lifetime short and use the default local media URL. WAHA can temporarily download images before the event filter runs. Use a test account isolated from unrelated conversations.

For the [live reader trial](../evidence/core-poc.md#live-test-reader-and-local-volume-reuse), both containers used the same WhatsApp Web revision. Record the actual revision for each trial. If a QR stops refreshing, check session state and saved authentication before retrying. Once the reader reports a linked identity and persistent keys, stop the first container. Mount its local NOWEB volume in a replacement with new metadata. Require the same identity after reconnect without scanning again. Keep any comparison of identities in memory.

The private selector can call `groupOptions(groups, me)` with the linked reader's full group response and its own identity. Show every returned row, including unavailable groups. Explain whether the reader is an administrator, membership could not be verified, or a record is unsupported. The list covers the linked session's response. It cannot establish that every chat on the phone is available. This trial needs ordinary membership to demonstrate access without administrator rights.

For matching names, provide enough context for the operator to distinguish the intended TEST group, such as its creation date and member count. Leave indistinguishable choices unavailable. Keep group IDs in the controller and use opaque selection tokens tied to both ID and name on the private page. Never expose the roster. The reader checks the selection again on fresh group data before listening. A supplied ID must match the exact name and a unique ID. If the ID is absent, the name must be unique. In both cases exactly one participant must match the reader and have no administrator role.

When the controller receives `LISTENING`, ask a different member to post `Intelliman text <challenge>` and an original photo captioned `Intelliman photo <challenge>` within four minutes. Use ordinary posts without replies or disappearing media. The reader only makes local GET requests and subscribes to incoming messages. It never calls a send or membership API.

Run the live command with the paired TEST container ID in `READER`, the binary path in `DAPRD` and file descriptor 3 supplied by the private controller. Pass the exact name in `group`, the selected ID in `groupId` when available, and a fresh 12-character lowercase hexadecimal challenge in `nonce`. Never enable shell tracing, attach a terminal, save the input or sample to a file, or log either end of the pipe. The pinned vendor WebSocket requires an API key query parameter. The Node process builds that URL internally on container loopback.

```bash
set -euo pipefail
bash scripts/poc/edge-local.sh "$DAPRD" --whatsapp-reader "$READER" <&3
```

The live command checks Dapr and Azurite and creates the Edge test container before opening the reader. Docker VFS can copy the full image on container creation. The static Dapr binary runs in its own container using the smaller pinned Alpine image already pulled for Redis. The Edge runner still uses the pinned .NET image. The `F08 lab prepared.` message only confirms resource preparation. Wait for the reader’s separate `LISTENING` signal on stderr before showing the prompts.

If preparation fails, check free space on the Docker data filesystem and in tmpfs. If a later step fails, keep the reader volume and use a fresh challenge for the next attempt. The lab discards the samples even after a failure.

The reader forwards only the matching pair. The harness decodes the image in memory, stages the pair in private tmpfs and checks the complete two direct commands, media digest and independent Blob download. Both destinations are `no-send`. The exit trap removes the temporary samples and lab services. Keep only aggregate status and the random run ID. For F08, independently demonstrate that a fresh reader container using the same authentication volume reconnects without another scan. A fixture pass or an unpaired connection check cannot establish this.

## Offline NOWEB storage check

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) F03/F04 · [launcher](../../scripts/poc/waha-auth-local.sh) · [storage test](../../scripts/poc/waha-auth.cjs) · [observations and limitations](../evidence/core-poc.md#offline-noweb-file-updates)

Use Bash, Linux Docker and GNU timeout. Pre-pull the pinned vendor image if necessary. No phone, API key, WhatsApp service or Azure resource is needed.

```sh
bash scripts/poc/waha-auth-local.sh
```

The launcher creates a new disposable Docker volume, passes its own random fixture ID and starts four network-isolated containers. Each has a fresh temporary metadata directory. The only shared files are synthetic records under the NOWEB directory. The process uses the vendor storage modules directly. It never starts a messaging session. Keep real authentication directories out of this test.

The phases seed the fixture, test a read-only mount, update it after restoring write access and check it again from a fresh read-only process. The recovery check uses a separate disposable marker. Only predefined observations may leave the container. Treat any `RISK` line as a finding even when the launcher completes. A successful exit verifies the experiment, leaving authenticated recovery and Azure Files semantics open.

Before using the Azure sender with real credentials, keep raw WAHA output out of all logs, including live console access. Check the selected share can accept changes while its owner holds the lock. On loss of storage or ownership, stop the runtime and refuse a competing owner until the previous process has been fenced. Validate this behavior on the target share with disposable data first.

## Synthetic Azure Files check

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) F03/F04 · [AppHost template](../../src/Intelliman.AppHost/TestFiles.bicep) · [job runner](../../scripts/ci/azure_files.py) · [workflow](../../.github/workflows/azure-test-services.yml)

Use the protected `main` branch and the GitHub `test` environment. The existing TEST Container Apps environment must be available. No WhatsApp account, queue grant or additional GitHub secret is used. To inspect the separate export locally after a Release build, use a fresh output directory and Linux Bicep 0.49.2.

```sh
dotnet src/Intelliman.AppHost/bin/Release/net10.0/Intelliman.AppHost.dll \
  --export-azure-model ./artifacts/files --environment TEST --prefix intelliman \
  --location westus2 --include-test-files
bicep build ./artifacts/files/intelliman-files.bicep --no-restore
```

1. Select `validate-files` in **Azure TEST PoC services** for provider validation only. The runner checks the compiled template hash, Azure scope, environment and existing resource names. An unrelated or active target stops the run.
2. Select `run-files` to repeat validation and deploy only the synthetic resources. The separate Standard LRS account `intellimanpocfilestest` has one 1 GiB quota SMB share. The environment obtains its key inside Resource Manager. The application media account keeps shared keys disabled. Never use this lab share for a linked session.
3. The [first Azure file-lock test failed](../evidence/core-poc.md#synthetic-noweb-on-azure-files). For diagnostics, Azure CLI checks existence of four fixed marker paths from that run and checks the current markers if handoff fails. The CLI can resolve the synthetic account key internally using the TEST identity. The runner requests no key output or file contents. Missing diagnostics cannot turn a failed job into a pass.
4. Three manual Consumption jobs run the pinned NOWEB storage code on fresh filesystems. A random directory on the mount backs only the NOWEB namespace. The seed, update and verify jobs check configuration, credential replacement, key creation and removal, with fresh SQLite metadata off the share. The cloud test uses ordinary vendor writes. The extra open-file and repair experiments run only locally. The seed job deliberately exits leaving a separate directory claim behind. Both later jobs must refuse that claim.
5. Two concurrent jobs contend for a new directory using exclusive creation. The owner holds it until the peer confirms refusal. After checking the private witness, the owner removes its own witness and the empty directory. The peer must then claim and release the same path and signal the owner. There is no timeout takeover. If a future runtime leaves a claim, establish that the old runtime cannot return before any operator recovery.

Do not start any of the five jobs separately during the trial. The runner compares the execution lists before and after starting each phase. It requires a fresh successful execution for each. Inspect the job history before retrying a timeout. Jobs have no schedule or automatic retries. A new run uses a new directory.

The manual job definitions, binding and small synthetic files remain in TEST for inspection. Idle jobs have no running replicas. Storage and transactions may incur charges. A pass covers this filesystem experiment only. It cannot prove isolation under a network partition, authenticated WAHA ownership, recovery from zero or WhatsApp delivery. Keep the sender unpaired until the runtime and protected operator checks are ready.

## Unpaired runtime on the synthetic share

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) F04 · [AppHost template](../../src/Intelliman.AppHost/TestGuard.bicep) · [runtime supervisor](../../scripts/poc/waha-runtime.cjs) · [session check](../../scripts/poc/waha-session.mjs)

Use the same isolated `--include-test-files` export. Compile `intelliman-guard.bicep` for a separate pair of manual jobs. In **Azure TEST PoC services**, `validate-guard` checks the existing synthetic share and template without deploying. `run-guard` repeats validation, deploys only those two jobs and runs them together. Leave all other manual jobs idle. There is no ingress, queue, application identity, linked account or additional storage binding.

Each job pairs a WAHA process supervisor with a [C# Dispatcher test](../../scripts/poc/dispatcher-crash.sh) in a separate container. The synthetic share mounts only on the supervisor. The two containers share a job-local EmptyDir. A named pipe transfers a fresh observer token and a separate WAHA API key. No key is embedded in the model or written to the share. Both processes discard their output. The loopback-only TEST observer checks liveness, health and uncached status and QR responses. Anonymous QR requests must fail with 403. Authorized status and QR must return 503 while WAHA is unavailable. A stopped session returns 200 with `STOPPED` and 409 respectively. There is no scan.

1. The first runtime creates and updates a stopped session with history disabled. The other job must be denied ownership. The supervising shell terminates only its own Dispatcher child with SIGKILL and requires exit 137.
2. During that outage the holder must observe loopback connection refusal and the same surviving WAHA session. The successor must still serve its own protected unavailable state and be refused ownership again. Only then does the shell start a fresh Dispatcher. It must see the same stopped session.
3. The holder hides only its disposable NOWEB directory. The supervisor must stop WAHA and confirm exit. HTTP health must return 200 and the authorized observer must report 503. Only then may the holder restore storage, check its witness and release ownership.
4. The successor must recover the stopped configuration with fresh local SQLite metadata. A missing ownership witness must stop WAHA and leave the claim intact. Both jobs must refuse a new claim. A fresh trial uses a new directory. On failure inspect both executions and the six milestones from `held` through `acquired` before retrying.

The Dispatcher failure occurs inside a running manual job. The path faults leave the share online. These checks do not exercise a Container App revision rollout, network partition, human sign-in, authenticated session, queue activation or real delivery.

## Local WAHA storage loss

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) F04 · [launcher](../../scripts/poc/waha-guard-local.sh) · [fault injection](../../scripts/poc/test-waha-guard.mjs) · [local observations](../evidence/core-poc.md#local-storage-loss-and-runtime-exit)

Use Linux Docker, Bash and GNU coreutils. Run from the repository root with the pinned WAHA image available. Never attach a real session or modify the launcher to use an existing directory.

```sh
bash scripts/poc/waha-guard-local.sh
```

The launcher supplies a network-isolated, non-root container with a fresh temporary filesystem at `/app/.sessions`. The lab generates its own in-memory API key, starts the vendor Node runtime with both output streams discarded and creates a stopped session. It checks the session layout, lock contention and process exit after each fault. The second startup must read the first configuration after write access returns.

The lab changes permissions and moves a lock file only on its temporary filesystem. It does not start an authenticated session. A successful run is a local observation. Before pairing an Azure sender, exercise the intended share with disposable data, verify exclusive ownership during replacement and check that the vendor process cannot keep running after the owner or storage is lost.

## TEST sender sign-in

> The operator [already linked Sender A and selected the destination](../evidence/core-poc.md#linked-azure-sender-and-test-destination). Preserve both sessions and the original private selection. Do not pair again or change the destination.

[IM-101 #7](https://github.com/niobium-nz/intelliman/issues/7) · [IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) · [Evidence](../evidence/core-poc.md#test-sender-sign-in)

Run the browser protocol tests offline after the locked restore. The test host generates its own signing key and substitutes the discovery configuration, token endpoint, managed identity and WAHA responses.

```sh
dotnet test --project tests/Intelliman.Server.Tests -c Release --no-restore --filter FullyQualifiedName~SenderSignInTests
```

The optional web client requires an isolated TEST Dispatcher. The normal scaffold, local operator probe and queue trials do not enable it. Under `Intelliman:SenderSignIn`, the following inputs describe the intended TEST binding. The hosting and Entra configuration are separate from this local test.

| Setting | Source and purpose |
| --- | --- |
| `Enabled` | Off by default. Enable only behind HTTPS-only ACA ingress to the C# host. Include the exact host in the Server host allowlist. |
| `Host` | The dedicated `intelliman-sender-test` app hostname in the West US 2 TEST environment. No scheme, path, port or wildcard. |
| `TenantId`, `OperatorId` | TEST environment secrets `AZURE_TENANT_ID` and `AZURE_OPERATOR_OBJECT_ID`. Require the selected user's object ID in that tenant. |
| `ClientId` | `AZURE_OPERATOR_CLIENT_ID` in the GitHub `test` environment. Use a dedicated single-tenant Entra web client with just the HTTPS redirect path `/operator/signin` on this exact host. Keep the GitHub deployment client separate. |
| `ManagedIdentityClientId` | Client ID of the TEST Dispatcher user-assigned managed identity. On the web client, trust that identity's principal ID as the federated subject with the tenant-specific v2 issuer and `api://AzureADTokenExchange` audience. No shared client secret. |
| `WahaKey` | Independent random 32-byte value in hex for the private local WAHA API. Keep the key in the runtime secret store. Never expose port 3000. |
| `ChooseDestination` | Off by default. Offer the read-only group inventory and private configuration export only with a compatible supervisor. |

The operator starts at `/operator/login`. ASP.NET Core requests only `openid profile` through authorization code flow with PKCE. It exchanges the code using the managed identity assertion. It checks the signed ID token, issuer, lifetime, nonce, audience, tenant and user before granting access. A secure HTTP-only session cookie carries the read grant for this sender and, when selection is enabled, a random key specific to this login. The grant lasts ten minutes for the observer, selection and queue pages. The [completed IM-106 client check](apphost.md#verify-the-published-waha-client-with-sender-a) used a fifteen-minute login to allow a ten-minute preview. Do not restart this trial. Both lifetimes are fixed. Process replacement ends the login.

The page at `/operator/whatsapp/sender` checks status. Only a deliberate button press asks for a QR while the session needs one. Requests for data require the session and a matching operation header. No endpoint accepts a browser-supplied group ID, session ID, return URL or API credential. This page cannot publish messages or administer groups. Verify unauthorized denial and actual operator sign-in before linking a real account.

### Offline TEST destination selection

[IM-101 #7](https://github.com/niobium-nz/intelliman/issues/7) · [IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) · [Evidence](../evidence/core-poc.md#offline-test-destination-selection)

Run `node --test scripts/poc/test-sender-destinations.cjs scripts/poc/test-sender-version.cjs` with Node 24 alongside the [browser protocol tests](#test-sender-sign-in). Both use synthetic inputs. The [inventory module](../../scripts/poc/sender-destinations.cjs) requires a working default sender before and after the group and count reads. It returns only display fields, eligibility and a keyed reference to the [C# host](../../src/Intelliman.Server/Poc/DestinationChoice.cs). The [isolated TEST host](apphost.md#isolated-test-sender-host) enables the selector and supplies the module through the supervisor.

After pairing, **Load TEST groups** explicitly requests the list. Check the name, size and creation time against the approved group on the phone. Ineligible and indistinguishable entries stay visible. Blank titles and groups that differ only by invisible characters with the same size and creation time cannot be selected. The operator must independently verify and record at least two owner-controlled administrators in the [private inventory](deployment-inputs.md#4-manual-destination-administrator-inventory). The provider can report administrator flags but cannot prove ownership. Leave the box unchecked if uncertain.

**Save private selection** requires a same-origin POST with a choice from the current login and explicit confirmation. The host reads the inventory again. Changes to the sender, group, title, administrator set, posting restriction or displayed details invalidate the choice. On success keep `intelliman-test-destination.txt` private. Its opaque reference is specific to this deployment key. Key rotation requires a new selection. Do not paste the file, group list or QR into chat or source control. Exporting the reference leaves routing disabled. No live delivery uses this file in this step.

## Offline NOWEB payload check

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) F02 · [Launcher](../../scripts/poc/noweb-payload.sh) · [Experiment](../../scripts/poc/noweb-payload.cjs) · [Results](../evidence/core-poc.md#offline-noweb-payload-check)

From the repository root on Linux AMD64 with Docker, run the following. Docker may need to pull the pinned WAHA image first.

```sh
bash scripts/poc/noweb-payload.sh
```

The launcher passes the [inventory module](../../scripts/poc/sender-destinations.cjs) and test code to Node on standard input. It disables the container network, runs without root and supplies no real accounts, credentials or user files. The test uses the vendor group and chat controllers, request types and NOWEB methods with a simulated session manager, hooks and socket. It checks a Unicode text message and an inline PNG with a caption, then checks refusal with a missing file source and simulated socket failures. Do not supply real destinations or attach session storage.

The [offline trial](../evidence/core-poc.md#private-destination-resolution-in-the-offline-lab) uses a synthetic export. Before each payload, the private resolver repeats the full inventory and requires exactly one eligible match with a stable working sender. Losing an administrator between requests blocks the photo. The returned address stays inside the test process. No endpoint accepts a file or enables a send.

The export binds the exact group ID, title, sender, posting restriction and observed administrator identities. It does not freeze all group members or attest to ownership. Check the group privately before a live trial. A change after the last inventory read remains possible. The socket boundary test does not establish WhatsApp receipt. F02 still needs observed delivery in the approved TEST group.

## Private operator probe

[IM-102 #8](https://github.com/niobium-nz/intelliman/issues/8) F02/F04 and [IM-103 #9](https://github.com/niobium-nz/intelliman/issues/9) F08 · [C# endpoints](../../src/Intelliman.Server/Poc/OperatorProbe.cs) · [offline checks](../../tests/Intelliman.Server.Tests/OperatorProbeTests.cs)

The probe is off by default. Enable it only in TEST, in an isolated network namespace with the owning WAHA instance or the [local status stub](#local-dispatcher-startup-wait). Use the Dispatcher for the `sender` alias or a WhatsApp-only Edge for `reader`. The two roles require different accounts, runtime credentials and volumes. The F06 transport-probe run ID, any other profile or missing keys prevent startup.

| Setting | Local TEST value |
| --- | --- |
| `Intelliman__OperatorProbe__Enabled` | `true` |
| `Intelliman__OperatorProbe__AccessToken` | One random 32-byte operator credential encoded as 64 hexadecimal characters |
| `Intelliman__OperatorProbe__WahaKey` | A second independent 64-character hexadecimal credential matching that instance's `WAHA_API_KEY` |

Pass both through the private process environment. Never put them in command arguments, URLs, examples, source, test reports or build logs. Bind the Server to container loopback. Disable HTTP tracing and Docker logs. Keep outside proxies, forwarded identity headers and public ingress out of this experiment. A production operator identity and authorization scheme remain separate decisions.

The operator requests `GET /operator/whatsapp/{alias}/status` or `GET /operator/whatsapp/{alias}/qr` with the operator bearer credential. Only the configured alias exists. The Server rejects non-loopback callers, query strings and incorrect credentials. It contacts the fixed WAHA `default` session only on `127.0.0.1:3000` with the separate API key. It returns a single status field or, during `SCAN_QR_CODE`, a PNG with private no-store headers. An unavailable runtime returns HTTP 503. A known non-scanning status returns 409 on the QR route. Health checks make no WAHA call.

These routes observe a session. They cannot create, pair, send, join, stop or replace one. The local supervisor starts the session on operator request. Keep any QR on the private operator display until it expires. Never include it in evidence.

After the Release build, run the offline status, readiness and failure checks with the following command.

```sh
dotnet tests/Intelliman.Server.Tests/bin/Release/net10.0/Intelliman.Server.Tests.dll --filter 'FullyQualifiedName~OperatorProbeTests'
```
