# Detailed dashboard status and paused same-job resume: actual isolated TEST acceptance

> **Historical record.** [Read scoped status and use private recovery controls](private-dashboard-runtime.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

24 December 2026 UTC. The earlier actual #31 status/pause receipt `fd7b4e314cd0b62f2d8e250fa059ac08017de066` remains valid. This run adds precise status outcome projection and mapped same-job resume against real Azure storage. No actual account, recipient, group, session change, provider, original data, public ingress, existing worker or PROD activity.

- Exact app source `82928a2a3a71c6b560dc000def56a84ad035dc77`, tree `fe42cd14c1507a7e061dcc09f67562387a1dcdbd`; runner `2bcb99c1fd3b05854fd0bc8fb5af9ded3cbadd6e`, tree `e4c50bf3d24d700c15c2549fc6027f3ed5c7c9b7`; unchanged framework `97a5384e5ebee254d0b79418cc7a8bad0aa54234`. Exact test blobs and pinned package/lock/downloader/start/build hashes in [runner receipt](dashboard-status-resume-runner.md).
- Pinned official Bicep 0.49.2 independently compiled on Mac with same template hashes as cloud: storage `1ba85c6a32a75f4d794b2bf6493221ab3614064780d48f43d53d0969da394191`; job `c0ad78235f69547bf7660396403ccfaac839bc2f679472c2c70b825614c194ae`. Official MCR immutable manifest and config hashes reverified, Linux amd64 SDK 10.0.405/ASP.NET 10.0.16. Exact TEST baseline and absent new nonce names preflight.
- Fresh disposable nonce `d2ff935d973069e1`, dedicated RG empty before deploy. Stage1 native What-if exactly 18 Create (account/services, six tables/private container, UAMI/seven child grants); Succeeded. Independent ARM readback exact OAuth-only LRS fixture store and UAMI, all seven solely child-scope grants; no broader permission or another resource. Stage2 native What-if one exact Job Create plus two already owned unchanged Ignore entries, before==after/no delta; no errors, diagnostics, potential/unrelated changes. Incremental job deployment Succeeded. Exact native readback verified immutable SDK/script and resolved runner args, one UAMI, Main lifecycle, existing TEST Consumption environment, 1 vCPU/2GiB, Manual, parallelism/completion 1, retry zero, 900s maximum, 270s live bound, no secrets/registry/volumes, zero prior executions.
- One manual start accepted at 20:51:01Z. Execution `imdashfx-d2ff935d973069e1-7clz3ms`, ARM actual start 20:51:02Z, end 20:53:06Z, terminal **Succeeded** (124 seconds), independently observed at 20:53:09Z. No repeated start or retry.

Sanitized native markers:

```text
2026-12-24T20:51:33.7040081Z Fresh official raw package hashes verified: 141.
2026-12-24T20:52:51.8754139Z Test run summary: Passed! (5 total, 5 succeeded, 0 failed, 0 skipped, 973ms)
2026-12-24T20:52:51.9000602Z Exact hash-verified dashboard fixture source graph and 5 offline checks verified.
2026-12-24T20:53:00.8364216Z Test run summary: Passed! (1 total, 1 succeeded, 0 failed, 0 skipped, 8.694s)
2026-12-24T20:53:00.8584040Z PASS native fictional dashboard detailed status and paused same-job resume audit (exact one selected test).
```

All five actual builds (package-free downloader, 3 framework projects, app/test) 0 warnings and 0 errors. Exact fresh raw 141 packages, 11 lock hashes, audit retained. The selected live test filter requires minimum1 and matches exactly one method; the PASS follows successful live test execution.

## Assertions proved

Physical rows independently seeded/read with actual Azure Table/Blob SDK, using the disposable scope-only managed identity and scoped fixture table factory. In addition to the previous #31 status/physical ETag/pause assertions:

- Six real selected jobs: all provider-accepted targets (2 completed), pending with one completed sibling (1 completed), action-required from three exact legacy known-before-submit refusals (1 completed), explicit uncertain (1 completed/1 uncertain), expired claim (1 completed/1 uncertain), active in-flight (1 completed/1 in-flight). Every case 2 total targets, zero unknown, per-target state and accepted operation count correct, selected target identity exact, physical target ETags unchanged. Unknown/missing state and bounded listings remain distinct. Completed here denotes provider acceptance, not recipient-side delivery.
- Existing mapped private same-job resume: wrong bearer 401, missing confirmation 400, foreign source 409, zero added storage factory calls for denied requests. Valid explicit request on fictional pending target with paused gate returns Retryable, accepted operations zero; exact duplicate is idempotent; changed reason conflicts. Physical SDK gate read remains paused, version 2, ETag changed once for new action; exact actor/action ID/same original job and target/plan digest/ResumeJob kind/version2 audit; no new replay ID. Physical partition contains precisely three rows (gate, pause audit, resume audit), no permits. Target ETag unchanged; two total expected gate mutations (pause+resume audit), zero calls to provider/history guard. No queue, send, fake acceptance of actual delivery, gate resume or real session change.
- Five local/native bootstrap offline checks include strengthened mapped replay authorization/duplicate audit/confirmation with synthetic accepted transport and mapped paused resume synthetic SDK regression. Existing actual #24 Table gate/replay permit and notice receipts and #22 Phase B repair evidence remain distinct; this fixture adds no replay execution table and does not claim actual replay custody or live account/session/notification delivery.

## Cleanup

Guard confirmed exact owned group, one exact terminal execution, seven child role IDs, private container/six tables, expected resources only. Removed exact Job and verified absent; removed each precise role assignment, independently enumerated residual new principal grants = 0; removed exact storage and UAMI; independent resource list empty before revalidated group tags and deletion of owned empty RG. Final exact all 19 group-scoped resources plus RG absent (20); no residual grants. Existing TEST five apps still Stopped, both original queues all management counts zero, ACA Succeeded Consumption exact projected before == after. No original data-plane reads or changes; no broad deletion, no credential retrieval. Private raw ARM and console retained separately. No recurring resource remains. Billed cost not measured.
