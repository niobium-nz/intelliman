# IM-101 scaffold scope and verification

<a id="rule-poc"></a>

<!-- rule:poc -->
Use the original feasibility records to establish exactly which probe, release, workload and observation passed. Keep probe configuration isolated from product roles. Preserve the scope of each one-use decision and private receipt. Do not replay a historical send, start a stopped account or infer new provider access, authorization or production acceptance from an earlier trial.
<!-- /rule -->

**Implementation**  [TransportProbe.cs](../../src/Intelliman.Server/Poc/TransportProbe.cs), [TransportFixtureFactory.cs](../../src/Intelliman.Core/Poc/TransportFixtureFactory.cs)

**Checks**  [TransportProbeTests.cs](../../tests/Intelliman.Server.Tests/TransportProbeTests.cs), [OperatorProbeTests.cs](../../tests/Intelliman.Server.Tests/OperatorProbeTests.cs), [test-sender-trial.cjs](../../scripts/poc/test-sender-trial.cjs)

See the [bounded F01 through F08 results](../evidence/core-poc.md), [original decision](../evidence/core-poc.md#release-owner-decision) and [subsequent engineering checkpoint](current-engineering-status.md). The scope below is the original IM-101 checklist. Use [current build instructions](build-and-run.md) for the developed application.

Tracking: [IM-101 (#7)](https://github.com/niobium-nz/intelliman/issues/7) | Feasibility reference: F01 | Design baseline: v0.4

IM-101 establishes a locally buildable application skeleton and a concrete inventory of confirmed, pending and owner-deferred deployment inputs. It does not perform the live hosting/provider PoC or install the Azure delivery workflow. The [input inventory](deployment-inputs.md) keeps unanswered environment/account questions visible without substituting fictional values.

## 1. The small implementation boundary

| In this issue | Evidence expected |
| --- | --- |
| `Intelliman.Contracts`, `Intelliman.Core`, `Intelliman.Server`, `Intelliman.AppHost` and appropriate tests | The actual solution/project graph restores and builds against pinned, verified dependencies. |
| `Intelliman` configuration root and role/environment composition | The same Server build binds an explicit role; LOCAL is distinct from TEST/PROD. |
| Independent watcher switches and fixed Facebook source/content defaults | A disabled WhatsApp watcher does not demand WhatsApp credentials. Facebook scope stays PublicThirdPartyPage/PageAuthoredOnly. |
| Minimal host/AppHost composition | Local startup needs no Azure/provider credentials; Azure definition export requires explicit TEST/PROD, prefix and location and does not start resources. |
| Niobium reuse/package decisions | Record what is actually referenced, its published version and the verified source/extension boundary; do not invent a completed Dapr, WAHA or Facebook package. |
| Nonsecret deployment/account inventory | Owner-confirmed `westus2`/`intelliman`, explicitly deferred operator/WhatsApp selections and pending Azure/Facebook access remain distinct, including the manual administrator inventory. |
| Local tests for meaningful implemented behavior | Exercise configuration/registration boundaries and invalid input handling without copying future provider workflows into this issue. |

The scaffold uses .NET SDK `10.0.405` and the published `Niobium.Platform` `5.0.94` package. See the [dependency baseline](dependency-baseline.md) for the source revision and the [verification record](verification.md) for restore, build and test results.

On 14 December 2026 (New Zealand), the owner confirmed West US 2 (`westus2`) and resource prefix `intelliman`, and deferred operator identity and WhatsApp account/group selection. These inputs are recorded in the [inventory](deployment-inputs.md). The explicit export carries the selected region into both Azure resources, while actual Azure identifiers and access remain separate prerequisites for later live work.

All three roles use the shared container defaults. The Server tests check readiness and liveness independently without contacting external providers.

### Local configuration

Use `Intelliman:Environment=LOCAL` and `ASPNETCORE_ENVIRONMENT=Development`. The initial profile selects `Edge` and `Direct`, with WhatsApp and Facebook watcher switches disabled. Role overrides are configuration of the same binary, not different implementations or a connection to live accounts.

Do not add real Azure endpoints, an operator principal, a provider token or a WAHA session merely to make a local configuration test pass. The complete [Edge](../examples/mvp-edge-settings.illustrative.json) and [Dispatcher](../examples/mvp-dispatcher-settings.illustrative.json) examples remain design illustrations until their owning features are implemented and tested.

## 2. Later issues retain their work

| Owner | Work that this scaffold does not claim |
| --- | --- |
| [IM-102 (#8)](https://github.com/niobium-nz/intelliman/issues/8) | Azure WAHA pairing, storage suitability, valid-session resume and whole-runtime ownership. |
| [IM-103 (#9)](https://github.com/niobium-nz/intelliman/issues/9) | Actual Service Bus Basic/Dapr activation, the joint cold-start-to-send proof, separately hosted role harness and real source access. |
| [IM-104 (#10)](https://github.com/niobium-nz/intelliman/issues/10) | Accepting the live core PoC and selecting the tested hosting/provider baseline. |
| [IM-105 (#11)](https://github.com/niobium-nz/intelliman/issues/11) | Shared Dapr publication/callback integration. No working queue binding is implied by a typed queue name in a scaffold. |
| [IM-106 (#12)](https://github.com/niobium-nz/intelliman/issues/12), [IM-107 (#13)](https://github.com/niobium-nz/intelliman/issues/13) | Provider operations and the functional post/storage/routing composition. |
| [IM-108 (#14)](https://github.com/niobium-nz/intelliman/issues/14), [IM-109 (#15)](https://github.com/niobium-nz/intelliman/issues/15), [IM-110 (#16)](https://github.com/niobium-nz/intelliman/issues/16) | Live watchers, actual Page/image retrieval, sender QR/session handling and configured WhatsApp sends. |
| [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) | Install/configure the real TEST/PROD workflow, reviewed bootstrap, OIDC, Azure resource composition, Dapr/scalers and environment deployment. |
| [IM-112 (#18)](https://github.com/niobium-nz/intelliman/issues/18) | Functional TEST acceptance and the explicitly scoped first production pilot. |

AppHost belongs in the solution now; a resource-deployment implementation does not. Installing full workflows or silently provisioning Azure would enlarge IM-101. The accepted Niobium review and quality conventions still apply to the code implemented here, and a repository without installed CI has no passing CI result to claim.

The Direct MVP still excludes outboxes, per-target delivery records, history reconciliation, custom retry/DLQ workflows, scheduled recovery, performance targets, notification email, administration and OpenAI preprocessing. No source ordering or loop-prevention feature is introduced. The Edge-local authentication exception does not require a general SQLite package or an offline post/media spool.

## 3. Local verification checklist

These checkboxes are a checklist, not pre-recorded results. The implementing PR records the exact commands, source SHA, exit outcomes and test/coverage artifacts. Use the committed SDK and project-defined test invocation.

- [ ] Record the current feature branch and exact source commit, with unrelated working-tree changes preserved.
- [ ] Verify the solution contains the four selected project boundaries and the appropriate references/tests. Provider SDK mechanics must not be copied into business code.
- [ ] Record the .NET SDK, published package versions and relevant source verification. An inspected NuGet page or repository source is not a successful application restore.
- [ ] Restore and build the solution locally using the committed settings, without supplying Azure, WhatsApp or Facebook credentials.
- [ ] Run the implemented tests with terminal results. Preserve machine-readable test and authored-code coverage output where the selected test platform supports it.
- [ ] Demonstrate binding/composition of the supported role profiles from the same Server build. A role label or endpoint must not assert that an unimplemented watcher, publisher or sender is active.
- [ ] Verify the independent watcher settings: absent/disabled WhatsApp configuration does not prevent binding the Facebook-only configuration shape. Do not make a provider call to demonstrate that property.
- [ ] Verify invalid values in the implemented configuration surface are rejected clearly; keep TEST/PROD distinct and prevent implicit credential/resource fallback. Assert the generated namespace/storage names for prefix `intelliman` and literal `westus2` locations for both environments.
- [ ] Smoke-test ordinary local host startup and the implemented local health/status surface, if present, without starting live provider jobs or Azure provisioning.
- [ ] Validate the changed documentation links and JSON snippets. Check that unresolved deployment/account identifiers remain explicitly pending or owner-deferred and no secrets or invented permissions appear.
- [ ] Confirm no production send, group membership mutation, account pairing, real Azure deployment or external provider discovery was used as scaffold verification.

The documented Niobium thresholds remain 90% combined authored-line coverage and 80% per application module for implemented code, using the actual repository test/coverage arrangement. Record scope/exclusions and results honestly. Empty project boundaries do not justify importing future features merely to create tests, and deferred functionality is not missing MVP coverage.

## 4. Evidence to attach to the implementation PR

| Evidence | Required content | Current meaning |
| --- | --- | --- |
| Source identity | Branch, exact tested SHA and PR link | Populate from the actual implementation; do not infer a passing result for a later commit. |
| Dependency verification | SDK and direct package versions, actual published availability/source match, restore result | Selected versions alone do not complete the build check. |
| Local verification | Commands, exit results, test counts, coverage reports and scoped startup results | Establishes only the isolated scaffold behavior. |
| Input inventory | Confirmed decisions, remaining TEST/PROD identifiers, manual administrator references and the owning later gate | Pending operator inputs remain explicit; no permission or account assignment is marked verified. |
| Scope record | Files/projects changed and deferred feature boundaries | Prevents queue wiring, live provider access or deployment from being implied by scaffolding. |
| Review/CI state | Actual independent review and available exact-head checks | A missing or not-yet-installed CI workflow is unavailable evidence, not success. |

The documentation baseline's bounded CheckpointNZ public-provider response remains historical discovery evidence. It is not an application test, permission verification or successful F07 PoC. Likewise, the owner's approved topology and local authentication choice are design decisions, not proof that a particular storage mount or account works.

## 5. Readiness for the next step

The scaffold can be reviewed with external inputs still listed as pending. Live PoC work must use real controlled accounts/resources and the declared scope when those inputs are supplied. Closing the implementation checklist must never convert a pending deployment input, an unexecuted provider proof or absent CI into a passed result. Production deployment and live posting remain later issue outcomes.
