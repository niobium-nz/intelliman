"""IM-111 (#17). Inspect the first Direct cutover's TEST prerequisites using ARM reads only."""
import json
import os
import sys
from typing import NamedTuple
from uuid import UUID

import azure_activation as activation
import azure_direct as direct
import azure_direct_preview as preview
import azure_edge_identities as edge
import azure_sender as sender
import azure_state as state
import azure_test as host
import azure_worker as worker
from azure_test import QUEUE_ADMIN_SETTING, require
from check_worker_parameters import AUDIENCE, PURPOSES, expected_trust, unique

TABLE_WRITER = "0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3"
TABLE_READER = "76199698-9eea-4c19-bc75-cec21354c6b6"
BLOB_WRITER = "ba92f5b4-2d11-453d-a403-e96b0029c9fe"
BUS_OWNER = "090c5cfd-751d-490a-894a-3ce6f1109419"
BUS_DATA = {activation.SENDER, activation.RECEIVER, BUS_OWNER}
QUEUE_POLICY = "No unexpected visible built-in data roles on the TEST dispatch queue"
RESTRICTED = "Named principals restricted to expected TEST assignments"
DESIGNATED = "owner-designated TEST data owner"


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


def prepared_state_grants(scope):
    """Exact independently prepared TEST recovery grants, optional to the older Direct check.

    These are not the six required bootstrap grants and not grant-deployment
    switches.  Staging later state must not block a working Direct release.
    """
    expected = f"/subscriptions/{os.environ['EXPECTED_SUBSCRIPTION']}/resourceGroups/{host.GROUP}/providers/"
    if scope.lower() != expected.lower():
        return ()
    tables = scope + host.STORAGE + "/tableServices/default/tables/"
    queue = scope + preview.QUEUE
    # PublicationRecoveryTestState, RecoveryControlTestState, ReplayTestState,
    # SessionNoticeTestState, DashboardTestAccess, HistoryRecoveryTestState.
    # Each tuple fixes the already-owned identity, physical scope and exact role.
    table_grants = (
        ("storage", "PublicationIntents", TABLE_WRITER),
        ("dispatcher", "PublicationIntents", TABLE_WRITER),
        ("dispatcher", "TargetDeliveries", TABLE_WRITER),
        ("dispatcher", "RecoveryControl", TABLE_WRITER),
        ("dispatcher", "OperatorReplayExecutions", TABLE_WRITER),
        ("storage", "SessionRecoveryNotices", TABLE_WRITER),
        ("dispatcher", "SessionRecoveryNotices", TABLE_WRITER),
        ("dispatcher", "SourceObservations", TABLE_READER),
        ("dispatcher", "FacebookPollProgress", TABLE_READER),
        ("storage", "SourceHistoryCoverage", TABLE_WRITER),
        ("storage", "SourceHistoryWatermarks", TABLE_WRITER),
    )
    return tuple(Grant(owner, tables + name, role, name) for owner, name, role in table_grants) + (
        Grant("dispatcher", queue, activation.SENDER, "Dispatcher recovery publication"),
    )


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


def identities(scope, expected, *, expected_records=None):
    records = identity_records(scope)
    require(expected_records is None or records == expected_records, "TEST identity inventory changed.")
    bindings = records.bindings
    trust = {f"Edge {p} federation": p in expected and matches_binding(bindings[p], expected[p])
             for p in PURPOSES}
    trust["Dispatcher has no external federation"] = not bindings["dispatcher"]
    return records.owners, trust


def queue_admin_designation(scope, owners):
    """One existing human subscription grant, designated privately by the TEST owner."""
    raw = os.environ.get(QUEUE_ADMIN_SETTING, "")
    if not raw:
        return None
    subscription = f"/subscriptions/{os.environ['EXPECTED_SUBSCRIPTION']}".lower()
    require(scope.lower() == f"{subscription}/resourcegroups/{host.GROUP}/providers/".lower()
            and len(raw) <= 256, "Invalid TEST queue administrator designation.")
    item = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(item, dict) and set(item) == {"principalId", "assignmentId"},
            "Invalid TEST queue administrator designation.")
    principal, assignment = (item[key] for key in ("principalId", "assignmentId"))
    for identifier in (principal, assignment):
        require(isinstance(identifier, str) and UUID(identifier).int and str(UUID(identifier)) == identifier,
                "Invalid TEST queue administrator designation.")
    require(principal not in owners.values(), "Workload cannot be the designated TEST queue administrator.")
    return principal, assignment


