"""IM-111 (#17). First installation, image-only refresh and reconciliation in TEST standby."""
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
REFRESH = "refresh-standby"
ROLLBACK = "rollback-standby"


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
    replicas: int


def inspect_installed(scope, image, model, version, aliases, expected, *, allow_inert_replica=False):
    """Verify an idle Direct revision, or the one private operator replica."""
    require(not allow_inert_replica or expected == "standby", "Only inert standby can be drained.")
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
        scale = props["template"]["scale"]
        mode = "worker" if scale.get("rules") else "operator" if scale["minReplicas"] else "standby"
        stopped = props["runningStatus"] == "Stopped"
        require(item["location"].lower().replace(" ", "") == host.REGION
                and props["provisioningState"] == "Succeeded"
                and (props["runningStatus"] == "Running" or (stopped and mode == "standby"))
                and bindings.matches(sender.APP + "--[a-z0-9-]+", name)
                and props["latestRevisionName"] == name, "Unready TEST application.")
        require(expected is None or mode == expected, "Unexpected Direct mode.")
        path += "/revisions/" + name
        active = host.read_resource(path, host.APP_VERSION)["properties"]
        count = int(mode == "operator")
        if allow_inert_replica:
            require(type(active["replicas"]) is int and active["replicas"] in (0, 1),
                    "Unexpected standby replica count.")
            count = active["replicas"]
        revision = preview.snapshot(scope, application=item, replicas=count, **({"stopped": True} if stopped else {}))
        require(revision.lower() == path.lower(), "Unexpected Direct revision.")
        require(type(active["active"]) is bool and (active["active"] or stopped)
                and type(active["replicas"]) is int and active["replicas"] == count,
                "Unexpected Direct revision count.")
        actual = deepcopy(item)
        actual["properties"]["template"] = active["template"]
        for app in (item, actual):
            preview.check_application(app, scope, mode, image, model["vendor"], model["script"],
                                      version, aliases, client, storage, live=True)
        return Installed(mode, item, active["template"], client, storage, count)

    first = read()
    worker.direct.isolation(scope)
    require(read() == first, "Direct mode changed during inspection.")
    return first


def verify_installed(scope, image, model, version, aliases):
    current = inspect_installed(scope, image, model, version, aliases, "standby")
    print("PASS - Direct standby installed. Desired and ready revision templates match the release at zero replicas.")
    print(f"Azure TEST application power: {current.app['properties']['runningStatus']}.")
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


def quiesce(scope, image, model, version, aliases, *, recheck=None, restore_stopped=False):
    """Stop only a fully checked inert standby that Azure otherwise leaves running."""
    args = (scope, image, model, version, aliases, "standby")
    first = inspect_installed(*args, allow_inert_replica=True)
    if not first.replicas and (not restore_stopped or first.app["properties"]["runningStatus"] == "Stopped"):
        return  # A stopped app or an accepted naturally idle Running app already meets the goal.
    if recheck is not None:
        recheck()
    require(inspect_installed(*args, allow_inert_replica=True) == first,
            "TEST standby changed before power down.")
    path = scope + preview.APP
    status = write_once("POST", path + "/stop", host.APP_VERSION, None, first.app.get("etag"))
    require(status in (200, 202), "Standby power-down unconfirmed; inspect only.")
    before = first.app["properties"]
    for _ in range(36):
        time.sleep(5)
        props = host.read_resource(path, host.APP_VERSION)["properties"]
        require(all(props[k] == before[k] for k in ("template", "configuration", "latestRevisionName"))
                and props["provisioningState"] not in ("Failed", "Canceled"), "TEST standby changed during power down.")
        if props["runningStatus"] == "Stopped" and props["provisioningState"] == "Succeeded":
            base = path + "/revisions"
            if all(r["properties"]["replicas"] == 0 for r in host.get_list(base)):
                return
    raise RuntimeError("Standby power-down did not settle; inspect only.")


def checked_template(directory):
    path = host.template(directory, preview.TEMPLATE)
    raw = Path(path).read_bytes()
    require(hashlib.sha256(raw).hexdigest() == preview.TEMPLATE[1], "Standby template changed.")
    template = json.loads(raw)
    return path, template


