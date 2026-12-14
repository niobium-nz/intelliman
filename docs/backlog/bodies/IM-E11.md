# [IM-E11] M1 - Small production MVP

## Outcome

Release original-content forwarding with independent watcher/sender accounts and eight implementation items. Implement only the selected Facebook backend; Meta PPCA gates only the Meta route.

## Tracking and implementation ownership

Track this epic and all its children in niobium-nz/intelliman. Implementation may occur in niobium-nz/Niobium, niobium-nz/intelliman; link those PRs here. Shared work does not require a new issue in another repository.

## Child work

- [ ] [IM-105](https://github.com/niobium-nz/intelliman/issues/11): Add the minimum shared Dapr queue adapter
- [ ] [IM-106](https://github.com/niobium-nz/intelliman/issues/12): Add the minimum shared WAHA session and posting client
- [ ] [IM-107](https://github.com/niobium-nz/intelliman/issues/13): Compose source-neutral contracts, Table/Blob storage and host profiles
- [ ] [IM-108](https://github.com/niobium-nz/intelliman/issues/14): Capture live WhatsApp text and images on the optional edge watcher
- [ ] [IM-109](https://github.com/niobium-nz/intelliman/issues/15): Poll Page-authored posts from configured public Facebook Pages
- [ ] [IM-110](https://github.com/niobium-nz/intelliman/issues/16): Post original content using the Azure-owned WhatsApp sender
- [ ] [IM-111](https://github.com/niobium-nz/intelliman/issues/17): Deploy the small Basic-tier topology with Niobium TEST/PROD conventions
- [ ] [IM-112](https://github.com/niobium-nz/intelliman/issues/18): Verify the functional MVP and release the first production pilot

## Completion gate

Record actual child evidence and the scoped outcome in IM-112.

## Tracking conventions

This is a normal epic tracking issue. Use its checklist and linked dependency bodies; logical phase metadata does not assert a native GitHub milestone or sub-issue relationship. The checklist links to the actual GitHub child issues; the repository issue index records all planning-key mappings. Feature implementation remains planned until its evidence is attached.

---

Design baseline: [intelliman v0.4](https://github.com/niobium-nz/intelliman/blob/462fcd57358296b9e3a14564d55adb4e34c7c218/docs/README.md) · [design commit](https://github.com/niobium-nz/intelliman/commit/462fcd57358296b9e3a14564d55adb4e34c7c218). Implementation remains planned until acceptance evidence is recorded.

<!-- intelliman-planning-key: IM-E11 -->
