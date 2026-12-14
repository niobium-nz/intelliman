# [IM-E12] M2 - Reliability and recovery after MVP

## Outcome

Add cloud handoffs, target evidence, source reconciliation, failure handling, cloud scheduling and operator recovery.

## Tracking and implementation ownership

Track this epic and all its children in niobium-nz/intelliman. Implementation may occur in niobium-nz/intelliman; link those PRs here. Shared work does not require a new issue in another repository.

## Child work

- [ ] [IM-113](https://github.com/niobium-nz/intelliman/issues/19): Add cloud persistence and outboxes for reliable handoffs
- [ ] [IM-114](https://github.com/niobium-nz/intelliman/issues/20): Add per-target delivery records and bounded uncertain-send recovery
- [ ] [IM-115](https://github.com/niobium-nz/intelliman/issues/21): Add source history reconciliation and outage-gap reporting
- [ ] [IM-116](https://github.com/niobium-nz/intelliman/issues/22): Add bounded retries and explicit Basic-tier dead-letter handling
- [ ] [IM-117](https://github.com/niobium-nz/intelliman/issues/23): Schedule cloud-owned recovery independently of the edge
- [ ] [IM-118](https://github.com/niobium-nz/intelliman/issues/24): Add basic operator recovery status and durable session notifications

## Completion gate

Each child may release after its own dependencies/evidence; close the epic after all selected child outcomes are recorded.

## Tracking conventions

This is a normal epic tracking issue. Use its checklist and linked dependency bodies; logical phase metadata does not assert a native GitHub milestone or sub-issue relationship. The checklist links to the actual GitHub child issues; the repository issue index records all planning-key mappings. Feature implementation remains planned until its evidence is attached.

---

Design baseline: [intelliman v0.4](https://github.com/niobium-nz/intelliman/blob/462fcd57358296b9e3a14564d55adb4e34c7c218/docs/README.md) · [design commit](https://github.com/niobium-nz/intelliman/commit/462fcd57358296b9e3a14564d55adb4e34c7c218). Implementation remains planned until acceptance evidence is recorded.

<!-- intelliman-planning-key: IM-E12 -->