def assignments(scope, owners, *, overlap=None):
    # Optional operator diagnostics expose only fixed categories, not counts, principal
    # names, IDs or assignment paths. The configured owner grant is noted separately.
    def record(role, location):
        if overlap is not None:
            label = {activation.SENDER: "sender", activation.RECEIVER: "receiver", BUS_OWNER: "data owner"}[role]
            overlap.add((location, label))

    # Inspect this resource group and its descendants. Countercheck assignments inherited
    # at the group separately. Neither read requires Graph, names or data-plane tokens.
    group = scope.removesuffix("/providers/")
    subscription = f"/subscriptions/{os.environ['EXPECTED_SUBSCRIPTION']}".lower()
    auth = f"{subscription}/providers/microsoft.authorization/"
    prefix = auth + "roledefinitions/"
    queue = (scope + preview.QUEUE).lower()
    designated = queue_admin_designation(scope, owners)

    def is_designated_owner(row, props):
        # The designated human keeps Azure queue admin rights. This check classifies
        # expected TEST access; it does not isolate the queue from that human.
        if (not designated or props["principalId"].lower() != designated[0]
                or str(row.get("id", "")).lower() != auth + "roleassignments/" + designated[1]
                or str(props.get("scope", "")).lower() != subscription
                or props["roleDefinitionId"].lower() != prefix + BUS_OWNER
                or props.get("principalType") != "User"
                or props.get("condition") not in (None, "") or props.get("conditionVersion") not in (None, "")):
            return False
        if overlap is not None:
            overlap.add(("subscription", DESIGNATED))
        return True

    required = {(owners[g.purpose], g.path.lower(), g.role): g.label for g in grants(scope).values()}
    optional = {(owners[g.purpose], g.path.lower(), g.role) for g in prepared_state_grants(scope)}
    allowed = set(required) | optional

    inherited = host.az("role", "assignment", "list", "--scope", group, "--include-inherited",
                        "--fill-principal-name", "false", "--fill-role-definition-name", "false")
    require(isinstance(inherited, list), "Unknown inherited assignment inventory.")
    restricted = not any(row["principalId"].lower() in owners.values() for row in inherited)
    seen = set()
    within_policy = True
    for row in inherited:
        if row["principalId"].lower() not in owners.values():
            definition = row["roleDefinitionId"].split("/")[-1].lower()
            if definition in BUS_DATA and not is_designated_owner(row, row):
                within_policy = False
                record(definition, "resource group or inherited")
    for row in host.get_list(scope + "Microsoft.Authorization/roleAssignments", "2022-04-01"):
        props = row["properties"]
        identity, path = props["principalId"].lower(), props["scope"].lower()
        if identity not in owners.values():
            # A legacy sender grant still matters when its consumer has been paused.
            definition = props["roleDefinitionId"].split("/")[-1].lower()
            if ((path == queue or queue.startswith(path + "/")) and definition in BUS_DATA
                    and not is_designated_owner(row, props)):
                within_policy = False
                location = ("dispatch queue" if path == queue else
                            "Service Bus namespace" if path == (scope + host.BUS).lower() else
                            "resource group or inherited")
                record(definition, location)
            continue
        role = props["roleDefinitionId"].lower()
        key = (identity, path, role.removeprefix(prefix))
        if (not role.startswith(prefix) or key not in allowed or key in seen
                or props.get("condition") or props.get("principalType") != "ServicePrincipal"):
            restricted = False
            continue
        seen.add(key)
    return {**{label: key in seen for key, label in required.items()},
            QUEUE_POLICY: within_policy, RESTRICTED: restricted}


def observe_resolver(scope, domain, identity, *, allow_stopped=False):
    """Inspect the desired and active templates without opening the operator endpoint."""
    item = host.read_resource(scope + sender.RESOURCE, host.APP_VERSION)
    before = item["properties"]
    mode = worker.IDLE if before["configuration"].get("ingress") is None else worker.OBSERVER
    stopped = before.get("runningStatus") == "Stopped"
    require(not stopped or (allow_stopped and mode == worker.IDLE), "Unexpected stopped TEST resolver.")
    # Only the first standby handoff can accept the original resolver explicitly
    # stopped; the same revision, storage, queue and zero-replica checks still apply.
    options = {"stopped": True} if stopped else {}
    current, count = worker.snapshot(scope, domain, identity, mode, "", **options)
    props = current["properties"]
    require(item.get("etag") == current.get("etag") and all(
        props.get(k) == before.get(k) for k in ("latestReadyRevisionName", "configuration", "template", "runningStatus")),
        "Unexpected resolver change during observation.")
    ingress = "absent" if mode == worker.IDLE else "attached"
    print(f"TEST resolver ingress {ingress}. Replicas {count}.")
    return current, mode, count


def baseline(scope, *, allow_detached, allow_stopped=False):
    # A stopped app can still have draining replicas. Check every revision and both Basic queues.
    direct.isolation(scope)
    sender.check_storage(scope)
    domain, client = sender.context(scope)
    current, mode, count = observe_resolver(scope, domain, client, allow_stopped=allow_stopped)
    require(count == 0 and (mode == worker.OBSERVER or (allow_detached and mode == worker.IDLE)),
            "Expected the idle TEST resolver.")
    props = current["properties"]
    # Ingress is application configuration. Removing it need not change the active revision.
    return mode, props["latestReadyRevisionName"], current.get("etag"), props["configuration"], props["template"], props.get("runningStatus")


def inspect():
    require(os.environ.get("OPERATION") == "inspect-direct-access" and not os.getenv("TRIAL")
            and not os.getenv("WINDOW_START"), "Use inspection with blank trial and window.")
    return inspect_access(expected_trust(os.environ.pop("EDGE_FEDERATION", "")), allow_detached=True)


def inspect_access(expected, *, allow_detached=False, expected_records=None, allow_stopped=False):
    if not expected:
        print("No expected federation configured. Both Edge trust checks will remain blocked.")
    scope = host.checked_scope()
    host.verify(scope + host.BUS, host.BUS)
    require(state.inventory()[1], "Missing application tables.")
    before = baseline(scope, allow_detached=allow_detached, allow_stopped=allow_stopped)
    owners, trust = identities(scope, expected, expected_records=expected_records)
    overlap = set()
    checks = {**trust, **assignments(scope, owners, overlap=overlap)}
    require(before == baseline(scope, allow_detached=allow_detached, allow_stopped=allow_stopped), "The observed resolver changed.")
    print("PASS - both PoC consumers stopped, both queues empty and resolver unchanged at zero.")
    for name, match in checks.items():
        print(("MATCH - " if match else "BLOCKED - ") + name)
    for location, role in sorted(overlap):
        if role == DESIGNATED:
            print("RETAINED - owner-designated TEST subscription Data Owner grant. "
                  "The designated administrator still has TEST queue data access.")
        else:
            print(f"REVIEW - other visible {role} permission: {location}.")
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
