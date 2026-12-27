# WAHA optional retained-history, Reader evidence and invitation adapter package release

> **Historical record.** [Update package versions and build profiles](dependency-baseline.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

**Verified published:** only `Niobium.WhatsApp.Waha` version `5.0.124`, repository-signed by NuGet.org and registered owner Niobium. The owner expressly approved only this successor release; no application pins or real operation are included here.

## Exact source and hosted custody
- [PR #24](https://github.com/niobium-nz/Niobium/pull/24), reviewed exact head `61a09f6b4101f147efb1f2ab2db4f5c137af3442`, exact base `989851ed24047cb92d0024eff07394521c26af49`, preserved tree `d88e992e1f1c9898330d5f7f718196e9b58668cb`.
- The PR was initially source-only/draft. All 16 changed paths individually matched preserved approved blobs; eight WAHA source files, four WAHA development docs, four WAHA test files. No other package project, workflow, or app change.
- [Hosted preview 51707003717](https://github.com/niobium-nz/Niobium/actions/runs/51707003717) detector selected only Niobium.WhatsApp.Waha, 279/279 targeted tests passed. Dry-run 5.0.123 was provisional, login/publish skipped.
- Existing primary connector made normal ready transition, then a normal merge guarded by the expected exact head. GitHub confirmed merge `89fd722bd66d1dd177f1c193bbd7b3b3067ae704`; all sixteen merged blobs independently matched the approved tree.
- [Actual hosted Publish 51723928060](https://github.com/niobium-nz/Niobium/actions/runs/51723928060), job 159896936318, terminal success. Actual detector selected only Niobium.WhatsApp.Waha, 279/279 targeted tests passed; normal build also produced unselected baseline local packages, which were not pushed. Exactly one push was logged: `Niobium.WhatsApp.Waha.5.0.124.nupkg` to official NuGet, success 2026-12-25 04:24:19 UTC. No second push.

## Independent public signed artifact readback
- Actual [NuGet package](https://www.nuget.org/packages/Niobium.WhatsApp.Waha/5.0.124), verified from official public [version index](https://api.nuget.org/v3-flatcontainer/niobium.whatsapp.waha/index.json) and [exact package bytes](https://api.nuget.org/v3-flatcontainer/niobium.whatsapp.waha/5.0.124/niobium.whatsapp.waha.5.0.124.nupkg). Normal indexing delay/transport timeouts were reconciled with bounded read-only checks, never re-published.
- Signed raw artifact: 84,214 bytes, SHA256 `3530bdcc0f4f2903465dd03801b4b890837dfa2e51776dd28f484db95603cf5f`.
- .NET SDK 10.0.405 `dotnet nuget verify --all` succeeded. Repository signature SHA256, NuGet.org Repository by Microsoft, official service index `https://api.nuget.org/v3/index.json`, registered owner **Niobium**. Repository signing certificate SHA256 `1F4B311D9ACC115C8DC8018B5A49E00FCE6DA8E2855F9F014CA6F34570BC482D`.
- Parsed public nuspec: ID and version exactly as above; source repository type git, commit exactly merged SHA; sole net10.0 dependency group: `Niobium.Helper` 5.0.0 and `Microsoft.Extensions.Http.Resilience` 10.9.0. Standard DLL, PDB, README, nuspec, NuGet metadata and repository signature; no extra dependency or package. The actual public signature/readback, not the provisional dry-run version, is the version-selection authority.
- The earlier first-wave `.122` remains separate. This receipt is documentation only. No Intelliman dependency pin, actual WAHA provider/account, recipient, invitation, Azure/worker/queue activity or PROD operation was performed in this release.

Prepared by delegated automated technical agent.
