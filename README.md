# intelliman

Configurable intelligence capture, optional transformation and message dispatch for public Facebook Pages and ordinary WhatsApp groups.

## Status

The architecture and phased development plan are approved by the project owner as of 14 December 2026, including local WhatsApp authentication persistence on Podman Edge. The [issue #8 scaffold](docs/development/build-and-run.md) now provides the four C# project boundaries, independently configured host roles, tests and a local-only Aspire resource-model export. Live provider integrations and the full hosting/provider PoC remain planned. A single public Facebook-provider read is preliminary evidence, not an end-to-end PoC result.

The owner confirmed Azure **West US 2 (`westus2`)** and resource prefix **`intelliman`** on 14 December 2026 (New Zealand). Operator identity and WhatsApp account/group selection are explicitly deferred. The [deployment input inventory](docs/development/deployment-inputs.md) keeps those decisions separate from pending subscriptions, resource bindings and Facebook-backend credentials. The local export takes explicit environment, prefix and location inputs; it does not deploy resources.

The first production milestone is a small functional relay for original text and supported images. Reliability hardening, optional AI rewriting, group administration and operational improvements have separate later stages.

## Local development

Use .NET SDK `10.0.405` and Aspire CLI `17.0.1` on `PATH`; see the [tool bootstrap instructions](docs/development/build-and-run.md):

```sh
dotnet tool restore
dotnet restore Intelliman.slnx --locked-mode
dotnet build Intelliman.slnx --configuration Release --no-restore
dotnet run --project src/Intelliman.Server --launch-profile Edge
```

The local host has both watchers disabled and needs no Azure or provider credentials. `/health` and `/alive` are health probes; Development-only `/scaffold` reports the selected role and explicitly shows that integrations are not active. The requested reusable Niobium container defaults are being developed in the framework; intelliman adoption awaits a verified published package release. See [build/run instructions](docs/development/build-and-run.md), [AppHost usage](docs/development/apphost.md), [verified dependency versions](docs/development/dependency-baseline.md) and [verification results](docs/development/verification.md).

## Review and completion

Follow the [PR approval handoff](docs/pr-approval-handoff.md) for branch verification, native code and security review, independent approval and merge checks. GitHub Actions verifies the scaffold on feature pushes, pull requests to `main` and merged commits. Azure deployment remains separate work.

## Target deployment model

| Role | Deployment | Ownership |
| --- | --- | --- |
| Edge | Always-on Podman | Configurable WhatsApp and public Facebook Page watchers; optional local WAHA reader account and local authentication storage |
| Dispatcher | Azure Container App, minimum zero replicas | Its own WAHA sender account and authentication; receives Basic queue commands through Dapr and sends to configured groups |
| Preprocessor | Separate Azure Container App, later release | Optional OpenAI transformation and publication to the dispatch queue; no WAHA account |

One versioned C# image supports the roles through configuration. The provider WAHA image is separate. A Facebook-only Edge requires no WAHA or WhatsApp credentials. Dispatcher does not depend on Edge for sending or authentication.

Application records use existing Niobium Azure Table abstractions, and images use Azure Blob. The Edge authentication exception permits provider-managed local files or a minimal local SQLite helper if needed, without adding shared SQLite support to Niobium. It does not add an offline message spool.

Service Bus uses Basic queues only. Dapr handles messaging, explicit queue scalers wake cloud consumers, and Aspire AppHost owns Azure infrastructure. TEST and PROD remain isolated and run in parallel. There is no post-ordering or loop-prevention requirement.

## Documentation

- [Architecture and requirements](docs/01_Architecture.md)
- [Detailed implementation design](docs/02_Implementation_Design.md)
- [Delivery stages and small production MVP](docs/03_Delivery_Plan.md)
- [Niobium reuse, conventions and evidence](docs/04_Niobium_Reuse_and_Evidence.md)
- [Feature development plan](docs/05_Feature_Development_Plan.md)
- [Approved decisions and conversation context](docs/06_Decisions_and_Conversation_Context.md)
- [Diagrams in Markdown and Mermaid](docs/diagrams/README.md)
- [Illustrative configuration](docs/examples/README.md)
- [GitHub issue index](docs/backlog/ISSUE_INDEX.md)
- [Bounded Facebook read evidence](docs/evidence/facebook-public-read.md)

The documentation distinguishes approved product decisions, externally documented platform behavior and untested implementation candidates. The Azure WAHA credential layout and runtime ownership need the PoC; the Facebook watcher implements one backend selected through real Page-authored text/image tests.

The [documentation PR #1](https://github.com/niobium-nz/intelliman/pull/1) records this baseline. All 26 development tasks and six stage trackers are created; their acceptance remains open.

## Roadmap

| Stage | Work items | Outcome |
| --- | --- | --- |
| M0 | IM-101 through IM-104 | Bounded provider and hosting feasibility |
| M1 | IM-105 through IM-112 | Eight-item functional production MVP |
| M2 | IM-113 through IM-118 | Delivery reliability and recovery |
| M3 | IM-119 through IM-121 | Separately hosted optional AI preprocessing |
| M4 | IM-122 through IM-124 | Group queries and membership administration |
| M5 | IM-125 through IM-126 | Operator views and measured lifecycle/capacity work |

The MVP has no outbox, per-target delivery ledger, custom retry framework, recovery sweep or performance gate. Partial fanout can duplicate earlier sends on broker redelivery, and interrupted writes can leave work unfinished. At-least-once recovery remains a later-stage objective.

The [IM-101 (#8)](https://github.com/niobium-nz/intelliman/issues/8) scaffold and [confirmed and deferred deployment inputs](docs/development/deployment-inputs.md) prepare the bounded proofs in [IM-102 (#9)](https://github.com/niobium-nz/intelliman/issues/9) and [IM-103 (#10)](https://github.com/niobium-nz/intelliman/issues/10), followed by the [IM-104 (#11)](https://github.com/niobium-nz/intelliman/issues/11) baseline decision. The [issue index](docs/backlog/ISSUE_INDEX.md) maps planning keys to the actual GitHub issues.
