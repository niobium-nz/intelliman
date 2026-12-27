# Configure relay routes

<a id="rule-routing"></a>

<!-- rule:routing -->
Use Relay:Enabled and the same RoutingRevision across participating roles. Change the revision when routing or recipient bindings change. Select one explicit Destination or Queue next hop. Resolve aliases against a single verified sender account and its own destination map. Keep physical group addresses off Edge. Queue requires the durable preprocessing configuration, exact profile and eventual destinations. Reject competing settings, mixed account scope and silent fallback to Direct.
<!-- /rule -->

**Implementation**  [RelaySettings.cs](../../src/Intelliman.Server/Direct/RelaySettings.cs), [PreprocessRouteSettings.cs](../../src/Intelliman.Server/Preprocessing/PreprocessRouteSettings.cs), [DirectRouting.cs](../../src/Intelliman.Core/Direct/DirectRouting.cs)

**Checks**  [RelaySettingsTests.cs](../../tests/Intelliman.Server.Tests/RelaySettingsTests.cs), [ScopedRoutingTests.cs](../../tests/Intelliman.Server.Tests/ScopedRoutingTests.cs), [PreprocessDisabledRouteTests.cs](../../tests/Intelliman.Server.Tests/PreprocessDisabledRouteTests.cs), [test_routing_references.py](../../scripts/ci/test_routing_references.py)

Configure the next hop on each route. The route ID is a label; no prefix or
substring changes what a route does. `Relay:Enabled` enables the relay host
without selecting a route type.

| Next hop | What it means | Status |
| --- | --- | --- |
| `{"Kind":"Destination","Destinations":["north"]}` | Forward to the listed receiving-group aliases. Dapr still transports the typed dispatch job to the Dispatcher. | Implemented |
| `{"Kind":"Queue","Queue":"preprocesspostcommand"}` | Hand off to the Preprocessor's queue as the next hop, without going straight to a WhatsApp group. | Implemented behind [explicit preprocessing settings](preprocessor-worker.md) for [#26](https://github.com/niobium-nz/intelliman/issues/26) |

Legacy `Destinations` arrays outside `NextHop` remain Direct. Do not set both.
For Queue configure the sibling `Preprocess` block with `ProfileId`, `ProfileVersion` and `Destinations`. Direct routes reject this block. A Queue route requires the durable outbox, `Relay:PreprocessSource:Enabled` on Edge, the separate worker and `Relay:PreprocessorDispatch:Enabled` on the durable Dispatcher. The [Edge stager](edge-durable-staging.md) currently limits this option to TEST. Without preprocessing enabled, the ordinary route parser rejects Queue.

## Routing revision and destination references

Set `Intelliman:RoutingRevision` on the Edge and Dispatcher to the same
routing revision. In the operator shell/GitHub environment its name is
`ROUTING_REVISION`. A polling interval change does not require a new revision.
Change it when deploying changed routing or recipient bindings so a previously
queued command cannot be sent under the new bindings. Existing enqueued commands
keep their compatibility field pending a separate wire change.

The authoritative receiving-group bindings are one private JSON object mapping
group aliases to the Dispatcher account's verified groups. Store it as
`DESTINATION_GROUPS`. The installer derives its alias inventory from this map.
For an inspection, mode change or Edge setup, export **only** the derived
revision and alias list. From the trusted Dispatcher operator environment:

```sh
export ROUTING_REVISION=r1
python3 -I -B scripts/ci/check_worker_parameters.py routing-references \
  < /private/path/destination-groups.json > /private/path/routing-references.json
```

Use the resulting single-line JSON as `ROUTING_REFERENCES` in the matching
environment and on Edge when staging. Keep the original group map and both
`SENDER_GUARD_KEY` and `SENDER_OPERATOR_KEY` off Edge. Publishing the generated
references is not a route activation. Do not derive them from an Edge route file
or hand-maintain an independent alias list. Existing `DIRECT_*` values are
migration fallbacks; if an installed standby has a legacy alias order, preserve
that order when migrating its existing references. Do not alter existing
secrets or installed routes as part of changing the file format.

App configuration also accepts the old `ConfigurationVersion` and
`Direct:Enabled` during migration. Do not supply conflicting values.

## Sources

See the [Edge example](../examples/mvp-edge-settings.illustrative.json).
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

[Onboarding UI #171](https://github.com/niobium-nz/intelliman/issues/171) manages linked accounts and receiving aliases. Use the [private operator](whatsapp-onboarding.md) for authorized setup. One sender account owns each route. Use an array of `{"AccountAlias":"sender","GroupAlias":"north"}` references when aliases are scoped. An unscoped alias belongs to the configured sender. Keep the forms consistent within a route and resolve each verified binding at dispatch. Verify the installed account independently.
