# intelliman: Niobium Reuse, Conventions and Evidence

Version 0.4 | 14 December 2026, New Zealand | Accepted intelliman conventions with a narrow Edge authentication exception

## 1. Review scope and evidence baseline

The source audit below describes the accepted design baseline. The subsequent [IM-101 dependency baseline](development/dependency-baseline.md) and [verification record](development/verification.md) record the actual published package restore, local build and tests for the scaffold; they do not imply completion of later integrations or deployment.

The owner accepted this design for [niobium-nz/intelliman](https://github.com/niobium-nz/intelliman), including the smaller MVP and local Edge authentication exception. The repository was identified and inspected before the documentation change: it contained a README headed `intelliman`, with no application, repository AGENTS file or workflow installed at that baseline. Its ruleset list was empty and main was unprotected when inspected. The owner instruction establishes intelliman's name and accepted scope; the repository sources below establish the adopted Niobium conventions. Adoption does not mean a trusted CI harness, branch protection, packages or deployments already exist or have passed.

This review uses the actual repository documentation, not only implementation examples. Default-branch commits were retrieved for the framework, Invoicing, Notification, AI, Agent Driver and DevOps. Their AGENTS files and relevant architecture, model, configuration, delivery, package and naming guides establish the conventions below. The original repository instructions govern their own projects; intelliman adopts the recorded architectural and delivery conventions through the accepted design. Documentation/issue tracking work is distinct from implementing the application or running the PoC.

| Repository | Current source inspected | Relevant evidence |
| --- | --- | --- |
| Niobium | `15f1f77b19f4880993d32459e706adbaa0ca22cc` | Architecture, rich domains, model ownership, Table/Blob, messaging, HTTP, packages and PR handoff |
| Niobium.Invoicing | `974a435e3ac07896a0452df20d1731d50b137c53` | Updated environment naming, TEST/PROD isolation, deployment, coverage and approval |
| Niobium.Notification | `1bb2ab8e32daf78f1588932c26ab6cf4a608d40c` | Independent service ownership, typed queue routing, generic configuration and deployment process |
| Niobium.AI.Agent.Driver | `dffb0b2c7a53a7a1fb2d132cecb778b0d7e95bd4` | Feature branches, layer ownership, self-contained tests and exact-commit release evidence |
| Niobium.AI | `82cc96bc7b8b409931036ff7219c2f0f942f9dc5` | Model ownership and standing delivery rules; earlier source audit of AI adapters |
| Niobium.DevOps | `ebffc6df53f026964a2ca79ccdeab5971b74b777` | Shared Azure naming and legacy template limits |

Invoicing advanced after the earlier design audit. Its current environment-configuration guide explicitly uses purpose-based names whose values are scoped to GitHub `test` or `prod`; a setting shared in purpose must not acquire a TEST-only stored name merely because it is first enabled in TEST. [N07]

Source is not a published package or deployed application. The framework project targets .NET 10 and its checked-in release line is `5.0`; this review does not establish every package's latest published version. Restore the intended published dependency graph, inspect transitive versions and repository metadata, and record the versions actually tested. Do not substitute local ProjectReferences or add redundant low-level pins to make a package upgrade appear complete. [N04] [N21]

## 2. Architectural and coding conventions to adopt

<a id="rule-ownership"></a>

<!-- rule:ownership -->
R21 requires shared Niobium abstractions where they fit. Contracts own wire representations and keys. Domains own state transitions and flows coordinate. Keep provider clients in adapters. Check the actual package version and dependency graph before reusing a capability. A source checkout alone does not establish published support.
<!-- /rule -->

| Convention verified in the documentation | intelliman application |
| --- | --- |
| Consumer Contracts owns stable wire/storage shapes; Core owns domains and flows; Server/Host owns entry points and composition. | Keep normalized source posts and dispatch commands in Contracts, routing/capture/dispatch rules in Core, and Dapr/HTTP/configuration entry points in the host. Separate deployment roles remain separately hosted even when they use the same application image. |
| Models own private identity, fingerprint, key and file-reference representation. | Source identity includes the source provider and its opaque post identity. A model constructs that identity and its Blob reference; watchers and flows do not duplicate hash/path logic. |
| Table models use business names annotated with EntityKey attributes. | Use meaningful properties such as Source, Account and ID as appropriate; do not expose PartitionKey/RowKey as business concepts. Preserve ETag metadata where conditional writes are used. |
| Rich domains own business rules and meaningful mutations; flows coordinate; adapters own SDK details. | Use GenericDomain/IRepository and IFileService. Keep Azure Table, Blob, Dapr and provider protocol mechanics outside application business code. |
| Finite outcomes use enums with deliberate storage representation. | Version source/destination kinds and operational outcomes; use an explicit compatible scalar representation where required by the installed Table adapter. |
| I/O and mutations occur before an if, followed by a named result test. | Follow this consistently in watcher, publishing, session and dispatch code. |
| Options are grouped by purpose; provider credentials remain at the provider boundary. | Bind application, watcher, dispatcher and provider options explicitly. Disabled roles neither demand unrelated credentials nor subscribe to unrelated queues. |
| Existing EditorConfig, nullable settings, analyzers, Async methods and cancellation conventions apply. | Establish these in the new solution and retain meaningful cancellation/error outcomes without adding the deferred reliability machinery. |

These rules are explicit in the framework architecture/domain/model guides and Driver's implementation guide. They do not require every application to implement every integration or all of Notification's delivery state machines. [N01] [N02] [N03] [N12]

Using Azure Table for ordinary application state is a direct fit for the existing framework. intelliman does not need a general SQLite repository, local durable media-journal package or an on-premises gateway that owns Azure sending accounts. The accepted exception is local Edge authentication: prefer WAHA's own session files on its persistent Podman volume, including vendor SQLite. A minimal application-owned SQLite authentication helper is permitted only if needed and does not require new Niobium SQLite support. Source observations, polling progress and later delivery state remain in Table; photos remain in Blob.

## 3. Reuse existing functionality first

| Capability | Reuse decision and scope |
| --- | --- |
| Domain and persistence contracts | Reuse Niobium.Abstractions GenericDomain, IDomainRepository, IRepository, EntityKey and registration conventions. Do not build a parallel intelliman repository framework. |
| Application state in Azure Table | Reuse Niobium.Database.StorageTable and appropriate platform composition. AppHost provisions the explicitly configured tables. Use the installed adapter's actual create/update/ETag semantics. |
| Photos and other media in Azure Blob | Reuse Niobium.File/IFileService and Niobium.File.Blob. Models own the container/name reference; provision containers through infrastructure and disable opportunistic creation on restricted access paths. |
| Host composition and telemetry | Server uses Niobium.Platform container defaults for OpenTelemetry, service discovery, HTTP clients and health probes. Functions hosting remains in Niobium.Platform.Functions. |
| Identity/operator access | Reuse verified Niobium authentication patterns where appropriate and add endpoint authorization at the host. Pairing/session credentials remain provider-side secrets; an authenticated principal alone is not authority for all operations. |
| Messaging contracts and conventions | Preserve Niobium.Messaging domain-event and stable-envelope concepts while adding the required Dapr transport. Do not couple intelliman business code to Azure Service Bus SDK types. |
| Edge authentication | Prefer WAHA vendor files on a persistent local Podman volume. Keep any necessary SQLite auth helper minimal and local to the application/provider boundary; do not create a new Niobium SQLite adapter for it. |
| Email when introduced | Prefer the independent Notification service's established generic contract and its own environment. intelliman owns its session-warning template/configuration and does not import Invoicing fixture names or billing concepts. |
| OpenAI when introduced | Reuse Niobium.AI's factory/typed-agent direction after suitability fixes and package verification. It is not a dependency of the smaller Direct MVP. |

The existing data-access guides document that a domain initialization is not a persisted row, forced save is an upsert rather than an ETag update, event callbacks are not a transactional outbox, and Table/Blob/queue calls have distinct commit boundaries. Those facts must be represented honestly even when advanced recovery is deferred. They do not require building an outbox, claim protocol or reconciliation engine into the MVP. [N03] [N05] [N06]

The Blob guide also records leading-slash naming, caller-owned returned streams, in-memory buffering, and separate upload/tag operations. Verify the simple image path against the consumed package and chosen access policy. A fake IFileService test is not evidence of real Azure permissions. [N05]

### Container-host reassessment — 14 December 2026

The original scaffold used `Niobium.Platform` 5.0.0. Its generic `AddServiceDefaults()` configured OpenTelemetry, but `MapDefaultEndpoints()` exposed probes only in Development. Server mapped both probes directly for all environments. [N22]

[Niobium PR #11](https://github.com/niobium-nz/Niobium/pull/11) added the container helpers. All three roles now use `AddContainerServiceDefaults()` and `MapContainerHealthEndpoints()` from the [published 5.0.94 package](development/dependency-baseline.md). The [Server tests](development/verification.md) cover the different responses to a degraded or unhealthy dependency.

## 4. Minimum shared extensions for the selected feature slice

The prior audit found a Dapr consumer precedent in Niobium.Store, and the current scoped search still finds its AddDapr/UseDapr composition and ASP.NET controllers. This is a consumer example, not evidence of a complete published Niobium Dapr messaging adapter. No reusable WAHA client, Facebook Page-post reader or Aspire AppHost was established by this review. Current organization search found no WAHA/Aspire.Hosting matches, and Facebook matches did not establish a Page-post watcher. These are bounded search findings, not proof that no unpublished implementation exists. [N19]

Deliver only the shared provider operations consumed by the current release:

| Extension | Initial boundary | Later additions |
| --- | --- | --- |
| Dapr messaging integration | Typed publication, actual queue-name mapping, selected envelope serialization and inbound callback outcomes. Keep Service Bus Basic selection and component provisioning in deployment configuration. | Explicit failure/quarantine/recovery, additional transport features and sophisticated retry controls when their stage is authorized. |
| WAHA adapter | Session status/QR, incoming text/image normalization where a WhatsApp watcher is enabled, and outgoing text/image send for the independent Azure dispatcher account. | History reconciliation, delivery evidence, membership queries and administration as their stages require. |
| Facebook Page adapter | One PoC-selected public-data-provider or Meta Graph backend, configured Page-owned post retrieval, text/image extraction and normalized provider identity. | Additional webhook modes, reconciliation and post types only when scoped. |
| Aspire composition | Shared extensions only where genuine reuse appears while implementing Intelliman.AppHost. | Broader framework hosting abstractions after another real consumer demonstrates the need. |

Names such as Niobium.Messaging.Dapr or a shared WAHA/Facebook package are proposals until the package ownership and existing modules are checked during implementation. Reuse the smallest appropriate existing extension point; publish a new package only when that is the appropriate shared boundary. Do not create a large generic channel framework or an application-specific copy of an Azure adapter first.

Typed queue names require special attention: Niobium's documented default is the lowercase command/event CLR type name, with producer, subscriber and infrastructure matching. Independent routed destinations are explicit configuration. Apply that convention to Dapr's queue mapping; do not copy the earlier environment-prefixed queue examples as an unexplained exception. Environment isolation comes from separate namespaces/resources. Preserve IDs in the selected envelope, but do not claim that a stable ID enables Basic-tier broker duplicate detection or business idempotency. [N06]

## 5. Configuration, environments and infrastructure

Apply the same environment contract from the beginning: TEST dependencies connect only to TEST, and PROD only to PROD. Use separate services, identities/grants and storage; a key prefix is not a substitute for isolation. Local mocks are explicit. The watcher and cloud dispatcher can use different provider accounts and own separate session credentials; neither is an environment fallback for the other. [N08]

Use GitHub environment-scoped purpose names with the same meaning across environments. Project values and secrets explicitly into the workflow runner. Keep runner-only fixtures distinct from application options and credential consumers; do not duplicate settings merely because runner input names differ. Document setting owner, consumer, kind and environment in an intelliman configuration inventory, using the `Intelliman` application options root. New installations use the current names rather than copying Invoicing's temporary legacy aliases. [N07]

The inspected Invoicing workflow uses GitHub OIDC, `id-token: write` and azure/login with environment-scoped Azure identifiers. Carry that identity pattern into the Aspire deployment workflow. It is evidence for deployment authentication, not permission to reuse a particular existing production principal without checking its scope. [N09]

Keep the reusable host infrastructure application agnostic and environment agnostic. The application composition owns queue/table/container names, provider settings and derived resource configuration. Adapt these ownership rules to Aspire AppHost and Container Apps. The precise APPSETTING_/APPSETTING_KV_ transformations and Key Vault refresh hooks in existing Functions deployments are implementation precedents, not a requirement to copy their scripts unchanged into ACA. Preserve the secret boundary and reference-only intent using the selected platform's supported mechanism. [N08] [N10] [N12]

| Resource | Documented naming convention |
| --- | --- |
| Resource group | `rg-niobium-<service-slug>-<env>` |
| Named resource | `<prefix>-<abbr>-<env>` |
| Service Bus namespace | `<prefix>-sb-<env>` |
| Application storage account | `<prefix>std<env>` |

The product/repository name is `intelliman`; application assemblies are `Intelliman.Contracts`, `Intelliman.Core`, `Intelliman.Server` and `Intelliman.AppHost`. The owner confirmed compact resource prefix `intelliman` and region West US 2 (`westus2`) on 14 December 2026 (New Zealand). The resulting namespace/storage export names are `intelliman-sb-test` / `intellimanstdtest` and `intelliman-sb-prod` / `intellimanstdprod`. These are model names; global availability, tenant/subscription, resource-group/runtime bindings and deployment permissions remain unverified. Final Container App role abbreviations belong to the deployment implementation. [N11]

The owner assigned the TEST reader and sender. Operator access and destination selection remain open. Actual identities and grants remain required at their live PoC/pairing/posting gates. Do not rename Niobium framework packages or infer resource names from another project. Bind existing resources by actual identity where intended; renaming an existing resource is a migration. Functions package storage (`sts`) is not required merely because the other services use Functions. Separate Preprocessor and Dispatcher resources can use role-qualified names following the general pattern. The [current inventory](development/deployment-inputs.md) distinguishes confirmed, pending and deferred values.

## 6. Development, test, review and release conventions

1. Use a feature/<description> branch from current main. Record repository/branch/SHA and preserve unrelated work. Publish the application contract only where a consumer actually needs a package.
2. Keep tests appropriate to the implemented scope. Use the established .NET/Microsoft.Testing.Platform/MSTest conventions and owned local fixtures. Invoicing, Notification and Driver document 90% combined authored line coverage and 80% per application module; apply the established quality gate to in-scope intelliman code without counting deferred features as missing MVP acceptance.
3. Every feature push and PR, including documentation changes and nested branch names, requires exact current source verification under the [intelliman PR process](pr-approval-handoff.md). Existing path-specific disposable fixture jobs are not deployment to configured TEST/PROD/Edge hosts. The current Intelliman workflow is source verification, not automatic feature deployment. Record exact-commit terminal results; candidate, trusted-main and installed-state evidence remain distinct. A green build, older run, read-only inventory or skipped job is not current deployed evidence.
4. Use exhaustive independently assigned agent code AND security review on every pushed PR head (including drafts) and changed base/merge-base comparison, actual model/reasoning effort evidence and genuine formal 5he11 approval of the current exact comparison with all known findings reconciled. Native automated review is supplementary if available. The author owns the PR, fixes and delivery; the implementation agent does not self-approve. Follow the documented independent pr_approver handoff when implementation reaches that stage.
5. Merge through protected main with tested-tree/current-head evidence and terminal merged-main verification. The established Niobium service precedent does not enable automatic PROD deployment in intelliman. Intelliman has separate protected operational workflows, and its existing [automatic TEST inventory](../.github/workflows/azure-test-feature.yml) runs protected-main code after qualified main or feature-push CI and is read-only. Qualify the exact source, immutable release record, current grants, native gates and operational authority before any installation or activation. A production post or membership change is not read-only; any live pilot requires separate explicit scope. Follow the [current owner decisions](06_Decisions_and_Conversation_Context.md#17-standing-approval-for-isolated-test-operations-on-27-december-2026-nzdt), including the standing isolated TEST permission without repeated owner confirmation.
6. Monitor required CI, publication and deployment to a terminal result. For new trusted workflow infrastructure, use the documented reviewed bootstrap/activation process; do not claim that a not-yet-installed trusted harness has passed or manufacture a readiness status.

These delivery conventions are repeated in Invoicing, Notification, Driver and the framework. The full existing applications' test inventories, provider-recovery policies and mandatory durable-notification states remain those applications' policies. They do not import advanced reliability, performance, error-handling, retry, backup or replay features into intelliman's revised MVP. The accepted smaller MVP and explicit Edge authentication exception control feature scope. No CI/deployment success is implied by a documentation-only baseline before the required workflow is installed and activated. [N04] [N08] [N10] [N12] [N13] [N14]

## 7. Deferred suitability checks and limits

The earlier commit-pinned AI source audit observed sensitive-content telemetry enabled in its Responses adapter and a provider-insensitive cached client. The AI repository head is unchanged, so keep these as explicit suitability work before the optional preprocessing release, with real package/source matching and targeted tests. They do not block the Direct relay MVP. [N15] [N16] [N17]

Likewise, maintain the documented Table/Blob mapping, ETag, registration-lifetime, HTTP resilience and transport-settlement caveats in the design. Implement only what the active slice requires; when a capability is missing, fix the shared package and consume a real published release. An inherited SDK retry may still occur even when custom application retry is deferred, so document effective behavior instead of promising exactly one external attempt. [N01] [N03] [N05] [N06] [N18]

The original documentation audit did not run an application package restore/build, trusted CI, Azure deployment or authenticated WhatsApp/Meta Graph account verification. Later isolated scaffold results are recorded separately in [scaffold verification](development/verification.md). The intelliman repository's initial files and protection state were inspected as described above; other projects' documented delivery conventions are not evidence that intelliman has already installed them. The earlier design review separately made one bounded read through a public-data provider for CheckpointNZ; its [sanitized evidence](evidence/facebook-public-read.md) is recorded without treating it as the application PoC. The PoC must supply provider and hosting feasibility evidence. No inference here restores the old local post journal, shared on-premises sending gateway or Standard-tier infrastructure, and the Edge authentication exception creates no Niobium SQLite package requirement.

## Sources

- N01: [Niobium architecture and conventions](https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/docs/architecture-and-conventions.md)
- N02: [Niobium model contracts](https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/docs/model-contracts.md)
- N03: [Niobium domains and data access](https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/docs/domain-data-access.md)
- N04: [Niobium package upgrades](https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/docs/package-upgrades.md)
- N05: [Niobium files and Blob storage](https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/docs/files-and-blob-storage.md)
- N06: [Niobium messaging](https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/docs/messaging.md)
- N07: [Invoicing environment configuration](https://github.com/niobium-nz/Niobium.Invoicing/blob/974a435e3ac07896a0452df20d1731d50b137c53/docs/environment-configuration.md)
- N08: [Invoicing AGENTS instructions](https://github.com/niobium-nz/Niobium.Invoicing/blob/974a435e3ac07896a0452df20d1731d50b137c53/AGENTS.md)
- N09: [Invoicing Azure deployment workflow](https://github.com/niobium-nz/Niobium.Invoicing/blob/974a435e3ac07896a0452df20d1731d50b137c53/.github/workflows/azure-deploy.yml)
- N10: [Notification AGENTS instructions](https://github.com/niobium-nz/Niobium.Notification/blob/1bb2ab8e32daf78f1588932c26ab6cf4a608d40c/AGENTS.md)
- N11: [DevOps Azure resource naming](https://github.com/niobium-nz/Niobium.DevOps/blob/ebffc6df53f026964a2ca79ccdeab5971b74b777/docs/azure-resource-naming.md)
- N12: [Agent Driver AGENTS instructions](https://github.com/niobium-nz/Niobium.AI.Agent.Driver/blob/dffb0b2c7a53a7a1fb2d132cecb778b0d7e95bd4/AGENTS.md)
- N13: [Agent Driver feature delivery](https://github.com/niobium-nz/Niobium.AI.Agent.Driver/blob/dffb0b2c7a53a7a1fb2d132cecb778b0d7e95bd4/docs/feature-branch-delivery.md)
- N14: [Niobium independent PR approval handoff](https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/docs/pr-approval-handoff.md)
- N15: [AI AGENTS instructions](https://github.com/niobium-nz/Niobium.AI/blob/82cc96bc7b8b409931036ff7219c2f0f942f9dc5/AGENTS.md)
- N16: [AI OpenAIChatClientFactory source](https://github.com/niobium-nz/Niobium.AI/blob/82cc96bc7b8b409931036ff7219c2f0f942f9dc5/src/Niobium.AI.OpenAI/OpenAIChatClientFactory.cs)
- N17: [AI OpenAIClientFactory source](https://github.com/niobium-nz/Niobium.AI/blob/82cc96bc7b8b409931036ff7219c2f0f942f9dc5/src/Niobium.AI.OpenAI/OpenAIClientFactory.cs)
- N18: [Niobium HTTP clients](https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/docs/http-clients.md)
- N19: [Store Dapr consumer precedent](https://github.com/niobium-nz/Niobium.Store/blob/1e705e560a40c04aaeef35ed41d292c40800efa0/src/Niobium.Store.Host/Controllers/OrderSettledEventConsumer.cs)
- N20: [Invoicing delivery and operations](https://github.com/niobium-nz/Niobium.Invoicing/blob/974a435e3ac07896a0452df20d1731d50b137c53/docs/delivery-and-operations.md)
- N21: [Framework release line](https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/.github/nuget-version)
- N22: [Niobium generic service defaults and default endpoints](https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/Niobium.Platform/ServiceDefaultsExtensions.cs)

[N01]: https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/docs/architecture-and-conventions.md
[N02]: https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/docs/model-contracts.md
[N03]: https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/docs/domain-data-access.md
[N04]: https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/docs/package-upgrades.md
[N05]: https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/docs/files-and-blob-storage.md
[N06]: https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/docs/messaging.md
[N07]: https://github.com/niobium-nz/Niobium.Invoicing/blob/974a435e3ac07896a0452df20d1731d50b137c53/docs/environment-configuration.md
[N08]: https://github.com/niobium-nz/Niobium.Invoicing/blob/974a435e3ac07896a0452df20d1731d50b137c53/AGENTS.md
[N09]: https://github.com/niobium-nz/Niobium.Invoicing/blob/974a435e3ac07896a0452df20d1731d50b137c53/.github/workflows/azure-deploy.yml
[N10]: https://github.com/niobium-nz/Niobium.Notification/blob/1bb2ab8e32daf78f1588932c26ab6cf4a608d40c/AGENTS.md
[N11]: https://github.com/niobium-nz/Niobium.DevOps/blob/ebffc6df53f026964a2ca79ccdeab5971b74b777/docs/azure-resource-naming.md
[N12]: https://github.com/niobium-nz/Niobium.AI.Agent.Driver/blob/dffb0b2c7a53a7a1fb2d132cecb778b0d7e95bd4/AGENTS.md
[N13]: https://github.com/niobium-nz/Niobium.AI.Agent.Driver/blob/dffb0b2c7a53a7a1fb2d132cecb778b0d7e95bd4/docs/feature-branch-delivery.md
[N14]: https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/docs/pr-approval-handoff.md
[N15]: https://github.com/niobium-nz/Niobium.AI/blob/82cc96bc7b8b409931036ff7219c2f0f942f9dc5/AGENTS.md
[N16]: https://github.com/niobium-nz/Niobium.AI/blob/82cc96bc7b8b409931036ff7219c2f0f942f9dc5/src/Niobium.AI.OpenAI/OpenAIChatClientFactory.cs
[N17]: https://github.com/niobium-nz/Niobium.AI/blob/82cc96bc7b8b409931036ff7219c2f0f942f9dc5/src/Niobium.AI.OpenAI/OpenAIClientFactory.cs
[N18]: https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/docs/http-clients.md
[N19]: https://github.com/niobium-nz/Niobium.Store/blob/1e705e560a40c04aaeef35ed41d292c40800efa0/src/Niobium.Store.Host/Controllers/OrderSettledEventConsumer.cs
[N20]: https://github.com/niobium-nz/Niobium.Invoicing/blob/974a435e3ac07896a0452df20d1731d50b137c53/docs/delivery-and-operations.md
[N21]: https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/.github/nuget-version

[N22]: https://github.com/niobium-nz/Niobium/blob/15f1f77b19f4880993d32459e706adbaa0ca22cc/Niobium.Platform/ServiceDefaultsExtensions.cs
