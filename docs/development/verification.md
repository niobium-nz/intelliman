# Issue #8 scaffold verification

Tracking: [#8 / IM-101](https://github.com/niobium-nz/intelliman/issues/8). Verification date: 14 December 2026, New Zealand. The implementation PR records the exact tested commit and review state; the results below apply only to this scaffold. The accepted design and later live PoC remain distinct.

## Results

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

The repository's deployment CI is not installed yet; no GitHub check or protected-environment release is claimed. Real Azure/account/operator inputs and manual destination-administrator assignments remain explicitly pending in the [inventory](deployment-inputs.md). The PR links #8 without automatically closing unresolved acceptance inputs.
