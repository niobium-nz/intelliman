# Opt-in Dispatcher publication recovery (#23)

<a id="rule-recovery"></a>

<!-- rule:recovery -->
Run publication recovery only on an explicitly consuming hosted Dispatcher. Match its recovery publisher to native app identity and the authorized Dapr component. Keep Edge and Preprocessor publishers distinct. Maintain independent checkpoints for pending publications, acknowledged jobs missing targets and due targets. Bound each sweep and wait for cancellation before restarting that loop. Verify cron activation separately from work while awake.
<!-- /rule -->

**Implementation**  [DirectComposition.cs](../../src/Intelliman.Server/Direct/DirectComposition.cs), [PublicationRecoveryHostedService.cs](../../src/Intelliman.Server/Direct/PublicationRecoveryHostedService.cs), [DurableTargetRecoveryHostedService.cs](../../src/Intelliman.Server/Direct/DurableTargetRecoveryHostedService.cs)

**Checks**  [PublicationRecoveryCompositionTests.cs](../../tests/Intelliman.Server.Tests/PublicationRecoveryCompositionTests.cs), [PublicationRecoveryLoopTests.cs](../../tests/Intelliman.Core.Tests/PublicationRecoveryLoopTests.cs), [AcknowledgedPublicationRecoveryTests.cs](../../tests/Intelliman.Core.Tests/AcknowledgedPublicationRecoveryTests.cs), [TargetRecoveryTests.cs](../../tests/Intelliman.Core.Tests/TargetRecoveryTests.cs)

## Hosted admission

The shared role accepts the owning TEST or PROD profile. `LOCAL`, a non-consuming sender and an absent or mismatched native identity fail admission. For the exact identity checks see [DirectDispatch](../../src/Intelliman.Server/Direct/DirectDispatch.cs), [SenderRuntime](../../src/Intelliman.Server/Direct/SenderRuntime.cs) and the [relay migration](relay-parity-migration.md).

- Relay:PublicationRecovery:Enabled = true, Relay:Enabled = true,
  Dispatch:Enabled = true, WhatsApp:Runtime:Enabled = true.
- Set `Dapr:RecoveryPublisherAppId` to the owning app ID and `Dapr:PubSubName` to its scoped component. The native `CONTAINER_APP_NAME` must agree. Keep the existing Edge publisher pair and `dispatchpostcommand`. Verify the separate [Preprocessor publisher](preprocessor-worker.md) if enabled.
- Configure Storage:ApplicationState to the reviewed owning Table endpoint,
  existing Storage:Media and destination aliases/account, and the complete
  current Routes:WhatsApp and Routes:FacebookPage (where configured). Supply
  the same RoutingRevision and exact ordered source/route/destination mapping
  as the Edge capture configuration. The constructor snapshots these values
  and does not read watcher/provider settings on the cloud Dispatcher.
  A route for another sender or unknown alias fails startup; a frozen intent
  with a changed revision, source, route or ordered destinations becomes
  ActionRequired rather than silently republishing.
- Register the shared PublicationIntent and PublicationScanCursor repositories
  against the one existing PublicationIntents table. Existing Blob payload and
  media readers verify the original immutable bytes during recovery. The real
  Dapr publisher is used for a bounded startup/periodic sweep, with the same
  retry policy and conditional claims as Edge. No Edge wake or provider poll.
- Existing workers with the flag absent/false use their original one-pair Dapr
  subscription and do not register a hosted publication sweep.

## Scheduling and evidence

The [publication sweep](publication-recovery-scheduling.md) runs at startup and waits 30 seconds after each completed pass. Its cooperative budget is 25 seconds for up to two pages of 25. With durable dispatch, the [target worker](../../src/Intelliman.Server/Direct/DurableTargetRecoveryHostedService.cs) separately alternates [acknowledged materialization](acknowledged-publication-recovery.md) and [due targets](target-recovery-scheduling.md). Each pass has a cooperative 110-second budget and the same page limits, with 30 seconds between passes. See the [isolated UTC cron result](im117-cron-2000-actual-receipt.md) for the exact activation evidence.

## Original integration test

At Niobium source commit `97c88d3c22cd6c0e27dde4d359eb9e4d7fecb024`, the 5.0.96 package lacked exact publisher pairs. This test used a private assembly. The [current Server project](../../src/Intelliman.Server/Intelliman.Server.csproj) references the published Dapr adapter.

The synthetic integration exercises an Edge capture with persisted due work,
then constructs a fresh Dispatcher with the actual composition and in-memory
durable storage/transport. The sweep publishes the identical logical job and
media digest, acknowledges its durable intent, and rejects a changed routing
revision or corrupted media; standby and wrong role/pair cannot schedule
recovery. No actual hosts, provider calls, broker, Azure grants or deployment
were used. This does not establish external exactly-once delivery.

The separate durable target runtime now supplies both the acknowledged-publication
materialization scan and unfinished-target due scan. See [runtime handoff](m2-runtime-handoff.md).
Check the selected [deployment inputs](deployment-inputs.md), installed release, state tables, grants and scale projection before any further authorized TEST operation. No PROD action follows.
