# [IM-E12] M2 - Reliability and recovery after MVP

## Outcome

Add cloud handoffs, target evidence, source reconciliation, failure handling, cloud scheduling and operator recovery.

## Tracking and implementation ownership

Track this epic and all its children in niobium-nz/intelliman. Implementation may occur in niobium-nz/intelliman; link those PRs here. Shared work does not require a new issue in another repository.

## Child work

- [ ] [IM-113](IM-113.md): Add cloud persistence and outboxes for reliable handoffs
- [ ] [IM-114](IM-114.md): Add per-target delivery records and bounded uncertain-send recovery
- [ ] [IM-115](IM-115.md): Add source history reconciliation and outage-gap reporting
- [ ] [IM-116](IM-116.md): Add bounded retries and explicit Basic-tier dead-letter handling
- [ ] [IM-117](IM-117.md): Schedule cloud-owned recovery independently of the edge
- [ ] [IM-118](IM-118.md): Add basic operator recovery status and durable session notifications

## Completion gate

Each child may release after its own dependencies/evidence; close the epic after all selected child outcomes are recorded.

## Tracking conventions

This is a normal epic tracking issue. Use its checklist and linked dependency bodies; logical phase metadata does not assert a native GitHub milestone or sub-issue relationship. Actual issue numbers/URLs are recorded after creation. Feature implementation remains planned until its evidence is attached.
