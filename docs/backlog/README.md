# intelliman development backlog

**Current owner correction:** [independent monitor and sender](../development/independent-roles.md). Live #17/#18/#215/#175 now track independent-source and sender-specific acceptance. #220 was superseded/not planned (not accepted). Original generated catalogue and issue body records below remain historical; later neutral durable recovery stays separately owned and tested.

<a id="rule-planning"></a>

<!-- rule:planning -->
Match the planning key to its GitHub issue and inspect live status. Preserve all 29 original requirements and the 32 issue mappings. Use dated implementation and verification evidence for each later increment. IM-111 tracks deployment and IM-112 tracks the pilot. Source and synthetic proofs alone cannot close either. Use neutral issue references in partial work.
<!-- /rule -->

Version 0.4 | 14 December 2026, New Zealand

All **32 tracking issues** have been created and verified in **niobium-nz/intelliman**: 26 work items and six epics. IM-105..112 are the eight-item Production MVP after the four-item mandatory PoC. Shared framework/AI implementation repositories remain explicit in the catalogue without moving their trackers.

Start with the [actual issue index](ISSUE_INDEX.md), [tracking guide](CREATION_GUIDE.md), [catalogue](intelliman_issue_catalogue.json), [inventory](intelliman_issue_inventory.csv), [feature plan](../05_Feature_Development_Plan.md) and [historical key map](RETIREMENT_MAP.md). JSON is a planning format and CSV is a review aid. After the repository migration, we matched all 32 live issue numbers and URLs by planning key and title. The former repository's issue and PR numbers do not apply here. Do not rerun issue creation for these mapped keys.

R29 permits persistent local Edge authentication and a minimal local authentication-only SQLite helper if needed. Ordinary application data stays in Azure Table/Blob; no new shared SQLite framework or offline post spool is introduced.

The generated issue bodies, checklist wording, data inventory and planning version are historical scope/traceability records. In particular, original feature-deployment or post-merge PROD language does not override the current [PR review process](../pr-approval-handoff.md), [owner decisions](../06_Decisions_and_Conversation_Context.md) or exact operational gates. Consult the live issues and [current engineering status](../development/current-engineering-status.md) for acceptance; closing an obsolete PR does not close its issue.

The two selected source types remain configurable. Facebook MVP implements one PoC-selected backend, not both. Templates/diagrams describe intended behavior; a bounded public read is not the hosting/application PoC.

## Original issue bodies

Use the following snapshots for original scope and traceability. For acceptance use each linked tracker.

