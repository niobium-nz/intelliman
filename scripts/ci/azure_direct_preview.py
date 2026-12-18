"""IM-111 (#17). Read-only TEST preview of the reviewed Direct model with synthetic inputs."""
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile

import azure_state
import azure_test as host
from azure_test import require
import check_worker_parameters as bindings

TEMPLATE = ("direct", "bb4bb548ba5e74854bcff9c2dfda3bc37449831fe7b3942413286bca22e3c22a")
APP = "Microsoft.App/containerApps/intelliman-sender-test"
MOUNT = host.ENVIRONMENT + "/storages/direct-sender-test"
COMPONENT = host.ENVIRONMENT + "/daprComponents/intelliman-sender-test-bus"
QUEUE = host.BUS + "/queues/dispatchpostcommand"
VERSION = "synthetic-check"


def snapshot(scope):
    props = host.read_resource(scope + QUEUE, "2024-01-01")["properties"]
    counts = props["countDetails"]
    require(props["status"] == "Active" and type(props["messageCount"]) is int
            and props["messageCount"] == 0
            and {"activeMessageCount", "scheduledMessageCount", "deadLetterMessageCount"} <= counts.keys()
            and all(type(v) is int and v == 0 for v in counts.values()), "Expected an empty active dispatch queue.")
    base = scope + APP + "/revisions"
    rows = host.get_list(base)
    require(all(type(r["properties"]["active"]) is bool and type(r["properties"]["replicas"]) is int
                and r["properties"]["replicas"] == 0 for r in rows), "Sender revisions must be at zero.")
    active = [r for r in rows if r["properties"]["active"]]
    require(len(active) == 1 and active[0]["id"].lower() == (base + "/" + active[0]["name"]).lower()
            and not host.get_list(active[0]["id"] + "/replicas"), "Inconsistent TEST sender inventory.")
    return active[0]["id"]


def inspect_changes(result, scope):
    require(result.get("status") == "Succeeded" and not result.get("error"), "Inconclusive worker preview.")
    expected = {(scope + MOUNT).lower(): "Create", (scope + COMPONENT).lower(): "Modify",
                (scope + APP).lower(): "Modify"}
    changes = {}
    for change in result["changes"]:
        if change["changeType"] in ("Ignore", "NoChange"):
            continue
        name = change["resourceId"].lower()
        require(name not in changes, "Unexpected repeated change in worker preview.")
        changes[name] = change["changeType"]
    require(changes == expected, "Worker preview differs from the reviewed first deployment.")


def run(directory):
    require(os.environ.get("OPERATION") == "validate-direct" and not os.environ.get("QUEUE_RUN"),
            "Expected Direct validation with no queue run.")
    path = host.template(directory, TEMPLATE)
    scope = host.checked_scope()
    host.verify(scope + host.BUS, host.BUS)
    require(azure_state.inventory()[1], "Both application tables must exist.")
    before = snapshot(scope)

    # This operation deliberately accepts no deployment values or private destination.
    # Use a non-deployable digest. Registry checks belong to the separate image workflow.
    args = dict(serverDigest="0" * 64, configurationVersion=VERSION, destinationAliases=["dryrun"],
                destinationGroups={"dryrun": "100@g.us"}, guardKey=secrets.token_hex(32),
                operatorKey=secrets.token_hex(32))
    with tempfile.TemporaryDirectory() as folder:
        params = Path(folder) / "synthetic.json"
        options = ["--resource-group", host.GROUP, "--mode", "Incremental",
                   "--name", "intelliman-test-direct-validation", "--validation-level", "Provider",
                   "--template-file", path, "--parameters", "@" + str(params)]
        for mode in ("standby", "operator", "worker"):
            values = dict(args, mode=mode)
            params.write_text(json.dumps({k: {"value": v} for k, v in values.items()}), encoding="utf-8")
            with params.open("rb") as stream:
                bindings.check(bindings.read(stream), mode=mode, version=VERSION,
                               image="docker.io/niobiumnz/intelliman@sha256:" + "0" * 64)
            validation = host.az("deployment", "group", "validate", *options)
            require(not validation.get("error") and not validation["properties"].get("error")
                    and validation["properties"].get("provisioningState") in (None, "Succeeded"),
                    "Provider rejected Direct configuration.")
            print(f"PASS - TEST validated the synthetic {mode} model.")
        result = host.az("deployment", "group", "what-if", *options, "--no-pretty-print",
                         "--no-prompt", "--result-format", "FullResourcePayloads")
        inspect_changes(result, scope)
    require(snapshot(scope) == before, "TEST sender revision changed during validation.")
    print("PASS - preview limited to the mount, Dapr component and sender. Revision unchanged at zero.")


if __name__ == "__main__":
    try:
        run(Path(sys.argv[1]))
    except Exception:
        sys.exit("STOP - Direct TEST validation failed. Inspect the model and target privately.")
