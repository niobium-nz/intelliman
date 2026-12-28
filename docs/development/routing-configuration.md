# Configure relay routes

<a id="rule-routing"></a>

<!-- rule:routing -->
Use the independent SourcePublicationV3 queue contract for the new plain MVP. The on-prem monitor configures only its own watched sources; the Azure sender configures a private source-to-destination policy, its own recipient map and its own policy revision. Keep the same queue and authenticated publisher boundary. Old v1/v2 routing references are historical compatibility only; do not require a shared revision or sender mapping in the monitor. Explicitly preserve old approved recipient bindings; reject unknown routes without successful acknowledgment and do not change sender policy while work is unresolved.
<!-- /rule -->

**Implementation**  [IndependentQueueSettings.cs](../../src/Intelliman.Server/Direct/IndependentQueueSettings.cs), [SenderOwnedRouting.cs](../../src/Intelliman.Core/Direct/SenderOwnedRouting.cs), [SourcePostPublication.cs](../../src/Intelliman.Contracts/Direct/SourcePostPublication.cs). For the separate historical v1/v2 or optional Preprocess paths, [RelaySettings.cs](../../src/Intelliman.Server/Direct/RelaySettings.cs), [PreprocessRouteSettings.cs](../../src/Intelliman.Server/Preprocessing/PreprocessRouteSettings.cs) and [DirectRouting.cs](../../src/Intelliman.Core/Direct/DirectRouting.cs) retain their compatibility behavior.

**Checks**  [IndependentQueueSettingsTests.cs](../../tests/Intelliman.Server.Tests/IndependentQueueSettingsTests.cs), [IndependentQueueContractTests.cs](../../tests/Intelliman.Core.Tests/IndependentQueueContractTests.cs), [DirectDispatchTests.cs](../../tests/Intelliman.Server.Tests/DirectDispatchTests.cs). Old [RelaySettingsTests.cs](../../tests/Intelliman.Server.Tests/RelaySettingsTests.cs), [ScopedRoutingTests.cs](../../tests/Intelliman.Server.Tests/ScopedRoutingTests.cs), [PreprocessDisabledRouteTests.cs](../../tests/Intelliman.Server.Tests/PreprocessDisabledRouteTests.cs), [test_routing_references.py](../../scripts/ci/test_routing_references.py) continue to test historical compatibility.

See the [independent monitor and sender design](independent-roles.md). New role-specific config explicitly sets `Intelliman:Relay:QueueContract=SourcePublicationV3`. Keep the monitor's stable source aliases; the sender uses exactly those provider + source identifiers as independent logical inputs, not by copying its producer's private settings. A sender owns `SenderRoutingRevision`, `SenderRoutes:{FacebookPage|WhatsApp}:{sourceId}:Destinations` (ordered receiving aliases) and the `Destinations:{alias}:GroupId` map belonging to its own approved WhatsApp account. Physical group addresses, sender account, policy revision, destinations and release settings do not belong in monitor config or its neutral publication.

## Routing revision and destination references

**Historical v1/v2 compatibility only.** Previously `RoutingRevision`, `ROUTING_REFERENCES`, logical route destination aliases and `ConfigurationVersion` were shared. These are not inputs to the independent monitor. The old decoder and exact legacy paths remain for existing old messages and historical stored work; do not republish or reinterpret them as v3. A new receiver only accepts them with its explicit retained `LegacyDispatch:RoutingRevision`, `LegacyDispatch:AccountAlias` (same independently approved sender runtime) and historical `LegacyDispatch:Destinations` binding. Missing/ambiguous mapping refuses without acknowledgment. Do not reuse a new recipient map for old aliases or silently change recipients while work is outstanding. The old direct/preprocessing implementation and recorded outcomes remain historical evidence, not a prerequisite to start the new monitor or sender. Neutral MVP does not enable the legacy durable/preprocessing switches.

## Sources

See the [on-prem monitor example](../examples/mvp-edge-settings.illustrative.json).
A Facebook watcher chooses its backend at watcher level. Each Facebook source
sets its own `WatchStartUtc`, the inclusive cutoff on **publication time**,
not its polling time. Leave it fixed across restarts. The historical
`TrialPostId`/enabled-trial settings are not accepted by the current product
watcher in either environment; an explicit legacy `TrialEnabled=false` is
compatible. Never reinterpret a bounded trial as ordinary continuous polling.
Keep the current source alias when changing harmless settings so its tracked
history survives.

Set the WhatsApp `AccountAlias` on each source. If a host receives a shared
catalog with more than one reader account, an already-bound reader runtime can
select its account with `Watchers:WhatsApp:Runtime:AccountAlias`; it accepts
only that account's configured groups. This change does not provision or link
multiple runtime sessions. Do not point different account aliases at the same
saved session. One existing reader pod still owns one private account binding
and one dedicated reader volume.

[Onboarding UI #171](https://github.com/niobium-nz/intelliman/issues/171) manages linked accounts and receiving aliases. Use the [private operator](whatsapp-onboarding.md) for authorized account setup. The existing combined routing draft is historical, not a normal deployment handoff. The new sender selects its own approved mapping and verifies its installed account independently; the monitor never requires that catalog.
