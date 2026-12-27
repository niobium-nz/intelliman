# Dependencies and build profiles

<a id="rule-dependencies"></a>

<!-- rule:dependencies -->
Read the current project references and lock files before updating shared Niobium packages. Verify published versions with locked restore and Release tests. Keep ordinary Direct independent of the AI package. Run the optional profile with NiobiumAI, NiobiumWahaHistory and NiobiumWahaInvitation enabled together. Preserve separate Server and Server.Tests AI locks and the normal locks for the other projects. Distinguish source experiments, restored packages, image publication and deployment evidence.
<!-- /rule -->

**Implementation**  [Directory.Build.props](../../Directory.Build.props), [Intelliman.Server.csproj](../../src/Intelliman.Server/Intelliman.Server.csproj), [verify.yml](../../.github/workflows/verify.yml)

**Checks**  [verify.sh](../../scripts/ci/verify.sh), [HistoryModeIsolationTests.cs](../../tests/Intelliman.Server.Tests/HistoryModeIsolationTests.cs), [InvitationExecutionTests.cs](../../tests/Intelliman.Server.Tests/InvitationExecutionTests.cs), [PreprocessorRuntimeTests.cs](../../tests/Intelliman.Server.Tests/PreprocessorRuntimeTests.cs)

## Current declarations

Read the [generated project inventory](project-inventory.md) and the matching locks. The ordinary Server references Niobium Platform, Messaging, Dapr and Resend 5.0.139, StorageTable, Blob and ServiceBus 5.0.142, and Facebook and WAHA 5.0.144. Group administration uses the default WAHA package. Optional AI selects Niobium.AI.OpenAI 1.0.0-preview.1. The history and invitation adapters each have a compile switch. Runtime enablement and deployed capability remain separate checks.

