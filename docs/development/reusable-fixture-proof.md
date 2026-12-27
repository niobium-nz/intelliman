# Reusable isolated fixture proof (#178)

> **Historical record.** [Run or inspect a bounded synthetic TEST fixture](native-test-fixture-workflow.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

The [hosted isolated fixture workflow](../../.github/workflows/isolated-fixture-proof.yml) starts with the preserved #24 hosted-notice fixture, whose [actual historical isolated TEST receipt](../../scripts/direct/notice-hosted-fixture/actual-test-receipt.md) is already recorded. This first reusable scenario deliberately distinguishes **reproduction of an exact historical no-provider fixture and native model** from a new actual Azure execution or acceptance of current application runtime.

The workflow automatically checks changes to its own fixture code/model/workflow, and can be manually run once by selecting `notice-hosted` (optional real one-minute wall-clock simulation). It pins the exact previous source/fixture commit and tree, four-create Bicep model/compiler, exact 34 public raw NuGet package hashes and SDK. The ordinary hosted verification uses the synthetic clock and non-network SDK transport; optional real-clock uses the same fictional transport. The tests build the actual linked pinned product types and the unchanged extracted hosted loop. The workflow has no cloud identity, Azure login, provider key, external communications or message/session capability. It validates, but never installs or starts, the exact nonce-table/identity/table-grant/manual-Job template.

The output retains the actual compiled ARM file and a bounded aggregate receipt (source/harness/compiler result, exact SHA and fictional vs native flags); no private account, recipient, raw rows, secret or cloud operation. The temporary flat package feed and build work are scoped to a fresh hosted-runner scratch directory and retired at shell exit; the runner itself is disposable. No Mac or physical test host involved.

Do not confuse a successful repeat of this **pinned historical fixture** with current provider acceptance or productive runtime progress. For a later product-source version, deliberately review and update the exact fixture pin, harness and package/source manifests together. The existing verified actual historical run remains valid and is not repeated just to create additional evidence. Next #178 work is a separately scoped native TEST fixture orchestration with exactly reviewed resources, readback, terminal evidence, and verified cleanup of only the fixture resources. It remains separate from actual live account or PROD acceptance.

## Native synthetic Edge handoff interruption proof

The separate **Run or inspect isolated native TEST fixture** workflow includes
`edge-handoff-storage`. In addition to ordinary `run`, select
`interrupt-after-readback` to intentionally enter the real cleanup path after
one exact synthetic Blob creation and independent byte/profile readback. It
returns success only when the planned interruption occurred and the exact
conditional deletion plus final absence were independently verified. This is
a deterministic TEST failure-path exercise, not an actual killed runner or
an application/account interruption. Real SIGINT/SIGTERM raises a distinct
cancellation; unlike a lost HTTP response, it is not swallowed as success,
although the same exact finally cleanup is attempted. If a real workflow is
terminated before cleanup, use its precise terminal originating run with
`inspect` then `reconcile`; unknown content is preserved and no duplicate
write/deletion is attempted. No provider, runtime start or real route.
