"""IM-102 #8. Synthetic TEST-only NOWEB file updates and cross-job lock handoff."""
import hashlib
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import azure_test as host
from azure_test import require

TEMPLATE = ("files", "35a6549f3b1e1e29ce17029d046cd31c9a8622871fa184fbabd5f11811e81baa")
PROBE = "0282bfed8deccc72c3a7790beebd17e1b8d04d145f04864a89ad75a18d79a6c3"
GUARD = ("guard", "8e215b719f15282b80f08ccff6fb475e4b7fc1be32c23993047dcca6b0a403f9")
RUNTIME = "25149464728660d539784f934a23f6683ebe8ddbf073fe60372b4772669a7f34"
SERVER = "docker.io/niobiumnz/intelliman@sha256:99ad9d0309a35392849e5c8db7413f5b9dc41db6b676db383a0ae8d65ff102b5"
DISPATCHER = "accd59c3d8c6d4d1616462c85af885a8819f2ba65aa43e6537c150424344e438"
SESSION = "50eaaf52ae3e2b0fd99bc538e156154cdcfb5e4e47ea21c3580051fe565b0141"
FIRST_TRIAL = "8996f7ad-eeca-4b56-af25-77533848d992"
IMAGE = "docker.io/devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf"
ACCOUNT = "intellimanpocfilestest"
STORAGE = "Microsoft.Storage/storageAccounts/" + ACCOUNT
MOUNT = host.ENVIRONMENT + "/storages/im102-synthetic"
PURPOSE = "intelliman-im102-synthetic"
PHASES = ("seed", "update", "verify", "owner", "peer")
GUARD_PHASES = ("holder", "successor")
TERMINAL = ("Succeeded", "Failed", "Stopped", "Degraded")
API = "2024-01-01"


def job(scope, phase):
    require(phase in PHASES + GUARD_PHASES, "Invalid probe phase.")
    return scope + "Microsoft.App/jobs/intelliman-files-" + phase + "-test"


def endpoint(path):
    return f"https://management.azure.com{path}?api-version={host.APP_VERSION}"


def items(path):
    data = host.az("rest", "--method", "get", "--url", endpoint(path))
    require(not data.get("nextLink") and isinstance(data["value"], list), "Incomplete TEST inventory.")
    return data["value"]


def executions(resource):
    records = items(resource + "/executions")
    return {record["name"]: record["properties"]["status"] for record in records}


def idle(records):
    require(all(value in TERMINAL for value in records.values()), "A TEST file job is still active or unknown.")


def tagged(item):
    require(item.get("tags", {}).get("purpose") == PURPOSE
            and item["location"].lower().replace(" ", "") == host.REGION,
            "Occupied target is not the dedicated synthetic TEST resource.")


def check_storage(scope):
    item = host.read_resource(scope + STORAGE, API)
    tagged(item)
    props = item["properties"]
    require(item["kind"] == "StorageV2" and item["sku"]["name"] == "Standard_LRS"
            and props["allowSharedKeyAccess"] is True and props["allowBlobPublicAccess"] is False
            and props["minimumTlsVersion"] == "TLS1_2" and props["supportsHttpsTrafficOnly"] is True,
            "Unexpected synthetic storage settings.")


def check_mount(item):
    binding = item["properties"]["azureFile"]
    require(binding["accountName"] == ACCOUNT and binding["shareName"] == "synthetic"
            and binding["accessMode"] == "ReadWrite", "Unexpected environment storage binding.")


def check_lab(scope):
    check_storage(scope)
    share = host.read_resource(scope + STORAGE + "/fileServices/default/shares/synthetic", API)["properties"]
    require(share["enabledProtocols"] == "SMB" and share["shareQuota"] == 1, "Unexpected TEST share.")
    check_mount(host.read_resource(scope + MOUNT, host.APP_VERSION))


def markers(trial, guard=False):
    # Only metadata on the dedicated synthetic account, after scope and ownership checks.
    # Never request key output or list/open files. The CLI handles storage authentication internally.
    steps = ("held", "refused", "releasing" if trial == FIRST_TRIAL else "released", "acquired")
    if guard:
        steps = ("held", "refused", "crashed", "refused-again", "released", "acquired")
    try:
        for step in steps:
            seen = host.az("storage", "file", "exists", "--account-name", ACCOUNT,
                           "--share-name", "synthetic", "--path", trial + "." + step, "--query", "exists")
            require(isinstance(seen, bool), "Unexpected marker result.")
            print(f"Marker {trial} {step} — {'present' if seen else 'absent'}.")
    except (RuntimeError, ValueError):
        # Diagnostics cannot promote failed executions or replace the actual handoff.
        print("Marker metadata unavailable. No inference about the failure stage.")


