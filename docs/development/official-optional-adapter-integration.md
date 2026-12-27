# Verified signed optional adapter integration and public image release

> **Historical record.** [Update package versions and build profiles](dependency-baseline.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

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

## Corrected terminal hosted verification and actual optional image

[Main verification 51728567766](https://github.com/niobium-nz/intelliman/actions/runs/51728567766) completed **successfully** on exact main `e683451d6fa1a075194e946f4ff3980ed9b77de3`. Ordinary job 159911948988 passed 746/746 application tests, 8,942/9,872 = 90.58% authored coverage, standalone ReaderReadback 13/13; optional job 159911948545 passed 771/771, 9,457/10,416 = 90.79%, standalone 13/13. All original module/combined gates; both separate Linux isolated storage and Direct relay image checks passed (eight fictional calls, exact text/photos/captions, restart and zero pending). Ordinary runner-local image ID `sha256:7f30afbcfefc49da97c6411dfe7d978211f5990ee082cff98ff135eb028d13c6` (artifact 17826875746); optional `sha256:26100d8074c62d402a76dd5691a2cb77a574bfc9c983028f3e580b18f1bbc2a1` (artifact 17826148947). These distinct runner-local archives were not public images. The initial source's separate Native Edge staging [51727598496](https://github.com/niobium-nz/intelliman/actions/runs/51727598496) passed both blank/prepared native fixture jobs; the correction changed only optional CI storage model preparation, not package, runtime or Edge code.

After the separate exact-image owner approval, [manual Server image run 51730795263](https://github.com/niobium-nz/intelliman/actions/runs/51730795263) on the same exact current main, attempt1, `operation=publish` and `adapter_profile=optional`, completed both build/check job [159919114182](https://github.com/niobium-nz/intelliman/actions/runs/51730795263/job/159919114182) and publisher [159920074355](https://github.com/niobium-nz/intelliman/actions/runs/51730795263/job/159920074355) successfully. All three roles/isolated profiles, no-account embedded onboarding/console, separate Edge scopes, isolated storage + Reader and Page progress, eight simulated calls across two destinations with exact text/photos/captions and restart/ownership/zero pending checks passed. Publisher verified same archive and exact checked image, one public tag and an anonymous amd64 digest pull with equality of the image ID. The fresh build's actual checked ID is distinct from the earlier runner-local verification builds; identity was compared within this run.

- Exact public tag: `docker.io/niobiumnz/intelliman:poc-e683451d6fa1a075194e946f4ff3980ed9b77de3-51730795263-1`.
- Exact checked and anonymously pulled image ID: `sha256:608d7e0b655a084b905c4539e30d803903a9b1bde5011b8f445947d20e11ea92`.
- Tested archive transfer: GitHub artifact 17826363709, 108,013,702 bytes, SHA256 `361d7d20a877085d4647bd228abfad64203b9e39632c245d725e6ca241612d65`.
- Public immutable distribution digest: `docker.io/niobiumnz/intelliman@sha256:124fc56ac74e43e81b8168d4cc1395ccc1ee5c131747afe3a13eb907ef12bacc`.

The approved publication used only the existing owner-authorized GitHub CLI dispatch on the connected Mac (no development/build on it); all builds and test output were hosted. No release manifest, Azure resource, selected account, route, worker, provider, recipient or membership was changed or activated as part of public image publication. This digest is available for a separately authorized, validated environment rollout, not proof of deployed main. [Issue acceptance boundaries](independent-work-acceptance-map.md) remain explicit.
