# intelliman issue index

Version 0.4 | 14 December 2026, New Zealand

Created and verified **32 open GitHub issues** in `niobium-nz/intelliman`: **26 development work items and six stage trackers**. The [documentation PR #1](https://github.com/niobium-nz/intelliman/pull/1) contains the accepted design. Feature implementation and PoC acceptance remain planned; creating an issue does not complete it.

Epics use linked child checklists. Work items link their required and conditional dependencies. Logical milestones are stage metadata; no native GitHub milestone, sub-issue or dependency object is claimed.

| Stage | Tracker | Development issues |
| --- | --- | --- |
| M0 - Core feasibility and inputs | [IM-E10 (#2)](https://github.com/niobium-nz/intelliman/issues/2) | [#8](https://github.com/niobium-nz/intelliman/issues/8), [#9](https://github.com/niobium-nz/intelliman/issues/9), [#10](https://github.com/niobium-nz/intelliman/issues/10), [#11](https://github.com/niobium-nz/intelliman/issues/11) |
| M1 - Small production MVP | [IM-E11 (#3)](https://github.com/niobium-nz/intelliman/issues/3) | [#12](https://github.com/niobium-nz/intelliman/issues/12), [#13](https://github.com/niobium-nz/intelliman/issues/13), [#14](https://github.com/niobium-nz/intelliman/issues/14), [#15](https://github.com/niobium-nz/intelliman/issues/15), [#16](https://github.com/niobium-nz/intelliman/issues/16), [#17](https://github.com/niobium-nz/intelliman/issues/17), [#18](https://github.com/niobium-nz/intelliman/issues/18), [#19](https://github.com/niobium-nz/intelliman/issues/19) |
| M2 - Reliability and recovery after MVP | [IM-E12 (#4)](https://github.com/niobium-nz/intelliman/issues/4) | [#20](https://github.com/niobium-nz/intelliman/issues/20), [#21](https://github.com/niobium-nz/intelliman/issues/21), [#22](https://github.com/niobium-nz/intelliman/issues/22), [#23](https://github.com/niobium-nz/intelliman/issues/23), [#24](https://github.com/niobium-nz/intelliman/issues/24), [#25](https://github.com/niobium-nz/intelliman/issues/25) |
| M3 - Optional OpenAI preprocessing | [IM-E13 (#5)](https://github.com/niobium-nz/intelliman/issues/5) | [#26](https://github.com/niobium-nz/intelliman/issues/26), [#27](https://github.com/niobium-nz/intelliman/issues/27), [#28](https://github.com/niobium-nz/intelliman/issues/28) |
| M4 - Group administration | [IM-E14 (#6)](https://github.com/niobium-nz/intelliman/issues/6) | [#29](https://github.com/niobium-nz/intelliman/issues/29), [#30](https://github.com/niobium-nz/intelliman/issues/30), [#31](https://github.com/niobium-nz/intelliman/issues/31) |
| M5 - Operational improvements | [IM-E15 (#7)](https://github.com/niobium-nz/intelliman/issues/7) | [#32](https://github.com/niobium-nz/intelliman/issues/32), [#33](https://github.com/niobium-nz/intelliman/issues/33) |

Start with **[IM-101 (#8)](https://github.com/niobium-nz/intelliman/issues/8)**. Complete the mandatory PoC before the eight-item production MVP. Reliability, AI, administration and operational improvements remain separate increments.

## M0 - Core feasibility and inputs

Record actual child evidence and the scoped outcome in IM-104. A No-Go does not authorize MVP implementation or release.

| Issue | Development outcome | Required dependencies |
| --- | --- | --- |
| [IM-101 (#8)](https://github.com/niobium-nz/intelliman/issues/8) | Confirm deployment inputs and scaffold the intelliman solution | None |
| [IM-102 (#9)](https://github.com/niobium-nz/intelliman/issues/9) | Prove Azure-owned WAHA authentication and scale-to-zero persistence | [IM-101 (#8)](https://github.com/niobium-nz/intelliman/issues/8) |
| [IM-103 (#10)](https://github.com/niobium-nz/intelliman/issues/10) | Prove Basic queues, independent cloud roles and Facebook-only capture | [IM-101 (#8)](https://github.com/niobium-nz/intelliman/issues/8) |
| [IM-104 (#11)](https://github.com/niobium-nz/intelliman/issues/11) | Accept the core PoC and freeze the functional MVP baseline | [IM-102 (#9)](https://github.com/niobium-nz/intelliman/issues/9), [IM-103 (#10)](https://github.com/niobium-nz/intelliman/issues/10) |

## M1 - Small production MVP

Record actual child evidence and the scoped outcome in IM-112.

| Issue | Development outcome | Required dependencies |
| --- | --- | --- |
| [IM-105 (#12)](https://github.com/niobium-nz/intelliman/issues/12) | Add the minimum shared Dapr queue adapter | [IM-104 (#11)](https://github.com/niobium-nz/intelliman/issues/11) |
| [IM-106 (#13)](https://github.com/niobium-nz/intelliman/issues/13) | Add the minimum shared WAHA session and posting client | [IM-104 (#11)](https://github.com/niobium-nz/intelliman/issues/11) |
| [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14) | Compose source-neutral contracts, Table/Blob storage and host profiles | [IM-104 (#11)](https://github.com/niobium-nz/intelliman/issues/11), [IM-105 (#12)](https://github.com/niobium-nz/intelliman/issues/12), [IM-106 (#13)](https://github.com/niobium-nz/intelliman/issues/13) |
| [IM-108 (#15)](https://github.com/niobium-nz/intelliman/issues/15) | Capture live WhatsApp text and images on the optional edge watcher | [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14) |
| [IM-109 (#16)](https://github.com/niobium-nz/intelliman/issues/16) | Poll Page-authored posts from configured public Facebook Pages | [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14) |
| [IM-110 (#17)](https://github.com/niobium-nz/intelliman/issues/17) | Post original content using the Azure-owned WhatsApp sender | [IM-105 (#12)](https://github.com/niobium-nz/intelliman/issues/12), [IM-106 (#13)](https://github.com/niobium-nz/intelliman/issues/13), [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14) |
| [IM-111 (#18)](https://github.com/niobium-nz/intelliman/issues/18) | Deploy the small Basic-tier topology with Niobium TEST/PROD conventions | [IM-107 (#14)](https://github.com/niobium-nz/intelliman/issues/14) |
| [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19) | Verify the functional MVP and release the first production pilot | [IM-108 (#15)](https://github.com/niobium-nz/intelliman/issues/15), [IM-109 (#16)](https://github.com/niobium-nz/intelliman/issues/16), [IM-110 (#17)](https://github.com/niobium-nz/intelliman/issues/17), [IM-111 (#18)](https://github.com/niobium-nz/intelliman/issues/18) |

## M2 - Reliability and recovery after MVP

Each child may release after its own dependencies/evidence; close the epic after all selected child outcomes are recorded.

| Issue | Development outcome | Required dependencies |
| --- | --- | --- |
| [IM-113 (#20)](https://github.com/niobium-nz/intelliman/issues/20) | Add cloud persistence and outboxes for reliable handoffs | [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19) |
| [IM-114 (#21)](https://github.com/niobium-nz/intelliman/issues/21) | Add per-target delivery records and bounded uncertain-send recovery | [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-113 (#20)](https://github.com/niobium-nz/intelliman/issues/20) |
| [IM-115 (#22)](https://github.com/niobium-nz/intelliman/issues/22) | Add source history reconciliation and outage-gap reporting | [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-113 (#20)](https://github.com/niobium-nz/intelliman/issues/20) |
| [IM-116 (#23)](https://github.com/niobium-nz/intelliman/issues/23) | Add bounded retries and explicit Basic-tier dead-letter handling | [IM-113 (#20)](https://github.com/niobium-nz/intelliman/issues/20), [IM-114 (#21)](https://github.com/niobium-nz/intelliman/issues/21) |
| [IM-117 (#24)](https://github.com/niobium-nz/intelliman/issues/24) | Schedule cloud-owned recovery independently of the edge | [IM-113 (#20)](https://github.com/niobium-nz/intelliman/issues/20), [IM-114 (#21)](https://github.com/niobium-nz/intelliman/issues/21), [IM-116 (#23)](https://github.com/niobium-nz/intelliman/issues/23) |
| [IM-118 (#25)](https://github.com/niobium-nz/intelliman/issues/25) | Add basic operator recovery status and durable session notifications | [IM-114 (#21)](https://github.com/niobium-nz/intelliman/issues/21), [IM-116 (#23)](https://github.com/niobium-nz/intelliman/issues/23), [IM-117 (#24)](https://github.com/niobium-nz/intelliman/issues/24) |

## M3 - Optional OpenAI preprocessing

Record actual child evidence and the scoped outcome in IM-121.

| Issue | Development outcome | Required dependencies |
| --- | --- | --- |
| [IM-119 (#26)](https://github.com/niobium-nz/intelliman/issues/26) | Prepare the shared Niobium AI adapter for controlled rewriting | [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19) |
| [IM-120 (#27)](https://github.com/niobium-nz/intelliman/issues/27) | Add the separately hosted preprocessor and versioned rewrite output | [IM-113 (#20)](https://github.com/niobium-nz/intelliman/issues/20), [IM-119 (#26)](https://github.com/niobium-nz/intelliman/issues/26) |
| [IM-121 (#28)](https://github.com/niobium-nz/intelliman/issues/28) | Verify and release optional AI preprocessing | [IM-120 (#27)](https://github.com/niobium-nz/intelliman/issues/27) |

## M4 - Group administration

Record actual child evidence and the scoped outcome in IM-124.

| Issue | Development outcome | Required dependencies |
| --- | --- | --- |
| [IM-122 (#29)](https://github.com/niobium-nz/intelliman/issues/29) | Extend the shared WAHA client for group queries and administration | [IM-106 (#13)](https://github.com/niobium-nz/intelliman/issues/13), [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19) |
| [IM-123 (#30)](https://github.com/niobium-nz/intelliman/issues/30) | Add authorized group queries and audited membership commands | [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19), [IM-122 (#29)](https://github.com/niobium-nz/intelliman/issues/29) |
| [IM-124 (#31)](https://github.com/niobium-nz/intelliman/issues/31) | Verify and release group administration | [IM-123 (#30)](https://github.com/niobium-nz/intelliman/issues/30) |

## M5 - Operational improvements

Each child may release after its own dependencies/evidence; close the epic after all selected child outcomes are recorded.

| Issue | Development outcome | Required dependencies |
| --- | --- | --- |
| [IM-125 (#32)](https://github.com/niobium-nz/intelliman/issues/32) | Add an operator dashboard for source, delivery and session inspection | [IM-118 (#25)](https://github.com/niobium-nz/intelliman/issues/25) |
| [IM-126 (#33)](https://github.com/niobium-nz/intelliman/issues/33) | Measure capacity and establish lifecycle operations for the deployed relay | [IM-112 (#19)](https://github.com/niobium-nz/intelliman/issues/19) |

## Records

- [Complete feature plan](../05_Feature_Development_Plan.md)
- [Actual issue mapping](issue_map.json)
- [Complete issue catalogue](intelliman_issue_catalogue.json)
- [Sortable issue inventory](intelliman_issue_inventory.csv)
- [Tracking maintenance guide](CREATION_GUIDE.md)
