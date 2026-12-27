# Combined retry and final route regression package-only verification

> **Historical record.** [Build the solution and check role startup](build-and-run.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

**Frozen product source:** `402faab6022b6065166f34c5ad4a335f337ecd5a`, tree `d28b0dc39b197850832046eed9ab51124187e863`. Both isolated cloud worktrees were verified at those IDs. The later test-only candidate is `903af603e90e06f8a4672f4b881626c9d0412139`, tree `053ce0a964957f91178fcd5b9444d9c423e152fc`; comparison shows exactly two test files and two documentation files, no changed product, scripts, workflow or dependency files.

## Package-only 402faab authored gate

SDK 10.0.405; official Coverlet 10.1.1 (assembly version 10.1.1.1+a84a5a9ab1). Each mode used isolated local cache/feed, regenerated **local-only** provisional dependency metadata, then a successful locked restore and Release build of all seven projects with zero warnings/errors. Every resolved shared dependency was type package in the seven assets graphs; only Intelliman project references remained. Ordinary uses WAHA_ADMIN compile support, no optional AI/history/invitation flag or source root. Successor uses the three optional compile flags, without source roots; no runtime mode activated. No published or committed dependency locks changed.

| Mode | Core | Server | AppHost | Total |
| --- | ---: | ---: | ---: | ---: |
| First wave .121 | 158 | 530 | 56 | 744/744 |
| Successor .122 + AI preview | 160 | 553 | 56 | 769/769 |

No failed or skipped tests in either mode. Original authored `coverage_gate.py`, merged Coverlet JSON via Core, Server, AppHost, no changed denominator/threshold:

| Module | First wave | Optional successor | Required |
| --- | ---: | ---: | ---: |
| Contracts | 355/362 (98.07%) | 355/362 (98.07%) | 80% |
| Core | 3067/3354 (91.44%) | 3128/3416 (91.57%) | 80% |
| Server | 5046/5680 (88.84%) | 5502/6162 (89.29%) | 80% |
| AppHost | 472/476 (99.16%) | 472/476 (99.16%) | 80% |
| Combined | 8940/9872 (90.56%) | 9457/10416 (90.79%) | 90% |

Exact local unsigned candidate package SHA256:

| Package | SHA256 |
| --- | --- |
| Niobium.Messaging.Dapr 5.0.121 | 6db33b8170484d151d3710e1f6d810ef940357ed9d56d37c8d44b4b9480b2d52 |
| Niobium.Messaging.ServiceBus 5.0.121 | e0165c47decd037edd98487898d114d8dd30ac2f6964df4fda34b32733e49c85 |
| Niobium.Platform.ServiceBus 5.0.121 (separately prepared reverse package; not a consuming-app asset) | 2da6226293db1dd9c4c2561b9ee68cc5c46100583d926655a2eb966eaf219b58 |
| Niobium.WhatsApp.Waha 5.0.121 | fe79235c772ef2e13fb9f1240541a688ccaf50ae0cc4d41ae01fbba91a4ad93a |
| Niobium.WhatsApp.Waha 5.0.122 | 1416cf5c00728b8eb010f65646aa6dd7c442db1def02a217400d13bb1ef39cd7 |
| Niobium.AI 1.0.0-preview.1 | c3365efa3980c7252e250c1e9acbff02b2c9613e1cb8500335561da9a5d86cb2 |
| Niobium.AI.OpenAI 1.0.0-preview.1 | 667f376c3bade80c764c89d05f688694b8c270748d1dbff06c753da1f1a11667 |

Standalone ReaderReadbackChecks: 13/13 using isolated provisional .121 package-only readback probe and test locked restores and builds, both 0 warnings/errors. Initial probe restore used the old default pin; repeated with the same explicit .121 property and re-locked local metadata only.

## Combined offline tooling

- Python: complete `scripts/ci` 738/738; private proxy 6/6.
- Node: all 116 non-telemetry cases from authored fixture groups passed. The two telemetry launches initially lacked dotnet on PATH, then both passed using verified SDK and the clean Release binary; legacy guard independently 12/12. No application fix needed.
- Chrome onboarding browser fixture not rerun because the cloud has no usable Chromium binary/ChromeDriver. Exact fixture blob `83f9fcfa9a4c9f6dfefc59075fcaa151fde80919` and complete Onboarding tree `63b29f7e8b18218640d480d23788e6f5585dfd77` unchanged from prior verified source. No new browser success claim or installation solely to repeat the unchanged fixture.
- Pinned Bicep 0.49.2 SHA256 `0ab9de90c2493f206f8281bae74f9ee2d5ed3605548dab1adf41fef185e1f7c5` independently verified. Seven affected materialized TEST models compiled with --no-restore; all authored cross-model validators and generated JS syntax checks passed, no Azure deployment.

| Compiled model | SHA256 |
| --- | --- |
| Reliability | 39f987ab351dc14dcd9ad18b7d9efd4ba7f633873ca85450a22f48afa6830663 |
| Preprocessor Dispatcher | f0402f940d585e84e4dfc169f8e85cd252312b09e3682af00b5ddc1f03af78ff |
| Preprocessor worker | fcaa14250b2e2c249e6f802f591bd29c19750521a06839faa145277491def194 |
| Gated Direct | 57be46261bb8c613d6b71c7863ed966ba0e6c71fa503b5ffd53c7c7cbb3df58d |
| Gated mixed | cb9f27e489e2ec147822dc279d896fab52ef0702a4f4668dc2d6358bed978832 |
| Notice Direct | 4f11ac72e5fb2a91927160ff25379f970ab2801e76804ff798649dcd2fc2e999 |
| Notice mixed | 28e6d36fc660d539c80230655dd09dfe7fe6cec4acd4ea565ed271104127a394 |

Neither actual native TEST trials nor live provider/account/queue/production operations were repeated. These are cloud-only package and authored offline fixture results; no release, cost, recipient, real delivery, production readiness, actual Azure failure or final issue acceptance inferred. 

## Test-only 903af6 final delta

Actual remote comparison, verified by local Git: only `docs/development/combined-independent-runtime-handoff.md`, `docs/development/preprocessor-worker.md`, new `tests/Intelliman.Server.Tests/PreprocessDisabledRouteTests.cs` blob `9e38529e6bd3f42a29c9e1cace6d6209d8315a81`, and `tests/Intelliman.Server.Tests/PreprocessorRuntimeTests.cs` blob `b00c1e85ec6532ef692641dd944261bef0c41d20`. No product, script, workflow, package or lock byte changed in the remote delta.

Advanced each independent local test worktree to exact 903af6, preserving only provisional local NuGet metadata. Rebuilt Server/test dependency graph in each mode, zero warnings/errors. Reran **all** Server and AppHost tests with Coverlet, merged with the unchanged Core report from the complete 402faab gate (Core tests and product source unchanged, Core suite not rerun solely for the test-only delta).

| Mode | Unchanged Core prior report | Fresh Server | Fresh AppHost | Corresponding total |
| --- | ---: | ---: | ---: | ---: |
| First wave .121 | 158 | 532 | 56 | 746/746 |
| Optional successor | 160 | 555 | 56 | 771/771 |

Zero failed or skipped tests. Both new named tests explicitly passed in each mode:
- RetiredQueueRouteRemainsHistoricallyKnownAfterFreshDirectEdgeHost
- RetiredQueueRevisionCannotRewriteOrRepublishSavedOutput

| Module | First wave | Optional successor | Required |
| --- | ---: | ---: | ---: |
| Contracts | 355/362 (98.07%) | 355/362 (98.07%) | 80% |
| Core | 3067/3354 (91.44%) | 3128/3416 (91.57%) | 80% |
| Server | 5046/5680 (88.84%) | 5504/6162 (89.32%) | 80% |
| AppHost | 472/476 (99.16%) | 472/476 (99.16%) | 80% |
| Combined | 8940/9872 (90.56%) | 9459/10416 (90.81%) | 90% |

Original coverage gate passed again in both modes. No native/live trial re-executed, no package publication, main merge, real storage/user/provider data, deployment or external message. Exact 402 tooling receipts apply to unchanged scripts/models; no claim that new 903 Core or Chrome fixture reran. This supersedes prior test-only evidence without expanding release authorization.
