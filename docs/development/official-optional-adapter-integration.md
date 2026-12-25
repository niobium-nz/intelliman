# Verified signed optional adapter integration (local graph gate)

25 December 2026 UTC. Owner explicitly approved the one WAHA successor and the two AI libraries, separately from the first-wave publication. The two releases are now public and independently verified: [WAHA 5.0.124 receipt](waha-124-public-release-receipt.md), [AI two-library preview receipt](ai-preview1-public-release-receipt.md). The source base before integration is hosted-green ordinary main `3db4ce845946decd38dc04a63eb9e1cd41801ebf` plus the verified docs-only native handoff `ebabd40b32c0f8ca1f12389f7cd7764f89c5952d`. No Ecommerce main push, live package/provider operation, application image publication, TEST/PROD rollout, account, route, recipient, membership or invitation action.

## Exact official signed consuming packages

| Package | Actual public version | Independently verified SHA256 |
|---|---|---|
| [Niobium.WhatsApp.Waha](https://www.nuget.org/packages/Niobium.WhatsApp.Waha/5.0.124) | 5.0.124 | `3530bdcc0f4f2903465dd03801b4b890837dfa2e51776dd28f484db95603cf5f` |
| [Niobium.AI](https://www.nuget.org/packages/Niobium.AI/1.0.0-preview.1) | 1.0.0-preview.1 | `88cd451be51e37eceef245527ce7cdbebb68872501bdbb6f953e381970dba31c` |
| [Niobium.AI.OpenAI](https://www.nuget.org/packages/Niobium.AI.OpenAI/1.0.0-preview.1) | 1.0.0-preview.1 | `830935f577bf52da01fdf5fff958253f5e5dc7fd3ecbdfc02d4850c01c60a423` |

Actual official NuGet-only restore with the independently inventoried public-only local dependency cache (no preview/local feed, no project/source override, normal online audit). The exact raw package bytes in the actual consuming cache matched all three verified public signed hash receipts and the official package source metadata. Waha pin 5.0.124 in both graphs; Dapr and Messaging.ServiceBus unchanged 5.0.122; no direct Platform.ServiceBus consuming reference. Normal lock delta exactly five files (Core, Server, Core/Server tests and standalone EdgeStorageCheck), only WAHA version/content hash and propagated project reference bounds; no unrelated package change.

`NiobiumAI=true` selects the published preview version; only Server and Server.Tests receive separate `packages.ai.lock.json`, including exact resolved core/adapter package content hashes. Ordinary build does not acquire the AI dependency. Optional Server graph 73→110 entries, Server.Tests 125→165; Microsoft transitives adjusted by the actual signed AI dependency graph. All eight ordinary locks remained byte-identical after optional restore. Explicit `NiobiumWahaHistory=true`, `NiobiumWahaInvitation=true` select the typed successor features independently; no enabled runtime route or provider implied. Both graphs restored in locked mode using official NuGet and built independently; optional artifacts used a separate output directory.

## Actual local cloud test / coverage gate

SDK 10.0.405. Both full seven-project Release builds zero warnings/errors. Each suite executed directly with Coverlet and the original authored merged coverage gate; no skip, changed denominator or relaxed threshold. Package-only typed SDK, history/target/Reader/invitation, retirement, operator and synthetic provider tests, not live acceptance.

| Graph | Core | Server | AppHost | Total | Authored combined |
|---|---:|---:|---:|---:|---:|
| Ordinary (signed WAHA) | 158 | 532 | 56 | 746/746 | 8,942/9,872 = 90.58% |
| Optional (signed WAHA + signed AI pair) | 160 | 555 | 56 | 771/771 | 9,459/10,416 = 90.81% |

Every original individual module threshold met (80%); combined threshold 90%. Ordinary module lines: AppHost 472/476; Contracts 355/362; Core 3067/3354; Server 5048/5680. Optional: AppHost 472/476; Contracts 355/362; Core 3128/3416; Server 5504/6162. MSBuild evaluated ordinary package selection without AI and explicit optional lock paths only for Server/tests. Existing offline Python CI 738/738 and proxy 6/6; YAML structure, valid GitHub step/job contexts and shell syntax checked. No physical user host used for this integration.

## Repeatable image/CI and remaining boundary

Existing main verification remains ordinary; a separate read-only optional verification job also runs the original full gate, then the same Linux image and Direct functional check with networking disabled. `ci_image.sh` checks selected history capability label and AI assemblies inside that exact stopped/isolated image. The existing manual Server image workflow now exposes `adapter_profile=ordinary|optional` (default ordinary), using exactly the checked profile for its currently manual build/check or separately authorized publish. No change to its native publication guard, no automatic publish/activation; no extra secrets, provider dependency or deployment in the ordinary graph.

This is the complete local candidate evidence before terminal main CI. Actual CI image digest/check/run will be recorded after the owner-authorized normal main push. Relevant all-independent criteria and existing release/dependency boundaries are tracked in [acceptance map](independent-work-acceptance-map.md). The user explicitly reprioritized independently actionable work before choosing actual PROD account/source/destination/routes; this does not mark #18's pilot complete or broaden later real provider/membership scope.


## First hosted optional graph checkpoint and fixture-only CI correction

On actual main `298c2bfedf6169615b0154f127207a130829b3df`, [verification 51727598604](https://github.com/niobium-nz/intelliman/actions/runs/51727598604) optional job 159908815043 passed its separately locked complete tests/coverage (771/771, 9,459/10,416 = 90.81%) and standalone ReaderReadback checks. Its image build and readiness/capability/isolated profiles ran, but the subsequent isolated storage job relay check failed with `TestStorageJob.json` absent. This new separate job had omitted the ordinary job's pre-existing storage model preparation. No real Azure call or package/application behavior failure was observed; the full image/relay gate is not claimed passed. Corrected optional workflow uses identical pinned Bicep 0.49.2/hash, `prepare_storage_job.sh`, offline model compilation and explicit JSON presence check before the existing `CHECK_STORAGE_JOB=true` image gate. No package/source/runtime change or skipped check. Await corrected terminal hosted verification.