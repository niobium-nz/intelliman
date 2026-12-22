"""IM-111 (#17). First Direct standby installation and read-only reconciliation in TEST."""
from copy import deepcopy
import hashlib
import http.client
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from typing import NamedTuple

import azure_direct_access as access
import azure_direct_preview as preview
import azure_resolver as resolver
import azure_sender as sender
import azure_test as host
import azure_worker as worker
import check_worker_parameters as bindings
from azure_test import require
from check_worker_parameters import route_settings as settings

NAME = "intelliman-test-direct-standby"
INSTALL = "install-standby"
INSPECT = "inspect-standby"


def history():
    # Names are case insensitive. Even an unsuccessful attempt blocks a replacement.
    rows = host.az("deployment", "group", "list", "--resource-group", host.GROUP,
                   "--query", "[].{name:name,state:properties.provisioningState}")
    require(isinstance(rows, list), "Incomplete TEST deployment history.")
    return [row["state"] for row in rows if row["name"].lower() == NAME]


def detached(scope, expected):
    observed = access.baseline(scope, allow_detached=True, allow_stopped=True)
    require(observed[0] == worker.IDLE, "Detach and verify the resolver first.")
    require(access.inspect_access(expected, allow_detached=True, allow_stopped=True), "Missing TEST access.")
    _, client = sender.context(scope)
    host.check_hosting(scope)
    require(worker.direct.component(scope, client), "Missing TEST queue component.")
    require(observed == access.baseline(scope, allow_detached=True, allow_stopped=True), "Resolver changed.")
    return observed


class Installed(NamedTuple):
    mode: str
    app: dict
    active_template: dict
    client: str
    storage: str


def inspect_installed(scope, image, model, version, aliases, expected):
    """Verify an idle Direct revision, or the one private operator replica."""
    require(history() == ["Succeeded"], "No confirmed standby deployment.")
    _, client = sender.context(scope)
    worker.guard(scope, client, activating=False)
    require(worker.direct.component(scope, client), "Missing TEST queue component.")
    require(access.state.inventory()[1], "Missing application tables.")
    storage = host.read_resource(scope + host.STORAGE, sender.STORAGE_API)["properties"]["primaryEndpoints"]["blob"]
    require(storage == "https://intellimanstdtest.blob.core.windows.net/", "Unexpected TEST media endpoint.")

    def read():
        path = scope + preview.APP
        item = host.read_resource(path, host.APP_VERSION)
        props = item["properties"]
        name = props["latestReadyRevisionName"]
        require(item["location"].lower().replace(" ", "") == host.REGION
                and props["provisioningState"] == "Succeeded" and props["runningStatus"] == "Running"
                and bindings.matches(sender.APP + "--[a-z0-9-]+", name)
                and props["latestRevisionName"] == name, "Unready TEST application.")
        scale = props["template"]["scale"]
        mode = "worker" if scale.get("rules") else "operator" if scale["minReplicas"] else "standby"
        require(expected is None or mode == expected, "Unexpected Direct mode.")
        count = int(mode == "operator")
        revision = preview.snapshot(scope, application=item, replicas=count)
        require(revision.lower() == (path + "/revisions/" + name).lower(), "Unexpected Direct revision.")
        active = host.read_resource(revision, host.APP_VERSION)["properties"]
        require(active["active"] is True and type(active["replicas"]) is int and active["replicas"] == count,
                "Unexpected Direct revision count.")
        actual = deepcopy(item)
        actual["properties"]["template"] = active["template"]
        for app in (item, actual):
            preview.check_application(app, scope, mode, image, model["vendor"], model["script"],
                                      version, aliases, client, storage, live=True)
        return Installed(mode, item, active["template"], client, storage)

    first = read()
    worker.direct.isolation(scope)
    require(read() == first, "Direct mode changed during inspection.")
    return first


def verify_installed(scope, image, model, version, aliases):
    inspect_installed(scope, image, model, version, aliases, "standby")
    print("PASS - Direct standby installed. Desired and active templates match the release at zero replicas.")
    print("No ingress, Dapr subscription, queue scaler or live account operation. Secret values were not read.")


