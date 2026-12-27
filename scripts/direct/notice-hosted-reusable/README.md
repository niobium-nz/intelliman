# Reusable hosted notice fixture (#178)

> **Historical fixture.** See the [fixture guide](../../../docs/development/native-test-fixture-workflow.md) and [parity requirements](../../../docs/development/environment-parity-audit.md) for current scope. Preserve the original receipt and avoid replaying its operations.

> **Withdrawn design, historical source only (26 December 2026).** No foundation account, identity, grant, per-run table or job was created. Its protected native workflow and command entry point are retired; only offline fictional tests remain. This deliberately different infrastructure is not acceptance evidence for ordinary QA. See [environment parity](../../../docs/development/environment-parity-audit.md) and [#178](https://github.com/niobium-nz/intelliman/issues/178). The original proposal below is retained for provenance, not deployment instructions.


Separate manual **Verify reusable isolated notice fixture** scenario. Keep the original historical notice model, receipts, workflow and source pin immutable.

Precondition: dedicated TEST foundation verified, exactly one independently authorized Table Data Contributor grant to the fixed identity at the isolated account. Never use the runtime storage account or broad deployment principal data grants. The new workflow uses only current protected main, exact first-attempt source, fixed TEST OIDC and GitHub-hosted runner. The offline action can be run without Azure, fixture-specific paths and source/SDK proof are frozen.

Both offline and native job clone the exact historical source 877519124673b841866806610d5dc0b76f76b5df / tree 16912be3b1a053adc451a7fbd80ba29ed6c42787. The disclosed overlay changes exactly one account literal in a private copy of FixtureManifest.cs, with exact before and after SHA-256 and all remaining fixture files byte-identical. All 34 historical package hashes and product source hashes are verified by the pinned build, and the offline real-minute fixture is required. The resulting same-run model receipt binds source/tree, overlay, startup, exact two-resource ARM bytes and no native claim. The native job startup contains the same overlay and build, fetches only the historical public source and pinned package feed, and the immutable Program and RealRun perform real Table storage 3-row startup/recovery assertions using fictional handoffs; no WhatsApp, provider, credentials or messages.

Operations:
- **offline**: pinned source and real-minute offline integration proof, never Azure.
- **preview**: verify fixed foundation and exact grant, stopped TEST and clean queues, provider validation and exactly two creates. Never write.
- **run**: same proof and preview, then one nonce `im124h<16 hex>` table in isolated account and one `im124r-<16 hex>` Manual Consumption job. No automatic grant/identity creation, no overrides or retries; one start only after private intent and fresh ownership readback. Fixture runtime 600s cap; only its job and table are deletable after terminal and exact ownership proof. Foundation and existing TEST resources remain unchanged.
- **interrupt-after-readback**: deliberate no-start lifecycle interruption proves cleanup for two created resources.
- **inspect / reconcile**: exact terminal originating run ID and protected source/artifact verified, no new job or start; inspect reads only, reconcile can remove only verified originating job/table. Independent baseline/foundation verification; unknown start/deletion or partial creation is not retried or guessed. Keep private journal and inspect without automatic cleanup if certainty is lost.

Source-only preparation does not establish actual cloud name availability, authorization, role propagation, or native success. Real protected preview, interrupted cleanup, discrepancy-safe reconciliation, live fictional table proof and stopped baseline readback remain separate acceptance steps. No other resources or PROD are touched.

## Source-preparation evidence

Development-only independent cloud checkout verified pinned SHA/tree, eight historical harness byte hashes and 34 local package hashes before build. The reviewed overlay SHA-256 changes from `ac44491f992988e2fd3b12c44a93d38b4fb1171296ce139519f3ef1e1b030df9` to `74edbee938465017ea390394b313b95bf9b56ab35f9901d6aa3b5588caeb139e`. Both offline and native-target builds under SDK 10.0.405 completed with zero warnings/errors. In the scripted SDK transport real-clock test, the periodic assertion completed at 60,295 ms with observed gap 60,199 ms; monitor version 2, exactly two fictional handed-off notices, previous ETag unchanged, same worker and no reader. The native-target binary was compiled only, not executed. 29 new fictional ownership/foundation/model tests and 10 original lifecycle regression tests passed. This does not assert actual Azure name/permission or native data-plane success.

Independent source-only Bicep compiler 0.49.2 (SHA-256 0ab9de90c2493f206f8281bae74f9ee2d5ed3605548dab1adf41fef185e1f7c5) confirmed the existing fixed UAMI client ID expression and full resource-ID expression exactly. This is not Azure role propagation or job execution. Reconciliation checks originating source ancestry and exact operational code (including shared identity normalization contract), not unrelated README edits. Exact historical fixture path/title and a changed required source contract are explicitly refused.
