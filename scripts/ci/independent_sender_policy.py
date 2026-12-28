"""Offline sender-only stopped model and private parameter projection.

No provider requests, credentials acquisition, writes or deployment. The input
is the already approved sender account/group binding and the sender's own
mapping from stable source identities to its own receiving aliases. It does
not reopen a combined draft or need the monitor's settings or release.
"""
from copy import deepcopy
import catalog_worker_inputs as catalog
from catalog_test_models import replace_one
from prepared_sender_standby import template as stopped_template
import check_worker_parameters as checks

CONTRACT = "SourcePublicationV3"


def source_id(value):
    # This deployment projection uses .NET environment paths. The actual
    # source identifier remains case sensitive, but paths must not collide.
    checks.require(checks.matches(r"[0-9A-Za-z_.-]{1,128}", value) and "__" not in value
                   and not value.endswith("_"), "sender source identity")
    return value


def policy(value, binding, environment):
    selected, aliases = catalog.binding(binding, environment)
    checks.require(isinstance(value, dict) and set(value) == {"revision", "routes", "retainedLegacy"},
                   "sender policy fields")
    revision = checks.check_revision(value["revision"])
    routes = value["routes"]
    checks.require(isinstance(routes, list) and 0 < len(routes) <= 128, "sender route inventory")
    seen = set()
    for route in routes:
        checks.require(isinstance(route, dict) and set(route) == {"provider", "sourceId", "destinations"}
                       and route["provider"] in ("FacebookPage", "WhatsApp"), "sender route fields")
        identity = route["provider"], source_id(route["sourceId"]).lower()
        checks.require(identity not in seen, "ambiguous sender source path")
        seen.add(identity)
        checks.check_aliases(route["destinations"])
        checks.require(set(route["destinations"]) <= set(aliases), "unapproved sender destination")
    retained = value["retainedLegacy"]
    if retained is not None:
        checks.require(isinstance(retained, dict) and set(retained) == {"routingRevision", "accountAlias", "destinationGroups"}
                       and retained["accountAlias"] == selected["accountAlias"], "retained sender binding")
        checks.check_revision(retained["routingRevision"])
        checks.group_aliases(retained["destinationGroups"])
    return {"revision": revision, "routes": deepcopy(routes), "retainedLegacy": deepcopy(retained)}


def parameters(binding, sender_policy, digest, keys, environment):
    """Existing private sender parameters, never a combined deployment draft.

    No worker start is admitted by this projection; any later change or
    transition needs independent sender-owned pending/in-flight-work custody.
    """
    selected = policy(sender_policy, binding, environment)
    result = catalog.parameters(binding, selected["revision"], digest, "standby", keys, environment)
    fields = result["parameters"]
    del fields["configurationVersion"]
    fields["senderPolicy"] = {"value": selected}
    return result


def template(source, environment):
    """Derive only the role-specific config from the exact existing one-app model.

    Use the existing stopped-only projection/pinned model, with explicit
    source matches so a change in the base template never silently applies.
    Keep the original legacy compiled contract intact for historical evidence.
    This returned source has no operational caller or admission by itself.
    """
    source = stopped_template(source, environment)
    source = replace_one(source, "@minLength(1)\n@maxLength(128)\nparam configurationVersion string",
                         "@secure()\nparam senderPolicy object")
    source = replace_one(source, "var destinations = [for (alias, index) in destinationAliases: {", """// Sender-owned source and destination mapping only. No monitor deployment input.
var policyRoutes = flatten(map(senderPolicy.routes, route => map(range(0, length(route.destinations)), index => {
  name: 'Intelliman__SenderRoutes__${route.provider}__${route.sourceId}__Destinations__${index}'
  value: route.destinations[index]
})))
var legacyAliases = senderPolicy.retainedLegacy == null ? [] : map(items(senderPolicy.retainedLegacy.destinationGroups), entry => entry.key)
var legacySecrets = map(range(0, length(legacyAliases)), index => {
  name: 'legacy-destination-${index}'
  value: senderPolicy.retainedLegacy.destinationGroups[legacyAliases[index]]
})
var legacyEnvironment = map(range(0, length(legacyAliases)), index => {
  name: 'Intelliman__LegacyDispatch__Destinations__${legacyAliases[index]}__GroupId'
  secretRef: 'legacy-destination-${index}'
})
var legacyMeta = senderPolicy.retainedLegacy == null ? [] : [
  { name: 'Intelliman__LegacyDispatch__RoutingRevision', value: senderPolicy.retainedLegacy.routingRevision }
  { name: 'Intelliman__LegacyDispatch__AccountAlias', value: senderPolicy.retainedLegacy.accountAlias }
]
var destinations = [for (alias, index) in destinationAliases: {""")
    source = replace_one(source, "value: destinationGroups[destinationAliases[index]]\n      }))",
                         "value: destinationGroups[destinationAliases[index]]\n      }), legacySecrets)")
    source = replace_one(source, "{ name: 'Intelliman__RoutingRevision', value: configurationVersion }",
                         "{ name: 'Intelliman__Relay__QueueContract', value: 'SourcePublicationV3' }\n"
                         "            { name: 'Intelliman__SenderRoutingRevision', value: senderPolicy.revision }")
    source = replace_one(source, "            ...destinations\n", "            ...destinations\n"
                         "            ...policyRoutes\n            ...legacyMeta\n            ...legacyEnvironment\n")
    return source
