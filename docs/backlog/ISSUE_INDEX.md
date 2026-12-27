# intelliman issue index

Version 0.4 | 14 December 2026, New Zealand

The December 2026 planning snapshot recorded **32 GitHub issues** in `niobium-nz/intelliman`: **26 development work items and six stage trackers**. The [design commit](https://github.com/niobium-nz/intelliman/commit/462fcd57358296b9e3a14564d55adb4e34c7c218) contains the accepted design. The links below use the current repository's issue numbers. The imported design predates the migration.

Epics use linked child checklists. Work items link their required and conditional dependencies. Logical milestones are stage metadata; no native GitHub milestone, sub-issue or dependency object is claimed.

| Stage | Tracker | Development issues |
| --- | --- | --- |
| M0 - Core feasibility and inputs | [IM-E10 (#1)](https://github.com/niobium-nz/intelliman/issues/1) | [#7](https://github.com/niobium-nz/intelliman/issues/7), [#8](https://github.com/niobium-nz/intelliman/issues/8), [#9](https://github.com/niobium-nz/intelliman/issues/9), [#10](https://github.com/niobium-nz/intelliman/issues/10) |
| M1 - Small production MVP | [IM-E11 (#2)](https://github.com/niobium-nz/intelliman/issues/2) | [#11](https://github.com/niobium-nz/intelliman/issues/11), [#12](https://github.com/niobium-nz/intelliman/issues/12), [#13](https://github.com/niobium-nz/intelliman/issues/13), [#14](https://github.com/niobium-nz/intelliman/issues/14), [#15](https://github.com/niobium-nz/intelliman/issues/15), [#16](https://github.com/niobium-nz/intelliman/issues/16), [#17](https://github.com/niobium-nz/intelliman/issues/17), [#18](https://github.com/niobium-nz/intelliman/issues/18) |
| M2 - Reliability and recovery after MVP | [IM-E12 (#3)](https://github.com/niobium-nz/intelliman/issues/3) | [#19](https://github.com/niobium-nz/intelliman/issues/19), [#20](https://github.com/niobium-nz/intelliman/issues/20), [#21](https://github.com/niobium-nz/intelliman/issues/21), [#22](https://github.com/niobium-nz/intelliman/issues/22), [#23](https://github.com/niobium-nz/intelliman/issues/23), [#24](https://github.com/niobium-nz/intelliman/issues/24) |
| M3 - Optional OpenAI preprocessing | [IM-E13 (#4)](https://github.com/niobium-nz/intelliman/issues/4) | [#25](https://github.com/niobium-nz/intelliman/issues/25), [#26](https://github.com/niobium-nz/intelliman/issues/26), [#27](https://github.com/niobium-nz/intelliman/issues/27) |
| M4 - Group administration | [IM-E14 (#5)](https://github.com/niobium-nz/intelliman/issues/5) | [#28](https://github.com/niobium-nz/intelliman/issues/28), [#29](https://github.com/niobium-nz/intelliman/issues/29), [#30](https://github.com/niobium-nz/intelliman/issues/30) |
| M5 - Operational improvements | [IM-E15 (#6)](https://github.com/niobium-nz/intelliman/issues/6) | [#31](https://github.com/niobium-nz/intelliman/issues/31), [#32](https://github.com/niobium-nz/intelliman/issues/32) |

Use the planning key to locate each original issue. The [bounded PoC](../evidence/core-poc.md) is complete. Verify acceptance and follow-up work in the [live tracker](https://github.com/niobium-nz/intelliman/issues) and check [dated engineering evidence](../development/current-engineering-status.md) before making release claims.

## M0 - Core feasibility and inputs

Record actual child evidence and the scoped outcome in IM-104. A No-Go does not authorize MVP implementation or release.

| Issue | Development outcome | Required dependencies |
| --- | --- | --- |
| [IM-101 (#7)](https://github.com/niobium-nz/intelliman/issues/7) | Confirm deployment inputs and scaffold the intelliman solution | None |
| [IM-102 (#8)](https://github.com/niobium-nz/intelliman/issues/8) | Prove Azure-owned WAHA authentication and scale-to-zero persistence | [IM-101 (#7)](https://github.com/niobium-nz/intelliman/issues/7) |
| [IM-103 (#9)](https://github.com/niobium-nz/intelliman/issues/9) | Prove Basic queues, independent cloud roles and Facebook-only capture | [IM-101 (#7)](https://github.com/niobium-nz/intelliman/issues/7) |
| [IM-104 (#10)](https://github.com/niobium-nz/intelliman/issues/10) | Accept the core PoC and freeze the functional MVP baseline | [IM-102 (#8)](https://github.com/niobium-nz/intelliman/issues/8), [IM-103 (#9)](https://github.com/niobium-nz/intelliman/issues/9) |

## M1 - Small production MVP

Record actual child evidence and the scoped outcome in IM-112.

| Issue | Development outcome | Required dependencies |
| --- | --- | --- |
| [IM-105 (#11)](https://github.com/niobium-nz/intelliman/issues/11) | Add the minimum shared Dapr queue adapter | [IM-104 (#10)](https://github.com/niobium-nz/intelliman/issues/10) |
| [IM-106 (#12)](https://github.com/niobium-nz/intelliman/issues/12) | Add the minimum shared WAHA session and posting client | [IM-104 (#10)](https://github.com/niobium-nz/intelliman/issues/10) |
| [IM-107 (#13)](https://github.com/niobium-nz/intelliman/issues/13) | Compose source-neutral contracts, Table/Blob storage and host profiles | [IM-104 (#10)](https://github.com/niobium-nz/intelliman/issues/10), [IM-105 (#11)](https://github.com/niobium-nz/intelliman/issues/11), [IM-106 (#12)](https://github.com/niobium-nz/intelliman/issues/12) |
| [IM-108 (#14)](https://github.com/niobium-nz/intelliman/issues/14) | Capture live WhatsApp text and images on the optional edge watcher | [IM-107 (#13)](https://github.com/niobium-nz/intelliman/issues/13) |
| [IM-109 (#15)](https://github.com/niobium-nz/intelliman/issues/15) | Poll Page-authored posts from configured public Facebook Pages | [IM-107 (#13)](https://github.com/niobium-nz/intelliman/issues/13) |
| [IM-110 (#16)](https://github.com/niobium-nz/intelliman/issues/16) | Post original content using the Azure-owned WhatsApp sender | [IM-105 (#11)](https://github.com/niobium-nz/intelliman/issues/11), [IM-106 (#12)](https://github.com/niobium-nz/intelliman/issues/12), [IM-107 (#13)](https://github.com/niobium-nz/intelliman/issues/13) |
| [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) | Deploy the small Basic-tier topology with Niobium TEST/PROD conventions | [IM-107 (#13)](https://github.com/niobium-nz/intelliman/issues/13) |
| [IM-112 (#18)](https://github.com/niobium-nz/intelliman/issues/18) | Verify the functional MVP and release the first production pilot | [IM-108 (#14)](https://github.com/niobium-nz/intelliman/issues/14), [IM-109 (#15)](https://github.com/niobium-nz/intelliman/issues/15), [IM-110 (#16)](https://github.com/niobium-nz/intelliman/issues/16), [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) |

## M2 - Reliability and recovery after MVP

Each child may release after its own dependencies/evidence; close the epic after all selected child outcomes are recorded.

| Issue | Development outcome | Required dependencies |
| --- | --- | --- |
| [IM-113 (#19)](https://github.com/niobium-nz/intelliman/issues/19) | Add cloud persistence and outboxes for reliable handoffs | [IM-112 (#18)](https://github.com/niobium-nz/intelliman/issues/18) |
| [IM-114 (#20)](https://github.com/niobium-nz/intelliman/issues/20) | Add per-target delivery records and bounded uncertain-send recovery | [IM-112 (#18)](https://github.com/niobium-nz/intelliman/issues/18), [IM-113 (#19)](https://github.com/niobium-nz/intelliman/issues/19) |
| [IM-115 (#21)](https://github.com/niobium-nz/intelliman/issues/21) | Add source history reconciliation and outage-gap reporting | [IM-112 (#18)](https://github.com/niobium-nz/intelliman/issues/18), [IM-113 (#19)](https://github.com/niobium-nz/intelliman/issues/19) |
| [IM-116 (#22)](https://github.com/niobium-nz/intelliman/issues/22) | Add bounded retries and explicit Basic-tier dead-letter handling | [IM-113 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-114 (#20)](https://github.com/niobium-nz/intelliman/issues/20) |
| [IM-117 (#23)](https://github.com/niobium-nz/intelliman/issues/23) | Schedule cloud-owned recovery independently of the edge | [IM-113 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-114 (#20)](https://github.com/niobium-nz/intelliman/issues/20), [IM-116 (#22)](https://github.com/niobium-nz/intelliman/issues/22) |
| [IM-118 (#24)](https://github.com/niobium-nz/intelliman/issues/24) | Add basic operator recovery status and durable session notifications | [IM-114 (#20)](https://github.com/niobium-nz/intelliman/issues/20), [IM-116 (#22)](https://github.com/niobium-nz/intelliman/issues/22), [IM-117 (#23)](https://github.com/niobium-nz/intelliman/issues/23) |

## M3 - Optional OpenAI preprocessing

Record actual child evidence and the scoped outcome in IM-121.

| Issue | Development outcome | Required dependencies |
| --- | --- | --- |
| [IM-119 (#25)](https://github.com/niobium-nz/intelliman/issues/25) | Prepare the shared Niobium AI adapter for controlled rewriting | [IM-112 (#18)](https://github.com/niobium-nz/intelliman/issues/18) |
| [IM-120 (#26)](https://github.com/niobium-nz/intelliman/issues/26) | Add the separately hosted preprocessor and versioned rewrite output | [IM-113 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-119 (#25)](https://github.com/niobium-nz/intelliman/issues/25) |
| [IM-121 (#27)](https://github.com/niobium-nz/intelliman/issues/27) | Verify and release optional AI preprocessing | [IM-120 (#26)](https://github.com/niobium-nz/intelliman/issues/26) |

## M4 - Group administration

Record actual child evidence and the scoped outcome in IM-124.

| Issue | Development outcome | Required dependencies |
| --- | --- | --- |
| [IM-122 (#28)](https://github.com/niobium-nz/intelliman/issues/28) | Extend the shared WAHA client for group queries and administration | [IM-106 (#12)](https://github.com/niobium-nz/intelliman/issues/12), [IM-112 (#18)](https://github.com/niobium-nz/intelliman/issues/18) |
| [IM-123 (#29)](https://github.com/niobium-nz/intelliman/issues/29) | Add authorized group queries and audited membership commands | [IM-112 (#18)](https://github.com/niobium-nz/intelliman/issues/18), [IM-122 (#28)](https://github.com/niobium-nz/intelliman/issues/28) |
| [IM-124 (#30)](https://github.com/niobium-nz/intelliman/issues/30) | Verify and release group administration | [IM-123 (#29)](https://github.com/niobium-nz/intelliman/issues/29) |

## M5 - Operational improvements

Each child may release after its own dependencies/evidence; close the epic after all selected child outcomes are recorded.

| Issue | Development outcome | Required dependencies |
| --- | --- | --- |
| [IM-125 (#31)](https://github.com/niobium-nz/intelliman/issues/31) | Add an operator dashboard for source, delivery and session inspection | [IM-118 (#24)](https://github.com/niobium-nz/intelliman/issues/24) |
| [IM-126 (#32)](https://github.com/niobium-nz/intelliman/issues/32) | Measure capacity and establish lifecycle operations for the deployed relay | [IM-112 (#18)](https://github.com/niobium-nz/intelliman/issues/18) |

## Records

- [Complete feature plan](../05_Feature_Development_Plan.md)
- [Actual issue mapping](issue_map.json)
- [Complete issue catalogue](intelliman_issue_catalogue.json)
- [Sortable issue inventory](intelliman_issue_inventory.csv)
- [Tracking maintenance guide](CREATION_GUIDE.md)
