# Cloud publication recovery loop (#23) — isolated candidate

> **Supporting reference.** [Schedule cloud recovery and materialize missing targets](publication-recovery-runtime.md).

A Dispatcher that is awake executes a scoped sweep immediately on startup,
then waits 30 seconds after each completed/bounded sweep before trying again.
Each sweep requests no more than two pages of 25 rows with a cooperative
25-second cancellation budget; it does not start an overlapping sweep when
the preceding one is slow. It awaits cancellation and exit; an adapter that
does not honor cancellation may delay shutdown, so never abandon it and
start concurrent publication. Existing conditional claims, backoff and fixed
query continuation govern recovery. Receipts contain only counts and finite
outcomes; no exception content, payload, source, provider identity or cursor
appears in the logging callback. Existing Edge publication is unchanged.

Register the scoped PublicationRecovery and TablePublicationScanStore with the
existing PublicationIntent repository and durable cursor repository (same
PublicationIntents table), matching routing/admission and outbox publisher.
Register PublicationRecoveryHostedService only on the explicitly enabled,
consuming Dispatcher, and TimeProvider.System if not already registered.
Do not register recovery during standby, interactive maintenance or stopped
mode; no Edge-dependent wake message exists. Existing host and deployment
defaults were not changed in this candidate.

Dispatcher's recovery publishes through its existing scoped Dapr component;
the receiving endpoint must admit exact pairs (Edge app/component and its
own Dispatcher app/component). Niobium.Messaging.Dapr 5.0.96 only accepts
one pair. The additive multi-pair overload is separately source-tested, not
published; do not configure a second publisher until the exact released
package is pinned and verified. The list matches routing metadata, not
identity authentication; retain native queue grants and Dapr scopes.

PublicationRecoveryTestState.bicep uses existing TEST storage, queue and
identities, declares PublicationIntents and TargetDeliveries and exact
table-scoped Storage Table Data Contributor grants to Edge storage and
Dispatcher on PublicationIntents, plus Dispatcher only on TargetDeliveries,
and queue-scoped Azure Service Bus Data Sender for Dispatcher. It does not alter preexisting
resource-wide grants, issuer, storage account, other tables, or apps. Existing
media read authority is required for recovery of immutable payloads. Inspect
native access/what-if before a separate TEST deployment.

PublicationRecoveryTestScale.bicep is output-only. It preserves existing
queue scaling and min=0/max=1 in consume mode, and optionally adds one UTC
cron window of 15 minutes each hour (00–15). This candidate cadence is explicit,
not a measured SLO. Both stopped and standby output no rules and disable
the hosted recovery flag. Queue activation remains possible outside the
window when consuming, and periodic recovery also executes then. This must
be composed into the existing host template explicitly; the projection does
not change any deployed Container App. KEDA cron does not itself execute
application code. See https://keda.sh/docs/2.21/scalers/cron/ and the existing
DirectWorker template. Actual ACA/KEDA acceptance, stopped-state readback,
no-edge recovery, queue/DLQ counts and restart evidence remain controlled TEST
work and are not established by offline source/build results.
