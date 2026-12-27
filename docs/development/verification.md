# IM-101 scaffold verification

> **Historical record.** [Build the solution and check role startup](build-and-run.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

[IM-101 (#7)](https://github.com/niobium-nz/intelliman/issues/7) tracks the local scaffold and [deployment inputs](deployment-inputs.md). The earlier scaffold results below apply to their respective revisions.

## Niobium container defaults

Verified on `feature/im-101-niobium-container-defaults` at `0cd68210b2972b56d549510d13accc6503f63664` with .NET SDK `10.0.405`, Aspire CLI `17.0.1` and [Niobium.Platform 5.0.94](dependency-baseline.md).

| Check | Local result |
| --- | --- |
| Locked restore and Release build | All seven projects built with zero warnings and zero errors. |
| `dotnet test --solution Intelliman.slnx --configuration Release --no-build` | All 89 passed (36 Core, 25 Server, 28 AppHost). No skips. |
| Readiness regression | A degraded test dependency previously returned HTTP 200 from `/health`. It now returns 503. An unhealthy dependency also returns 503. Both responses contain only the status. |
| Liveness | `/alive` returned 200 for both readiness-only failures and 503 for an unhealthy check tagged `live`. |
| Coverlet 10.1.1 | 276/280 authored lines (98.57%). Contracts 10/10, Core 32/32, Server 55/55, AppHost 179/183. Both coverage thresholds passed. The instrumented assemblies and symbols matched their original hashes afterwards. |
| Role startup | The same Release binary served all three roles in separate runs. Aspire also launched all three together as distinct local processes with `--include-preprocessor`. Both probes returned 200 and `/scaffold` reported the expected LOCAL role, disabled watchers and no active integrations. |
| OpenTelemetry | With `OTEL_SERVICE_NAME` set per role and OpenTelemetry logging at Information, a loopback OTLP HTTP receiver observed the configured service name on logs, metrics and traces. Of the three paths tested, only `/scaffold` produced a request trace. |
| Offline Azure export | TEST and PROD generated distinct Basic namespace and storage names, both in `westus2`, with only `dispatchpostcommand`. |

All local processes were stopped. No deployment, Azure Monitor export, live provider access or GitHub CI result is claimed. The remaining account and resource inputs are still open.

## Recorded scaffold baseline

| Check | Result and scope |
| --- | --- |
| Dependency restore | Published packages restored successfully in locked mode using the committed graph. See [dependency baseline](dependency-baseline.md). |
| Release build | All seven projects built, zero warnings and zero errors; source-control metadata enabled. |
| Core suite | 36 passed, zero failed or skipped. |
| Server suite | 22 passed, zero failed or skipped. |
| AppHost suite | 24 passed, zero failed or skipped. |
| Total | **82 tests passed.** |
| Direct Server startup | Edge, Dispatcher and Preprocessor ran from the same Release binary on separate local ephemeral HTTP ports. `/health` and `/alive` returned healthy; `/scaffold` reported the expected role, LOCAL environment, disabled watchers and no active integrations. Processes were stopped after verification. |
| Azure model | Actual local Bicep/file export and TEST/PROD model tests; Basic-only queue settings, private media and distinct environment names verified. No provisioning. |
| Configuration isolation | Regression tests confirm disabled Facebook textual scope values are ignored; cloud roles ignore malformed Edge watcher values; invalid active settings fail startup. |
| Review | Independent read-only review found the eager-binding issue above; corrected before final tests. Local review is not a native GitHub approval. |

### Authored-code line coverage

| Application module | Covered / total lines | Line coverage |
| --- | --- | --- |
| `Intelliman.Contracts` | 10 / 10 | 100% |
| `Intelliman.Core` | 32 / 32 | 100% |
| `Intelliman.Server` | 59 / 59 | 100% |
| `Intelliman.AppHost` | 162 / 166 | 97.59% |
| **Combined** | **263 / 267** | **98.50%** |

The 90% combined and 80% per-module authored-line gates pass. Coverage includes these four application assemblies, excludes test/third-party assemblies, and excludes only generated `obj` source files. Authored top-level code remains included. The four uncovered lines are AppHost entry forwarding and the real local orchestration `Build`/`Run`/return path; they remain in the denominator.

Coverlet console `10.1.1` instrumented the compiled Release assemblies, ran each direct MTP executable, and merged its native JSON reports. Before/after DLL and PDB hashes matched, confirming instrumentation was restored. Native JSON, Cobertura, exact commands, source hashes and binary hashes are retained in the verification workspace under ignored `artifacts/coverage`; they are not application source files.

## Confirmed-input follow-up — 14 December 2026

The owner confirmed Azure region West US 2 (`westus2`) and prefix `intelliman`, while deferring operator identity and WhatsApp account/group selection. The follow-up adds a required explicit `--location`, writes that location into both top-level Azure resources and records it in `model.json`. Tests now cover the approved TEST/PROD names and literal locations, missing/invalid location arguments and explicit alternate-region propagation as an isolated test fixture.

The follow-up passed locked restore and a complete Release build with zero warnings/errors. All **86 tests passed**: Core 36, Server 22 and AppHost 28, with no failures or skips. File-based coverage measured **280/284 authored lines (98.59%)**; AppHost measured **179/183 (97.81%)**, and Contracts/Core/Server remain at 100%. Both accepted coverage gates pass. The four uncovered AppHost orchestration lines remain in the denominator, and instrumented binaries were restored exactly. The PR records the tested source commit.

Both explicit region assignments and removal of unused default location parameters are tested against the rendered Bicep. The initial counts above remain a historical baseline. No Azure deployment or provider action is part of this follow-up.

## Reproduce

Use the [build guide](build-and-run.md) on a host with the pinned SDK and Aspire tooling. The original verification used a serialized build and direct test executables on a host with restricted IPC.

```sh
dotnet restore Intelliman.slnx --locked-mode --disable-build-servers -m:1
dotnet build Intelliman.slnx --configuration Release --no-restore --disable-build-servers -m:1
dotnet tests/Intelliman.Core.Tests/bin/Release/net10.0/Intelliman.Core.Tests.dll
dotnet tests/Intelliman.Server.Tests/bin/Release/net10.0/Intelliman.Server.Tests.dll
dotnet tests/Intelliman.AppHost.Tests/bin/Release/net10.0/Intelliman.AppHost.Tests.dll
```

For file-based coverage, install the pinned verification tool in a temporary tool directory and use its documented console target support. For example, from the repository root:

```sh
dotnet tool install coverlet.console --version 10.1.1 --tool-path artifacts/tools
artifacts/tools/coverlet tests/Intelliman.Core.Tests/bin/Release/net10.0/Intelliman.Core.Tests.dll \
  --target dotnet \
  --targetargs tests/Intelliman.Core.Tests/bin/Release/net10.0/Intelliman.Core.Tests.dll \
  --include '[Intelliman.Contracts]*' --include '[Intelliman.Core]*' \
  --include '[Intelliman.Server]*' --include '[Intelliman.AppHost]*' \
  --exclude-by-file '**/obj/**' \
  --format json --format cobertura --output artifacts/coverage/core/
```

Run Server and AppHost targets in turn with the same includes/exclusion and `--merge-with` pointing to the previous suite's native `coverage.json`. Measure the combined report using covered authored lines divided by total authored lines, and check each module separately. Do not average module percentages or broaden source exclusions to meet the threshold.

## Limits and next gates

The original scaffold host blocked the Unix sockets used by `dotnet test`'s MTP CLI transport and the native coverage controller. Those paths failed before executing tests. Direct supported MTP execution and Coverlet file-based instrumentation produced the successful results above without relaxing the host's permissions.

An optional build-tool bootstrap check without the installed Aspire executable was blocked by automatic approval review when it attempted an HTTP request to the instance-metadata address `169.254.169.254`. That request was not authorized or retried. The successful build uses the already installed, pinned Aspire CLI explicitly on `PATH`; the automatic DNX bootstrap path remains unverified here. A parallel restore also exited without diagnostics under the restricted build-server environment; serialized `-m:1` verification is used for the recorded build/restore path.

The same restriction blocked Aspire orchestration on the original host. The container defaults follow-up above verified the running AppHost on a host with local socket support.

No Docker/Podman image, Azure resource, Dapr component, WAHA session, WhatsApp send, Facebook application read or membership change was tested or created by this work. This is not the full PoC or a deployed TEST/PROD release. Container packaging and the live hosting/provider proofs remain their owning later work.

The repository's deployment CI is not installed yet; no GitHub check or protected-environment release is claimed. The [inventory](deployment-inputs.md) distinguishes confirmed `westus2`/`intelliman`, owner-deferred operator and WhatsApp selections, and pending tenant/subscription, actual resource access and Facebook credentials. Manual destination-administrator assignments must still be recorded before a live pilot. IM-101 stays open for the remaining inputs.
