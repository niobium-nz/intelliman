# Exact isolated target retry policy fixture source proof

- Released baseline `3db4ce845946decd38dc04a63eb9e1cd41801ebf`, tree
  `36dced62159488f19435e6d8e19987c6330091b8`, product subtree
  `d23e184ab0896fa46b4df7c20ca63d5c6cef90ce`. Harness source pin
  `fe1a2428f06bac64fda0487d80707364163f49d3`, tree
  `3469d04c53b295a58f33b2aed8fe313745d35691`.
- SDK 10.0.405, actual normal `Server/Core/Contracts` referenced projects;
  unchanged product locks, no source or version overrides. Fresh-empty
  locked restore succeeded with sole flat source and all 89 raw package
  hashes verified both before and after restore; no HTTP cache. Raw hash
  inventory SHA256 `d8e5d9ddd5cc1ac41527fc4218a19196534ebee3287a941cc0432a40934562fb`,
  fixture lock SHA256 `984341c3858eda1d8ff82ecafbf3e40f7dfdffbc617e59765bbdcf9e5622831b`.
  Both exact offline and real build configurations passed 0 warnings/errors.
- The three public officially indexed first-wave 5.0.122 package signatures
  verified with `dotnet nuget verify --all`: Waha raw SHA256
  `4c32701e4a1842105bce849b65e93f943ca2011bc38645e26152cb86692ee136`,
  Dapr `f8afd3e1d73444d4ca5537345b966dab147221f7d3e44c77f4ba2412ee2ca83f`,
  ServiceBus `d005eedc512cb38bc2705d494334d749cc6a842da0061514be9adaf9fc59658c`.
  These are the actually consumed three; Platform.ServiceBus .122 is not a
  consuming reference of this normal product graph.
- Complete exact local SDK synthetic self-test used actual ASP.NET mapped
  callback, normal handler/coordinator, target storage and recovery scan,
  controlled UTC fixture clock, scripted publication/transport/repair grant.
  Verified these sanitized markers (synthetic stage only):

```
EVIDENCE synthetic deferred cap=2 initialBackoff=7 maxBackoff=14 attempts=1 partialReceipt=1 siblingReceipts=2 callback=RETRY sweepExamined=0 providerCalls=4 gateCalls=4 targetETagsUnchanged=true
EVIDENCE synthetic restarted configuredCap=5 frozenCap=2 beforeDueExamined=0 dueExamined=1 attempts=2 exhausted=true staleETagRejected=true originalPartialReceipt=true siblingETagUnchanged=true providerCalls=5 gateCalls=5
EVIDENCE synthetic repair grantedAttempt=3 sameJob=true consumed=true repeatReadbackOnly=true finalCallback=SUCCESS finalSweepExamined=0 targetRows=2 manifestRows=1 cursorRows=1 providerCalls=6 gateCalls=6 earlierReceiptsUnchanged=true siblingETagUnchanged=true
PASS offline target retry mapped callback, native SDK transport fixture; no Azure/provider
```

- Pinned Bicep 0.49.2 compiled ARM SHA256
  `ea2388f4c5f8a685ef3371e63d0adb314b8eba7a5eaa08a329bf25d24e0eb8db`.
  Static `verify-job.py` verifies all four exact resource declarations,
  literal TEST storage/environment, true single identity and table-only
  role, exact bootstrap and immutable source/official image, no queue,
  secret/registry/other resource, one manual replica 600s/no retries,
  exact cleanup ID output. One separately authorized native fixture, not a
  deployment of product or real data. Before any actual execution, verify
  exact current official image manifest/config, four absent IDs and no
  scope grants, Create-only native What-if, exact readiness and role readback,
  single execution, terminal and actual-stage markers (different prefix
  from bootstrap), cleanup only exact four owned resources and unchanged
  original baseline. No Azure action in this source-proof step.