def plan(options, scope, image, model, version, aliases):
    validation = host.az("deployment", "group", "validate", *options)
    require(not validation.get("error") and not validation["properties"].get("error")
            and validation["properties"].get("provisioningState") in (None, "Succeeded"),
            "Provider rejected standby.")
    result = host.az("deployment", "group", "what-if", *options, "--no-pretty-print",
                     "--no-prompt", "--result-format", "FullResourcePayloads")
    require(not result.get("potentialChanges") and not result.get("diagnostics") and
            all(not row.get("unsupportedReason") and row["changeType"] in ("Modify", "Ignore")
                for row in result["changes"]), "Unexpected standby scope.")
    preview.inspect_changes(result, scope)
    preview.inspect_release(result, scope, "standby", image, model["vendor"], model["script"],
                            version=version, aliases=aliases)


def write_once(method, path, version, properties, etag=None):
    # The CLI deployment client can repeat PUT after a lost response.
    arm = "management.azure.com"
    token = host.az("account", "get-access-token", "--resource", f"https://{arm}/",
                    "--subscription", os.environ["EXPECTED_SUBSCRIPTION"], "--query", "accessToken")
    require(isinstance(token, str) and token, "Missing TEST deployment credential.")
    headers = {"Authorization": "Bearer " + token}
    if etag:
        headers["If-Match"] = etag
    body = None
    if properties is not None:
        headers["Content-Type"] = "application/json"
        payload = {"properties": properties}
        if method == "PATCH":
            payload["location"] = host.REGION
        body = json.dumps(payload).encode()
    connection = http.client.HTTPSConnection(arm, timeout=60)
    try:
        connection.request(method, f"{path}?api-version={version}", body, headers)
        with connection.getresponse() as response:
            return response.status
    finally:
        connection.close()


def submit_once(scope, template, parameters):
    deployment = scope + "Microsoft.Resources/deployments/" + NAME
    version = "2025-04-01"
    print("Submitting the first TEST standby deployment once.", flush=True)
    status = write_once("PUT", deployment, version,
                        {"mode": "Incremental", "template": template, "parameters": parameters})
    # 200 means an update. Only a new deployment is expected here.
    require(status == 201, "Unconfirmed first standby request.")

    # Only read the fixed deployment's status. Never follow a redirect or a polling URL.
    for _ in range(60):
        state = host.read_resource(deployment, version)["properties"]["provisioningState"]
        if state == "Succeeded":
            return
        require(state in ("Accepted", "Running", "Creating"), "Unconfirmed standby deployment.")
        time.sleep(10)
    raise RuntimeError("Standby deployment still pending.")


def finish_stopped_install(scope, image, model, version, aliases, token):
    """Restore power only to the verified, unsubscribed new TEST standby."""
    path = scope + preview.APP
    initial = host.read_resource(path, host.APP_VERSION)
    if initial["properties"].get("runningStatus") == "Running":
        return  # The provider already restored app power; do not send another write.
    _, client = sender.context(scope)
    media = host.read_resource(scope + host.STORAGE, sender.STORAGE_API)["properties"]["primaryEndpoints"]["blob"]
    require(media == "https://intellimanstdtest.blob.core.windows.net/", "Unexpected TEST media endpoint.")

    def read():
        app = host.read_resource(path, host.APP_VERSION)
        props = app["properties"]
        name = props["latestRevisionName"]
        require(props["provisioningState"] == "Succeeded" and props["runningStatus"] == "Stopped"
                and bindings.matches(sender.APP + "--[a-z0-9-]+", name),
                "Expect the exact new standby revision at stopped power.")
        preview.check_application(app, scope, "standby", image, model["vendor"], model["script"],
                                  version, aliases, client, media, live=True)
        base = path + "/revisions"
        revisions = host.get_list(base)
        target = base + "/" + name
        require(sum(row["name"] == name and row["id"].lower() == target.lower() for row in revisions) == 1
                and all(type(row["properties"]["replicas"]) is int and row["properties"]["replicas"] == 0
                        for row in revisions) and host.get_list(target + "/replicas") == [],
                "Unexpected TEST standby replicas while stopped.")
        revision = host.read_resource(target, host.APP_VERSION)["properties"]
        require(type(revision["replicas"]) is int and revision["replicas"] == 0,
                "New standby revision is not at zero.")
        actual = deepcopy(app)
        actual["properties"]["template"] = revision["template"]
        preview.check_application(actual, scope, "standby", image, model["vendor"], model["script"],
                                  version, aliases, client, media, live=True)
        return app

    first = read()
    worker.guard(scope, client, activating=False)
    require(history() == ["Succeeded"], "No completed TEST standby deployment.")
    resolver.release_gate(token)
    require(read() == first, "TEST standby changed before power restoration.")
    status = write_once("POST", path + "/start", host.APP_VERSION, None, first.get("etag"))
    require(status in (200, 202), "Standby power restoration unconfirmed; inspect only.")
    for _ in range(36):
        time.sleep(5)
        props = host.read_resource(path, host.APP_VERSION)["properties"]
        require(props["template"] == first["properties"]["template"]
                and props["configuration"] == first["properties"]["configuration"],
                "The deployed TEST standby changed while restoring power.")
        require(props["provisioningState"] not in ("Failed", "Canceled"), "TEST standby restoration failed.")
        if (props["runningStatus"] == "Running" and props["provisioningState"] == "Succeeded"
                and props["latestRevisionName"] == props["latestReadyRevisionName"]):
            return
    raise RuntimeError("Standby power did not settle; inspect only.")