See [both verification profiles](build-and-run.md#tests-and-coverage) and the [optional adapter evidence](official-optional-adapter-integration.md). The following versions, gaps and test results describe their original revisions.

## Historical scaffold baseline

Tracking: [IM-101 (#7)](https://github.com/niobium-nz/intelliman/issues/7). Versions below were retrieved from published package metadata and restored in the scaffold. The committed project files and package lock files are the full dependency graph; source inspection alone is not package integration evidence.

| Dependency | Selected version | Purpose and verification |
| --- | --- | --- |
| .NET SDK / target | `10.0.405` / `net10.0` | Official release metadata, downloaded SDK hash, installed SDK and actual build. Runtime used for verification: `10.0.16`. |
| `Niobium.Platform` | `5.0.94` | The restored .NET 10 package identifies commit `6bf3005b73926acd6fc238ee62537134fe6596c4`, the merge of [Niobium PR #11](https://github.com/niobium-nz/Niobium/pull/11). |
| Aspire hosting packages and CLI | `17.0.1` | `AppHost`, `Dotnet`, `Azure.ServiceBus`, `Azure.Storage`; published package source commit `81f56a6b6c58135826723e0e84426b2c42efcfe6`; actual model/export tests. |
| `MSTest.Sdk` | `4.5.3` | Actual Core, Server and AppHost tests through Microsoft.Testing.Platform. |
| `Microsoft.AspNetCore.Mvc.Testing` | `10.0.16` | Executes the actual Server `Program` through `WebApplicationFactory`. |
| `Microsoft.Bcl.Cryptography` | `10.0.16` | Explicit AppHost override for a vulnerable Aspire transitive dependency; see below. |
| `Microsoft.SourceLink.GitHub` | `11.0.101` | Private build-time dependency retained from the original SHA-256 checkout. It also accepts SHA-1 IDs. |
| `coverlet.console` | `10.1.1` | Verification-only tool, installed separately; no application dependency. File-based instrumentation avoids a coverage controller's blocked IPC transport. |

## Reuse implemented now

This subsection describes the IM-101 scaffold at the version in the preceding table.

Server references the published `Niobium.Platform` package directly. Its transitive `Niobium.Abstractions` and `Niobium.Helper` packages are resolved by the package graph; there are no substitute framework project references or redundant direct pins.

Server calls `AddContainerServiceDefaults()` once to register OpenTelemetry, HTTP client defaults, service discovery and health checks. `MapContainerHealthEndpoints()` maps both probes in every environment. This replaces the 5.0.0 scaffold’s `AddServiceDefaults()` call and application-owned probe mappings. The Server and Server test lock files include `Microsoft.Extensions.Diagnostics.HealthChecks.Common` 10.9.0 through Niobium.Platform.

Contracts/Core do not invent repositories or import backend SDKs. Actual post models, Table repositories, Blob operations and messaging enter in their owning feature issues, using the existing Niobium abstractions described in the [reuse design](../04_Niobium_Reuse_and_Evidence.md). No published Niobium Dapr, WAHA or Facebook integration is asserted by this scaffold. Missing reusable mechanics must be implemented and published in the appropriate shared module when that feature is developed.

## Container telemetry

The container defaults select one export route. A configured `OTEL_EXPORTER_OTLP_ENDPOINT` takes precedence over `APPLICATIONINSIGHTS_CONNECTION_STRING`. With neither value set, no exporter runs. Local startup needs neither setting.

Set `OTEL_SERVICE_NAME` per role to distinguish instances of the same Server build. The [verification record](verification.md) covers local OTLP export and probe filtering. Azure Monitor export remains untested here.

## Dependency corrections found by the build

Aspire `17.0.1` brings `Microsoft.Bcl.Cryptography/10.0.15` through its Service Bus/SQL Server hosting dependency graph. Restore rejected it with `NU1903` for [GHSA-jhxf-6qff-p2jg](https://github.com/advisories/GHSA-jhxf-6qff-p2jg). The explicit `10.0.16` override resolves that advisory. Its project comment explains when to remove the override. NuGet auditing and warnings-as-errors remain enabled.

The original scaffold used SHA-256 Git object IDs. The SDK-bundled SourceLink rejected the 64-character commit identifier. The current checkout uses SHA-1. The published `Microsoft.SourceLink.GitHub/11.0.101` source explicitly accepts 40- or 64-character IDs; the shared private reference fixes the build without disabling source-control queries. A temporary diagnostic build that disabled metadata queries is not the final verification command.

## Primary references

- [.NET 10 official release metadata](https://builds.dotnet.microsoft.com/dotnet/release-metadata/10.0/releases.json).
- [Published Niobium.Platform 5.0.94](https://www.nuget.org/packages/Niobium.Platform/5.0.94) and [container defaults at the package commit](https://github.com/niobium-nz/Niobium/blob/6bf3005b73926acd6fc238ee62537134fe6596c4/Niobium.Platform/ContainerServiceDefaultsExtensions.cs).
- [Aspire AppHost guidance](https://aspire.dev/get-started/aspire-sdk/) and [CLI invocation resolver at the package source commit](https://github.com/microsoft/aspire/blob/81f56a6b6c58135826723e0e84426b2c42efcfe6/src/Aspire.Hosting.Tasks/ResolveAspireCliInvocation.cs).
- [MSTest.Sdk 4.5.3](https://www.nuget.org/packages/MSTest.Sdk/4.5.3) and [MTP direct execution guidance](https://learn.microsoft.com/dotnet/core/testing/microsoft-testing-platform-intro).
- [SourceLink SHA-1/SHA-256 validation at the published package commit](https://github.com/dotnet/dotnet/blob/d203efbcc95e6e682202de9bfe890a1bfd20a3f9/src/sourcelink/src/Common/GitProvider/GetSourceLinkUrlGitTask.cs).
- [Coverlet console 10.1.1](https://www.nuget.org/packages/coverlet.console/10.1.1), package source commit `a84a5a9ab1dda0fc0aa223542d1b4398c34559f4`.

## Dapr queue adapter

[IM-105 #11](https://github.com/niobium-nz/intelliman/issues/11) · [Niobium PR #12](https://github.com/niobium-nz/Niobium/pull/12) · [Publish run](https://github.com/niobium-nz/Niobium/actions/runs/50294630353)

On 18 December 2026 UTC, Server restored [Niobium.Messaging.Dapr 5.0.96](https://www.nuget.org/packages/Niobium.Messaging.Dapr/5.0.96) directly. The repository signature verified and the package identifies [the reviewed merge](https://github.com/niobium-nz/Niobium/commit/d7ab2f938d15a98cb75bfb512c6e2d21d4334063). Both Server and its tests resolved Niobium.Helper 5.0.0 and Microsoft.Extensions.Http.Resilience 10.9.0 alongside Niobium.Platform 5.0.94. Neither graph includes Azure.Messaging.ServiceBus. The application keeps the broker implementation outside its business rules.

The [consumer test](../../tests/Intelliman.Server.Tests/DaprAdapterTests.cs) exercises the existing synthetic dispatch contract, default queue name, separate publishing and subscribing components, and callback through loopback fixtures. It uses the container HTTP defaults. Run it with the [normal locked verification](build-and-run.md).

A separate local check used the restored package and a Dapr 1.19.3 sidecar with the in-memory component. Dapr discovered `dispatchpostcommand`, accepted one fresh synthetic command and delivered one matching callback. The receiver compared the complete decoded command with the original, including its job ID and the `no-send` destination. No provider was connected. The Azure Basic queue acceptance check requires separate evidence. The [earlier F05 trial](../evidence/core-poc.md#f05-live-queue-delivery) used the PoC implementation and must never be replayed.

## WAHA session and group clients

[IM-106 #12](https://github.com/niobium-nz/intelliman/issues/12) · [Niobium PR #13](https://github.com/niobium-nz/Niobium/pull/13) · [Publish run](https://github.com/niobium-nz/Niobium/actions/runs/50296659072)

On 18 December 2026 UTC, Server restored [Niobium.WhatsApp.Waha 5.0.98](https://www.nuget.org/packages/Niobium.WhatsApp.Waha/5.0.98). The NuGet repository signature verified. The package identifies [the reviewed merge](https://github.com/niobium-nz/Niobium/commit/5f036929471d377b2f7a0fa70736405e69d5ea3d). It resolves alongside Niobium.Messaging.Dapr 5.0.96, Niobium.Platform 5.0.94, Niobium.Helper 5.0.0 and Microsoft.Extensions.Http.Resilience 10.9.0.

### Local verification

- Both roles used the released DLL against the [pinned WAHA image](../evidence/core-poc.md#f05-live-queue-delivery) (`devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf`). A self-contained Linux x64 .NET 10 probe ran beside the vendor process in Apple Container with Rosetta. Each role used a separate disposable container, fresh API key and empty temporary directory. Only loopback was available. No authentication volume was attached.
- Each client verified NOWEB 2026.11.1 and the absence of a default session, created a stopped session with history disabled and read back `STOPPED`. Neither started a WhatsApp session or requested a QR.
- The [consumer tests](../../tests/Intelliman.Server.Tests/WahaPrivacyTests.cs) inject the reader and sender into separate test hosts. Local fixtures exercise a captioned image download, original text and image submission and rejection of a mismatched receipt. No provider receives the fixture posts.
- Default HTTP tracing captured a synthetic message ID in a file URL. The [host filter](../../src/Intelliman.Server/Program.cs) excludes loopback requests carrying an API key. The regression test failed without the filter and passed with it while an unrelated HTTP control remained visible.

The ordinary host still leaves the clients inactive. Live account checks require fresh operator scope. Preserve the existing logins and private destination, keep Reader B paused and never repeat the completed PoC posts.

### Session transitions in 5.0.104

[IM-108 #14](https://github.com/niobium-nz/intelliman/issues/14) uses [Niobium.WhatsApp.Waha 5.0.104](https://www.nuget.org/packages/Niobium.WhatsApp.Waha/5.0.104). [Framework PR #15](https://github.com/niobium-nz/Niobium/pull/15) fixed repeated start and stop requests when the peer received the POST and closed before responding. The [publication](https://github.com/niobium-nz/Niobium/actions/runs/50477553013) released only this package. The NuGet repository signature, [source commit](https://github.com/niobium-nz/Niobium/commit/93e03eac1fe916a8d92d3b5787780ddb4f5eb9f1), locked restore and Server DLL matched.

The [reader command tests](../../tests/Intelliman.Server.Tests/ReaderSessionCommandTests.cs) counted four HTTP requests per transition with 5.0.98 and one with 5.0.104 under the same lost-response condition. The command reports uncertainty in both cases. The Linux check used a network-disabled container and an empty WAHA store for status. Only simulated endpoints received start and stop requests. These tests do not establish live delivery or session recovery.

On 19 December 2026 UTC, two network-isolated Linux containers exercised the same 5.0.104 DLL as the TEST Server. The published package and Server assemblies matched byte for byte. Each client used a fresh temporary store and the pinned WAHA HTTP handlers with a simulated connection. Each client created a stopped session in an empty store. After starting, it verified a QR image containing an inert string, observed a simulated connection and stopped. Both refused QR access outside the scan state. The reader made zero posting calls. The sender made one simulated text call and one simulated image call. Neither container mounted a real login.

### Controlled client check

[IM-106 #12](https://github.com/niobium-nz/intelliman/issues/12) completed the opt-in TEST check on 19 December 2026 UTC. See the [receiving-phone result](apphost.md#verify-the-published-waha-client-with-sender-a). Do not repeat this trial. The [operator page](../../src/Intelliman.Server/Poc/TrialPage.cs) previews a fixed IM-106 text and a blue, green and gold PNG with a caption. The historic two-post setting is rejected by this build. Keep the earlier reservations and authentication files intact.

The [owner decision](../06_Decisions_and_Conversation_Context.md#14-private-review-time-on-20-december-2026-nzdt) requires ten minutes for comparison. The client check used a fixed fifteen-minute login. To allow time for file verification and comparison, the server required more than eleven minutes remaining when the preview was requested. The browser checked the link once a minute until closure, a failed check, expiry or submission. These requests could neither renew the deadline nor submit a post. In a separate ten-minute offline test the rendered page stayed open past the old two-minute limit, then closed the preview at the deadline without making a delivery request.

The [IM-106 Server](https://github.com/niobium-nz/intelliman/blob/bef77a4dd1a979f81e16ecda285fc5af3d568f96/scripts/ci/direct-release.json) and [supervisor](https://github.com/niobium-nz/intelliman/blob/bef77a4dd1a979f81e16ecda285fc5af3d568f96/scripts/poc/sender-adapter.cjs) required the same fixed duration of 600,000 milliseconds. The [current Direct release](../../scripts/ci/direct-release.json) can advance independently of that completed trial. The supervisor rejects missing or different durations. It checks the original deadline again before reservation and before each post. Leave enough time for both posts. A partial result still consumes the reservation.

The [TEST Dispatcher](../../src/Intelliman.Server/Poc/DeliveryTrial.cs) uses the published sender for status, text and image requests. The [local supervisor module](../../scripts/poc/sender-adapter.cjs) rechecks the saved reference, member list, session ownership and fixed deadline before submitting each payload. The supervisor starts its clock when it creates the ticket. A late click can leave too little time for one or both calls. Both browser requests bind the displayed duration and content digest to the same page version. The supervisor reserves the trial once on the existing session volume and requires distinct text and image receipt IDs. The private group ID stays inside the replica. A failed or missing receipt ends the check without a retry.

Run the [offline tests](build-and-run.md) and `node --test scripts/poc/test-sender-trial.cjs` to check the simulated login, package requests, supervisor and failure cases. AppHost writes a separate `sender-adapter.cjs` export for the TEST sender. For timing regression tests, use the simulated clock. The supervisor accepts an otherwise valid request at 599,999 ms and rejects it at 600,000 ms. This includes the image request after a successful text. Never remove a reservation to run a test.

## IM-107 Direct storage

[IM-107 (#13)](https://github.com/niobium-nz/intelliman/issues/13) initially pinned published Niobium.Abstractions, Niobium.File, Niobium.Database.StorageTable and Niobium.File.Blob 5.0.0. NuGet metadata for the new direct dependencies names commit `15f1f77b19f4880993d32459e706adbaa0ca22cc`. Repository signatures and restore were checked locally. The service registers the adapters with host-specific options because the two storage modules guard registration once per process.

[IM-110 (#16)](https://github.com/niobium-nz/intelliman/issues/16) pins the Server and its tests to [Niobium.File.Blob 5.0.106](https://www.nuget.org/packages/Niobium.File.Blob/5.0.106), published from [Niobium #16](https://github.com/niobium-nz/Niobium/pull/16). Only the Direct Dispatcher opts into the provider-side 8 MiB media-read cap. Edge and other callers retain the default behavior. The lockfiles select the published package without changing the remaining dependency versions.

The [Direct profile](direct-storage.md) was exercised locally against Azurite 3.37.0 on an isolated network. A disposable account and pre-created resources supported a private PNG write, verified read, independent read-only download and separate domain reads of observations and poll progress. This used emulator credentials and a test Table client factory. Azure identity and deployed data permissions remain deployment checks.

## IM-109 public Page adapter

The initial [IM-109 (#15)](https://github.com/niobium-nz/intelliman/issues/15) release consumed [Niobium.Facebook.ScrapeCreators 5.0.102](https://www.nuget.org/packages/Niobium.Facebook.ScrapeCreators/5.0.102) from [framework PR #14](https://github.com/niobium-nz/Niobium/pull/14). The [main publication](https://github.com/niobium-nz/Niobium/actions/runs/50364720257) passed 150 platform tests and selected that one package. The repository signature verified and the package identifies commit `45be7dc520e1f29a43d108ee21b2a0474196dc2d`. The Server output matches the packaged assembly byte for byte. The graph resolves Niobium.Helper 5.0.0 and Microsoft.Extensions.Http.Resilience 10.9.0. The [polling guide](page-polling.md) separates fixture, live reader and deployment evidence.

[IM-112 (#18)](https://github.com/niobium-nz/intelliman/issues/18) now pins [Niobium.Facebook.ScrapeCreators 5.0.108](https://www.nuget.org/packages/Niobium.Facebook.ScrapeCreators/5.0.108). [Framework PR #18](https://github.com/niobium-nz/Niobium/pull/18) removes the business-status check while keeping exact public Page identity, privacy and publication validation. [Publish run #108](https://github.com/niobium-nz/Niobium/actions/runs/51019497621) published only that package after 163 platform tests. Its NuGet repository signature and eight expected archive entries verified, and the package identifies merge `d2a00df80d0bb6bfb531805d75383c729984a770`. The earlier failed launch was not retried. This dependency change does not authorize a live Page or sender trial.