def preflight(scope):
    env = host.read_resource(scope + host.ENVIRONMENT, host.APP_VERSION)
    require(env["properties"]["provisioningState"] == "Succeeded"
            and env["location"].lower().replace(" ", "") == host.REGION, "TEST environment unavailable.")
    occupied = host.inventory()
    if (scope + STORAGE).lower() in occupied:
        check_storage(scope)
    for storage in items(scope + host.ENVIRONMENT + "/storages"):
        if storage["id"].lower() == (scope + MOUNT).lower():
            check_mount(storage)
    for phase in PHASES + GUARD_PHASES:
        resource = job(scope, phase)
        if resource.lower() in occupied:
            tagged(host.read_resource(resource, host.APP_VERSION))
            idle(executions(resource))


def named(items, field, expected):
    by_name = {item[field]: item for item in items}
    require(len(items) == len(by_name) and by_name.keys() == set(expected), "Unexpected job layout.")
    return [by_name[name] for name in expected]


def check_control(mount):
    require(mount["mountPath"] == "/mnt/test-control" and not mount.get("subPath"),
            "Unexpected control mount.")


def check_guard_layout(template, phase):
    volume, scratch = named(template["volumes"], "name", ("synthetic", "control"))
    require(scratch["storageType"] == "EmptyDir" and not scratch.get("storageName"),
            "An ephemeral control volume is required.")
    probe, dispatcher = named(template["containers"], "name", ("probe", "dispatcher"))
    mount, control = named(probe["volumeMounts"], "volumeName", ("synthetic", "control"))
    check_control(control)
    check_control(named(dispatcher["volumeMounts"], "volumeName", ("control",))[0])
    require(dispatcher["image"] == SERVER and dispatcher["command"] == ["/bin/bash"]
            and len(dispatcher["args"]) == 2 and dispatcher["args"][0] == "-c"
            and hashlib.sha256(dispatcher["args"][1].encode()).hexdigest() == DISPATCHER
            and len(dispatcher["env"]) == 1 and dispatcher["env"][0]["name"] == "INTELLIMAN_FILES_PHASE"
            and dispatcher["env"][0]["value"] == phase and not dispatcher["env"][0].get("secretRef"),
            "Unexpected Dispatcher image, script or settings.")
    return volume, probe, mount


def check_job(item, environment, phase, trial):
    tagged(item)
    identity = item.get("identity") or {}
    props = item["properties"]
    config = props["configuration"]
    template = props["template"]
    require(props["environmentId"].lower() == environment.lower() and props["workloadProfileName"] == "Consumption"
            and props["provisioningState"] == "Succeeded" and item["tags"]["trial"] == trial
            and not identity.get("userAssignedIdentities") and identity.get("type", "None") == "None"
            and config["triggerType"] == "Manual" and config["replicaRetryLimit"] == 0
            and config["replicaTimeout"] == 360 and config["manualTriggerConfig"]["parallelism"] == 1
            and config["manualTriggerConfig"]["replicaCompletionCount"] == 1
            and not config.get("secrets") and not config.get("registries")
            and not template.get("initContainers"), f"Unexpected settings for {phase}.")
    if phase in GUARD_PHASES:
        volume, container, mount = check_guard_layout(template, phase)
    else:
        volume, = template["volumes"]
        container, = template["containers"]
        mount, = container["volumeMounts"]
    require(volume["name"] == mount["volumeName"] == "synthetic" and volume["storageType"] == "AzureFile"
            and volume["storageName"] == "im102-synthetic" and mount["mountPath"] == "/mnt/synthetic"
            and not mount.get("subPath"), "Unexpected probe volume.")
    scripts = [RUNTIME, SESSION] if phase in GUARD_PHASES else [PROBE]
    require(container["image"] == IMAGE and container["command"] == ["/usr/local/bin/node"]
            and container["args"][:1] == ["--eval"]
            and [hashlib.sha256(arg.encode()).hexdigest() for arg in container["args"][1:]] == scripts
            and len(container["env"]) == 2 and all(not e.get("secretRef") for e in container["env"])
            and {e["name"]: e["value"] for e in container["env"]} == {
                "INTELLIMAN_FILES_PHASE": phase, "INTELLIMAN_STORAGE_FIXTURE": trial},
            f"Unexpected image, code or fixture in {phase}.")


