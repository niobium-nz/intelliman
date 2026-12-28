# Current engineering status (28 December 2026 UTC)

**Current priority: independent monitor and sender (owner correction 29 December 2026 NZDT).** See the [independent monitor and sender design](independent-roles.md). The private deployment-config Blob prerequisite is retired ([#220](https://github.com/niobium-nz/intelliman/issues/220), not planned, not completed). The monitor publishes neutral content to Service Bus without sender settings; the Azure WhatsApp sender owns recipient policy/account/release. Role-specific actual staging, compatibility, release, and receiving evidence remain open; no new actual acceptance is claimed by the source proposal. The former coupled operation failure and all historical evidence below remain unchanged. The previous TEST operator inspection failure is still historical evidence, not a monitor startup prerequisite.

This checkpoint covers protected main [`bf30c7bd`](https://github.com/niobium-nz/intelliman/commit/bf30c7bd4f168042f65bd60baa6fe0d8df8e85f3)
and the subsequent offline fixture tests in [#285](https://github.com/niobium-nz/intelliman/pull/285).
Use the [engineering task index](README.md) for source checks. Recheck
the live issue roster, exact source, workflow receipts and environment
state before acting. Documents 01–06 and the generated issue bodies
describe the original design. Check the owner decisions and the
applicable approval for each operation.

## Accepted work and remaining release gate

- All **4 original PoC items** (#7–10) and all eight F01–08 checks
  passed. See the [bounded PoC evidence](../evidence/core-poc.md).
- **10 of 22** original post-PoC work items are complete (#11–16,
  #22, #24, #25 and #31). See the [original issue mapping](../backlog/ISSUE_INDEX.md)
  and [historical acceptance map](independent-work-acceptance-map.md).
- **6 of 8** functional MVP items are complete. [#17](https://github.com/niobium-nz/intelliman/issues/17)
  requires verified target deployment before [#18](https://github.com/niobium-nz/intelliman/issues/18)
  can demonstrate an actual production pilot. The [live issue roster](https://github.com/niobium-nz/intelliman/issues)
  has **25 open issues** at this checkpoint, including epics and later
  reliability, preprocessing, administration and operator work.

## Latest operational evidence

### TEST operator and monitoring

- For [#175](https://github.com/niobium-nz/intelliman/issues/175), the
  [independent stopped check](https://github.com/niobium-nz/intelliman/actions/runs/52252148006)
  verified the [earlier installation](https://github.com/niobium-nz/intelliman/actions/runs/52251896118)
  of [image 52234627412](https://github.com/niobium-nz/intelliman/actions/runs/52234627412)
  with zero replicas, no owner lease and no deadline. That result
  applies only to that release at the time of the check.
- The [new image](https://github.com/niobium-nz/intelliman/actions/runs/52256841238)
  includes [#277](https://github.com/niobium-nz/intelliman/pull/277).
  [#279](https://github.com/niobium-nz/intelliman/pull/279) pinned
  `sha256:634e7fce20e6b579402385afc6abe066a8e1fb2b404cc9251418bd702ea75aa6`.
  The [stopped installation](https://github.com/niobium-nz/intelliman/actions/runs/52262432113)
  failed after template submission. The [health inventory](https://github.com/niobium-nz/intelliman/actions/runs/52269824374)
  completed with findings. It observed `Stopped` and the expected configured
  image. The active image, revision, replica count and lease remain unverified.
- The [independent read after #283](https://github.com/niobium-nz/intelliman/actions/runs/52280551551/job/161679528570#step:5:1)
  stopped at `page-empty-after-full`. The page after a full page had no
  entries or continuation link. Review the existing platform diagnostics
  for 28 December 2026, 10:57:55–10:58:18 UTC. Establish whether the list
  included all active and draining revisions before relying on any count.
  Follow [operator promotion](hosted-operator-promotion.md) and preserve
  the failed attempt without replaying the installation.
- For [#177](https://github.com/niobium-nz/intelliman/issues/177) and
  [#32](https://github.com/niobium-nz/intelliman/issues/32),
  [#284](https://github.com/niobium-nz/intelliman/pull/284) keeps an
  incomplete revision inventory for an installed app from clearing
  earlier replica warnings or admitting retention storage scans.
  The [source checks](https://github.com/niobium-nz/intelliman/actions/runs/52283934463)
  cover this guard. The [automatic TEST inventory](https://github.com/niobium-nz/intelliman/actions/runs/52285284753)
  checked assignment metadata. It did not exercise the runtime.
  Assess [health history](operations-health-comparison.md),
  [retention](retention-inventory-review.md#hosted-metadata-readiness-177)
  and [cost readiness](lifecycle-capacity.md#cost-data-readiness-177)
  separately. Missing observations cannot establish zero activity or cost.
- The native TEST requests on [27 December](https://github.com/niobium-nz/intelliman/actions/runs/52028498661)
  and [28 December](https://github.com/niobium-nz/intelliman/actions/runs/52193508858)
  expired without receipts. Cloud inventory cannot establish the native
  host's state. Both the cause and current native state remain unknown.

### Early closure of an interactive operator window

For [#210](https://github.com/niobium-nz/intelliman/issues/210),
the [original PROD window](https://github.com/niobium-nz/intelliman/issues/210#issuecomment-8090507976)
was recovered at its deadline. The protected recovery stopped the app,
verified zero replicas and retired the lease. A separate inspection
confirmed the stopped state. [Early closure](onboarding-operator-window.md#finish-an-interactive-window-early)
still needs TEST evidence of a verified stop before the original
deadline, zero replicas, lease retirement and independent inspection.

### TEST storage fixture

For [#178](https://github.com/niobium-nz/intelliman/issues/178), the
[hosted results](native-test-fixture-workflow.md#hosted-storage-results-on-28-december-2026-utc)
pair the normal case and the planned interruption with separate read-only
inspections. Both writers recorded accepted version-bound deletion of a
fictional Blob. Both inspections confirmed absence. The planned interruption
still ran cleanup. [#285](https://github.com/niobium-nz/intelliman/pull/285)
exercises abrupt writer exit and recovery offline. Hosted runner
cancellation, QA access and deployed baseline checks remain open.

### Historical retired PROD private deployment-config transfer

For [#220](https://github.com/niobium-nz/intelliman/issues/220), the
[read-only reconciliation](https://github.com/niobium-nz/intelliman/actions/runs/52207677736/job/161443938850#step:5:1)
matched the private catalog to the [original preparation](https://github.com/niobium-nz/intelliman/actions/runs/51952360826).
The Blob read returned `StorageAccessDenied`. Object presence/absence and provider cause were not established. Historical observation: 28 December 2026,
04:12:12–04:12:17 UTC, with the former original plan expiry 9 January 2027 at 13:12 UTC. No action is now needed on that expiry: the owner explicitly rejected the deployment-config transfer, #220 was closed not planned, and the original plan/image/journal and unsuccessful evidence remain historical. Do not repeat or investigate that old read or preparation as a current prerequisite. [#215](https://github.com/niobium-nz/intelliman/issues/215) now requires independently staged and verified stopped on-prem monitor, without requiring sender install or its recipient evidence.

## Exact source, image and native proof

**Historical evidence through #255** (28 December 2026 NZDT). The table
records protected main [`960f8673`](https://github.com/niobium-nz/intelliman/commit/960f8673333fe7ceb90c2a00d9962295a148fc8b)
and earlier checkpoints. Use the [latest operational evidence](#latest-operational-evidence)
for the subsequent upgrade and handoff decisions.

| Evidence | Verified result and limit |
| --- | --- |
| [Checkpoint main verification 52168354295](https://github.com/niobium-nz/intelliman/actions/runs/52168354295) and [automatic TEST inventory 52169241107](https://github.com/niobium-nz/intelliman/actions/runs/52169241107) | Original checkpoint main CI ordinary/optional and checked image receipt, plus independent protected read-only inventory, all succeeded. The 172 Server inputs match the existing public image publication source. Source/inventory qualification only. |
| [Historical main verification 52105843971](https://github.com/niobium-nz/intelliman/actions/runs/52105843971) | Exact `f272a054` success, ordinary and separately locked optional profiles passed; ordinary source job reported 1,317 Python and 935 .NET tests, authored combined coverage above 90%, module gates passed. Source evidence only. |
| [Optional public image publication 52076110587](https://github.com/niobium-nz/intelliman/actions/runs/52076110587) and [#245](https://github.com/niobium-nz/intelliman/pull/245) | Existing public Docker Hub image from exact source `43919e2`, immutable digest `sha256:46e52bf2922a65ebfca747cacd18e3a2a20b288dd76ad5467c42873b3e89154e`; independently reviewed source catalog pin, merged `d009a79b`. Publication and pin are not installation. [Receipt details](workflow-release-receipts.md). |
| [Native historical metadata qualification 52105843660](https://github.com/niobium-nz/intelliman/actions/runs/52105843660) | Actual original first-attempt fixed #245 metadata/review/CI receipt proof succeeded, Contents/Actions/PullRequests read only. No dispatch, operational authority or installed state proved. [Full evidence and limitations](reviewed-test-promotion-native-smoke-plan.md#actual-qualified-historical-metadata-result-28-december-2026-nzdt). |
| [Common Edge issuer source #238](https://github.com/niobium-nz/intelliman/pull/238) | Independently reviewed exact common TEST/PROD and strict historical compiler-model compatibility, source merged at `7a7e0000`; actual merged-main [verification 52108577171](https://github.com/niobium-nz/intelliman/actions/runs/52108577171) passed, including ordinary/optional profile and checked CI receipt. No public document publication, grants, target-host staging, deployment or actual installed-state acceptance. |
| [Checkpoint TEST preview parent 52169528779](https://github.com/niobium-nz/intelliman/actions/runs/52169528779) / [sole child 52169624341](https://github.com/niobium-nz/intelliman/actions/runs/52169624341) | Actual exact protected original preview and checkpoint succeeded; existing established operator, no native auth/client-secret setup required, no runtime start or activation. |
| [Stopped TEST install 52170532204](https://github.com/niobium-nz/intelliman/actions/runs/52170532204) / [independent stopped readback 52170982428](https://github.com/niobium-nz/intelliman/actions/runs/52170982428) | Actual separately admitted established template and receipt update succeeded, reader catalog and native authorization verified, observed maximum replicas 0, no intentional start, no auth write or containment stop. Independent original readback verified exact installed release, Stopped, replicas 0, no owned window/deadline. Sampled zero is not proof of all transient events or future state. No linked account, real send, Edge or PROD operation. [Issue custody](https://github.com/niobium-nz/intelliman/issues/175#issuecomment-8130439255). |
| [Historical read-only TEST inventory 52109508123](https://github.com/niobium-nz/intelliman/actions/runs/52109508123) | Successful existing exact-main inventory after #238 (and earlier [52106558169](https://github.com/niobium-nz/intelliman/actions/runs/52106558169)), not stopped upgrade or deployment acceptance. The existing automatic workflow admits qualified main and feature-push CI while executing only protected-main source. |

## Current execution boundaries and next gates

- [Owner decisions §§16–17](../06_Decisions_and_Conversation_Context.md#16-standing-approval-for-public-docker-hub-images-on-27-december-2026-nzdt)
  provide standing scoped routine public image publication and isolated
  TEST operations. Do not ask again for in-scope work; retain the
  documented exact source, immutable receipt, independent review, native
  gates and ambiguity controls. TEST and PROD must use the same implementation with explicitly isolated
  configuration and credentials; actual configured-host equivalence
  remains unverified.
  No authority to expand grants/credentials, perform real external
  messaging/account/QR/membership/route changes, add paid provider
  calls, stage a real Edge host or activate PROD follows from those
  standing decisions. A new executing trigger requires separate explicit
  activation authorization; do not bypass access controls.
- The [reviewed connector intent design](reviewed-test-promotion-intent-proposal.md)
  remains non-operative. The existing authenticated native CLI supplies
  the dispatch run ID. Preserve one-use private custody and the exact
  attempt. Linked-group and saved-link pause/restore acceptance for
  #175 and verification of stopped PROD promotion remain open.
- For [#185](https://github.com/niobium-nz/intelliman/issues/185) and
  [#26](https://github.com/niobium-nz/intelliman/issues/26), review the
  [environment parity audit](environment-parity-audit.md),
  [common hosting foundation](common-hosting-foundation.md) and
  [Preprocessor role](preprocessor-worker.md). The [Direct check](../../scripts/ci/azure_direct_access.py)
  rejects Preprocessor send access to `dispatchpostcommand`. The
  [standby inventory](../../scripts/ci/worker_topology_inventory.py)
  requires it. Keep Direct unchanged pending review of the mixed-route
  policy. Configured TEST and PROD parity remains unverified.
- Preserve the [#220 tracker correction](https://github.com/niobium-nz/intelliman/issues/220#issuecomment-8120497545)
  and the review objections on #224 and #236. The stacked migration
  draft #237 had no independent review. All three PRs remain closed
  unmerged. A new timestamp cannot establish missing historical identity
  custody. This record authorizes no new read, grant, secret,
  installation or handoff attempt.
- Production activation remains out of scope. The deployment and pilot
  require actual acceptance under explicit authority.

## Read next

Follow the [development document index](README.md) and
[PR approval process](../pr-approval-handoff.md). Read the specific
issue and current runbook together. Treat a historical result, missing
receipt or disputed proof according to its actual limitations.
