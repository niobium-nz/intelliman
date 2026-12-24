# IM-116 Phase A actual isolated Basic broker receipt

24 December 2026 UTC; independently delegated automation; no application or production rollout.

## Exact basis

- Corrected six-resource fixture source `1b805fae87c6f0d76114c92949859c3ebc5f2890`, tree `d9c8e43b373e814b54bca1c510b325a32bb05334`; six source-file Git blob IDs independently matched the reviewed cloud files. Compiled Bicep 0.49.2 JSON SHA-256 `6c9c1f82955059cdca8d030c907047bfc493d4a521c1935affcb33644d302b6e`.
- Synthetic harness source `8f3812fa323491b0b1101065893eec291c643ea9`, framework `91c778f1e0bcf6a176ed6393b822bcc1b9cdd2b4`. Official Microsoft SDK manifest SHA-256 `cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17`: independent HTTPS manifest and config digest verification succeeded, linux/amd64 and SDK 10.0.405, runtime 10.0.16. Pinned Dapr 1.19.3 binary SHA-256 `a568d820d42c80964759af9857a40549e2f573aaab4db53a71c9a25b12f05a35`. Corrected flat feed bootstrap verified all 69 immutable raw nupkg hashes and fresh-empty offline restore/build/self-test before the cloud trial.
- Actual TEST existing West US 2 Consumption environment and Basic namespace; exact fresh nonce-derived queue, two UAMIs, two queue-scoped built-in role assignments and one manual job. All six IDs independently proven absent before deployment. Provider validation and full-resource What-if verified exactly six Creates, ignored rows independently observed existing in TEST; no Modify/Delete or broader grants. One incremental HTTP201 deployment, terminal Succeeded; exact ARM configuration and complete per-principal role inventory verified. After bounded role visibility wait, exact model/before verifier passed again, one manual HTTP200 start; no overrides or retry.

## Outcome

The corrected job ran 2026-12-24 17:12:46–17:14:11 UTC (one execution, Succeeded). Explicit offline self-test PASS and broker/Dapr publisher/native inspector PASS/DLQ preserved both observed in the exact execution console. Two sanitized synthetic records recovered from the original console, distinct sequence numbers/body/message hashes and expected classifications:

| Classification | Sequence | Delivery count | Body length | Message SHA-256 | Body SHA-256 |
| --- | ---: | ---: | ---: | --- | --- |
| fixture-malformed | 3 | 0 | 36 | `db9297bff32ce4d42b7a43ea5f423c1141a4f9592478003fb2acf37e6a289fb0` | `2b877e65e667b32d7a55b3d47b54fe7980382e3460e0184a7555d1a786538262` |
| delivery-limit | 4 | 3 | 791 | `022fceed0c60ee4bed0ceaa5580f758dfbbf49bd7d664703df5bedcd8fa7bfdd` | `6bb9fbbc3522fcbba9528a2da3ab0a419089ee819392f4393b87970d0bc7dce3` |

The fixture exercises transient redelivery, successful settlement of its transient input, explicit synthetic malformed dead lettering, exhaustion at three delivery attempts, and repeated non-destructive native DLQ peek of the retained exact messages. Independent management readback confirmed exactly one successful execution, active=0, scheduled=0, transfer=0, transfer-dead-letter=0 and DLQ=2; exact after verifier passed. No real message content or original application queue data was used.

## Reconciliation and cleanup

The earlier separate one-start fixture (`80027f1ef5f97ea4ac4c5e5681feafa1ad053f6f`) failed before harness/token/broker at NuGet restore (NU1101 local feed discovery). It was not retried; dedicated queue management readback was all zero and all exact six resources were independently removed with zero residual roles. The corrected attempt used a new nonce only after verified clean state.

For the successful corrected trial, independent terminal and exact ownership readback preceded one delete request each: fixture job HTTP202, both exact role assignments HTTP200, the unique dedicated fixture queue HTTP200 (only the two synthetic retained DLQ rows removed with the disposable queue), both exact UAMIs HTTP200. All six recorded IDs independently verified absent, residual role assignments zero. Original five TEST apps Stopped/zero replicas, status and latest/ready revisions unchanged, both original queues all active/scheduled/dead-letter/transfer counts zero, original resource/group/environment/namespace/queue configuration and six required plus twelve optional state-role tuples unchanged. No deployment to PROD, production/real account, provider/WAHA call, actual relay send, existing queue data operation or application activation. Deployment history remains for management audit; raw IDs, tokens, credentials and payloads are not included.

**Phase A accepted for the actual Basic broker/Dapr standalone publisher/native inspector behavior only.** Phase B still needs the actual application repair admission, conditional Table/Blob/target evidence and canonical original Dapr dispatch DLQ proof; no claim of IM-116 final acceptance, production behavior, or guaranteed billing/throughput is made.
