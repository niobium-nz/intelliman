"""Private stopped-deployment inputs from an independently verified prepared route.

No credential export, disk output, resource update or process start. The same
protected deployment job can consume this plan and its existing scoped runtime
keys; an Edge controller receives only its own selected reader/source profile.
"""
from copy import deepcopy
import re

import catalog_worker_inputs as catalog
from prepared_routing import identity, public_summary, require


def nested(values):
    result = {}
    for key, value in values.items():
        require(isinstance(key, str) and isinstance(value, str))
        parts = key.split(":")
        require(parts and all(parts))
        current = result
        for name in parts[:-1]:
            item = current.setdefault(name, {})
            require(isinstance(item, dict))
            current = item
        require(parts[-1] not in current)
        if parts[-1] in ("IntervalSeconds", "TimeoutSeconds", "BatchLimit"):
            require(re.fullmatch(r"[0-9]+", value))
            value = int(value)
        current[parts[-1]] = value

    def arrays(value):
        if isinstance(value, dict):
            output = {}
            for key, item in value.items():
                if key == "Destinations":
                    require(isinstance(item, dict) and set(item) == {str(index) for index in range(len(item))} and item)
                    output[key] = [arrays(item[str(index)]) for index in range(len(item))]
                else:
                    output[key] = arrays(item)
            return output
        return value
    return arrays(result)


def worker_binding(verified):
    stage = verified["environment"]
    selected = verified["sender"]
    result = {"environment": stage, "accountAlias": selected["accountAlias"], "slot": selected["slot"],
              "accountFingerprint": selected["accountFingerprint"], "destinationGroups": verified["senderGroups"]}
    return catalog.binding(result, stage)[0]


def edge_settings(stage, revision, kind, watcher, routes):
    # Ordinary Direct-mode settings use the exact existing configuration
    # grammar; no sender group addresses or runtime credentials are included.
    require(stage in ("TEST", "PROD") and kind in ("FacebookPage", "WhatsApp"))
    return {"Intelliman": {"Environment": stage, "Role": "Edge", "PipelineMode": "Direct",
        "Relay": {"Enabled": True}, "RoutingRevision": revision, "Dapr": {"PubSubName": "intelliman-edge-queues"},
        "Storage": {"ApplicationState": f"https://intellimanstd{stage.lower()}.table.core.windows.net",
                    "Media": f"https://intellimanstd{stage.lower()}.blob.core.windows.net"},
        "Watchers": {kind: watcher}, "Routes": {kind: routes}}}


def selected_routes(routes, sources):
    matches = {alias: route for alias, route in routes.items() if route["SourceId"] in sources}
    require(len(matches) == len(sources) and {route["SourceId"] for route in matches.values()} == set(sources))
    return matches


def required_queue(routes):
    return sum(route["NextHop"]["Kind"] == "Queue" for route in routes.values())


def plan(verified):
    stage, revision = verified["environment"], identity(verified["revision"])
    sender = worker_binding(verified)
    refs = catalog.references(sender, revision, stage)
    projected = nested(verified["workerSettings"])
    watchers, routes = projected["Watchers"], projected["Routes"]
    require(set(watchers) == set(routes) and set(watchers) <= {"FacebookPage", "WhatsApp"})
    edge = []
    if "FacebookPage" in watchers:
        watcher = deepcopy(watchers["FacebookPage"])
        watcher["Enabled"] = True
        watcher["Polling"]["Enabled"] = True
        subset = selected_routes(routes["FacebookPage"], watcher["Sources"])
        edge.append({"profile": "pages", "reader": None, "queueRoutes": required_queue(subset),
                     "settings": edge_settings(stage, revision, "FacebookPage", watcher, subset)})
    if "WhatsApp" in watchers:
        all_sources = watchers["WhatsApp"]["Sources"]
        reader_accounts = verified["readers"]
        require({item["AccountAlias"] for item in all_sources.values()} == {item["accountAlias"] for item in reader_accounts})
        for account in reader_accounts:
            sources = {name: value for name, value in all_sources.items() if value["AccountAlias"] == account["accountAlias"]}
            subset = selected_routes(routes["WhatsApp"], sources)
            watcher = {"Enabled": True, "Capture": {"Enabled": True}, "Runtime": {"AccountAlias": account["accountAlias"]},
                       "Sources": sources}
            edge.append({"profile": "reader", "reader": account, "queueRoutes": required_queue(subset),
                         "settings": edge_settings(stage, revision, "WhatsApp", watcher, subset)})
    else:
        require(not verified["readers"])
    require(edge and sum(len(next(iter(item["settings"]["Intelliman"]["Routes"].values()))) for item in edge) == verified["routeCount"])
    return {"environment": stage, "revision": revision, "binding": sender, "routingReferences": refs, "edge": edge,
            "queueRoutes": sum(item["queueRoutes"] for item in edge), "prepared": verified}


def sender_parameters(stopped_plan, server_digest, keys):
    # Only the selected receiving groups become dispatcher parameters. Stable
    # keys are supplied by the owning existing private runtime configuration;
    # neither the logical draft nor the public workflow inputs contain them.
    return catalog.parameters(stopped_plan["binding"], stopped_plan["revision"], server_digest,
                              "standby", keys, stopped_plan["environment"])


def summary(stopped_plan):
    result = public_summary(stopped_plan["prepared"])
    result.update({"edgeProfiles": len(stopped_plan["edge"]),
                   "pageProfiles": sum(item["profile"] == "pages" for item in stopped_plan["edge"]),
                   "queueRoutes": stopped_plan["queueRoutes"],
                   "requiresInstalledPreprocessor": stopped_plan["queueRoutes"] > 0,
                   "stoppedPlanPrepared": True})
    # Queue projections are not runnable until the actual installed independent
    # durable preprocessing/runtime overlay is verified. No activation here.
    return result
