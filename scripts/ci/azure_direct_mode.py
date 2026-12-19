"""IM-111 (#17). Switch an installed, private TEST Dispatcher without replacing its secrets."""
from copy import deepcopy
import os
from pathlib import Path
import sys
import time

import azure_direct_access as access
import azure_direct_preview as preview
import azure_direct_standby as standby
import azure_resolver as resolver
import azure_sender as sender
import azure_test as host
from azure_test import require

INSPECT = "inspect-direct-mode"
TRANSITIONS = {
    "open-operator-mode": ("standby", "operator"),
    "close-operator-mode": ("operator", "standby"),
    "enable-worker-mode": ("standby", "worker"),
    "disable-worker-mode": ("worker", "standby"),
}


def change(scope, installed, target, image, model, version, aliases):
    """Only mode-dependent fields of the checked DirectWorker model may change."""
    require((installed.mode, target) in TRANSITIONS.values(), "Unsupported Direct transition.")
    item = deepcopy(installed.app)
    props = item["properties"]
    template = props["template"]
    consuming = target == "worker"
    config = props["configuration"]
    # PATCH merges nested objects, including Dapr settings preserved from standby.
    dapr = None
    if consuming:
        dapr = dict(enabled=True, appId=sender.APP, appPort=8080, appProtocol="http")
        config["dapr"] = {**(config.get("dapr") or {}), **dapr}
    elif installed.mode == "worker":
        config.pop("dapr", None)
    rule = dict(name="queue", custom=dict(type="azure-servicebus", identity=scope + sender.IDENTITY,
                metadata=dict(namespace="intelliman-sb-test", queueName=host.QUEUES[0], messageCount="1")))
    scale = dict(minReplicas=int(target == "operator"), rules=[rule] if consuming else [])
    template["scale"].update(scale)

    server, supervisor = sender.check_sender_volume(template)
    for row in server["env"]:
        if row["name"] == "Intelliman__WhatsApp__Runtime__Enabled":
            row["value"] = str(target != "standby")
        elif row["name"] == "Intelliman__Dispatch__Enabled":
            row["value"] = str(consuming)
    for row in supervisor["env"]:
        if row["name"] == "INTELLIMAN_SENDER_MODE":
            row["value"] = "worker" if consuming else "operator"
    preview.check_application(item, scope, target, image, model["vendor"], model["script"],
                              version, aliases, installed.client, installed.storage, live=True)
    patch = {"template": {"containers": template["containers"], "scale": scale}}
    if "worker" in (installed.mode, target):
        patch["configuration"] = {"dapr": dapr}
    return patch


def check_access(scope, expected):
    owners, trust = access.identities(scope, expected)
    checks = {**trust, **access.assignments(scope, owners)}
    require(expected and all(checks.values()), "Direct access blocked.")


def wait_for_revision(scope, previous, target):
    path = scope + preview.APP
    for _ in range(60):
        time.sleep(5)
        props = host.read_resource(path, host.APP_VERSION)["properties"]
        require(props["provisioningState"] not in ("Canceled", "Failed")
                and props["configuration"].get("ingress") is None, "Unsafe or failed update.")
        name = props["latestRevisionName"]
        if (props["provisioningState"] != "Succeeded" or name == previous
                or name != props.get("latestReadyRevisionName")):
            continue
        rows = host.get_list(path + "/revisions")
        # Wait for the old revision to drain before the independent full inspection.
        active = [r["name"] for r in rows if r["properties"]["active"]]
        if active == [name] and all(r["properties"]["replicas"] == int(
                r["name"] == name and target == "operator") for r in rows):
            return name
    raise RuntimeError("Direct mode did not settle.")


def run(directory):
    operation = os.getenv("OPERATION")
    require((operation == INSPECT or operation in TRANSITIONS)
            and os.environ["ATTEMPT"] == "1" and not os.getenv("QUEUE_RUN"),
            "Use a fresh Direct mode selection without a trial.")
    token = os.environ.pop("GH_TOKEN", "")
    trust = os.environ.pop("EDGE_FEDERATION", "")
    require(not any(os.environ.pop(k, "") for k in (
        "DIRECT_DESTINATION_GROUPS", "DIRECT_OPERATOR_KEY", "DIRECT_GUARD_KEY")),
        "Do not pass private installation inputs.")
    image = preview.candidate()
    _, template = standby.checked_template(directory)
    scope = host.checked_scope()
    if operation == INSPECT:
        require(not token and not trust, "Unexpected Direct inspection inputs.")
        if not standby.history():
            access.baseline(scope, allow_detached=True)
            print("NOT INSTALLED - original TEST resolver verified at zero. No mode change available.")
            return
        current = standby.inspect_installed(scope, image, template["variables"], *standby.settings(), None)
        print(f"PASS - private TEST {current.mode} mode. Replicas {int(current.mode == 'operator')}.")
        print("Management inspection only. No account, message or permission operation.")
        return

    source, target = TRANSITIONS[operation]
    enabling = target != "standby"
    expected = access.expected_trust(trust)
    require(token and bool(expected) == enabling, "Unexpected Direct release or access settings.")
    inputs = (scope, image, template["variables"], *standby.settings())
    resolver.release_gate(token)
    before = standby.inspect_installed(*inputs, source)
    if enabling:
        check_access(scope, expected)
    patch = change(scope, before, target, *inputs[1:])
    require(host.checked_scope() == scope, "Changed TEST scope.")
    require(standby.inspect_installed(*inputs, source) == before, "Direct source changed.")
    if enabling:
        check_access(scope, expected)
    resolver.release_gate(token)
    # Keep publishers paused. These last reads cannot exclude a concurrent writer without an ETag.
    standby.worker.direct.isolation(scope)
    require(host.read_resource(scope + preview.APP, host.APP_VERSION) == before.app, "Direct app changed.")
    previous = before.app["properties"]["latestRevisionName"]
    print(f"Requesting one private TEST change from {source} to {target}.", flush=True)
    status = standby.write_once("PATCH", scope + preview.APP, host.APP_VERSION, patch, before.app.get("etag"))
    require(status in (200, 202), "Unconfirmed Direct mode update.")
    name = wait_for_revision(scope, previous, target)
    after = standby.inspect_installed(*inputs, target)
    require(after.app["properties"]["latestRevisionName"] == name and after.client == before.client
            and after.storage == before.storage, "Different Direct target.")
    if enabling:
        check_access(scope, expected)
    print(f"PASS - private TEST {target} mode verified. Replicas {int(target == 'operator')}.")
    print("No session request or publication. Keep publishers paused until independently verified.")


if __name__ == "__main__":
    try:
        run(Path(sys.argv[1]))
    except Exception:
        sys.exit("STOP - Direct TEST mode unconfirmed. Keep publishers paused. Use inspect-direct-mode only.")
