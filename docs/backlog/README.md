# intelliman development backlog

Version 0.4 | 14 December 2026, New Zealand

All **32 tracking issues** belong in **niobium-nz/intelliman**: 26 work items and six epics. IM-105..112 are the eight-item Production MVP after the four-item mandatory PoC. Shared framework/AI implementation repositories remain explicit in the catalogue without moving their trackers.

Start with the [creation guide](CREATION_GUIDE.md), [catalogue](intelliman_issue_catalogue.json), [inventory](intelliman_issue_inventory.csv), [feature plan](../05_Feature_Development_Plan.md) and [historical key map](RETIREMENT_MAP.md). JSON is a planning format and CSV is a review aid. Actual GitHub numbers/URLs must come from creation receipts; none is inferred from an IM key.

R29 permits persistent local Edge authentication and a minimal local authentication-only SQLite helper if needed. Ordinary application data stays in Azure Table/Blob; no new shared SQLite framework or offline post spool is introduced.

The two selected source types remain configurable. Facebook MVP implements one PoC-selected backend, not both. Templates/diagrams describe intended behavior; a bounded public read is not the hosting/application PoC.
