# #26 actual isolated preprocessing custody receipt

> **Historical fixture.** See the [fixture guide](../../../../docs/development/native-test-fixture-workflow.md) and [parity requirements](../../../../docs/development/environment-parity-audit.md) for current scope. Preserve the original receipt and avoid replaying its operations.

2026-12-24 UTC; source-only TEST fixture acceptance, not product release or issue closure.

- Exact fixture source `98a56b0ebbae2a4775deabe4314bb3c6357fb493`, model commit `3e0404e4e077648c978f3e55bf32cce9df0f6f54`, prior management runbook `751f04aa5dfaefeff1289f3bfa24af244de3aff1`.
- Product base `96a874c400b8fa73bfa48b38a3edc82a1ec9564b`, Niobium `97a5384e5ebee254d0b79418cc7a8bad0aa54234`, Niobium.AI `76fd9c55d0b32d8dc4a0f589310abf05c70b8b16`. Actual job used those exact Git pins and verified 340 source-file hashes and 236 raw public package hashes with fresh flat feed/cache, offline self-test then real compilation. Actual stage success necessarily followed bootstrap checks.
- Exact compiled model SHA256 `8272bd851aeb10590fa7affaab3d7b9f9000e86fbd9efbab728e2a68e551f41f` and startup `021dad6284d87b119b6d6c2353f236739e55385918b35238f5eab52a542b593f`; Bicep 0.49.2. Fresh official MCR manifest digest `cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17`, config digest `e57cb344eee8f79f4c10201e8cc50651ab7877d1986378c200127e07ca30b229`, verified Linux amd64 SDK10.0.405. Dapr archive and extracted v1.19.3 binary verified by bootstrap against frozen hashes.
- Preflight: all five providers registered; ACA Consumption 0/100 cores, two existing westus2 Basic-region namespaces, storage aggregate UsedCapacity 291854 bytes, StorageV2 Standard_LRS shared key disabled. Original baseline 22 resources and 22 grants, five stopped apps, two empty queues, seven jobs. Actual native FullResourcePayloads What-if: 25 Create/22 Ignore, no other changes, exact six built-in role IDs/action definitions. Pre-create exact 25 absent, child-only role tuples and independently enumerated grants no namespace residue.
- One deployment from exact compiled model at 20:33:24, Succeeded. Prestart readback: exact 11 resource config/identity/manifest and 14 child role assignments, effective/all/group/inherited 3/6/5, two empty new queues, zero previous executions, no original baseline change. Three fixture UAMIs attached to one trusted job; no extra role or identity.
- One manual start accepted 20:35:47, execution start 20:35:48, terminal **Succeeded 20:37:53 (125 seconds)**, one replica, zero retry. Fixture name `im126-1172e50c65dfb2eb`, one execution suffix `c2ffcgi`. No public package/image publication or real provider, recipient, account, route, sender, WAHA, or original-data call. No other job started. 1200s manual job cap, 4m actual harness cap; console shows runtime stages at 20:37:44–20:37:49.
- Actual direct SDK evidence below is separately read through scoped fixture Dispatcher identity from actual nonce Tables/Blob/queues after product writes; independent administrative ARM verification confirms exact resource/role/queue counters, not administrator data-plane read. Two input row/blob records, one rewrite row/blob, one dispatch row/blob. Exact preserved invalid original DLQ; known-before-send fault and restart virtual lease recovery, duplicate no rewrite, typed custody and tamper rejection. Final native queue counters input DLQ1 with all four other counters zero, output all five zero; exactly one successful execution/replica. 
- Cleanup: independent final ARM snapshot and scope/foreign role/queue checks passed. 25 explicit resource/role deletions, all exit status 0; all 25 individually absent and zero residual assignments for all three fixture principals at **20:42:08 UTC**. Original exact baseline projections unchanged, same StorageV2/Basic/ACA, five stopped apps, two empty original queues, 22 resources, 22 role grants, seven jobs. Private Mac management scratch removed on completion; no raw identifiers/records/credentials exported or retained publicly. Existing local sign-in unchanged.
- Management collector and verifier now accommodate actual precise ARM 404 shapes: `ContainerNotFound` on the exact container; `ParentResourceNotFound` on a queue-child role only after exact namespace absence and exact-parent confirmation plus full assignment enumeration proving no related grant; no authorization failures accepted. Source fixture/model unchanged. Actual collector and verifier passed native prestart, final and cleanup; source-only verifier self-test passed.

## Sanitized exact console evidence
```
PASS offline actual Host DI/typed callback and worker against in-memory custody; crossed pair denied and duplicate idempotent
STAGE exact fixture identity and scope verified
STAGE empty isolated storage/queues and both Dapr publishers ready
STAGE original input/blob persisted and typed Dapr handoff confirmed
STAGE actual callback persisted rewrite/outbox, duplicate idempotent, invalid result retained in DLQ
STAGE restarted host recovered exactly one durable next-hop publication
EVIDENCE inputs=2 rewrite=1 dispatch=1 blobs=4 preprocessCompleted=2 preprocessDLQ=1 dispatchCompleted=1 dispatchDLQ=0 modelCalls=2 valid=1 invalid=1 publisherAttempts=2 actualNextHopPublishes=1 duplicateNoRewrite=true beforeSendFailureRecovered=true exactDispatcherCustody=true
PASS isolated actual Basic/Dapr preprocess-to-dispatch custody; scripted typed model only; no provider or sender
```

## Observed private receipt digests
These are one-time integrity fingerprints of observed private snapshots, not public raw snapshot files. Only sanitized console and this receipt are kept remotely.

```
baseline.json 0075febfe91d73b3f22a9e32569500ff48ec2ea913c1660ab43b7e9a1a083f82
whatif.json e71899cd6bca60af1fb88490d769649c5364fa7f2f8201222039a0fdc324308b
precreate-absence.json a880f26726782cf8a2d65df57faec465c2a2521122426b6dbbb8db7dd1aaa0f4
deployment.json 6bbe74e734a03d71228d564e623ab4def2627d4f895a29a3572a55e39efe8a5f
before.json 31ba0ee82cd5ea19c48d88c69b461c58a1c4f0af1727d5e13b5488a6d58cbe4f
after.json c5b8a4937474e54891cc00c6e15e3ae5020227d49a0fc7cdb332de1c4e6e991b
cleanup.json 81027d4b84847cc5f447cf57211345d36e68df7b808ed81fd11fea7f7df34a39
console-sanitized.txt d9db8ef045e4f514d54622f40a2d6f1bed22b1d70859c12b42c0c4ad07f545e4
cleanup-results.txt 4c5ef9866cf762f6897999ee938869e515344604266997e9f9337369266ef0c4
```

Absence distribution: 8 ResourceNotFound, 1 ContainerNotFound, 6 ParentResourceNotFound (two queues and four queue grants, independently verified exact parent and no assignment residue), 10 RoleAssignmentNotFound. All 25 deletion receipts exit zero.

## Acceptance boundary
PASS real Basic/Dapr publish + native broker PeekLock and settlement, real product PreprocessorHost/typed callback and persistence, real Table ETags/Blob custody, actual restarted host conditional outbox/duplicate and invalid result, real scoped SDK readback and exact typed Dispatcher custody with scripted fictional model. This proves the isolated data-plane role assignments, **not** distinct separately deployed ACA processes, actual managed Dapr receive/KEDA queue scaling/cron execution, live Direct bypass, media-bearing actual custody, released product runtime, or real OpenAI provider quality. Keep #26 open against remaining acceptance criteria. The fixture has been removed. No live send/provider/release authorized or performed.
