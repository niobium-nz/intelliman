# intelliman issue creation and tracking guide

Version 0.4 | 14 December 2026, New Zealand

## Created tracking and repository ownership

All 26 feature/work-item issues and six epic issues have been created in **niobium-nz/intelliman**. See the [issue index](ISSUE_INDEX.md), [actual mapping](issue_map.json) and [design commit](https://github.com/niobium-nz/intelliman/commit/462fcd57358296b9e3a14564d55adb4e34c7c218). Do not recreate these mapped issues; update the existing tracker when its scope changes. Shared implementation may occur in niobium-nz/Niobium or niobium-nz/Niobium.AI; record the implementation PRs on the intelliman tracker. Do not create additional issues in those implementation repositories as part of this task.

## Files and representations

- [intelliman_issue_catalogue.json](intelliman_issue_catalogue.json) contains complete titles/bodies, requirements, dependencies, logical phases, implementation ownership and actual GitHub mappings and nullable optional native relationship fields. It is a project planning format, not a native GitHub bulk-import API payload.
- [intelliman_issue_inventory.csv](intelliman_issue_inventory.csv) contains 32 sortable tracking rows. It is a review aid, not an assumed native GitHub importer format.
- [bodies/](bodies/) contains the 32 rendered issue bodies. These templates link to the current issues and the imported design commit. The live issues also retain historical references and follow-up evidence.
- [RETIREMENT_MAP.md](RETIREMENT_MAP.md) and [intelliman_retirement_map.json](intelliman_retirement_map.json) preserve historical keys without treating them as completed work or invented remote issue numbers.
- [intelliman_validation_report.json](intelliman_validation_report.json) records document consistency checks, not implemented features or passed feasibility tests.

## Completed creation procedure and future maintenance

The procedure below records how these trackers were created. For future changes, inspect the actual mapping first and skip every already-created key.

1. Use the approved repository and documentation branch/commit. Create the six normal epic tracking issues, then create the 26 work items using each github_title and body_markdown.
2. Apply the existing enhancement/documentation labels. Keep type, area, priority and phase labels as planning metadata unless corresponding native labels are separately available. Do not invent a created native milestone, sub-issue or dependency object.
3. Record actual issue numbers, URLs and returned node IDs in the catalogue and creation receipt immediately. Resume from those receipts and check an uncertain key before retrying creation.
4. Replace planning-key body links with actual issue URLs. Populate each epic checklist with its children and each work item with linked dependencies. These body links are the supported relationship representation for this operation.
5. Preserve logical milestone metadata for later automation. Populate native_github fields only when the corresponding GitHub object or relationship actually exists; body-linked epics do not imply a native parent relationship.
6. Update the published catalogue/inventory from actual receipts. Issue creation does not complete feature acceptance; status remains planned until implementation evidence exists.

## Facebook backend selection

IM-103/F07 selects one backend for public Page-authored posts. ScrapeCreators is the first no-Facebook-login candidate; approved Meta Graph with the necessary app/system-user credentials is an alternative. PPCA approval gates only the Graph route. IM-109 implements only the selected backend behind the small Niobium reader boundary. The bounded CheckpointNZ public read does not prove pagination, image downloads or the relay. See the [discovery evidence](../evidence/facebook-public-read.md) and [implementation design](../02_Implementation_Design.md#3-mvp-source-capture-and-routing).

## Edge authentication exception

Intelliman uses Azure Table for ordinary application records and Blob for images. The optional Edge WhatsApp reader retains its own WAHA authentication on a persistent local Podman volume. A minimal application-owned SQLite helper may be used for authentication only if needed; it does not create a Niobium SQLite package or permit local message/progress/outbox storage. IM-108 verifies valid authentication across container recreation.

## Delivery conventions

Use Intelliman.Contracts/Core/Server/AppHost, the Intelliman configuration root and the documented Niobium implementation boundaries. Feature branches, current-commit terminal CI, TEST verification, genuine independent approval, protected main and production verification apply as documented in [04](../04_Niobium_Reuse_and_Evidence.md). The 90% combined authored and 80% per-module coverage convention applies to implemented code; deferred reliability/performance work is not an MVP acceptance requirement.

No MVP issue depends on later work. A No-Go in IM-104 does not unlock MVP implementation. A narrowed release needs an explicit scope/dependency revision rather than falsely completing the blocked adapter. S/M/L are relative estimates, not promised dates. All feature acceptance boxes remain unchecked until the implementing team records evidence.
