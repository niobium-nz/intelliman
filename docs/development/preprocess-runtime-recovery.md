# IM-120 recovered working custody

> **Historical record.** [Route posts through the optional Preprocessor](preprocessor-worker.md). Check the [dated acceptance record](current-engineering-status.md) before relying on earlier status or running a procedure.

This is a privately verified source-integration checkpoint, not a released or deployed build. The previous local implementation was lost in a cloud executor reset. It was reconstructed and independently verified again rather than asserting a prior fixture receipt for revised source.

Fresh cloud proof (2026-12-24 UTC):
- SDK 10.0.405, exact Niobium private combined candidate `91c778f1e0bcf6a176ed6393b822bcc1b9cdd2b4` (Waha/Dapr/ServiceBus Release assemblies), exact Niobium.AI private source `1127d058a2ec2ae6aaaf0dd4c73baacd58a98ea8`, existing public Azure.Messaging.ServiceBus 7.20.2 and Niobium.Platform.Notification.Email.Resend 5.0.94. Zero build warnings/errors.
- 135/135 Core tests and 133/133 selected Server tests (PreprocessorRuntimeTests, PublicationStorageTests, PublicationRecoveryCompositionTests, DurableDispatchRuntimeTests, DirectDispatchTests, DirectHostTests, PagePollingTests, DurableSourceTests, DashboardEndpointTests). Includes actual Niobium conditional Table SDK with synthetic transports, exact typed Dapr callback, isolated fake IChatClient typed response, mixed routes and immutable transformed dispatch custody, and prior Direct regressions.
- At this historical source checkpoint Bicep 0.49.2 compiled the former `PreprocessorTest.bicep`: 14 resources, `enableWorker=false` default. The current canonical role source is `PreprocessorHost.bicep`, with explicit owning context and separate default-off provisioning and worker inputs.
- All provider/broker/storage verification was synthetic; no actual deployments, authenticated provider calls, new accounts, invitations, paid operations or production changes.

For private reproducibility, build the three Niobium source projects Release and use `-p:NiobiumReliabilitySourceRoot=<exact-checkout>` and `-p:NiobiumAISourceRoot=<exact-AI-checkout>` on the Intelliman build, with an isolated restore (no lockfile publication). Public adapter pins and lock files are deliberately not changed to invented or unpublished versions. Default public-pin build is not yet the released acceptance build. See [operation and rollout boundaries](preprocessor-worker.md). Source integration of separately recovered replay/group administration remains the next checkpoint.
