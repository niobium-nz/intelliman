# Actual isolated TEST gate fixture receipt

This supersedes the historical source-only status in [README.md](README.md). One authorized synthetic TEST run, not a deployed application runtime or provider test.

- Application/harness source: `9024c608a6389debf4faf662c0d1a75be3262dde`; exact unchanged product base `8ebb2d22b2b6440baece3669dac267427ef6a693`.
- Bicep CLI 0.49.2, binary SHA256 `0ab9de90c2493f206f8281bae74f9ee2d5ed3605548dab1adf41fef185e1f7c5`; [job.bicep](job.bicep) SHA256 `012827cc901413e4c21ad0ba9247f1bf6d72e54485c0bbc91dd6755647ddb5fa`, compiled ARM JSON SHA256 `3aab93e8e807466e219dc6e352fd9b91034b5ca0e363773266438ec19924f917`. Compile using `bicep build job.bicep --outfile job.compiled.json`; embedded startup SHA256 `7c3cbaf0e52ddf80831c8d55407337edb801aa6786e701bb1345babfb2142af1`.
- Anonymously read official MCR manifest and config, raw digests `cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17` / `e57cb344eee8f79f4c10201e8cc50651ab7877d1986378c200127e07ca30b229`; Linux amd64, SDK 10.0.405.
- ADMIN preflight: existing TEST StorageV2 Standard_LRS (shared key disabled), existing ACA Consumption profile; incremental ARM What-if **4 Create, 22 Ignore, zero Modify/Delete**. All four exact selected IDs absent before deployment. Confirmed one new Table, UAMI, table-scoped Storage Table Data Contributor assignment, Manual job. Independent ARM deployment and scope/configuration readback succeeded; new principal had exactly one effective fixture-table assignment, no inherited/broader grant; no executions before start. Existing five apps remained stopped, both original queues all counts zero.
- One execution `im124-2bf68b6e1312dc40-5w6664d`: 2026-12-24T17:40:17+00:00 to 2026-12-24T17:41:26+00:00, terminal **Succeeded**, one replica, 69 seconds. No execution override or retry. Exact fresh feed, source, offline self-test and real build were checked by the pinned script. The real Azure Table SDK performed actual gate and audit/permit transactions; direct physical Table SDK readback (outside the store adapter) used the same dedicated fixture-only UAMI. This is not an independently authenticated administrator-side data read (administrator did not hold a Table data role, and none was added).

## Sanitized actual console

```text
2026-12-24T17:41:11.5139698Z stdout F   Restored /tmp/im124/build/GateFixture.csproj (in 757 ms).
2026-12-24T17:41:16.9970270Z stdout F Build succeeded.
2026-12-24T17:41:16.9975240Z stdout F     0 Warning(s)
2026-12-24T17:41:16.9975375Z stdout F     0 Error(s)
2026-12-24T17:41:17.1802627Z stdout F PASS offline self-test: fixture inputs and actual contract transitions; NO Azure calls
2026-12-24T17:41:19.4177839Z stdout F Build succeeded.
2026-12-24T17:41:19.4179395Z stdout F     0 Warning(s)
2026-12-24T17:41:19.4179444Z stdout F     0 Error(s)
2026-12-24T17:41:23.8183583Z stdout F EVIDENCE gateVersion=6 rows=7 action=4 dispatch=1 replay=1 raceWinner=pause staleAbsent=true duplicateRolledBack=true
2026-12-24T17:41:23.8188275Z stdout F PASS actual isolated Table gate/permit fixture; fictional ownership only; no dispatch
```

The fixture verified: one initial gate; initialize duplicate does not overwrite; pause and audit atomic; stale ETag fails without an orphan audit; duplicate action ID rolls back attempted gate update and prior audit is reconciled; changed reason conflicts; paused and wrong source/target grants denied; normal vs replay permits use distinct physical rows; stale original and replay custody ETags fail; competing same-ETag actual batch yields one winner. Exactly 7 physical rows and logical gate version 6. Fictional source, target and replay custody stores intentionally remain read-only in-memory. No provider, queue, dispatch, or WAHA request. Does not establish real publication/target/replay custody storage, live operator endpoint, permit consumption or actual delivery. #24's closure criterion beyond the gate transaction must be evaluated separately.

## Cleanup verified

After terminal result, exact fixture ownership/configuration and identity/principal/role readback confirmed unchanged; removed only job, exact table-scoped grant, fixture table and UAMI. Independent ARM readback returned ResourceNotFound for job/table/UAMI, RoleAssignmentNotFound for exact grant; zero residual grants for the principal. Before/after admin projections match all 22 original group resources, 5 original stopped apps, 2 original zero-count queues, storage config, ACA env config, and 7 existing jobs. No broader deletion, no new reader role, no other resource change. Administrative deployment history retained. No live resource remains from this fixture.

Configured cost bound 600 active vCPU-s / 1200 active GiB-s, actual execution 69 seconds (billing may include service overhead, transfer/logging and Table transactions; invoice not verified). No recurring workload. [ACA pricing](https://azure.microsoft.com/en-us/pricing/details/container-apps/), [Table RBAC](https://learn.microsoft.com/en-us/azure/storage/tables/assign-azure-role-data-access).
