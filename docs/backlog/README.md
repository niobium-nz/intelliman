# intelliman development backlog

Version 0.4 | 14 December 2026, New Zealand

All **32 tracking issues** have been created and verified in **niobium-nz/intelliman**: 26 work items and six epics. IM-105..112 are the eight-item Production MVP after the four-item mandatory PoC. Shared framework/AI implementation repositories remain explicit in the catalogue without moving their trackers.

Start with the [actual issue index](ISSUE_INDEX.md), [tracking guide](CREATION_GUIDE.md), [catalogue](intelliman_issue_catalogue.json), [inventory](intelliman_issue_inventory.csv), [feature plan](../05_Feature_Development_Plan.md) and [historical key map](RETIREMENT_MAP.md). JSON is a planning format and CSV is a review aid. After the repository migration, we matched all 32 live issue numbers and URLs by planning key and title. The former repository's issue and PR numbers do not apply here. Do not rerun issue creation for these mapped keys.

R29 permits persistent local Edge authentication and a minimal local authentication-only SQLite helper if needed. Ordinary application data stays in Azure Table/Blob; no new shared SQLite framework or offline post spool is introduced.

The generated issue bodies, checklist wording, data inventory and planning version are historical scope/traceability records. In particular, original feature-deployment or post-merge PROD language does not override the current [PR review process](../pr-approval-handoff.md), [owner decisions](../06_Decisions_and_Conversation_Context.md) or exact operational gates. Consult the live issues and [current engineering status](../development/current-engineering-status.md) for acceptance; closing an obsolete PR does not close its issue.

The two selected source types remain configurable. Facebook MVP implements one PoC-selected backend, not both. Templates/diagrams describe intended behavior; a bounded public read is not the hosting/application PoC.
