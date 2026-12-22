"""IM-111 (#17). Switch an installed, private TEST Dispatcher without replacing its secrets."""
from copy import deepcopy
import os
from pathlib import Path
import sys
import time

import azure_direct_access as access
import azure_direct_preview as preview
import azure_page_trial as page_trial
import azure_direct_standby as standby
import azure_resolver as resolver
import azure_sender as sender
import azure_test as host
import check_worker_parameters as bindings
from azure_test import require

INSPECT = "inspect-direct-mode"
TRANSITIONS = {
    "open-operator-mode": ("standby", "operator"),
    "close-operator-mode": ("operator", "standby"),
    "enable-worker-mode": ("standby", "worker"),
    "disable-worker-mode": ("worker", "standby"),
}


def change(scope, installed, target, image, model, version, aliases, trial=None):
    """Only mode-dependent fields of the checked DirectWorker model may change."""
    require((installed.mode, target) in TRANSITIONS.values(), "Unsupported Direct transition.")
    item = deepcopy(installed.app)
    props = item["properties"]
    template = props["template"]
    previous_suffix = template.pop("revisionSuffix", None)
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
    if trial is not None:
        # The exact old variant was checked by inspect_installed. Only this
        # TEST trial may replace the guard, and its exact predecessor is restored.
        supervisor["args"] = ["--eval", model["script"]]
    for row in supervisor["env"]:
        if row["name"] == "INTELLIMAN_SENDER_MODE":
            row["value"] = "worker" if consuming else "operator"
    preview.check_application(item, scope, target, image, model["vendor"], model["script"],
                              version, aliases, installed.client, installed.storage, live=True)
    patch = {"template": {"containers": template["containers"], "scale": scale}}
    if previous_suffix:
        # Do not reuse an image-refresh name for an ordinary mode transition.
        patch["template"]["revisionSuffix"] = None
    if "worker" in (installed.mode, target):
        patch["configuration"] = {"dapr": dapr}
    return patch


def check_access(scope, expected):
    owners, trust = access.identities(scope, expected)
    checks = {**trust, **access.assignments(scope, owners)}
    require(expected and all(checks.values()), "Direct access blocked.")


def wait_for_revision(scope, previous, target):
    path = scope + preview.APP
    revisions = path + "/revisions"
    # Worker startup may leave one replica until the 300s Azure scale-to-zero
    # cooldown ends. Give it two further minutes for polls and provider readback.
    attempts = 84 if target == "worker" else 60
    for _ in range(attempts):
        time.sleep(5)
        props = host.read_resource(path, host.APP_VERSION)["properties"]
        require(props["provisioningState"] not in ("Canceled", "Failed")
                and props["configuration"].get("ingress") is None, "Unsafe or failed update.")
        name = props["latestRevisionName"]
        if (props["provisioningState"] != "Succeeded" or name == previous
                or name != props.get("latestReadyRevisionName")):
            continue
        require(bindings.matches(sender.APP + "--[a-z0-9-]+", name), "Unexpected TEST revision.")
        stopped = props.get("runningStatus") == "Stopped"
        if props.get("runningStatus") != "Running" and not (target == "standby" and stopped):
            continue
        rows = host.get_list(revisions)
        # An old revision must drain. A new inert standby can need an explicit power-down.
        require(all(type(r["properties"]["active"]) is bool and type(r["properties"]["replicas"]) is int
                    for r in rows), "Unexpected TEST revision inventory.")
        ready = [r for r in rows if r["name"] == name]
        active = [r for r in rows if r["properties"]["active"]]
        if len(ready) != 1 or (active != ready and not (target == "standby" and stopped and not active)):
            continue
        current, = ready
        count = current["properties"]["replicas"]
        counts = (0, 1) if target == "standby" and not stopped else (int(target == "operator"),)
        if count not in counts or any(r["properties"]["replicas"] for r in rows if r is not current):
            continue
        revision = revisions + "/" + name
        require(current["id"].lower() == revision.lower(), "Unexpected TEST revision ID.")
        instances = revision + "/replicas"
        running = host.get_list(instances)
        if len(running) != count:
            continue
        if target == "operator" and not preview.operator_replica_ready(running[0], instances, name):
            continue
        return name
    raise RuntimeError("Direct mode did not settle; inspect only.")


