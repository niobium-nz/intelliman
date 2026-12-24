# Provisional Niobium 5.0.121 package-only proof (not a release)

This branch is an expected-version source pin against Intelliman `8ebb2d22b2b6440baece3669dac267427ef6a693`. It is intentionally **not merge-ready**: it includes no local-generated lockfiles, no public package publication, no build artifact and no deployment. Niobium #23 at exact `91c778f1e0bcf6a176ed6393b822bcc1b9cdd2b4` is pending owner release authorization. The hosted detector proposed 5.0.121; if the real release revision differs, update the pin and regenerate public package locks from the signed published artifacts. A local unsigned nupkg hash is not the published signed hash.

## Four local package candidate receipts

Built all four selected package roots using .NET SDK 10.0.405, Release 0 warnings/errors. Followed the official `.github/scripts/New-ProjectVersionProps.ps1` version model (PowerShell was unavailable locally; equivalent generated local Directory.Build.props with project-local BUILD_BUILDNUMBER = 5.0.0 baseline, conditional 5.0.121 on the four selected project paths). Queried actual evaluated MSBuild Versions: selected four 5.0.121; Helper/Identity/Messaging/Platform.Identity unchanged 5.0.0. No unrelated baseline build output was added to the candidate feed. All four .nuspec repository commits match 91c778, IDs/versions exact, dependency edges from the actual packages:

| Candidate | Local unsigned nupkg SHA-256 | Framework package dependencies |
|---|---|---|
| Niobium.Messaging.Dapr 5.0.121 | `6db33b8170484d151d3710e1f6d810ef940357ed9d56d37c8d44b4b9480b2d52` | Helper 5.0.0 |
| Niobium.Messaging.ServiceBus 5.0.121 | `e0165c47decd037edd98487898d114d8dd30ac2f6964df4fda34b32733e49c85` | Identity 5.0.0; Messaging 5.0.0 |
| Niobium.Platform.ServiceBus 5.0.121 | `2da6226293db1dd9c4c2561b9ee68cc5c46100583d926655a2eb966eaf219b58` | Messaging.ServiceBus 5.0.121; Platform.Identity 5.0.0 |
| Niobium.WhatsApp.Waha 5.0.121 | `fe79235c772ef2e13fb9f1240541a688ccaf50ae0cc4d41ae01fbba91a4ad93a` | Helper 5.0.0 |

Three missing baseline public packages were retrieved anonymously from official NuGet flat container after cloud CDN timeout. Exact ID/version, original repository commit 15f1f77b19f4880993d32459e706adbaa0ca22cc, official V3 catalog SHA-512 and size matched each raw package and its repository signature entry existed (not a separate signature-chain attestation). No locally reconstructed baseline was substituted:

- [Messaging 5.0.0 official catalog](https://api.nuget.org/v3/catalog0/data/2026.12.11.06.38.08/niobium.messaging.5.0.0.json), 32,382 B, SHA-256 `f951f2d65433fc371fbdd7efe0bc6cb614621015efd0b2c4768f4b73e9b645e4`.
- [Platform.Identity 5.0.0 official catalog](https://api.nuget.org/v3/catalog0/data/2026.12.11.06.38.08/niobium.platform.identity.5.0.0.json), 74,045 B, SHA-256 `a123786ebb26966023d87c3589270445632b0aedb433262305178894c7bb254c`.
- [Platform 5.0.0 official catalog](https://api.nuget.org/v3/catalog0/data/2026.12.11.06.39.10/niobium.platform.5.0.0.json), 79,565 B, SHA-256 `6fdc5aedfae8432fa484a75d3eef199aaad73871460da04e25da49025386abe9`.

## Actual package-only consumer proof

A fresh isolated NuGet global cache and explicit source mapping directed exactly the four candidate IDs to the local four-file feed; all other project dependencies to established public-package flat feed. No private source references, NiobiumAISourceRoot, AI version, reliability source override, or manual assembly reference. The default Waha version property enables the existing Server and test conditional flags. Direct Server ServiceBus reference replaces the need for private source injection; no unused Platform.ServiceBus application dependency was added.

All seven actual application/test project asset graphs restored successfully; package type=package (not project/source) at 5.0.121 with exact candidate raw hashes and selected-feed metadata. Core/its tests consume Waha; Server/its tests consume Waha, Dapr and ServiceBus; Contracts/AppHost/its tests consume none. Baseline Messaging/Identity/Helper 5.0.0 are from the public flat feed. 319 restored package files from the public flat feed and three candidate files matched the provided raw packages; the separate implicit MSTest.Sdk resolver retrieved official NuGet 4.5.3, whose hash matched the existing public package cache. Build also extracted four Aspire CLI tool archives lacking source metadata, not application library dependency entries; these tool archive hashes were not independently matched against the flat feed. No external provider/credential/host operation.

Independent tiny package-only reverse-dependency proof restored actual Platform.ServiceBus 5.0.121 and ServiceBus 5.0.121 from selected feed plus public Platform.Identity, Platform and Messaging 5.0.0 from public feed (all raw hashes match); Release 0 warnings/errors, loaded types reported both assembly versions 5.0.121.0 without service invocation.

The ordinary Direct solution compiled all seven projects, including AppHost and test assemblies, in Release, 0 warnings/errors. Direct MTP ran independently scoped, previously source-checked offline test subsets: 35 Core (five pure in-memory recovery/dispatch/ledger classes) and 17 Server (fake Table/Blob SDK, fake broker and five scripted Waha HTTP admin methods), 52/52 passed, 0 failed/skipped within selection. Other Core/Server tests and all AppHost tests were not run for this candidate; the initial combined run was stopped at a credential-endpoint safety boundary before any tests were collected. The scoped tests substitute synthetic transport responses, not a live provider or broker. No full-suite or coverage-gate pass is claimed here.

## Before public consumption

Revalidate exact Niobium #23 merge/release SHA/tree, detector and actual signed published versions/metadata for four expected IDs; refresh normal consumer lockfiles from the public feed, then run complete authorized offline validation and ordinary CI/native review at exact consuming head. Preserve the existing TEST/PROD access boundary and separate AI release. Do not treat source branch or local-only locks as a published release.