def checked_template(directory):
    path = host.template(directory, preview.TEMPLATE)
    raw = Path(path).read_bytes()
    require(hashlib.sha256(raw).hexdigest() == preview.TEMPLATE[1], "Standby template changed.")
    template = json.loads(raw)
    return path, template


def run(directory):
    operation = os.environ.get("OPERATION")
    require(operation in (INSPECT, INSTALL) and os.environ["ATTEMPT"] == "1" and not os.getenv("QUEUE_RUN"),
            "Use a fresh standby operation without a queue run.")
    # Remove private deployment inputs before any child process, including read-only checks.
    token = os.environ.pop("GH_TOKEN", "")
    trust = os.environ.pop("EDGE_FEDERATION", "")
    groups = os.environ.pop("DIRECT_DESTINATION_GROUPS", "")
    guard = os.environ.pop("DIRECT_GUARD_KEY", "")
    operator = os.environ.pop("DIRECT_OPERATOR_KEY", "")
    image = preview.candidate()
    path, template = checked_template(directory)
    model = template["variables"]
    scope = host.checked_scope()
    prior = history()
    if operation == INSPECT:
        require(not any((token, trust, groups, guard, operator)), "Unexpected secrets for standby check.")
        if not prior:
            access.baseline(scope, allow_detached=True, allow_stopped=True)
            print("NOT INSTALLED - no standby deployment found. Original resolver verified at zero.")
            return
        verify_installed(scope, image, model, *settings())
        return

    require(not prior, "Previous standby attempt. Inspect only.")
    expected = access.expected_trust(trust)
    require(expected and token, "Missing release or workload bindings.")
    version, aliases = settings()
    params = dict(mode="standby", configurationVersion=version, serverDigest=image.split(":")[-1],
                  destinationAliases=aliases, destinationGroups=json.loads(groups, object_pairs_hook=bindings.unique),
                  operatorKey=operator, guardKey=guard)
    bindings.check(params, mode="standby", version=version, image=image)
    resolver.release_gate(token)
    before = detached(scope, expected)
    with tempfile.TemporaryDirectory() as private:
        file = Path(private) / "parameters.json"
        data = json.dumps({key: {"value": value} for key, value in params.items()}).encode()
        require(len(data) <= 65536, "Oversized worker input.")
        with file.open("xb") as stream:
            stream.write(data)
        options = ["--resource-group", host.GROUP, "--mode", "Incremental", "--name", NAME,
                   "--validation-level", "Provider", "--template-file", path, "--parameters", "@" + str(file)]
        plan(options, scope, image, model, version, aliases)
        require(host.checked_scope() == scope and detached(scope, expected) == before, "Changed TEST target.")
        resolver.release_gate(token)
        require(history() == [] and host.template(directory, preview.TEMPLATE) == path
                and not file.is_symlink() and file.read_bytes() == data, "Standby inputs changed.")
        submit_once(scope, template, json.loads(data))
    if before[-1] == "Stopped":
        finish_stopped_install(scope, image, model, version, aliases, token)
    verify_installed(scope, image, model, version, aliases)


if __name__ == "__main__":
    try:
        os.umask(0o077)
        run(Path(sys.argv[1]))
    except Exception:
        sys.exit("STOP - TEST standby unconfirmed. Use inspect-standby and check deployment history. Do not retry a write.")
