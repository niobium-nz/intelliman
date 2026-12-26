# Configure relay routes

Configure the next hop on each route. The route ID is a label; no prefix or
substring changes what a route does. `Relay:Enabled` enables the relay host
without selecting a route type.

| Next hop | What it means | Status |
| --- | --- | --- |
| `{"Kind":"Destination","Destinations":["north"]}` | Forward to the listed receiving-group aliases. Dapr still transports the typed dispatch job to the Dispatcher. | Implemented |
| `{"Kind":"Queue","Queue":"preprocesspostcommand"}` | Hand off to the Preprocessor's queue as the next hop, without going straight to a WhatsApp group. | Planned in [#26](https://github.com/niobium-nz/intelliman/issues/26); rejected until there is a real Preprocessor |

Legacy `Destinations` arrays outside `NextHop` remain Direct; do not set both.
A queue route does not fall back to Direct. Where the AI service gets its later
destination and transform policy is part of [#26](https://github.com/niobium-nz/intelliman/issues/26),
not implied by a route name or environment variable.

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

[Onboarding UI #171](https://github.com/niobium-nz/intelliman/issues/171) will
list accounts, link a new account, and manage receiving group aliases within the
selected account. The same underlying account may be selected as a reader or
sender, but their runtime sessions and storage remain separate. A group alias
may be reused in a different account; future multi-account destination routing
must resolve both the account alias and the group alias, not the group alias
alone. The currently deployed Dispatcher still binds one sender account.
