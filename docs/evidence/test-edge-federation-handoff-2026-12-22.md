# IM-111 TEST Edge federation and storage, 22 December 2026 NZDT

> **Dated evidence.** Use the [current engineering guide](../development/edge-pod.md) and [acceptance record](../development/current-engineering-status.md) for subsequent work. Any live action needs its own applicable authority.

This records one isolated TEST checkpoint for [IM-111 (#17)](https://github.com/niobium-nz/intelliman/issues/17). The source used for all Azure checks was [c1d106ead693](https://github.com/niobium-nz/intelliman/commit/c1d106ead6937b2c3c7c7a37edbc10893c77451e). No application implementation or workflow changed in this evidence commit.

| Step | Verified outcome |
| --- | --- |
| Public issuer | All four HTTPS discovery and key documents matched the expected bytes. The independent role-specific signing keys both passed the offline check. |
| Azure trust | Provider preview returned zero changes with defaults and exactly two creates when enabled. The one TEST deployment succeeded. Independent Azure readback matched the exact storage and publisher bindings and confirmed no Dispatcher federation. No role assignments changed during the trust installation. |
| Protected TEST inventory | The matching pair was installed in the GitHub TEST environment only. [Read-only Actions run](https://github.com/niobium-nz/intelliman/actions/runs/50914720561/job/157168169002) returned `MATCHED`, with both prior consumers stopped, the resolver at zero, and both queues empty. |
| Actual workload sign-in | On the operator Mac, the pinned Server image and the separately built .NET 10.0.405 checker completed one Entra exchange each for storage and publisher. The checker was built from a locked restore with warnings as errors. No access token was logged or retained. |
| Actual TEST storage | One bounded read/write test verified `SourceObservations`, `FacebookPollProgress` and the private media Blob container. It created only a fresh marker in each table and a 32-byte synthetic Blob, compared the contents, removed only the written versions, and checked the active records were absent. No existing data was touched. |

No application worker, Watcher, Dapr subscriber or WhatsApp session started. No messages were published and no PROD settings changed. These checks do not establish publisher queue delivery, SDK renewal, Dispatcher restart or end-to-end forwarding. No MVP issue was closed.

## Resume

- Do not reinstall the already verified trust or repeat the successful storage write. Use the [Edge runbook](../development/edge-pod.md) and the operator's original private receipts for inspection if needed.
- The existing manual Azure jobs require GitHub to report `main` as protected. This access check was dispatched before protection was removed. A subsequent Azure workflow must actually execute its job and return its expected result; do not mistake a skipped job for a passed deployment.
- The [standby runbook](../development/direct-worker.md#install-and-verify-the-first-test-standby) still needs the privately reconciled approved TEST destination and its protected configuration. Standby has no activation source. Account checks, live TEST publish and the PROD pilot are separate.
- Keep the [MVP issues](https://github.com/niobium-nz/intelliman/issues/2) open until their actual acceptance criteria are met. No tokens, private subjects, tenant IDs, destinations or raw service responses belong in the repository.
