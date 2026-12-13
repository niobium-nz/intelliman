# intelliman planning-key history

Version 0.4 | 14 December 2026, New Zealand

All active tracking belongs to niobium-nz/intelliman. Historical keys below are planning identifiers, not GitHub issue numbers and not completed features. The v0.2 backlog was reduced to 26 work items; v0.4 renames the active v0.3 keys to IM without adding items.

## v0.3 to v0.4 key rename

| Historical key | Active key | Meaning |
| --- | --- | --- |
| MR-101 | IM-101 | Renamed planning key; no completion implied |
| MR-102 | IM-102 | Renamed planning key; no completion implied |
| MR-103 | IM-103 | Renamed planning key; no completion implied |
| MR-104 | IM-104 | Renamed planning key; no completion implied |
| MR-105 | IM-105 | Renamed planning key; no completion implied |
| MR-106 | IM-106 | Renamed planning key; no completion implied |
| MR-107 | IM-107 | Renamed planning key; no completion implied |
| MR-108 | IM-108 | Renamed planning key; no completion implied |
| MR-109 | IM-109 | Renamed planning key; no completion implied |
| MR-110 | IM-110 | Renamed planning key; no completion implied |
| MR-111 | IM-111 | Renamed planning key; no completion implied |
| MR-112 | IM-112 | Renamed planning key; no completion implied |
| MR-113 | IM-113 | Renamed planning key; no completion implied |
| MR-114 | IM-114 | Renamed planning key; no completion implied |
| MR-115 | IM-115 | Renamed planning key; no completion implied |
| MR-116 | IM-116 | Renamed planning key; no completion implied |
| MR-117 | IM-117 | Renamed planning key; no completion implied |
| MR-118 | IM-118 | Renamed planning key; no completion implied |
| MR-119 | IM-119 | Renamed planning key; no completion implied |
| MR-120 | IM-120 | Renamed planning key; no completion implied |
| MR-121 | IM-121 | Renamed planning key; no completion implied |
| MR-122 | IM-122 | Renamed planning key; no completion implied |
| MR-123 | IM-123 | Renamed planning key; no completion implied |
| MR-124 | IM-124 | Renamed planning key; no completion implied |
| MR-125 | IM-125 | Renamed planning key; no completion implied |
| MR-126 | IM-126 | Renamed planning key; no completion implied |
| MR-E10 | IM-E10 | Renamed planning key; no completion implied |
| MR-E11 | IM-E11 | Renamed planning key; no completion implied |
| MR-E12 | IM-E12 | Renamed planning key; no completion implied |
| MR-E13 | IM-E13 | Renamed planning key; no completion implied |
| MR-E14 | IM-E14 | Renamed planning key; no completion implied |
| MR-E15 | IM-E15 | Renamed planning key; no completion implied |

## v0.2 retirement and supersession

