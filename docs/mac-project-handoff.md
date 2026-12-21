# Intelliman Mac project handoff

## Start here

Development paused on 21 December 2026 with the Direct MVP still open. This branch saves work in progress for [IM-110 #16](https://github.com/niobium-nz/intelliman/issues/16) and [IM-111 #17](https://github.com/niobium-nz/intelliman/issues/17). Transfer is disabled by default. Nothing here authorizes deployment, account pairing, group changes or a message.

| Reference | What to use |
| --- | --- |
| Branch | `feature/im-110-sender-transfer` |
| Code checkpoint | [ac983777b45f725ace3a5e2955d8ee523739eab8](https://github.com/niobium-nz/intelliman/commit/ac983777b45f725ace3a5e2955d8ee523739eab8) |
| Protected base | [5b0756d](https://github.com/niobium-nz/intelliman/commit/5b0756d2412efea43d319c73a3beec5ee43e5c91) from [PR #165](https://github.com/niobium-nz/intelliman/pull/165) |
| Last merged evidence | [Synthetic handoff rehearsal](https://github.com/niobium-nz/intelliman/issues/16#issuecomment-7886231943) and [main verification](https://github.com/niobium-nz/intelliman/actions/runs/50621423308) |

When work resumes, start in the existing feature worktree on the Mac. From any checkout of this repository, use `git worktree list` to locate it. Fetch the branch from origin if working on another machine. Review [AGENTS.md](../AGENTS.md), the [owner decisions](06_Decisions_and_Conversation_Context.md) and the [delivery plan](03_Delivery_Plan.md). Check current GitHub issues and compare the branch with current protected main before editing.

## What works and what is missing

The original Sender A selection is an opaque reference. Direct needs a private mapping from a logical alias to a verified address. Edge receives logical aliases only. The [existing transfer library](../scripts/direct/selection.cjs) and [synthetic rehearsal](development/direct-worker.md#rehearse-the-original-test-destination-handoff) exercise that exchange without saving a GitHub secret.

This branch adds the sender half of the connection.

- [SenderSignIn](../src/Intelliman.Server/Poc/SenderSignIn.cs) isolates `Intelliman:SenderSignIn:TransferSelection` from group selection and earlier delivery trials. The selected Microsoft operator gets a 15-minute, nonrenewing cookie. Starting a preview requires more than 11 minutes left to allow the full ten-minute comparison.
- [TransferPage](../src/Intelliman.Server/Poc/TransferPage.cs) expects a loopback opener on the Mac and one browser message port. The operator checks the port and clicks **Connect Sender A**. The page checks the existing session and relays one preview and one release. The Mac peer is missing, so opening the page alone cannot complete this flow.
- [SelectionTransfer](../src/Intelliman.Server/Poc/SelectionTransfer.cs) validates the signed-in session, origin, operation, expiry and request and response fields. It forwards the two operations to the local supervisor.
- [AppHost](../src/Intelliman.AppHost/AzureModelExporter.cs) exports `sender-transfer.cjs` for the isolated TEST sender. The [access adapter](../scripts/direct/selection-access.cjs) checks existing credential files and uses the read-only inventory and ownership callbacks. The deployment template does not select this export. No live secret installer is connected.

## Verification at the checkpoint

The local run passed 366 .NET tests with 2,593 of 2,624 lines covered (98.82%) and 17 existing Node selection tests. The [middleware tests](../tests/Intelliman.Server.Tests/SenderSignInTests.cs) use a simulated identity provider and [fake supervisor](../tests/Intelliman.Server.Tests/TransferFixture.cs). The [AppHost tests](../tests/Intelliman.AppHost.Tests/AppHostModelTests.cs) inspect the export. These checks do not exercise a real browser exchange, the new adapter against a running supervisor, or a live TEST deployment.

With the [repository toolchain](development/build-and-run.md), run these checks from the feature worktree.

```sh
git status --short --branch
git diff --check origin/main...HEAD
node --check scripts/direct/selection-access.cjs
node --test scripts/direct/test-selection.cjs
bash scripts/ci/verify.sh
```

## Resume in this order

1. Exercise the new access adapter and the exported supervisor with synthetic inventory and disposable fixture files in an isolated environment. Cover missing or linked credentials, a different login, expired grants, two concurrent requests, interrupted release and changed membership. Verify that the adapter can never call a send operation.
2. Implement the private Mac peer. Keep the original file on the Mac. Pin the expected TEST origin, bind one browser port to the current operator window and test the full browser handshake with simulated sign-in. Verify the preview with `operator.compare` before showing group details. Require fresh private confirmation before `operator.decide(true)`. Pass the sealed reply to `operator.consume` only once. Test an expired preview and a disconnected peer.
3. Review the private secret installation and the TEST deployment binding separately. Keep addresses, credentials, proofs, files and screenshots out of Git, CI output, tickets and chat. Stop on uncertain writes and reconcile privately. Follow the [protected review process](pr-approval-handoff.md) before merging. Leave the original resolver in place until the [standby prerequisites](development/direct-worker.md#install-and-verify-the-first-test-standby) are verified.
4. Recheck [TEST access](development/deployment-inputs.md#inspect-access-before-the-first-direct-cutover) before any cutover. The last management check on the base commit found six scoped grants, empty queues and zero sender replicas. Both Edge trust bindings were absent. The hosted issuer and additional legacy and inherited queue access still need resolution. Recheck live state before relying on those observations. Do not remove unrelated grants or weaken isolation.

## Remaining MVP acceptance

All eight PoC checks passed. The owner approved functional MVP development in [#10](https://github.com/niobium-nz/intelliman/issues/10). Issues #11, #12, #13 and #15 were closed at this checkpoint.

| Open issue | Evidence still needed |
| --- | --- |
| [IM-108 #14](https://github.com/niobium-nz/intelliman/issues/14) | Live reader capture of text and captioned images, Blob and queue verification, and retained authentication after recreation. |
| [IM-110 #16](https://github.com/niobium-nz/intelliman/issues/16) | Protected sender operation and real queue delivery with Edge stopped, verified on the receiving phone. |
| [IM-111 #17](https://github.com/niobium-nz/intelliman/issues/17) | Isolated deployment, verified workload identity and data access, activation and scale to zero. |
| [IM-112 #18](https://github.com/niobium-nz/intelliman/issues/18) | Both source paths in TEST and a separately authorized narrow production pilot using the same image digest. |

Keep Reader B paused, preserve both existing logins and leave the original selection unchanged. Never replay F05 or IM-106. A live comparison requires the intended group, all current members, posting rights and control of two administrators to be verified privately. A transfer does not authorize delivery. Obtain fresh authorization for any new live messages.