def resume_mode(scope, before, target, image, model, version, aliases, recheck):
    """After an authorized mode update, start only the confirmed new revision."""
    path = scope + preview.APP
    previous = before.app["properties"]["latestReadyRevisionName"]

    def read():
        item = host.read_resource(path, host.APP_VERSION)
        p = item["properties"]
        require(p["provisioningState"] not in ("Canceled", "Failed")
                and p["configuration"].get("ingress") is None, "Unsafe TEST mode update.")
        name = p["latestRevisionName"]
        if p["provisioningState"] != "Succeeded" or name == previous:
            return None
        require(bindings.matches(sender.APP + "--[a-z0-9-]+", name), "Unexpected TEST revision.")
        preview.check_application(item, scope, target, image, model["vendor"], model["script"],
                                  version, aliases, before.client, before.storage, live=True)
        if p["runningStatus"] == "Running":
            return item  # The platform already restored power.
        if p["runningStatus"] != "Stopped":
            return None
        versions = path + "/revisions"
        revision = versions + "/" + name
        rows = host.get_list(versions)
        require(all(type(r["properties"]["replicas"]) is int
                    and r["properties"]["replicas"] == 0 for r in rows),
                "An existing TEST sender replica prevents startup.")
        if not any(row["name"] == name and row["id"].lower() == revision.lower() for row in rows):
            return None
        require(host.get_list(revision + "/replicas") == [], "The new TEST revision has a replica already.")
        active = deepcopy(item)
        active["properties"]["template"] = host.read_resource(revision, host.APP_VERSION)["properties"]["template"]
        preview.check_application(active, scope, target, image, model["vendor"], model["script"],
                                  version, aliases, before.client, before.storage, live=True)
        return item

    for _ in range(36):
        time.sleep(5)
        item = read()
        if item is None:
            continue
        if item["properties"]["runningStatus"] == "Running":
            return
        recheck()
        standby.worker.direct.isolation(scope)
        require(read() == item, "TEST mode changed before restoring power.")
        status = standby.write_once("POST", path + "/start", host.APP_VERSION, None, item.get("etag"))
        require(status in (200, 202), "TEST mode start unconfirmed. Inspect only.")
        return
    raise RuntimeError("No new verified TEST revision to start.")


def run(directory):
    operation = os.getenv("OPERATION")
    require((operation == INSPECT or operation in TRANSITIONS)
            and os.environ["ATTEMPT"] == "1" and not os.getenv("QUEUE_RUN"),
            "Use a fresh Direct mode selection without a queue trial.")
    token = os.environ.pop("GH_TOKEN", "")
    trust = os.environ.pop("EDGE_FEDERATION", "")
    require(not any(os.environ.pop(k, "") for k in (
        "DIRECT_DESTINATION_GROUPS", "DIRECT_OPERATOR_KEY", "DIRECT_GUARD_KEY")),
        "Do not pass private installation inputs.")
    image = preview.candidate()
    _, template = standby.checked_template(directory)
    scope = host.checked_scope()
    if operation == INSPECT:
        require(not token and not trust and not os.getenv("TEST_PAGE_TRIAL"),
                "Unexpected Direct inspection inputs.")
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
    version, aliases = standby.settings()
    base_model = template["variables"]
    trial = page_trial.parse(os.environ.pop("TEST_PAGE_TRIAL", ""), operation, aliases)
    trial_model = page_trial.worker_model(base_model, trial)

    def for_mode(mode):
        return (scope, image, trial_model if mode == "worker" else base_model, version, aliases)

    source_inputs, target_inputs = for_mode(source), for_mode(target)
    resolver.release_gate(token)
    before = standby.inspect_installed(*source_inputs, source)
    if enabling:
        check_access(scope, expected)
    patch = change(scope, before, target, *target_inputs[1:], **({"trial": trial} if trial else {}))
    require(host.checked_scope() == scope, "Changed TEST scope.")
    require(standby.inspect_installed(*source_inputs, source) == before, "Direct source changed.")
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
    if enabling and before.app["properties"]["runningStatus"] == "Stopped":
        def recheck():
            check_access(scope, expected)
            resolver.release_gate(token)
        resume_mode(scope, before, target, *target_inputs[1:], recheck)
    name = wait_for_revision(scope, previous, target)
    if target == "standby":
        standby.quiesce(*target_inputs, recheck=lambda: resolver.release_gate(token),
                        **({"restore_stopped": True} if trial else {}))
    after = standby.inspect_installed(*target_inputs, target)
    require(after.app["properties"]["latestRevisionName"] == name and after.client == before.client
            and after.storage == before.storage, "Different Direct target.")
    if enabling:
        check_access(scope, expected)
    if trial:
        require(target != "standby" or after.app["properties"]["runningStatus"] == "Stopped",
                "TEST trial standby did not stop.")
        print("The TEST one-photo guard was enabled." if target == "worker" else "Stopped TEST standby restored.")
    print(f"PASS - private TEST {target} mode verified. Replicas {int(target == 'operator')}.")
    print("No session request or publication. Keep publishers paused until independently verified.")


if __name__ == "__main__":
    try:
        run(Path(sys.argv[1]))
    except Exception:
        sys.exit("STOP - Direct TEST mode unconfirmed. Keep publishers paused. Use inspect-direct-mode only.")
