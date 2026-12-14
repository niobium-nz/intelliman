# Scaffold dependency baseline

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
