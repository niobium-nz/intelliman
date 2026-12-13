# AppHost scaffold and offline Azure model

This implements the AppHost portion of [issue #8 / IM-101](https://github.com/niobium-nz/intelliman/issues/8). It starts configuration-selected local Server processes or exports Azure resource definitions. Actual deployment is [issue #18 / IM-111](https://github.com/niobium-nz/intelliman/issues/18).

## Toolchain

The solution targets .NET 10 and pins SDK `10.0.405`. AppHost uses `Microsoft.NET.Sdk` with `Aspire.Hosting.AppHost`, `Aspire.Hosting.Dotnet`, `Aspire.Hosting.Azure.ServiceBus` and `Aspire.Hosting.Azure.Storage`, all at `17.0.1`. Tests use `MSTest.Sdk/4.5.3`.

Put the .NET SDK and an explicitly installed Aspire CLI `17.0.1` on `PATH`, following the [verified bootstrap instructions](build-and-run.md). Aspire 17 requires its CLI bundle for AppHost builds. By default, its [resolver](https://github.com/microsoft/aspire/blob/81f56a6b6c58135826723e0e84426b2c42efcfe6/src/Aspire.Hosting.Tasks/ResolveAspireCliInvocation.cs) prefers a plain `aspire` executable on `PATH`, then falls back to the hosting package's paired CLI through `dnx`. Restoring a local tool does not add a global executable. Initial builds can initialize the runtime bundle automatically. The optional DNX bootstrap check was blocked by automatic approval review during an attempted instance-metadata request; it is not part of the successful build evidence.

The model uses `AddDotnetProject` with the Server project path; the deprecated `Aspire.AppHost.Sdk` and generated `Projects.*` references are not used. See the [official AppHost project guidance](https://aspire.dev/get-started/aspire-sdk/).

From the repository root:

```sh
dotnet tool restore
dotnet restore Intelliman.slnx --locked-mode
dotnet build Intelliman.slnx --no-restore
```

The AppHost project has one documented dependency override: `Microsoft.Bcl.Cryptography/10.0.16`. Aspire `17.0.1` brings `10.0.15` through its Service Bus and SQL Server hosting graph. The first restore detected [GHSA-jhxf-6qff-p2jg](https://github.com/advisories/GHSA-jhxf-6qff-p2jg); `10.0.16` is the published fix. Remove the override when the hosting dependency graph supplies the fixed version. Vulnerability auditing and warnings-as-errors remain enabled.

The shared build configuration references `Microsoft.SourceLink.GitHub/11.0.101` privately. The SDK-bundled SourceLink rejected this repository's 64-character SHA-256 commit IDs; the [published update's source](https://github.com/dotnet/dotnet/blob/d203efbcc95e6e682202de9bfe890a1bfd20a3f9/src/sourcelink/src/Common/GitProvider/GetSourceLinkUrlGitTask.cs) explicitly accepts both 40-character SHA-1 and 64-character SHA-256 IDs. Source-control queries stay enabled; no permanent metadata-disable setting is needed.

## Local roles

```sh
dotnet run --project src/Intelliman.AppHost
```

The default model contains two independently configured processes, `intelliman-edge` and `intelliman-dispatcher`, both running `Intelliman.Server.csproj`. Each receives:

- Its own `Intelliman:Role` value.
- `Intelliman:Environment=LOCAL` and `PipelineMode=Direct`.
- Both watcher `Enabled` values set to `false`.
- `ASPNETCORE_ENVIRONMENT=Development`, allowing the scaffold metadata endpoint.
- A dynamically allocated HTTP endpoint. Standalone Server launch-profile ports are ignored.

No Azure resources, emulators, WAHA containers or Dapr sidecars are registered by this local model. No provider clients are implemented in this scaffold. The Aspire dashboard is disabled to keep the local composition bounded.

To inspect the separate future Preprocessor role:

```sh
dotnet run --project src/Intelliman.AppHost -- --include-preprocessor
```

This adds another process using the same Server project. It does not implement preprocessing or call OpenAI. Edge, Dispatcher and Preprocessor are separate process resources; they are not combined into a single running host.

## Export Azure definitions without deployment

Build first, then invoke the built AppHost directly for this finite command. In Aspire 17, `dotnet run` delegates to the CLI, which expects an orchestrated application lifecycle.

```sh
dotnet src/Intelliman.AppHost/bin/Debug/net10.0/Intelliman.AppHost.dll \
  --export-azure-model artifacts/azure-model/test \
  --environment TEST \
  --prefix intelliman \
  --location westus2
```

The owner confirmed resource prefix `intelliman` and West US 2 (`westus2`) on 14 December 2026 (New Zealand). Export still requires explicit `TEST` or `PROD`, `--prefix` and `--location`; there are no implicit Azure defaults. A prefix contains 3–15 lowercase letters or digits, starting with a letter. Location accepts the lowercase region-code shape, not a display name; this is a syntax check, not a subscription/region availability check.

Both top-level resources use the selected location as a Bicep literal. The export does not fall back to the resource group location or select a subscription, resource group or existing account. The [inventory](deployment-inputs.md) separates confirmed inputs, owner-deferred account/identity decisions and remaining access prerequisites.

The output directory contains:

| File | Contents |
| --- | --- |
| `intelliman-servicebus.bicep` | Basic namespace named `<prefix>-sb-<environment>` and `dispatchpostcommand` queue. |
| `intelliman-storage.bicep` | Standard LRS account named `<prefix>std<environment>`, private `intelliman-media` container and storage service endpoints. |
| `model.json` | Selected prefix, environment and concrete `azureLocation`, queue/container names, independent role list and deferred deployment work. |

For the approved inputs, the generated names and location are:

| Environment | Service Bus namespace | Storage account | Location |
| --- | --- | --- | --- |
| TEST | `intelliman-sb-test` | `intellimanstdtest` | `westus2` |
| PROD | `intelliman-sb-prod` | `intellimanstdprod` | `westus2` |

These are export-model names. Their global availability and actual Azure bindings have not been verified.

The application Table names `SourceObservations` and `FacebookPollProgress` are recorded as reserved inputs. The Table service is represented in the Aspire model; individual application tables are not created by this scaffold. Naming and access must be finalized with the later provider and deployment implementation.

Add `--include-preprocessor` to export the optional `preprocesspostcommand` queue and record the separate future role. The MVP model omits that queue. TEST and PROD inputs produce distinct physical namespace and storage names.

The exporter generates the Aspire Bicep resources locally, writes the definitions and returns. It never runs or starts the Azure model. The files are not a complete deployment: they contain no Container Apps, Dapr components, identity assignments, WAHA session mounts, KEDA rules or deployment workflows. Default Aspire identity-based access settings are retained for later integration; the scaffold does not manufacture secrets or grant access.

The implementation uses the verified [Service Bus hosting APIs](https://aspire.dev/integrations/cloud/azure/azure-service-bus/azure-service-bus-host/), [Azure infrastructure customization](https://aspire.dev/integrations/cloud/azure/customize-resources/), [Blob hosting APIs](https://aspire.dev/integrations/cloud/azure/azure-storage-blobs/azure-storage-blobs-host/) and [Table hosting APIs](https://aspire.dev/integrations/cloud/azure/azure-storage-tables/azure-storage-tables-host/).

## Verification and limits

The initial 24-test AppHost baseline covered role separation and disabled watchers; explicit export inputs; TEST/PROD naming; Basic-only queues without sessions, duplicate detection or forwarding; private media configuration; optional preprocessing; generated files; and command exit behavior. The checks construct models and export files without starting resources. The confirmed-input update adds explicit-location validation and generated-location assertions; current verification status is recorded in the [verification record](verification.md).

Normal test invocation:

```sh
dotnet test --project tests/Intelliman.AppHost.Tests/Intelliman.AppHost.Tests.csproj
```

The initial implementation environment prohibited Unix sockets. That blocked `dotnet test`'s IPC transport before tests started. The same compiled tests passed through supported direct Microsoft.Testing.Platform execution:

```sh
dotnet tests/Intelliman.AppHost.Tests/bin/Debug/net10.0/Intelliman.AppHost.Tests.dll
```

The actual export command also completed without cloud or container credentials. Local orchestration was attempted but Aspire's backchannel/DCP sockets encountered the same host restriction; the process was stopped. Full local orchestration remains to be verified on a host allowing those sockets. These results are scaffold evidence, not an Azure deployment, successful source read, WhatsApp send, authentication persistence proof or completed PoC.
