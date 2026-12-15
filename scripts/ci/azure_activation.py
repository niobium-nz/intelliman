"""IM-103 F06. Inspect TEST hosting or submit a single fixed no-send fixture through Dapr."""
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

import azure_test as host
from azure_test import require

RECEIVER = "4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0"
SENDER = "69a216fc-b8fb-44d8-bc22-1f3c2cd27a39"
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


def queue(scope, name):
    return scope + host.BUS + "/queues/" + name


def grants(scope):
    owners = {}
    for role in host.ROLES:
        identity = host.hosting_ids(role)[2]
        owners[role] = host.read_resource(scope + identity, "2024-11-30")["properties"]["principalId"].lower()
    roles = set()
    for name in host.QUEUES:
        path = queue(scope, name)
        assignments = host.az("role", "assignment", "list", "--scope", path, "--fill-principal-name", "false",
                              "--fill-role-definition-name", "false")
        for item in assignments:
            if item["scope"].lower() == path.lower() and not item.get("condition"):
                roles.add((item["principalId"].lower(), name, item["roleDefinitionId"].split("/")[-1].lower()))
    checks = {
        "Dispatcher receive": (owners["Dispatcher"], DISPATCH, RECEIVER) in roles,
        "Preprocessor receive": (owners["Preprocessor"], PREPROCESS, RECEIVER) in roles,
        "Preprocessor send": (owners["Preprocessor"], DISPATCH, SENDER) in roles,
    }
    # Ask ARM about the authenticated caller, without Graph access or reading a bearer token.
    permissions = get_list(queue(scope, PREPROCESS) + "/providers/Microsoft.Authorization/permissions", "2022-04-01")
    checks["publisher send"] = any(
        not p.get("notDataActions") and not p.get("condition") and
        any(action.lower() == "microsoft.servicebus/*/send/action" for action in p.get("dataActions", []))
        for p in permissions)
    for label, present in checks.items():
        print(f"Queue access — {label}: {'found' if present else 'unconfirmed'}.")
    return all(checks.values())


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
    server, = props["template"]["containers"]
    env = {v["name"]: v.get("value") for v in server["env"]}
    require(server["name"] == "server" and server["image"] == host.IMAGE
            and env.get("Intelliman__TransportProbeRunId") == host.PROBE
            and env.get("Intelliman__Role") == role and env.get("Intelliman__Environment") == "TEST"
            and not server.get("args") and not server.get("command"),
            f"Unrecognized active workload for {role}.")
    count = props["replicas"]
    require(type(count) is int and count in (0, 1), f"Unexpected {role} replica count.")
    return name, count


def baseline(scope):
    require(queues_empty(scope), "Queue work present or counters unavailable. No publication allowed.")
    versions = {}
    for role in host.ROLES:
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
    require((operation == "inspect" and not trial) or (operation == "publish" and trial == host.PROBE),
            "Expected inspect or one explicit matching TEST trial.")
    scope = host.checked_scope()
    host.verify(scope + host.BUS, host.BUS)
    host.check_hosting(scope)
    access = grants(scope)
    versions = baseline(scope)
    if operation == "inspect":
        print("Inspection only. No message was published.")
        return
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
        sys.exit(f"F06 incomplete ({type(problem).__name__}). Do not replay a possible publication.")
