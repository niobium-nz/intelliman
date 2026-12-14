# Issue #8 scaffold verification

Tracking: [#8 / IM-101](https://github.com/niobium-nz/intelliman/issues/8). Verification date: 14 December 2026, New Zealand. The implementation PR records the exact tested commit and review state. The baseline results below precede the confirmed region/prefix follow-up and apply only to that recorded scaffold revision. The accepted design and later live PoC remain distinct.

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

The requested new Niobium container-default APIs in [Niobium PR #11](https://github.com/niobium-nz/Niobium/pull/11) remain a shared-framework publication dependency. The consuming package version and actual API adoption must be recorded after that release; this input update does not assert them.

## Reproduce

Use the [build guide](build-and-run.md) on a host with the pinned SDK and Aspire tooling. The local verification build adds `--disable-build-servers -m:1` to avoid this host's restricted build-server IPC:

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

This execution host blocks the Unix sockets used by `dotnet test`'s MTP CLI transport and the native coverage controller. Those paths failed before executing tests. Direct supported MTP execution and Coverlet file-based instrumentation produced the successful results above without relaxing the host's permissions.

An optional build-tool bootstrap check without the installed Aspire executable was blocked by automatic approval review when it attempted an HTTP request to the instance-metadata address `169.254.169.254`. That request was not authorized or retried. The successful build uses the already installed, pinned Aspire CLI explicitly on `PATH`; the automatic DNX bootstrap path remains unverified here. A parallel restore also exited without diagnostics under the restricted build-server environment; serialized `-m:1` verification is used for the recorded build/restore path.

Aspire local orchestration was attempted but its backchannel/DCP sockets encountered the same restriction. The model tests and file export passed; full AppHost process orchestration was not verified here. Direct Server HTTP startup for all three roles did pass. Verify AppHost startup on a normal development host as part of the next hosting proof.

No Docker/Podman image, Azure resource, Dapr component, WAHA session, WhatsApp send, Facebook application read or membership change was tested or created by this work. This is not the full PoC or a deployed TEST/PROD release. Container packaging and the live hosting/provider proofs remain their owning later work.

The repository's deployment CI is not installed yet; no GitHub check or protected-environment release is claimed. The [inventory](deployment-inputs.md) distinguishes confirmed `westus2`/`intelliman`, owner-deferred operator and WhatsApp selections, and pending tenant/subscription, actual resource access and Facebook credentials. Manual destination-administrator assignments must still be recorded before a live pilot. The PR links #8 without automatically closing unresolved acceptance inputs.
