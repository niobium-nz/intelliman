# Current engineering status (28 December 2026 NZDT)

Dated checkpoint at verified protected main
`8ab42a63dc0f83d718e2096941b5b6b63583b66a` following the independently
reviewed stopped installation, current native health/history qualification
and saved TEST linked-group diagnosis. This is an evidence index, not
a live status service. Recheck current GitHub issue/PR states, source,
native runs and environment state before acting. The accepted original
design in documents 01–06 and generated issue bodies records historical
scope, not current implementation or permission.

## Accepted work and remaining release gate

- Mandatory PoC: **4/4 original work items** (#7–10), all eight F01–08
  checks passed. [Actual bounded PoC evidence](../evidence/core-poc.md).
- Original post-PoC work items: **10/22 closed completed**: #11–16,
  #22, #24, #25 and #31. Functional production MVP is **6/8**, not
  production accepted. [Original planning keys/issue mapping](../backlog/ISSUE_INDEX.md);
  [historical per-item acceptance map](independent-work-acceptance-map.md).
- The two remaining functional MVP issues are [#17](https://github.com/niobium-nz/intelliman/issues/17)
  (CI/target deployment and verification) and [#18](https://github.com/niobium-nz/intelliman/issues/18)
  (actual production pilot). Later reliability, preprocessing,
  administration and operator work remain separate; source or fixture
  success is not actual acceptance. At this checkpoint GitHub has
  **25 open issues**, including epics and subsequently added operational
  work. After merging the stopped installation correction and health/history
  source through #256, no PR remained open at this checkpoint; that is queue disposition, not issue closure. Use the [live issue roster](https://github.com/niobium-nz/intelliman/issues)
  rather than counting historical checkboxes or source PRs as delivery.

## Exact source, image and native proof

| Evidence | Verified result and limit |
| --- | --- |
| [Current main verification 52176025539](https://github.com/niobium-nz/intelliman/actions/runs/52176025539) and [automatic TEST inventory 52176992075](https://github.com/niobium-nz/intelliman/actions/runs/52176992075) | Exact merged #256 original CI ordinary/optional and checked image receipt, protected read-only inventory, all succeeded. Current reporting-only changes leave all 172 Server inputs identical to the existing publication and stopped installed release. |
| [Previous main verification 52168354295](https://github.com/niobium-nz/intelliman/actions/runs/52168354295) and [automatic TEST inventory 52169241107](https://github.com/niobium-nz/intelliman/actions/runs/52169241107) | Original current main CI ordinary/optional and checked image receipt, plus independent protected read-only inventory, all succeeded. The 172 Server inputs match the existing public image publication source. Source/inventory qualification only. |
| [Historical main verification 52105843971](https://github.com/niobium-nz/intelliman/actions/runs/52105843971) | Exact `f272a054` success, ordinary and separately locked optional profiles passed; ordinary source job reported 1,317 Python and 935 .NET tests, authored combined coverage above 90%, module gates passed. Source evidence only. |
| [Optional public image publication 52076110587](https://github.com/niobium-nz/intelliman/actions/runs/52076110587) and [#245](https://github.com/niobium-nz/intelliman/pull/245) | Existing public Docker Hub image from exact source `43919e2`, immutable digest `sha256:46e52bf2922a65ebfca747cacd18e3a2a20b288dd76ad5467c42873b3e89154e`; independently reviewed source catalog pin, merged `d009a79b`. Publication and pin are not installation. [Receipt details](workflow-release-receipts.md). |
| [Native historical metadata qualification 52105843660](https://github.com/niobium-nz/intelliman/actions/runs/52105843660) | Actual original first-attempt fixed #245 metadata/review/CI receipt proof succeeded, Contents/Actions/PullRequests read only. No dispatch, operational authority or installed state proved. [Full evidence and limitations](reviewed-test-promotion-native-smoke-plan.md#actual-qualified-historical-metadata-result-28-december-2026-nzdt). |
| [Common Edge issuer source #238](https://github.com/niobium-nz/intelliman/pull/238) | Independently reviewed exact common TEST/PROD and strict historical compiler-model compatibility, source merged at `7a7e0000`; actual merged-main [verification 52108577171](https://github.com/niobium-nz/intelliman/actions/runs/52108577171) passed, including ordinary/optional profile and checked CI receipt. No public document publication, grants, target-host staging, deployment or actual installed-state acceptance. |
| [Current TEST preview parent 52169528779](https://github.com/niobium-nz/intelliman/actions/runs/52169528779) / [sole child 52169624341](https://github.com/niobium-nz/intelliman/actions/runs/52169624341) | Actual exact protected original preview and checkpoint succeeded; existing established operator, no native auth/client-secret setup required, no runtime start or activation. |
| [Stopped TEST install 52170532204](https://github.com/niobium-nz/intelliman/actions/runs/52170532204) / [independent stopped readback 52170982428](https://github.com/niobium-nz/intelliman/actions/runs/52170982428) | Actual separately admitted established template and receipt update succeeded, reader catalog and native authorization verified, observed maximum replicas 0, no intentional start, no auth write or containment stop. Independent original readback verified exact installed release, Stopped, replicas 0, no owned window/deadline. Sampled zero is not proof of all transient events or future state. No linked account, real send, Edge or PROD operation. [Issue custody](https://github.com/niobium-nz/intelliman/issues/175#issuecomment-8130439255). |
| [Current TEST health and history 52177511059](https://github.com/niobium-nz/intelliman/actions/runs/52177511059) | Actual original aggregate and schema-3 history, both jobs succeeded. Five known apps stopped/0 observed replicas, both queues empty, no findings or new attention, two comparable prior TEST receipts. [Issue custody](https://github.com/niobium-nz/intelliman/issues/177#issuecomment-8131501987). Private retention/repair/notice are not accepted. |
| [Saved TEST linked-group diagnosis 52178985344](https://github.com/niobium-nz/intelliman/actions/runs/52178985344) | Actual original success, one saved account, nine eligible groups, unchanged logical bindings and verified saved link; no new QR, sends or session pause/restore. The native final result reports stopped/zero and retired its lease. At the dated checkpoint the independent post-window stopped readback had not been submitted because the authenticated Linux CLI host was unavailable; this is not complete #175 acceptance. |
| [Historical read-only TEST inventory 52109508123](https://github.com/niobium-nz/intelliman/actions/runs/52109508123) | Successful existing exact-main inventory after #238 (and earlier [52106558169](https://github.com/niobium-nz/intelliman/actions/runs/52106558169)), not stopped upgrade or deployment acceptance. The existing automatic workflow admits qualified main and feature-push CI while executing only protected-main source. |

## Current execution boundaries and next gates

- [Owner decisions §§16–17](../06_Decisions_and_Conversation_Context.md#16-standing-approval-for-public-docker-hub-images-on-27-december-2026-nzdt)
  provide standing scoped routine public image publication and isolated
  TEST operations. On 28 December the owner explicitly reaffirmed that
  routine TEST deployment/configuration, failure tests and designated isolated TEST sends do not need repeated permission.
  Use ordinary engineering and native verification, not extra owner approval loops; retain the
  documented exact source, immutable receipt, independent review, native
  gates and ambiguity controls. TEST and PROD must use the same implementation with explicitly isolated
  configuration and credentials; actual configured-host equivalence
  remains unverified.
  No authority to expand grants/credentials, perform real external
  messaging/account/QR/membership/route changes, add paid provider
  calls, stage a real Edge host or activate PROD follows from those
  standing decisions. A new executing trigger requires separate explicit
  activation authorization; do not bypass access controls.
- [#175](https://github.com/niobium-nz/intelliman/issues/175): the
  connected GitHub source/review tools do not expose a new native manual
  workflow dispatch. The fixed historical native metadata capability is
  now proven. The [reviewed connector intent design](reviewed-test-promotion-intent-proposal.md)
  remains non-operative. A separately verified existing authenticated
  native GitHub CLI route now supplies the exact workflow-dispatch run ID
  without repeated interactive owner sign-in. Current checked source,
  immutable publication, one-use private pending/returned custody and
  unique exact native attempts were preserved. Using the existing native
  workflow (not a new executing trigger), the actual stopped TEST upgrade,
  read-only preview and independent stopped release verification above
  all passed. The existing saved TEST group-only diagnosis now also passed,
  with native stopped final outcome. Independent post-window readback,
  selected saved-session pause/restore test and stopped PROD composition
  remain separate evidence. Routine existing isolated TEST work does not
  need another owner approval; #175 is still open.
- [#177](https://github.com/niobium-nz/intelliman/issues/177): the existing
  [read-only inventory and history comparison](operations-health-comparison.md)
  and [stopped retention readiness](retention-inventory-review.md#hosted-metadata-readiness-177)
  are distinct current operational readiness gates. The current redacted aggregate
  and schema-3 history now passed actual native TEST verification above. Existing [cost readiness](lifecycle-capacity.md#cost-data-readiness-177)
  distinguishes billing lag/partial access from zero. No private reference
  traversal, repair execution, new alert destination or runtime wake follows.
- [#185](https://github.com/niobium-nz/intelliman/issues/185):
  [environment parity audit](environment-parity-audit.md) and
  [common hosting foundation](common-hosting-foundation.md) govern
  common model work. The exact common hosted TEST operator has now been
  installed stopped and independently verified. Actual #26 legacy F06
  and product worker image differences are documented in the [role topology checkpoint](preprocessor-worker.md#actual-test-role-topology-versus-the-legacy-f06-fixture-26185).
  The optional TEST-only topology receipt is source work until native observation; it is not representative runtime acceptance. An AppHost model or
  disposable CI staging result is not configured native/PROD equivalence.
- [#210](https://github.com/niobium-nz/intelliman/issues/210):
  [operator promotion](hosted-operator-promotion.md) governs exact
  stopped/zero/lease lifecycle closure. Verify actual metadata before
  claiming current stopped state. A source correction is not execution.
- [#215](https://github.com/niobium-nz/intelliman/issues/215) and
  [#220](https://github.com/niobium-nz/intelliman/issues/220):
  actual stopped Edge installation and private recipient-side evidence
  remain open (the unexpected GitHub keyword closure of #220 after the
  source-only integration was corrected, with [tracker correction](https://github.com/niobium-nz/intelliman/issues/220#issuecomment-8120497545)). Retained historical #224/#236/#237 source and objections
  are linked in the issue histories; they were closed unmerged to remove
  stale/stacked PRs. Preserve useful source under one genuinely current
  independently reviewed scope. Historical missing identity custody
  cannot be converted into authority by a new timestamp. No old attempt,
  installation, secret or grant is authorized by these records.
- PROD remains outside activation scope; no new real pilot, message,
  route or membership changes are established here. Close #17/#18
  only with actual selected production acceptance under explicit scope.

## Read next

Follow the [development document index](README.md) and
[PR approval process](../pr-approval-handoff.md). Read the specific
issue and current runbook together. Treat a historical result, missing
receipt or disputed proof according to its actual limitations.
