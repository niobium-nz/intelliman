# IM-117 19:00 UTC isolated scheduled activation observation

Exact C# fixture `5a442cf652ed6510fdeaaf47af30f8a9e2ddcd08`; revised inert source
`92eddd7c8d1d85fa74b368e72d045ee39029fbed`, compiled Bicep ARM SHA-256
`2e0f7b71657c42523fd0926f6eb9a5640968105366096d97dfb604d765c0576d`.
Same 13-create scope, current original baseline verified, exact native Create-only
What-if, one incremental HTTP201, provisioning Succeeded and exact independent
all-13/six-grant readback. Initial replica inert marker recovered; 13 management
samples over 284 seconds, known restart count 0 and actual zero reached before
seed. No source/SDK/token/broker operation from inert initialization.

One manual seed HTTP200, unique actual execution Succeeded 18:40:01–18:41:17 UTC.
Exact seed marker:
```
PASS seed: two exact durable immutable intents; zero real broker calls; startup due now, periodic due after cron end.
```
Independent pre-seed exact 13-ID/role/model readback, zero recovery replicas,
empty fixture queue; after seed, 28 management samples from 18:41:34.58 through
19:00:04.89 had zero recovery replicas, zero active/scheduled/transfer/DLQ
counts and the same active revision. Original TEST baseline unchanged.

At approximately 19:00:21.98 the next actual ARM replica list contained a new
exact-scope replica (not a manual start or normal queue event). The observer
was overly strict on transient status `properties.containers`: expected count
exactly one and name proof before the ready fields were necessarily populated.
The field was present (otherwise a KeyError, not this explicit error), but its
actual count/name was not retained, so empty/incomplete/other status shape
cannot be distinguished retrospectively. The app's configured one proof user
container/no managed Dapr or ingress was independently exact. The scheduler
activation itself is independently observed via zero before, new exact-scope
replica shortly after hour, and one sanitized exact-app system activation
indicator. **No product startup, periodic sweep, broker publish, queue
overlap or scale-down-by-cooldown is claimed for this stopped trial.**

Observer stopped exact fixture once HTTP202; verified Stopped and zero
at 19:00:26.85 UTC. Post-stop independent fixture queue all five counts zero,
one seed execution Succeeded, actual app Stopped. No Unsafe/unknown broker
submission observed, no deliberate rerun; no WAHA, source account, provider,
real recipient, original app/queue data or PROD operations. Thirteen exact
fixture-only DELETEs accepted, all 13 independently absent, no residual
fixture grants, original five apps stopped/zero, original two queues empty,
all original grants, storage and ACA unchanged.

## Correct observer boundary

The separate readiness helper models the native
[2025-07-01 replica API](https://learn.microsoft.com/en-us/rest/api/resource-manager/containerapps/container-apps-revision-replicas/get-replica?view=rest-resource-manager-containerapps-2025-07-01).
Missing/empty/pending proof-container readiness is not ownership error. Extra
status-only entries are counted without exposing names or IDs and do not imply
an extra configured user container. The actual exact configured app and single
active revision/replica identity remain independently enforced. Require exactly
one named proof status with ready true and known restart count within the
existing +6 minute readiness deadline. Pre-ready known restart can be recorded
only when exact queue remains empty and no earlier product marker/claim/unknown
submission is established; actual fixture source refuses prior committed
claims/acknowledgments and duplicate publisher invocations. Once ready, preserve
known restart count, exact identity/revision across startup/first ack,
cron/queue overlap and later periodic/drain. Stop on changed scope, >1 replica,
earlier unknown submission, actual known restart after baseline or deadline,
not ordinary pending status. Eight pure local tests passed. Product source, exact
cron cadence and deployed Bicep are unchanged.

No rerun of the same nonce/window. A later fresh separately coordinated
TEST fixture must repeat preflight, operational zero before seed, one seed,
actual cron activation and readiness proof; no provider access or normal
queue data. This receipt establishes actual scheduled activation but not the
full IM-117 acceptance.
