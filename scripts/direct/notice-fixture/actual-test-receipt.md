# Actual isolated TEST session-notice Table fixture receipt

This supersedes source-only status in [README.md](README.md) and [model-proof.md](model-proof.md). One authorized synthetic TEST trial only.

- Exact source pin `f114b84fcdc578cf0ecc56ea7c374bf77f1f102f`, tree `607aad3714448a3937f1d0e34745d3d288062563`, parent maintenance rollback fix `4230490943a2eea72304812d02bc2441d739e478` (original source 8ebb2d22). Exact repaired source regression was red/green: original failed because duplicate deterministic prior maintenance intent aborted simultaneous auth transition; fixed 10/10 Core MTP tests pass. No actual provider implementation was changed.
- Bicep 0.49.2, compiled ARM SHA256 `01e4074207a37a898827a585cc82de4ed02124db2db175b4909d897efbf12149`; pinned [job model](job.bicep) and startup/source/34 raw flat public package inventories per model-proof. Independently downloaded official MCR manifest/config raw digests `cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17` and `e57cb344eee8f79f4c10201e8cc50651ab7877d1986378c200127e07ca30b229`; Linux amd64, SDK 10.0.405.
- Current TEST baseline: existing StorageV2 Standard_LRS, shared key disabled, existing ACA Consumption; original five apps stopped, both original queues all counts zero, 22 original group-scoped/descendant grants (17 storage, 4 Service Bus, 1 group), no prior fixture residual grants. Incremental What-if **4 Create, 22 Ignore, 0 Modify/Delete**, all four exact IDs confirmed absent before creation. Deployment Succeeded. Independent administrative readback verified exact table, UAMI, table-scoped role and manual job with one effective grant, no broader/inherited grant, one identity, no secrets/overrides, zero prior executions; original apps/queues unchanged.
- One execution `im124n-e6a3f9e2fc9731ad-sy2yqmt` from 2026-12-24T18:04:07+00:00 to 2026-12-24T18:05:20+00:00, **Succeeded**, 1 replica, 73 seconds. No execution override and no retry.

## Sanitized actual console

```text
2026-12-24T18:05:01.5042685Z stdout F   Restored /tmp/im124n/build/NoticeFixture.csproj (in 823 ms).
2026-12-24T18:05:07.5210484Z stdout F Build succeeded.
2026-12-24T18:05:07.5210674Z stdout F     0 Warning(s)
2026-12-24T18:05:07.5210780Z stdout F     0 Error(s)
2026-12-24T18:05:07.6330020Z stdout F PASS offline notice model self-test; NO Azure calls or provider
2026-12-24T18:05:10.3420137Z stdout F Build succeeded.
2026-12-24T18:05:10.3421110Z stdout F     0 Warning(s)
2026-12-24T18:05:10.3421272Z stdout F     0 Error(s)
2026-12-24T18:05:14.9024151Z stdout F EVIDENCE rows=9 monitors=2 notices=6 cursor=1 readerVersion=6 senderVersion=1 handedOff=2 uncertain=2 exhausted=1 ready=1 knownAttempts=2 unknownAttempts=1 maintenanceAttempts=1 revertedMaintenancePreserved=true dueIds=2 competingClaimWinners=1
2026-12-24T18:05:14.9029087Z stdout F PASS actual isolated Table notification state; fictional handoff only
```

The real Azure Table SDK probe verified actual monitor+intent same-partition transactions, deterministic duplicate/stale rollback, exact conditional claim, due query and persisted cursor across restart, two fictional role scopes, authentication-needed and verified same-account recovery, wrong/unavailable/stopped observation without inferred authentication expiry, A→B→A previously handed-off maintenance record and ETag unchanged while auth recovery committed, known pre-submit retry across restart, unknown and expired claim never blindly resubmitted, exactly one competing claim winner, previous reminder lifetime expiration and a new independent maintenance slot. Physical direct SDK readback outside the store adapter verified exact row IDs/classes, monitor/notice content, ETags, active/due fields and complete cursor: 9 rows, 2 monitors, 6 notices, 1 cursor. Synthetic handoff objects only: two HandedOff, two Uncertain, one Exhausted, one Ready. There was no provider, actual account, real email/recipient, WAHA, queue, hosted registration or actual Reader identity verification. Same dedicated Table-only UAMI for physical data readback; no separate administrator data role was granted and administrator did not read row data.

## Exact cleanup verified

After terminal success, checked exact owned four resource IDs, identity principal, role scope, job configuration/script/identity and fixture ownership unchanged. Removed only the new job, the exact table-scoped assignment, the nonce table, the UAMI. Independent ARM checks returned ResourceNotFound for job/table/UAMI and RoleAssignmentNotFound for the exact assignment; zero residual principal role assignments. Before/after normalized management projections identical: 22 original resources, 5 original stopped apps, 2 original zero-count queues, storage/ACA environment settings, 7 pre-existing jobs, and all 22 original group-scoped/descendant role grants. No actual notice table touched; no broader deletion or permission. Administrative deployment history retained. No live fixture resources remain.

Configured maximum 600 vCPU-s/1200 GiB-s for one Consumption replica; actual duration 73 seconds, plus small Table operations/log/transfer (invoice and allowance not verified). No recurring compute.

Actual storage/coordinator boundary passes. Live identity evidence, actual notification transport, real recipient receipt and production enablement remain separate acceptance questions, not claimed by this fixture.
