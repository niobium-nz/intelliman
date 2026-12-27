# Official first-wave hosted main CI acceptance

> **Historical record.** [Update package versions and build profiles](dependency-baseline.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

25 December 2026 UTC. Exact signed package consumer commit [3db4ce845946decd38dc04a63eb9e1cd41801ebf](https://github.com/niobium-nz/intelliman/commit/3db4ce845946decd38dc04a63eb9e1cd41801ebf) is verified actual remote main, fast-forward from `d63bc91d7be40004d9172a1435fd2f5ddf8965c3`, no force/rule change. See [public signed release](official-first-wave-release.md) and [official locked/local integration](official-first-wave-integration.md). Normal package graph Dapr, Messaging.ServiceBus, Waha all 5.0.122. Reverse Platform.ServiceBus was released but not an application dependency; optional Waha history/invitation and AI remain disabled.

All three expected hosted workflows on that exact main push completed successfully:

| Workflow | Verified outcome |
|---|---|
| [Intelliman verification #840](https://github.com/niobium-nz/intelliman/actions/runs/51708116686), job 159845424453 | Success; actual 158/158 Core, 532/532 Server, 56/56 AppHost = 746/746, combined 8,940/9,872 (90.56%, threshold90%), all original module thresholds. Original ordinary lock restore/build, offline Python/Node, private dashboard fictional actions, actual Chrome loopback onboarding fixture, private operator proxy, separate readback, telemetry and protected model compilation passed. Linux Server image built/checked with external networking disabled, no public publish. Reports retained by workflow. |
| [Onboarding WAHA contract #56](https://github.com/niobium-nz/intelliman/actions/runs/51708114594) | Success; offline pinned no-account two-slot named stop/recreate with local SQLite/durable session. No real QR/provider account. |
| [Native Edge staging #96](https://github.com/niobium-nz/intelliman/actions/runs/51708114603) | Both prepared-reader and blank-reader disposable hosted matrix jobs succeeded; runner-local engine and network-disabled stopped staging. Unrequested operator engine/helper build jobs skipped by original conditions. No physical user host used. |

The local signed-package coverage receipt was 90.58%; hosted fresh run independently measured 90.56%. Do not treat local/provisional packages as actual artifact versions, or hosted verification as public image publication or actual cloud rollout.

Relevant trackers updated individually: [#19](https://github.com/niobium-nz/intelliman/issues/19#issuecomment-8053342174), [#20](https://github.com/niobium-nz/intelliman/issues/20#issuecomment-8053346269), [#22](https://github.com/niobium-nz/intelliman/issues/22#issuecomment-8053351312), [#23](https://github.com/niobium-nz/intelliman/issues/23#issuecomment-8053356628), [#28](https://github.com/niobium-nz/intelliman/issues/28#issuecomment-8053362929), [#29](https://github.com/niobium-nz/intelliman/issues/29#issuecomment-8053367268). #28 shared tested/published/pinned criterion additionally checked. All relevant issue dependencies and actual controlled/provider/deployment acceptance remain open.

No public Docker image, actual service start, real account, source/destination/route, paid provider, membership/invitation, or existing TEST/PROD operation occurred from this integration. Main verification workflows are separate from manual image/activation. This docs-only checkpoint is preserved on combined draft to avoid a redundant main CI run solely for receipt; include it with the next approved code integration.