def start(scope, phase, trial):
    resource = job(scope, phase)
    check_job(host.read_resource(resource, host.APP_VERSION), scope + host.ENVIRONMENT, phase, trial)
    previous = executions(resource)
    idle(previous)
    # This API may return 202 with no body. Correlate exactly one fresh execution, never an old success.
    print(f"Starting {phase}.", flush=True)
    result = subprocess.run(["az", "rest", "--method", "post", "--url", endpoint(resource + "/start"),
                             "--only-show-errors", "--output", "none"], stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
    require(result.returncode == 0, f"Start failed for {phase}. Inspect executions before retrying.")
    return resource, set(previous), time.monotonic()


def finish(phase, started):
    resource, previous, began = started
    while time.monotonic() - began < 600:
        records = executions(resource)
        fresh = records.keys() - previous
        require(len(fresh) <= 1, f"Ambiguous {phase} executions.")
        if fresh:
            status = records[fresh.pop()]
            if status in TERMINAL:
                print(f"{phase} — {status} after {time.monotonic() - began:.1f}s of observation.", flush=True)
                return status == "Succeeded"
        time.sleep(6)
    raise RuntimeError(f"Timed out waiting for {phase}. Inspect executions before retrying.")


def exercise(scope, trial):
    writes = True
    for phase in PHASES[:3]:
        if not finish(phase, start(scope, phase, trial)):
            writes = False
            break
    if writes:
        print("PASS — fresh jobs verified NOWEB writes, local metadata and rejection of the abandoned claim.")
    owner = start(scope, "owner", trial)
    peer = start(scope, "peer", trial)
    held = finish("owner", owner)
    handed_off = finish("peer", peer)
    if held and handed_off:
        print("PASS — competing directory claim refused, then acquired after release.")
    else:
        markers(trial)
    require(writes and held and handed_off, "Synthetic Azure Files proof incomplete. Do not pair a sender.")


def exercise_guard(scope, trial):
    holder = start(scope, "holder", trial)
    successor = start(scope, "successor", trial)
    first = finish("holder", holder)
    second = finish("successor", successor)
    if not (first and second):
        markers(trial, guard=True)
        raise RuntimeError("Unpaired runtime guard incomplete. Do not pair a sender.")
    print("PASS — C# terminated with WAHA alive. Overlap was refused before and during the outage.")
    print("PASS — restarted Dispatcher read STOPPED. Health stayed available during WAHA handoff.")
    print("PASS — anonymous QR refused. Authorized QR reported stopped or unavailable without issuing a QR.")
    print("PASS — live unpaired holder refused overlap and exited after synthetic storage path loss.")
    print("PASS — successor restored STOPPED configuration and exited after witness loss. Takeover refused.")


def run(operation, directory):
    require(operation in ("validate-files", "run-files", "validate-guard", "run-guard"),
            "Unknown TEST Files operation.")
    guard = operation.endswith("-guard")
    spec = GUARD if guard else TEMPLATE
    host.template(directory, spec)
    scope = host.checked_scope()
    preflight(scope)
    if guard:
        check_lab(scope)
    options = host.validate(directory, spec)
    if operation.startswith("validate-"):
        print("Validation only. No deployment or job start requested.")
        return
    preflight(scope)
    host.template(directory, spec)
    print(f"Deploying isolated TEST template {spec[0]}.", flush=True)
    trial = str(uuid4())
    result = host.az("deployment", "group", "create", *options, "--parameters", "trial=" + trial)["properties"]
    require(result["provisioningState"] == "Succeeded", "Files deployment failed.")
    check_lab(scope)
    print(f"PASS — isolated 1 GiB SMB quota and TEST environment binding. Synthetic trial {trial}.")
    if guard:
        exercise_guard(scope, trial)
    else:
        markers(FIRST_TRIAL)
        exercise(scope, trial)


if __name__ == "__main__":
    try:
        run(sys.argv[1], Path(sys.argv[2]))
    except (KeyError, TypeError, ValueError, OSError, IndexError, subprocess.TimeoutExpired) as exc:
        sys.exit(f"Missing or invalid input or Azure response ({type(exc).__name__}).")
    except RuntimeError as exc:
        sys.exit(str(exc))
