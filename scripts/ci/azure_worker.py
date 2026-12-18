"""IM-103 #9. Move one approved TEST run off HTTPS and back without publishing or reading session files."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import azure_direct as direct
import azure_sender as sender
import azure_test as host
from azure_test import require

# Detached states have neither Dapr nor HTTP ingress. Only the next checked step can leave them.
APPROVAL = "approval"
SEALED = "offline approval"
WORKER = "paired worker"
IDLE = "offline observer"
OBSERVER = "observer"


def policy(mode, run_id):
    scripts = {APPROVAL: sender.CONSENT_SCRIPT, SEALED: sender.CONSENT_SCRIPT,
               WORKER: sender.DIRECT_SCRIPT, IDLE: sender.SCRIPT, OBSERVER: sender.SCRIPT}
    return {"allowed_scripts": (scripts[mode],), "detached": mode in (SEALED, IDLE),
            "expected_run": sender.queue_id(run_id) if mode in (APPROVAL, SEALED, WORKER) else None}


def web_settings(domain, identity):
    prefix = "Intelliman__SenderSignIn__"
    settings = {"AllowedHosts": "localhost;127.0.0.1;" + domain,
                "Intelliman__Environment": "TEST", "Intelliman__Role": "Dispatcher",
                prefix+"Enabled": "true", prefix+"ChooseDestination": "true", prefix+"Host": domain,
                prefix+"TenantId": os.environ["EXPECTED_TENANT"], prefix+"ManagedIdentityClientId": identity}
    refs = {prefix+"ClientId": "client", prefix+"OperatorId": "operator", prefix+"WahaKey": "observer"}
    return ([{"name": k, "value": v} for k, v in settings.items()]
            + [{"name": k, "secretRef": v} for k, v in refs.items()])


def patch_for(target, original, variables, scope, domain, identity, run_id):
    """Build a minimal ARM patch, then separately validate the expected state before the write."""
    app = deepcopy(original)
    props = app["properties"]
    config = props["configuration"]
    if target == SEALED:
        config["ingress"] = None
        patch = {"configuration": {"ingress": None}}
    elif target == OBSERVER:
        web = {"external": True, "allowInsecure": False, "targetPort": 8080, "transport": "auto",
               "traffic": [{"latestRevision": True, "weight": 100}]}
        config["ingress"] = dict(web, fqdn=domain)
        patch = {"configuration": {"ingress": web}}
    else:
        require(target in (WORKER, IDLE) and config.get("ingress") is None,
                "Never change worker code with an attached ingress.")
        spec = props["template"]
        server, supervisor = sorted(spec["containers"], key=lambda c: c["name"])
        if target == WORKER:
            config["dapr"] = {"enabled": True, "appId": sender.APP, "appPort": 8080, "appProtocol": "http"}
            rules = [{"name": "queue", "custom": {"type": "azure-servicebus", "identity": scope+sender.IDENTITY,
                      "metadata": {"namespace": "intelliman-sb-test", "queueName": host.QUEUES[0], "messageCount": "1"}}}]
            server["env"] = [{"name": "Intelliman__Environment", "value": "TEST"},
                             {"name": "Intelliman__Role", "value": "Dispatcher"},
                             {"name": "Intelliman__DirectProbe__RunId", "value": run_id},
                             {"name": "Intelliman__DirectProbe__Key", "secretRef": "observer"}]
            supervisor["args"][1] = variables["directScript"]
        else:
            config["dapr"] = None
            rules = []
            server["image"] = variables["server"]
            server["env"] = web_settings(domain, identity)
            supervisor["args"][1] = variables["script"]
            supervisor["env"] = [entry for entry in supervisor["env"] if entry["name"] == "INTELLIMAN_OBSERVER"]
        spec["scale"]["rules"] = rules
        patch = {"configuration": {"dapr": config["dapr"]},
                 "template": {"containers": spec["containers"], "scale": {"rules": rules}}}
    sender.check_app(app, scope, domain, identity, **policy(target, run_id))
    return patch


def guard(scope, identity, activating):
    sender.check_storage(scope)
    host.verify(scope + host.BUS, host.BUS)
    host.check_hosting(scope)
    direct.isolation(scope)
    if activating:
        require(direct.component(scope, identity), "The scoped paired Dapr component is missing.")
        require(direct.access(scope), "Confirm the temporary queue publisher permission first.")


def snapshot(scope, domain, identity, mode, run_id, *, stopped=False):
    expected = policy(mode, run_id)
    item, count = sender.replica_state(scope, domain, identity, stopped=stopped, **expected)
    props = item["properties"]
    secrets = props["configuration"]["secrets"]
    require(not props["configuration"].get("registries") and len(secrets) == 3
            and {entry["name"] for entry in secrets} == {"operator", "client", "observer"},
            "Unexpected TEST app secret names or registry.")
    # Check what is running independently of the app's desired template.
    path = scope+sender.RESOURCE+"/revisions/"+props["latestReadyRevisionName"]
    revision = host.read_resource(path, host.APP_VERSION)["properties"]
    require(type(revision["active"]) is bool and (stopped or revision["active"])
            and type(revision["replicas"]) is int and revision["replicas"] == count,
            "Paired revision changed during inspection.")
    actual = deepcopy(item)
    actual["properties"]["template"] = revision["template"]
    sender.check_app(actual, scope, domain, identity, **expected)
    return item, count


def is_stopped(scope):
    state = host.read_resource(scope + sender.RESOURCE, host.APP_VERSION)["properties"]["runningStatus"]
    require(state in ("Stopped", "Running"), "Sender power is in transition. Inspect again.")
    return state == "Stopped"


def power(scope, domain, identity, run_id, *, start, after_detach=False):
    # Stop only a detached, unsubscribed intermediate. Start only a verified final target.
    # No power operation is available on the approval page or the running queue worker.
    mode = (WORKER if run_id else OBSERVER) if start else (SEALED if run_id else IDLE)
    require(not after_detach or mode == SEALED, "Expected the detached approval for this run.")
    guard(scope, identity, mode == WORKER or after_detach)
    before, count = snapshot(scope, domain, identity, mode, run_id, stopped=start)
    if after_detach and count == 0:
        print("TEST offline approval at zero. No stop requested.")
        return
    if not start:
        require(count == 1, "Expected one detached replica. Inspect before proceeding.")
    action = "start" if start else "stop"
    url = f"https://management.azure.com{scope}{sender.RESOURCE}/{action}?api-version={host.APP_VERSION}"
    try:
        result = subprocess.run(["az", "rest", "--method", "post", "--url", url,
                                 "--only-show-errors", "--output", "none"], stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=90)
    except (subprocess.TimeoutExpired, OSError):
        raise RuntimeError("Uncertain TEST power request. Inspect without replay.") from None
    require(result.returncode == 0, "TEST power request unconfirmed. Inspect without replay.")
    target = "Running" if start else "Stopped"
    for _ in range(36):
        time.sleep(5)
        props = host.read_resource(scope + sender.RESOURCE, host.APP_VERSION)["properties"]
        if props.get("runningStatus") != target:
            continue
        keys = ("latestReadyRevisionName", "template")
        require(all(before["properties"][k] == props[k] for k in keys),
                "Sender changed during power operation. Inspect without replay.")
        # ARM can report Stopped before the old replica disappears. Only poll reads.
        if not start and host.get_list(scope + sender.RESOURCE + "/revisions/" +
                                       props["latestReadyRevisionName"] + "/replicas"):
            continue
        after, count = snapshot(scope, domain, identity, mode, run_id, stopped=not start)
        require(all(before["properties"][k] == after["properties"][k] for k in keys),
                "Sender changed during power operation. Inspect without replay.")
        print(f"TEST {mode} power — {target}. Replica count — {count}. No cold activation claim.")
        return
    raise RuntimeError("Sender power change unconfirmed. Inspect without replay.")


def change(scope, domain, identity, variables, run_id, before, after):
    guard(scope, identity, after in (SEALED, WORKER))
    stopped = before in (SEALED, IDLE) and is_stopped(scope)
    item, count = snapshot(scope, domain, identity, before, run_id, stopped=stopped)
    require(count == 0, "An active sender prevents this change. Wait for automatic scale-down.")
    old = item["properties"]["latestReadyRevisionName"]
    patch = patch_for(after, item, variables, scope, domain, identity, run_id)
    sender.patch_app(scope, item, patch)
    # Network-only changes may keep the same revision. A container change must roll it.
    for _ in range(60):
        time.sleep(5)
        current = host.read_resource(scope+sender.RESOURCE, host.APP_VERSION)
        props = current["properties"]
        require(props["provisioningState"] not in ("Failed", "Canceled"), "Sender update failed. Inspect before proceeding.")
        if props["provisioningState"] != "Succeeded" or props["latestRevisionName"] != props["latestReadyRevisionName"]:
            continue
        if "template" in patch and props["latestReadyRevisionName"] == old:
            continue
        if (props["configuration"].get("ingress") is None) != (after != OBSERVER):
            continue
        sender.check_app(current, scope, domain, identity, **policy(after, run_id))
        how = "confirmed manual stop at zero" if stopped else "observed zero"
        print(f"PASS — {how} before change and confirmed {after} configuration.")
        return stopped
    raise RuntimeError("Unconfirmed TEST update. Inspect the app before any further change.")


def inspect(scope, domain, identity, run_id):
    # Follow interrupted changes even if there is queued work or a permission has expired.
    sender.check_storage(scope)
    props = host.read_resource(scope+sender.RESOURCE, host.APP_VERSION)["properties"]
    supervisor, = [c for c in props["template"]["containers"] if c["name"] == "supervisor"]
    script = hashlib.sha256(supervisor["args"][1].encode()).hexdigest()
    detached = props["configuration"].get("ingress") is None
    modes = {sender.CONSENT_SCRIPT: SEALED if detached else APPROVAL,
             sender.SCRIPT: IDLE if detached else OBSERVER, sender.DIRECT_SCRIPT: WORKER}
    require(script in modes, "Unrecognized paired handoff state. No change requested.")
    mode = modes[script]
    stopped = is_stopped(scope)
    _, count = snapshot(scope, domain, identity, mode, run_id, stopped=stopped)
    if stopped:
        print("TEST app manually stopped. This cannot establish a cold baseline.")
    print(f"TEST sender state — {mode}. Replica count — {count}. No HTTP wake or publication.")
    print("State observation only. Verify broker, component and permissions separately before publication.")


def run(operation, directory):
    operations = {"activate-paired-worker": (APPROVAL, SEALED, WORKER),
                  "resume-offline-worker": (SEALED, WORKER),
                  "retire-paired-worker": (WORKER, IDLE, OBSERVER),
                  "cancel-offline-worker": (SEALED, IDLE, OBSERVER),
                  "restore-offline-worker": (IDLE, OBSERVER)}
    power_ops = ("stop-offline-worker", "start-verified-worker")
    require(operation in (*operations, "inspect-paired-worker", "detach-approval-worker", *power_ops)
            and os.environ["ATTEMPT"] == "1",
            "Expected one fresh TEST worker operation.")
    run_id = os.getenv("QUEUE_RUN", "")
    if operation == "restore-offline-worker":
        require(not run_id, "Restoring a detached read-only observer takes no queue run.")
    elif run_id or operation not in power_ops:
        sender.queue_id(run_id)
    variables = json.loads(Path(host.template(directory, sender.TEMPLATE)).read_bytes())["variables"]
    scope = host.checked_scope()
    domain, identity = sender.context(scope)
    if operation == "inspect-paired-worker":
        return inspect(scope, domain, identity, run_id)
    if operation == "detach-approval-worker":
        change(scope, domain, identity, variables, run_id, APPROVAL, SEALED)
        power(scope, domain, identity, run_id, start=False, after_detach=True)
        print("Inspect offline approval again. No worker installed or command published.")
        return
    if operation in power_ops:
        return power(scope, domain, identity, run_id, start=operation == "start-verified-worker")
    path = operations[operation]
    for before, after in zip(path, path[1:]):
        was_stopped = change(scope, domain, identity, variables, run_id, before, after)
    if was_stopped and is_stopped(scope):
        power(scope, domain, identity, run_id if path[-1] == WORKER else "", start=True)
    print("Control-plane operations only. No authenticated calls or message publication. Recheck after scale-down.")


if __name__ == "__main__":
    try:
        run(os.environ["OPERATION"], Path(sys.argv[1]))
    except RuntimeError as problem:
        sys.exit(str(problem))
    except Exception as problem:
        sys.exit(f"Paired worker change incomplete ({type(problem).__name__}). Inspect before further writes.")
