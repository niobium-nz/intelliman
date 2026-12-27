# Current engineering status (28 December 2026 NZDT)

Dated checkpoint at verified protected main
`7a7e00005493be012540cff67a9a26762b222258`, including the preceding
protected-main native qualification at `f272a054b5807afaafc93510043e8ce53cb91b1d`. This is an evidence index, not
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
  work. After merging the useful common Edge model source #238, no PR
  remained open at this checkpoint; that is queue disposition, not issue closure. Use the [live issue roster](https://github.com/niobium-nz/intelliman/issues)
  rather than counting historical checkboxes or source PRs as delivery.

## Exact source, image and native proof

| Evidence | Verified result and limit |
| --- | --- |
| [Main verification 52105843971](https://github.com/niobium-nz/intelliman/actions/runs/52105843971) | Exact `f272a054` success, ordinary and separately locked optional profiles passed; ordinary source job reported 1,317 Python and 935 .NET tests, authored combined coverage above 90%, module gates passed. Source evidence only. |
| [Optional public image publication 52076110587](https://github.com/niobium-nz/intelliman/actions/runs/52076110587) and [#245](https://github.com/niobium-nz/intelliman/pull/245) | Existing public Docker Hub image from exact source `43919e2`, immutable digest `sha256:46e52bf2922a65ebfca747cacd18e3a2a20b288dd76ad5467c42873b3e89154e`; independently reviewed source catalog pin, merged `d009a79b`. Publication and pin are not installation. [Receipt details](workflow-release-receipts.md). |
| [Native historical metadata qualification 52105843660](https://github.com/niobium-nz/intelliman/actions/runs/52105843660) | Actual original first-attempt fixed #245 metadata/review/CI receipt proof succeeded, Contents/Actions/PullRequests read only. No dispatch, operational authority or installed state proved. [Full evidence and limitations](reviewed-test-promotion-native-smoke-plan.md#actual-qualified-historical-metadata-result-28-december-2026-nzdt). |
| [Common Edge issuer source #238](https://github.com/niobium-nz/intelliman/pull/238) | Independently reviewed exact common TEST/PROD and strict historical compiler-model compatibility, source merged at `7a7e0000`; actual merged-main [verification 52108577171](https://github.com/niobium-nz/intelliman/actions/runs/52108577171) passed, including ordinary/optional profile and checked CI receipt. No public document publication, grants, target-host staging, deployment or actual installed-state acceptance. |
| [Read-only TEST inventory 52109508123](https://github.com/niobium-nz/intelliman/actions/runs/52109508123) | Successful existing exact-main inventory after #238 (and earlier [52106558169](https://github.com/niobium-nz/intelliman/actions/runs/52106558169)), not stopped upgrade or deployment acceptance. The existing automatic workflow admits qualified main and feature-push CI while executing only protected-main source. |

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
- [#175](https://github.com/niobium-nz/intelliman/issues/175): the
  connected GitHub source/review tools do not expose a new native manual
  workflow dispatch. The fixed historical native metadata capability is
  now proven. The [reviewed connector intent design](reviewed-test-promotion-intent-proposal.md)
  remains non-operative; exact future operation authority, replay/conflict
  and write-ahead custody, current stopped/no-lease preview and actual
  operation evidence are required. Existing manual promotion remains the
  trusted workflow. No stopped TEST upgrade has been dispatched on the
  basis of the metadata qualification.
- [#185](https://github.com/niobium-nz/intelliman/issues/185):
  [environment parity audit](environment-parity-audit.md) and
  [common hosting foundation](common-hosting-foundation.md) govern
  common model work. An AppHost model or disposable CI staging result
  is not actual configured host equivalence.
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
