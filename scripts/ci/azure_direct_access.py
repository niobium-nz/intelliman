"""IM-111 (#17). Inspect the first Direct cutover's TEST prerequisites using ARM reads only."""
import json
import os
import re
import sys
from typing import NamedTuple
from urllib.parse import urlsplit
from uuid import UUID

import azure_activation as activation
import azure_direct as direct
import azure_direct_preview as preview
import azure_edge_identities as edge
import azure_sender as sender
import azure_state as state
import azure_test as host
import azure_worker as worker
from azure_test import require
from check_worker_parameters import unique

TABLE_WRITER = "0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3"
BLOB_WRITER = "ba92f5b4-2d11-453d-a403-e96b0029c9fe"
BUS_OWNER = "090c5cfd-751d-490a-894a-3ce6f1109419"
BUS_DATA = {activation.SENDER, activation.RECEIVER, BUS_OWNER}
AUDIENCE = "api://AzureADTokenExchange"
PURPOSES = ("storage", "publisher")
ISOLATED = "No other visible built-in bus data grants on dispatch queue"
RESTRICTED = "Named principals restricted to expected TEST assignments"


class Grant(NamedTuple):
    purpose: str
    path: str
    role: str
    label: str


def grants(scope):
    """The six fixed AppHost switches, shared by inspection and administrator preview."""
    media = scope + host.STORAGE + "/blobServices/default/containers/intelliman-media"
    tables = scope + host.STORAGE + "/tableServices/default/tables/"
    observations, progress = state.TABLES
    queue = scope + preview.QUEUE
    return {
        "edgePublish": Grant("publisher", queue, activation.SENDER, "Edge publish on dispatch queue"),
        "dispatcherReceive": Grant("dispatcher", queue, activation.RECEIVER, "Dispatcher receive on dispatch queue"),
        "dispatcherMedia": Grant("dispatcher", media, activation.BLOB_READER, "Dispatcher read on private media"),
        "edgeMedia": Grant("storage", media, BLOB_WRITER, "Edge write on private media"),
        "edgeObservations": Grant("storage", tables + observations, TABLE_WRITER, f"Edge access on {observations}"),
        "edgeProgress": Grant("storage", tables + progress, TABLE_WRITER, f"Edge access on {progress}"),
    }


def expected_trust(raw):
    if not raw:
        return {}
    settings = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(settings, dict) and set(settings) == set(PURPOSES), "Unexpected federation settings.")
    for value in settings.values():
        require(isinstance(value, dict) and set(value) == {"issuer", "subject"}
                and all(isinstance(v, str) and 1 <= len(v) <= 600 and v.isprintable()
                        and v == v.strip() and "*" not in v for v in value.values()),
                "Invalid issuer or subject.")
        issuer = value["issuer"]
        url = urlsplit(issuer)
        require(url.scheme == "https" and url.hostname and not any(c in issuer for c in "?#\\ ")
                and not re.search(r"%(?![0-9a-fA-F]{2})", issuer)
                and ("[" not in url.netloc or re.fullmatch(r"\[[^\]]+\](?::[0-9]+)?", url.netloc))
                and not url.netloc.endswith(":") and url.port != 0
                and url.username is None and url.password is None, "Invalid issuer.")
    require(settings["storage"]["subject"] != settings["publisher"]["subject"],
            "Edge workload subjects must be distinct.")
    return settings


def identity_paths(scope):
    paths = {purpose: f"{scope}{edge.TYPE}/{name}" for purpose, name in zip(PURPOSES, edge.NAMES, strict=True)}
    paths["dispatcher"] = scope + host.hosting_ids("Dispatcher")[2]
    return paths


class IdentityRecords(NamedTuple):
    owners: dict
    clients: dict
    bindings: dict


def identity_records(scope):
    owners, clients, bindings, seen = {}, {}, {}, set()
    for purpose, path in identity_paths(scope).items():
        name = path.split("/")[-1]
        item = host.read_resource(path, edge.VERSION)
        props = item["properties"]
        require(item["type"].lower() == edge.TYPE.lower() and item["name"] == name
                and item["location"].lower().replace(" ", "") == host.REGION
                and props["tenantId"].lower() == os.environ["EXPECTED_TENANT"].lower(),
                "Unexpected TEST identity.")
        for field in ("clientId", "principalId"):
            identifier = UUID(props[field])
            require(identifier.int and identifier not in seen, "Invalid or shared identity.")
            seen.add(identifier)
        owners[purpose] = str(UUID(props["principalId"]))
        clients[purpose] = str(UUID(props["clientId"]))
        if purpose != "dispatcher":
            require(item["tags"] == {"purpose": name.removesuffix("-identity")}, "Unexpected Edge purpose.")
        rows = host.get_list(path + "/federatedIdentityCredentials", edge.VERSION)
        require(isinstance(rows, list) and all(isinstance(r, dict) and isinstance(r.get("properties"), dict)
                                              for r in rows), "Incomplete TEST federation inventory.")
        bindings[purpose] = rows
    return IdentityRecords(owners, clients, bindings)


def matches_binding(rows, expected):
    if len(rows) != 1:
        return False
    props = rows[0]["properties"]
    return (props.get("audiences") == [AUDIENCE] and not props.get("claimsMatchingExpression")
            and all(props.get(k) == expected[k] for k in ("issuer", "subject")))