| Historical key | Disposition | Active keys | Reason |
| --- | --- | --- | --- |
| MR-001 | Replaced | IM-101 | Inputs and the smaller release boundary. |
| MR-002 | Merged | IM-101 | Package restore and scaffold use the documented Niobium process. |
| MR-003 | Replaced | IM-102, IM-103 | Bounded hosting, transport and source-access proofs. |
| MR-004 | Split | IM-102, IM-108, IM-115 | Pairing/live capture now; history reconciliation is later. |
| MR-005 | Split | IM-103, IM-105, IM-111, IM-116 | Basic/Dapr normal envelopes now; advanced malformed/DLQ handling later. |
| MR-006 | Deferred | IM-114 | Partial-fanout and uncertain-send recovery no longer gate MVP. |
| MR-007 | Removed and reframed | IM-113, IM-115 | Azure-independent local buffering is removed. Later cloud intents/history recovery cannot guarantee offline capture. |
| MR-008 | Replaced | IM-104 | New F01-F08 feasibility decision. |
| MR-009 | Merged conditionally | IM-102, IM-104 | WEBJS is considered inside the bounded PoC only for a demonstrated NOWEB blocker. |
| MR-010 | Split | IM-105, IM-116 | Minimal normal Dapr integration now; raw-envelope quarantine/recovery later if needed. |
| MR-011 | Retired | None | General local SQLite repositories remain retired. R29 permits only a minimal Edge-local authentication helper if necessary, without a Niobium SQLite extension. |
| MR-012 | Retired and replaced | IM-107 | The new local durable-file package is removed; existing Blob/IFileService handles application media. |
| MR-013 | Split | IM-106, IM-115, IM-122 | Minimal sessions/messages client now; history and administration later. |
| MR-014 | Split | IM-107, IM-114, IM-120 | Roles/contracts now; immutable delivery/result workflows when their feature is introduced. |
| MR-015 | Reframed | IM-108, IM-113 | Live capture uses Azure state, with cloud handoff hardening later; no local source inbox. |
| MR-016 | Split | IM-107, IM-108, IM-109, IM-113 | Normal Blob/publication path now; cloud outbox later. |
| MR-017 | Deferred | IM-115 | Source reconciliation belongs after MVP. |
| MR-018 | Removed and reframed | IM-110, IM-114, IM-118 | The edge sending gateway is removed. Azure owns sending; evidence and pause/recovery controls arrive later. |
| MR-019 | Split | IM-106, IM-108, IM-110, IM-118 | Each WhatsApp-owning host has protected QR/status; notification/advanced operations later. |
| MR-020 | Replaced | IM-111 | Basic and one dispatchpostcommand queue per environment replace the old multi-queue Standard design. |
| MR-021 | Deferred | IM-114 | Per-target manifests/claims are not MVP work. |
| MR-022 | Split | IM-110, IM-114, IM-116 | Straightforward multi-group send now; target progress, retries and continuations later. |
| MR-023 | Deferred and redesigned | IM-113, IM-116, IM-117 | Cloud-owned persistence, failures and cron replace edge recovery commands and native forwarding. |
| MR-024 | Deferred | IM-118 | Durable email and advanced recovery controls are removed from MVP. |
| MR-025 | Reduced and deferred | IM-111, IM-126 | Basic Podman/cloud deployment now; lifecycle operations later; application SQLite backup is removed. |
| MR-026 | Reduced and split | IM-111, IM-118, IM-125, IM-126 | Baseline service defaults/security now; custom alerts, dashboard and measured tuning later. |
| MR-027 | Merged | IM-101, IM-111, IM-112 | Existing Niobium build/review/promotion process applies to the small release. |
| MR-028 | Replaced | IM-112 | Normal-path acceptance replaces the former 19-case reliability-heavy MVP gate. |
| MR-029 | Merged | IM-112 | One scoped functional production pilot. |
| MR-030 | Replaced | IM-119 | AI suitability fixes remain outside the Direct MVP. |
| MR-031 | Replaced | IM-120 | Explicit separate Preprocessor ACA and typed queue. |
| MR-032 | Merged | IM-120 | Typed rewriting and saved output within the AI feature. |
| MR-033 | Split | IM-113, IM-120 | Shared cloud handoff behavior plus saved AI result flow. |
| MR-034 | Replaced | IM-121 | AI-specific acceptance and Direct regression. |
| MR-035 | Merged | IM-121 | Scoped AI production release. |
| MR-036 | Replaced | IM-122 | Shared provider group administration mechanics. |
| MR-037 | Merged | IM-123 | Authorized group read workflow. |
| MR-038 | Merged | IM-123 | Scoped audited group mutations. |
| MR-039 | Split | IM-101, IM-123, IM-124 | Manual administrator inventory now; protections/visibility with administration. |
| MR-040 | Merged | IM-124 | Actual group administration acceptance. |
| MR-041 | Merged | IM-124 | Scoped administration production release. |
| MR-042 | Replaced | IM-125 | Advanced operator view remains later. |
| MR-043 | Merged | IM-126 | Measured capacity and cost work. |
| MR-044 | Merged | IM-126 | Retention/lifecycle operations respect enabled persisted state. |
| MR-045 | Merged | IM-126 | Upgrade/session/lifecycle verification follows enabled features. |

## Earlier epic mapping

- MR-E00 -> IM-E10
- MR-E01 -> IM-E11, IM-E12
- MR-E02 -> IM-E13
- MR-E03 -> IM-E14
- MR-E04 -> IM-E15
