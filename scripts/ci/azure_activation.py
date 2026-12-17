"""IM-102/103. Inspect TEST replicas and prerequisites, manage F06 apps or submit a no-send fixture."""
from contextlib import contextmanager
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time

import azure_sender as sender
import azure_test as host
from azure_test import require

RECEIVER = "4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0"
SENDER = "69a216fc-b8fb-44d8-bc22-1f3c2cd27a39"
BLOB_READER = "2a2b9908-6ea1-4ae2-8e65-a410df84e7d1"
PUBLISHER = "intelliman-probe-test"
COMPONENT = Path(__file__).resolve().parents[1] / "poc/activation/publisher.yaml"
DAPR_SHA = "a568d820d42c80964759af9857a40549e2f573aaab4db53a71c9a25b12f05a35"
CONFIG_SHA = "9946b148937b0a53bf1afbca26d549cf7684c4794acb2608fa15c37d9ba8e197"
DISPATCH, PREPROCESS = host.QUEUES


def fixture():
    return {"dispatch": {
        "schemaVersion": 1, "jobId": host.PROBE, "routeId": "test-only", "configurationVersion": "poc-v1",
        "post": {"sourceId": "synthetic", "providerPostId": host.PROBE.replace("-", ""), "text": "F06 pass-through"},
        "destinations": [{"destinationId": "no-send"}]}, "profileVersion": "pass-through-v1"}


def get_list(path, version=host.APP_VERSION):
    response = host.az("rest", "--method", "get", "--url",
                       f"https://management.azure.com{path}?api-version={version}")
    require(not response.get("nextLink") and isinstance(response["value"], list), "Unexpected paged inventory.")
    return response["value"]


def inspect_sender_replicas(scope):
    """F03. Stay on the management plane. Even a health request would wake the sender."""
    domain, identity = sender.context(scope)
    sender.check_storage(scope)
    app_path = scope + sender.RESOURCE
    revisions = app_path + "/revisions"

    def snapshot():
        app = host.read_resource(app_path, host.APP_VERSION)
        sender.check_app(app, scope, domain, identity)
        props = app["properties"]
        name = props["latestReadyRevisionName"]
        require(props.get("runningStatus") == "Running" and re.fullmatch(re.escape(sender.APP) + r"--[a-z0-9-]+", name),
                "Expected a running TEST sender with a ready revision.")
        rows = get_list(revisions)
        require(all(type(row["properties"].get("active")) is bool for row in rows),
                "Unknown sender revision state.")
        for row in rows:
            if not row["properties"]["active"]:
                remaining = row["properties"].get("replicas")
                require(type(remaining) is int and remaining == 0, "Cannot rule out a draining sender revision.")
        active = [row for row in rows if row["properties"]["active"]]
        require(len(active) == 1 and active[0]["name"] == name
                and active[0]["id"].lower() == (revisions + "/" + name).lower(),
                "Expected only the ready TEST sender revision to be active.")
        count = active[0]["properties"]["replicas"]
        require(type(count) is int and count in (0, 1), "Unexpected sender replica count.")
        return name, count

    name, count = snapshot()
    path = revisions + "/" + name + "/replicas"
    replicas = get_list(path)
    require(len(replicas) == count and all(
        re.fullmatch(re.escape(name) + r"-[a-z0-9-]+", row["name"])
        and row["id"].lower() == (path + "/" + row["name"]).lower() for row in replicas),
        "Sender replica inventory and revision disagree. Check again after scaling settles.")
    require(snapshot() == (name, count), "Sender revision or count changed during inspection.")
    print(f"Observed TEST sender replicas — {count}. App running, one active revision.")
    print("Management reads only. No sender HTTP request, session check or message publication.")


def queue(scope, name):
    return scope + host.BUS + "/queues/" + name


def direct_roles(path):
    assignments = host.az("role", "assignment", "list", "--scope", path, "--fill-principal-name", "false",
                          "--fill-role-definition-name", "false")
    return {(item["principalId"].lower(), item["roleDefinitionId"].split("/")[-1].lower())
            for item in assignments if item["scope"].lower() == path.lower() and not item.get("condition")}


def explicit_send_action(path):
    # Match the explicit Service Bus send action. Do not infer access from a management role.
    permissions = get_list(path + "/providers/Microsoft.Authorization/permissions", "2022-04-01")
    return any(not p.get("notDataActions") and not p.get("condition") and
               any(action.lower() == "microsoft.servicebus/*/send/action" for action in p.get("dataActions") or ())
               for p in permissions)