def identities(scope, expected):
    records = identity_records(scope)
    bindings = records.bindings
    trust = {f"Edge {p} federation": p in expected and matches_binding(bindings[p], expected[p])
             for p in PURPOSES}
    trust["Dispatcher has no external federation"] = not bindings["dispatcher"]
    return records.owners, trust


def assignments(scope, owners):
    # Inspect this resource group and its descendants. Countercheck assignments inherited
    # at the group separately. Neither read requires Graph, names or data-plane tokens.
    group = scope.removesuffix("/providers/")
    prefix = f"/subscriptions/{os.environ['EXPECTED_SUBSCRIPTION']}/providers/Microsoft.Authorization/roleDefinitions/"
    queue = (scope + preview.QUEUE).lower()
    required = {(owners[g.purpose], g.path.lower(), g.role): g.label for g in grants(scope).values()}

    inherited = host.az("role", "assignment", "list", "--scope", group, "--include-inherited",
                        "--fill-principal-name", "false", "--fill-role-definition-name", "false")
    require(isinstance(inherited, list), "Unknown inherited assignment inventory.")
    restricted = not any(row["principalId"].lower() in owners.values() for row in inherited)
    seen = set()
    isolated = not any(row["principalId"].lower() not in owners.values()
                       and row["roleDefinitionId"].split("/")[-1].lower() in BUS_DATA for row in inherited)
    for row in host.get_list(scope + "Microsoft.Authorization/roleAssignments", "2022-04-01"):
        props = row["properties"]
        identity, path = props["principalId"].lower(), props["scope"].lower()
        if identity not in owners.values():
            # A legacy sender grant still matters when its consumer has been paused.
            if ((path == queue or queue.startswith(path + "/"))
                    and props["roleDefinitionId"].split("/")[-1].lower() in BUS_DATA):
                isolated = False
            continue
        role = props["roleDefinitionId"].lower()
        key = (identity, path, role.removeprefix(prefix.lower()))
        if (not role.startswith(prefix.lower()) or key not in required or key in seen
                or props.get("condition") or props.get("principalType") != "ServicePrincipal"):
            restricted = False
            continue
        seen.add(key)
    return {**{label: key in seen for key, label in required.items()},
            ISOLATED: isolated, RESTRICTED: restricted}


def observe_resolver(scope, domain, identity):
    """Inspect the desired and active templates without opening the operator endpoint."""
    item = host.read_resource(scope + sender.RESOURCE, host.APP_VERSION)
    mode = worker.IDLE if item["properties"]["configuration"].get("ingress") is None else worker.OBSERVER
    current, count = worker.snapshot(scope, domain, identity, mode, "")
    props = current["properties"]
    require(item.get("etag") == current.get("etag") and all(
        props[k] == item["properties"][k] for k in ("latestReadyRevisionName", "configuration", "template")),
        "Unexpected resolver change during observation.")
    ingress = "absent" if mode == worker.IDLE else "attached"
    print(f"TEST resolver ingress {ingress}. Replicas {count}.")
    return current, mode, count


def baseline(scope, *, allow_detached):
    # A stopped app can still have draining replicas. Check every revision and both Basic queues.
    direct.isolation(scope)
    sender.check_storage(scope)
    domain, client = sender.context(scope)
    current, mode, count = observe_resolver(scope, domain, client)
    require(count == 0 and (mode == worker.OBSERVER or (allow_detached and mode == worker.IDLE)),
            "Expected the idle TEST resolver.")
    props = current["properties"]
    # Ingress is application configuration. Removing it need not change the active revision.
    return mode, props["latestReadyRevisionName"], current.get("etag"), props["configuration"], props["template"]


def inspect():
    require(os.environ.get("OPERATION") == "inspect-direct-access" and not os.getenv("TRIAL")
            and not os.getenv("WINDOW_START"), "Use inspection with blank trial and window.")
    return inspect_access(expected_trust(os.environ.pop("EDGE_FEDERATION", "")), allow_detached=True)


def inspect_access(expected, *, allow_detached=False):
    if not expected:
        print("No expected federation configured. Both Edge trust checks will remain blocked.")
    scope = host.checked_scope()
    host.verify(scope + host.BUS, host.BUS)
    require(state.inventory()[1], "Missing application tables.")
    before = baseline(scope, allow_detached=allow_detached)
    owners, trust = identities(scope, expected)
    checks = {**trust, **assignments(scope, owners)}
    require(before == baseline(scope, allow_detached=allow_detached), "The observed resolver changed.")
    print("PASS - both PoC consumers stopped, both queues empty and resolver unchanged at zero.")
    for name, match in checks.items():
        print(("MATCH - " if match else "BLOCKED - ") + name)
    print("Management metadata only. No workload signed in, sent a message or changed resources.")
    return all(checks.values())


if __name__ == "__main__":
    try:
        matched = inspect()
    except Exception:
        sys.exit("STOP - Direct access inspection inconclusive. Check TEST privately.")
    result = "MATCHED" if matched else "BLOCKED"
    print("Direct access inventory " + result)
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            print("inventory=" + result, file=output)