def refresh(scope, previous, image, model, version, aliases, token, *, rollback=False):
    """Replace only the dispatcher image; never open ingress or restore active power."""
    pattern = r"docker[.]io/niobiumnz/intelliman@sha256:[a-f0-9]{64}"
    require(token and bindings.matches(pattern, previous) and bindings.matches(pattern, image) and previous != image,
            "Expected adjacent verified TEST release image digests.")
    old = (scope, previous, model, version, aliases, "standby")
    new = (scope, image, model, version, aliases, "standby")
    recheck = lambda: resolver.release_gate(token)
    recheck()
    before = inspect_installed(*old)
    properties = before.app["properties"]
    require(properties["runningStatus"] == "Stopped", "Refresh requires an explicitly stopped standby.")
    app_path = scope + preview.APP
    digest = image.rsplit(":", 1)[1][:16]
    suffix = ("b-" + digest + "-" + previous.rsplit(":", 1)[1][:12]) if rollback else "r-" + digest
    revision_name = sender.APP + "--" + suffix

    def history_check():
        rows = host.get_list(app_path + "/revisions")
        require(all(r["name"].lower() != revision_name for r in rows),
                "An image change to that revision was already attempted. Inspect only.")
        if rollback:
            # Verify the rollback target was previously installed on this exact stopped sender.
            # Do not activate or reuse its old configuration. The current standby stays authoritative.
            retired_name = sender.APP + "--r-" + digest
            records = [r for r in rows if r["name"] == retired_name]
            require(len(records) == 1, "Missing the previous installed TEST image revision.")
            path = app_path + "/revisions/" + retired_name
            retired = host.read_resource(path, host.APP_VERSION)
            props = retired["properties"]
            dispatcher = [c for c in props["template"]["containers"] if c["name"] == "dispatcher"]
            require(retired["id"].lower() == path.lower() and retired["name"] == retired_name
                    and props["provisioningState"] == "Provisioned" and props["active"] is False
                    and type(props["replicas"]) is int and props["replicas"] == 0
                    and len(dispatcher) == 1 and dispatcher[0]["image"] == image,
                    "Previous TEST image revision is not the verified inactive target.")
        else:
            # Preserve the original no-retry rule after any ambiguous image update.
            # A prior rollback to this digest does not make the normal path eligible.
            require(not any(bindings.matches(sender.APP + "--b-" + digest + "-[a-f0-9]{12}", r["name"])
                            for r in rows), "A rollback to that image was already attempted. Inspect only.")

    history_check()
    def with_image(template):
        result = deepcopy(template)
        dispatcher, = [c for c in result["containers"] if c["name"] == "dispatcher"]
        dispatcher["image"] = image
        return result

    def revision_content(template):
        result = deepcopy(template)
        # The expected generated name is checked separately. Compare like endpoints:
        # App GET adds server defaults that revision GET does not serialize.
        result.pop("revisionSuffix", None)
        return result

    desired = with_image(properties["template"])
    desired["revisionSuffix"] = suffix
    expected_revision = with_image(revision_content(before.active_template))

    recheck()
    require(host.checked_scope() == scope and inspect_installed(*old) == before,
            "TEST standby changed before refresh.")
    history_check()
    status = write_once("PATCH", app_path, host.APP_VERSION, {"template": desired}, before.app.get("etag"))
    require(status in (200, 202), "Image refresh outcome unconfirmed. Inspect only.")
    for _ in range(48):
        time.sleep(5)
        item = host.read_resource(app_path, host.APP_VERSION)
        current = item["properties"]
        require(current["provisioningState"] not in ("Failed", "Canceled")
                and current["configuration"] == properties["configuration"]
                and current["latestRevisionName"] in (properties["latestRevisionName"], revision_name),
                "Unexpected TEST state after the image-only refresh. Inspect only.")
        if (current["provisioningState"] != "Succeeded" or current["latestReadyRevisionName"] != revision_name):
            continue
        actual = inspect_installed(*new, allow_inert_replica=True)
        require(actual.app["properties"]["latestReadyRevisionName"] == revision_name
                and actual.app["properties"]["configuration"] == properties["configuration"]
                and revision_content(actual.active_template) == expected_revision,
                "The ready TEST revision differs from the image-only request.")
        quiesce(scope, image, model, version, aliases, recheck=recheck, restore_stopped=True)
        verified = inspect_installed(*new)
        require(verified.app["properties"]["runningStatus"] == "Stopped"
                and verified.app["properties"]["latestReadyRevisionName"] == revision_name
                and verified.app["properties"]["configuration"] == properties["configuration"]
                and revision_content(verified.active_template) == expected_revision,
                "The refreshed standby did not remain stopped on the expected revision.")
        print("PASS - changed only the TEST dispatcher image and revision name; verified stopped at zero.")
        return
    raise RuntimeError("TEST image refresh is still pending. Inspect only.")


def run(directory):
    operation = os.environ.get("OPERATION")
    require(operation in (INSPECT, INSTALL, REFRESH, ROLLBACK) and os.environ["ATTEMPT"] == "1" and not os.getenv("QUEUE_RUN"),
            "Use a fresh standby operation without a queue run.")
    if operation == ROLLBACK:
        require(os.environ.get("GITHUB_REF_PROTECTED") == "true" and not os.environ.get("TEST_CANDIDATE_SHA"),
                "A TEST rollback requires protected main.")
    # Remove private deployment inputs before any child process, including read-only checks.
    token = os.environ.pop("GH_TOKEN", "")
    trust = os.environ.pop("EDGE_FEDERATION", "")
    groups = bindings.compatible_env("DESTINATION_GROUPS", "DIRECT_DESTINATION_GROUPS", pop=True)
    guard = bindings.compatible_env("SENDER_GUARD_KEY", "DIRECT_GUARD_KEY", pop=True)
    operator = bindings.compatible_env("SENDER_OPERATOR_KEY", "DIRECT_OPERATOR_KEY", pop=True)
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

    if operation in (REFRESH, ROLLBACK):
        require(prior == ["Succeeded"] and not any((trust, groups, guard, operator)),
                "Expected an installed TEST standby, without installation inputs.")
        refresh(scope, os.environ.pop("PREVIOUS_CHECKED_IMAGE", ""), image, model, *settings(), token,
                rollback=operation == ROLLBACK)
        return

    require(not prior, "Previous standby attempt. Inspect only.")
    expected = access.expected_trust(trust)
    require(expected and token, "Missing release or workload bindings.")
    destination_groups = json.loads(groups, object_pairs_hook=bindings.unique)
    version, aliases = settings(destination_groups)
    params = dict(mode="standby", configurationVersion=version, serverDigest=image.split(":")[-1],
                  destinationAliases=aliases, destinationGroups=destination_groups,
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
    quiesce(scope, image, model, version, aliases, recheck=lambda: resolver.release_gate(token))
    verify_installed(scope, image, model, version, aliases)


if __name__ == "__main__":
    try:
        os.umask(0o077)
        run(Path(sys.argv[1]))
    except Exception:
        sys.exit("STOP - TEST standby unconfirmed. Use inspect-standby and check deployment history. Do not retry a write.")