def grants(scope):
    owners = {}
    for role in host.ROLES:
        identity = host.hosting_ids(role)[2]
        owners[role] = host.read_resource(scope + identity, "2024-11-30")["properties"]["principalId"].lower()
    roles = set()
    for name in host.QUEUES:
        for principal, role_id in direct_roles(queue(scope, name)):
            roles.add((principal, name, role_id))
    checks = {
        "Dispatcher receive": (owners["Dispatcher"], DISPATCH, RECEIVER) in roles,
        "Preprocessor receive": (owners["Preprocessor"], PREPROCESS, RECEIVER) in roles,
        "Preprocessor send": (owners["Preprocessor"], DISPATCH, SENDER) in roles,
    }
    # Ask ARM about the authenticated caller, without Graph access or reading a bearer token.
    checks["publisher send"] = explicit_send_action(queue(scope, PREPROCESS))
    for label, present in checks.items():
        print(f"Queue access — {label}: {'found' if present else 'unconfirmed'}.")
    return all(checks.values())


def inspect_sender(scope):
    """IM-101/102/103. Inspect the no-send baseline before any sender deployment or pairing."""
    flag = os.environ["OPERATOR_SETTING_AVAILABLE"]
    require(flag in ("true", "false"), "Invalid operator availability flag.")
    print("TEST operator setting — " + ("available, identity unverified." if flag == "true" else "unavailable."))
    host.verify(scope + host.STORAGE, host.STORAGE)
    principal = host.read_resource(scope + host.hosting_ids("Dispatcher")[2], "2024-11-30")["properties"]["principalId"]
    media = scope + host.STORAGE + "/blobServices/default/containers/intelliman-media"
    reader = (principal.lower(), BLOB_READER) in direct_roles(media)
    print("Dispatcher media container reader role — " + ("found." if reader else "unconfirmed."))
    path = queue(scope, DISPATCH)
    publish = explicit_send_action(path)
    print("Workflow send permission on dispatchpostcommand — " + ("found." if publish else "unconfirmed."))
    props = host.read_resource(path, "2024-01-01")["properties"]
    duration, limit = props["lockDuration"], props["maxDeliveryCount"]
    require(isinstance(duration, str) and re.fullmatch(r"PT(?:[1-5]M|[1-9][0-9]?S)", duration)
            and type(limit) is int and limit > 0, "Unexpected dispatch queue timing or delivery limit.")
    print(f"Dispatch queue — lockDuration={duration}, maxDeliveryCount={limit}.")
    print(f"F06 Dapr configuration — handlerTimeoutInSec={host.HANDLER_SECONDS}, lockRenewalInSec={host.RENEWAL_SECONDS}.")
    print("Queues empty." if queues_empty(scope) else "Queue work present or counters unconfirmed.")
    state = running(scope, "Dispatcher")
    print(f"Dispatcher app state — {state}.")
    if state == "Running":
        print(f"Observed Dispatcher replicas — {revision(scope, 'Dispatcher')[1]}.")
    print("Inspection only. No operator sign-in, role changes, message publication or WhatsApp access.")


def queues_empty(scope):
    empty = True
    for name in host.QUEUES:
        state = host.read_resource(queue(scope, name), "2024-01-01")["properties"]
        require(state["status"] == "Active", "An expected queue is inactive.")
        require(not (state.get("countDetails") or {}).get("deadLetterMessageCount"), "Dead letters detected.")
        if state.get("messageCount") != 0 or any((state.get("countDetails") or {}).values()):
            empty = False
    return empty


def revision(scope, role):
    app, resource, _ = host.hosting_ids(role)
    versions = get_list(scope + resource + "/revisions")
    active = [item for item in versions if item["properties"]["active"] is True]
    require(len(active) == 1, f"Expected one active revision for {role}.")
    item = active[0]
    props = item["properties"]
    name = item["name"]
    require(re.fullmatch(re.escape(app) + r"--[a-z0-9-]+", name)
            and item["id"].lower() == (scope + resource + "/revisions/" + name).lower(),
            f"Unrecognized active revision for {role}.")
    host.check_server(role, props["template"])
    count = props["replicas"]
    require(type(count) is int and count in (0, 1), f"Unexpected {role} replica count.")
    return name, count


def running(scope, role):
    resource = host.hosting_ids(role)[1]
    props = host.read_resource(scope + resource, host.APP_VERSION)["properties"]
    state = props.get("runningStatus")
    require(state in ("Running", "Stopped", "Progressing"), f"Unknown {role} running status.")
    # ARM can expose the requested power state while the operation is still being provisioned.
    provisioning = props.get("provisioningState")
    require(provisioning in ("Succeeded", "InProgress", "Updating"),
            f"Cannot confirm {role} provisioning. Inspect TEST.")
    return state if provisioning == "Succeeded" else "Progressing"