| Original scope | Live tracker |
| --- | --- |
| [M0 - Core feasibility and inputs](bodies/IM-E10.md) | [IM-E10 (#1)](https://github.com/niobium-nz/intelliman/issues/1) |
| [M1 - Small production MVP](bodies/IM-E11.md) | [IM-E11 (#2)](https://github.com/niobium-nz/intelliman/issues/2) |
| [M2 - Reliability and recovery after MVP](bodies/IM-E12.md) | [IM-E12 (#3)](https://github.com/niobium-nz/intelliman/issues/3) |
| [M3 - Optional OpenAI preprocessing](bodies/IM-E13.md) | [IM-E13 (#4)](https://github.com/niobium-nz/intelliman/issues/4) |
| [M4 - Group administration](bodies/IM-E14.md) | [IM-E14 (#5)](https://github.com/niobium-nz/intelliman/issues/5) |
| [M5 - Operational improvements](bodies/IM-E15.md) | [IM-E15 (#6)](https://github.com/niobium-nz/intelliman/issues/6) |
| [Confirm deployment inputs and scaffold the intelliman solution](bodies/IM-101.md) | [IM-101 (#7)](https://github.com/niobium-nz/intelliman/issues/7) |
| [Prove Azure-owned WAHA authentication and scale-to-zero persistence](bodies/IM-102.md) | [IM-102 (#8)](https://github.com/niobium-nz/intelliman/issues/8) |
| [Prove Basic queues, independent cloud roles and Facebook-only capture](bodies/IM-103.md) | [IM-103 (#9)](https://github.com/niobium-nz/intelliman/issues/9) |
| [Accept the core PoC and freeze the functional MVP baseline](bodies/IM-104.md) | [IM-104 (#10)](https://github.com/niobium-nz/intelliman/issues/10) |
| [Add the minimum shared Dapr queue adapter](bodies/IM-105.md) | [IM-105 (#11)](https://github.com/niobium-nz/intelliman/issues/11) |
| [Add the minimum shared WAHA session and posting client](bodies/IM-106.md) | [IM-106 (#12)](https://github.com/niobium-nz/intelliman/issues/12) |
| [Compose source-neutral contracts, Table/Blob storage and host profiles](bodies/IM-107.md) | [IM-107 (#13)](https://github.com/niobium-nz/intelliman/issues/13) |
| [Capture live WhatsApp text and images on the optional edge watcher](bodies/IM-108.md) | [IM-108 (#14)](https://github.com/niobium-nz/intelliman/issues/14) |
| [Poll Page-authored posts from configured public Facebook Pages](bodies/IM-109.md) | [IM-109 (#15)](https://github.com/niobium-nz/intelliman/issues/15) |
| [Post original content using the Azure-owned WhatsApp sender](bodies/IM-110.md) | [IM-110 (#16)](https://github.com/niobium-nz/intelliman/issues/16) |
| [Deploy the small Basic-tier topology with Niobium TEST/PROD conventions](bodies/IM-111.md) | [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17) |
| [Verify the functional MVP and release the first production pilot](bodies/IM-112.md) | [IM-112 (#18)](https://github.com/niobium-nz/intelliman/issues/18) |
| [Add cloud persistence and outboxes for reliable handoffs](bodies/IM-113.md) | [IM-113 (#19)](https://github.com/niobium-nz/intelliman/issues/19) |
| [Add per-target delivery records and bounded uncertain-send recovery](bodies/IM-114.md) | [IM-114 (#20)](https://github.com/niobium-nz/intelliman/issues/20) |
| [Add source history reconciliation and outage-gap reporting](bodies/IM-115.md) | [IM-115 (#21)](https://github.com/niobium-nz/intelliman/issues/21) |
| [Add bounded retries and explicit Basic-tier dead-letter handling](bodies/IM-116.md) | [IM-116 (#22)](https://github.com/niobium-nz/intelliman/issues/22) |
| [Schedule cloud-owned recovery independently of the edge](bodies/IM-117.md) | [IM-117 (#23)](https://github.com/niobium-nz/intelliman/issues/23) |
| [Add basic operator recovery status and durable session notifications](bodies/IM-118.md) | [IM-118 (#24)](https://github.com/niobium-nz/intelliman/issues/24) |
| [Prepare the shared Niobium AI adapter for controlled rewriting](bodies/IM-119.md) | [IM-119 (#25)](https://github.com/niobium-nz/intelliman/issues/25) |
| [Add the separately hosted preprocessor and versioned rewrite output](bodies/IM-120.md) | [IM-120 (#26)](https://github.com/niobium-nz/intelliman/issues/26) |
| [Verify and release optional AI preprocessing](bodies/IM-121.md) | [IM-121 (#27)](https://github.com/niobium-nz/intelliman/issues/27) |
| [Extend the shared WAHA client for group queries and administration](bodies/IM-122.md) | [IM-122 (#28)](https://github.com/niobium-nz/intelliman/issues/28) |
| [Add authorized group queries and audited membership commands](bodies/IM-123.md) | [IM-123 (#29)](https://github.com/niobium-nz/intelliman/issues/29) |
| [Verify and release group administration](bodies/IM-124.md) | [IM-124 (#30)](https://github.com/niobium-nz/intelliman/issues/30) |
| [Add an operator dashboard for source, delivery and session inspection](bodies/IM-125.md) | [IM-125 (#31)](https://github.com/niobium-nz/intelliman/issues/31) |
| [Measure capacity and establish lifecycle operations for the deployed relay](bodies/IM-126.md) | [IM-126 (#32)](https://github.com/niobium-nz/intelliman/issues/32) |