def diagnostics(role):
    # These logs are best-effort. Do not disclose raw service responses, message bodies or identities.
    args = ["az", "containerapp", "logs", "show", "--resource-group", host.GROUP,
            "--name", host.hosting_ids(role)[0], "--type", "system", "--tail", "100", "--only-show-errors"]
    try:
        result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=16)
    except subprocess.TimeoutExpired:
        return "unavailable"
    if result.returncode:
        return "unavailable"
    markers = ("KEDAScalerFailed", "KEDAScaleTargetActivated", "KEDAScaleTargetDeactivated",
               "FailedToPullImage", "ErrImagePull", "ImagePullBackOff", "Unauthorized",
               "AuthorizationFailed", "Forbidden", "UnauthorizedAccess", "DaprComponentError")
    return ", ".join(m for m in markers if m.lower() in result.stdout.lower()) or "no recognized markers"


def inspect(scope, access):
    empty = queues_empty(scope)
    print("Queues empty." if empty else "Queue work present or counters unconfirmed.")
    ready = access and empty
    for role in host.ROLES:
        state = running(scope, role)
        print(f"{role} app state: {state}.")
        if state != "Running":
            ready = False
            continue
        _, count = revision(scope, role)
        print(f"Observed {role} replicas: {count}.")
        if count or not access:
            print(f"{role} recent system markers: {diagnostics(role)}.")
        ready = ready and count == 0
    print("Cold baseline observed." if ready else "Live trial not ready.")
    print("Inspection only. No message was published.")


def change_power(scope, role, start):
    operation = "start" if start else "stop"
    resource = host.hosting_ids(role)[1]
    url = f"https://management.azure.com{scope}{resource}/{operation}?api-version={host.APP_VERSION}"
    # ARM can return 202 with an empty body. Confirm status through GETs rather than relying on stdout.
    result = subprocess.run(["az", "rest", "--method", "post", "--url", url, "--output", "none",
                             "--only-show-errors"], stdin=subprocess.DEVNULL, capture_output=True, timeout=90)
    require(result.returncode == 0, f"Cannot confirm {role} {operation} request. Inspect TEST.")
    target = "Running" if start else "Stopped"
    for _ in range(30):
        if running(scope, role) == target:
            print(f"PASS — {role} app state is {target}.")
            return
        time.sleep(5)
    raise RuntimeError(f"Cannot confirm {role} state. Inspect TEST.")


def manage(scope, access, start):
    require(access or not start, "Resolve TEST queue access before resuming.")
    source = "Stopped" if start else "Running"
    states = {role: running(scope, role) for role in host.ROLES}
    require("Progressing" not in states.values(), "An app is transitioning. Inspect TEST first.")
    require(queues_empty(scope), "Both queues must be empty before changing app state.")
    for role, state in states.items():
        if state == "Running":
            _, count = revision(scope, role)
            print(f"Observed {role} replicas: {count}. Recent system markers: {diagnostics(role)}.")
    for role, state in states.items():
        if state != source:
            print(f"{role} already {state}.")
            continue
        host.check_hosting(scope)
        require(running(scope, role) == source and queues_empty(scope), "State changed. Inspect TEST first.")
        change_power(scope, role, start)
    host.check_hosting(scope)
    target = "Running" if start else "Stopped"
    for role in host.ROLES:
        require(running(scope, role) == target, f"Cannot confirm final {role} state. Inspect TEST.")
    print("No message published. A manually stopped app is not a cold activation result.")


def baseline(scope):
    require(queues_empty(scope), "Queue work present or counters unavailable. No publication allowed.")
    versions = {}
    for role in host.ROLES:
        require(running(scope, role) == "Running", f"{role} must be enabled before measuring scale from zero.")
        name, count = revision(scope, role)
        print(f"Observed {role} replicas: {count}.")
        require(count == 0, "Both roles must be at zero before the trial.")
        versions[role] = name
    return versions


def exchange(key, body=None):
    connection = http.client.HTTPConnection("127.0.0.1", 3500, timeout=40 if body else 2)
    headers = {"dapr-api-token": key, "Content-Type": "application/json"}
    try:
        if body is None:
            connection.request("GET", "/v1.0/metadata", headers=headers)
        else:
            connection.request("POST", f"/v1.0/publish/{PUBLISHER}-bus/{PREPROCESS}", json.dumps(body), headers)
        response = connection.getresponse()
        if body is None:
            require(response.status == 200, "Cannot confirm publisher identity.")
            return json.load(response)
        require(response.status == 204, "Dapr did not confirm publication. Do not replay.")
    finally:
        connection.close()


@contextmanager
def publisher(binary):
    require(hashlib.sha256(binary.read_bytes()).hexdigest() == DAPR_SHA
            and hashlib.sha256(COMPONENT.read_bytes()).hexdigest() == CONFIG_SHA, "Publisher digest mismatch.")
    key = secrets.token_hex(32)
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copyfile(COMPONENT, Path(tmp) / "publisher.yaml")
        with subprocess.Popen([str(binary), "--app-id", PUBLISHER, "--resources-path", tmp,
                               "--dapr-listen-addresses", "127.0.0.1", "--enable-metrics=false"],
                              env=dict(os.environ, DAPR_API_TOKEN=key), stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
            try:
                for _ in range(30):
                    require(process.poll() is None, "Publisher exited before activation.")
                    try:
                        info = exchange(key)
                        break
                    except ConnectionRefusedError:
                        time.sleep(1)
                else:
                    raise RuntimeError("Publisher startup timed out.")
                component, = info["components"]
                require(info["id"] == PUBLISHER and info["runtimeVersion"] == "1.19.3-stablecomponents"
                        and not info.get("subscriptions") and component["name"] == PUBLISHER + "-bus"
                        and component["type"] == "pubsub.azure.servicebus.queues" and component["version"] == "v1",
                        "Unexpected publisher runtime or component.")
                print("PASS — Dapr 1.19.3 loaded the dedicated queue publisher without subscriptions.")
                yield key
            finally:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()


def receipt(scope, role, name):
    app, resource, _ = host.hosting_ids(role)
    replicas = get_list(scope + resource + "/revisions/" + name + "/replicas")
    if not replicas:
        return False
    replica, = replicas
    require(re.fullmatch(re.escape(name) + r"-[a-z0-9-]+", replica["name"]), "Unexpected replica name.")
    # Tail this replica's live console only. Never echo CLI diagnostics or unfiltered logs.
    try:
        result = subprocess.run(["az", "containerapp", "logs", "show", "--resource-group", host.GROUP,
                                 "--name", app, "--revision", name, "--replica", replica["name"],
                                 "--container", "server", "--type", "console", "--format", "text", "--tail", "200",
                                 "--only-show-errors"], capture_output=True, text=True, timeout=24,
                                stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return False
    marker = f"F06 transport probe {host.PROBE} accepted by {role}"
    return result.returncode == 0 and any(line.rstrip().endswith(marker) for line in result.stdout.splitlines())


def observe(scope, versions, start):
    seen, accepted = set(), set()
    while time.monotonic() - start < 360:
        for role, expected in versions.items():
            name, count = revision(scope, role)
            require(name == expected, "Active revision changed during the trial.")
            if count == 1 and role not in seen:
                seen.add(role)
                print(f"Observed one {role} replica at +{time.monotonic() - start:.1f}s.")
            if count == 1 and role not in accepted and receipt(scope, role, name):
                accepted.add(role)
                print(f"PASS — {role} accepted {host.PROBE} by +{time.monotonic() - start:.1f}s.")
        if accepted == set(host.ROLES) and queues_empty(scope):
            print("PASS — both callbacks observed and both TEST queues empty. No WhatsApp or Edge process.")
            return
        time.sleep(6)
    raise RuntimeError("Missing activation, receipt or final queue evidence. Inspect the trial before any new publication.")


def run(operation, trial, binary):
    require((operation in ("inspect", "inspect-sender", "inspect-sender-replicas") and not trial)
            or (operation in ("pause", "resume", "publish") and trial == host.PROBE),
            "Expected inspect or one explicit matching TEST trial.")
    scope = host.checked_scope()
    if operation == "inspect-sender-replicas":
        return inspect_sender_replicas(scope)
    host.verify(scope + host.BUS, host.BUS)
    host.check_hosting(scope)
    access = grants(scope)
    if operation == "inspect-sender":
        return inspect_sender(scope)
    if operation == "inspect":
        return inspect(scope, access)
    if operation in ("pause", "resume"):
        return manage(scope, access, start=operation == "resume")
    versions = baseline(scope)
    require(access, "Cannot confirm TEST queue permissions. Nothing published.")
    with publisher(binary) as key:
        require(baseline(scope) == versions, "Revision changed before publication.")
        print(f"Submitting one no-send input for {host.PROBE}. Do not replay on an uncertain result.", flush=True)
        start = time.monotonic()
        exchange(key, fixture())
        print(f"PASS — publisher HTTP 204 at +{time.monotonic() - start:.1f}s.")
    observe(scope, versions, start)


if __name__ == "__main__":
    try:
        run(os.environ["OPERATION"], os.getenv("TRIAL", ""), Path(os.environ["RUNNER_TEMP"]) / "daprd")
    except RuntimeError as problem:
        sys.exit(str(problem))
    except Exception as problem:
        if os.getenv("OPERATION") == "inspect-sender-replicas":
            sys.exit(f"Sender replica inspection incomplete ({type(problem).__name__}).")
        sys.exit(f"F06 incomplete ({type(problem).__name__}). Do not replay a possible publication.")
