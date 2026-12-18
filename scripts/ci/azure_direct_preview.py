"""IM-111 (#17). Read-only TEST preview of the reviewed Direct model with synthetic inputs."""
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile

import azure_sender as sender
import azure_state
import azure_test as host
from azure_test import require
import check_worker_parameters as bindings

TEMPLATE = ("direct", "918f8ce4766812631b27bd89508b87d4b2764efbf1092d8c1a57ece19b888e20")
APP = sender.RESOURCE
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
    sender.check_storage(scope)
    current = host.read_resource(scope + APP, host.APP_VERSION)["properties"]
    require(current["environmentId"].lower() == (scope + host.ENVIRONMENT).lower(),
            "Unexpected sender environment.")
    sender.check_sender_volume(current["template"])
    base = scope + APP + "/revisions"
    rows = host.get_list(base)
    require(all(type(r["properties"]["active"]) is bool and type(r["properties"]["replicas"]) is int
                and r["properties"]["replicas"] == 0 for r in rows), "Sender revisions must be at zero.")
    active = [r for r in rows if r["properties"]["active"]]
    require(len(active) == 1 and active[0]["id"].lower() == (base + "/" + active[0]["name"]).lower()
            and not host.get_list(active[0]["id"] + "/replicas"), "Inconsistent TEST sender inventory.")
    require(active[0]["name"] == current["latestRevisionName"] == current["latestReadyRevisionName"],
            "The mounted sender revision changed or is unready.")
    return active[0]["id"]


def inspect_changes(result, scope):
    require(result.get("status") == "Succeeded" and not result.get("error"), "Inconclusive worker preview.")
    expected = {(scope + COMPONENT).lower(): "Modify", (scope + APP).lower(): "Modify"}
    changes = {}
    for change in result["changes"]:
        if change["changeType"] in ("Ignore", "NoChange"):
            continue
        name = change["resourceId"].lower()
        require(name not in changes, "Unexpected repeated change in worker preview.")
        changes[name] = change["changeType"]
    require(changes == expected, "Worker preview differs from the reviewed first deployment.")


def inspect_release(result, scope, mode, image, vendor):
    """Check the resolved TEST plan, including the difference between zero and queue activation."""
    app, = (c for c in result["changes"] if c["resourceId"].lower() == (scope + APP).lower())
    proposed = app["after"]["properties"]
    config = proposed["configuration"]
    # ARM can expand null ingress to defaults. A preview cannot establish detachment.
    ingress = config.get("ingress")
    require(config["activeRevisionsMode"] == "Single" and (ingress is None or (
        ingress.get("external") is False and not ingress.get("targetPort") and not ingress.get("fqdn")
        and not ingress.get("exposedPort") and not ingress.get("additionalPortMappings")
        and not ingress.get("customDomains"))), "Unexpected preview ingress or revision policy.")
    template = proposed["template"]
    server, supervisor = sender.check_sender_volume(template)
    require(server["name"] == "dispatcher" and server["image"] == image
            and supervisor["name"] == "supervisor" and supervisor["image"] == vendor,
            "Unexpected TEST images.")
    worker = mode == "worker"
    guard_mode, = (e["value"] for e in supervisor["env"] if e["name"] == "INTELLIMAN_SENDER_MODE")
    require(guard_mode == ("worker" if worker else "operator"), "Unexpected supervisor mode.")
    for name in ("Intelliman__WhatsApp__Runtime__Enabled", "Intelliman__Dispatch__Enabled"):
        flag, = (e["value"] for e in server["env"] if e["name"] == name)
        require(flag.lower() == str(worker).lower(), "Unexpected TEST runtime settings.")
    scale = template["scale"]
    require(scale["minReplicas"] == 0 and scale["maxReplicas"] == 1, "Unexpected TEST scale bounds.")
    dapr = config.get("dapr") or {}
    if worker:
        rule, = scale["rules"]
        custom = rule["custom"]
        require(dapr["enabled"] is True and dapr["appId"] == "intelliman-sender-test"
                and custom["type"] == "azure-servicebus"
                and custom["metadata"] == dict(namespace="intelliman-sb-test",
                                              queueName="dispatchpostcommand", messageCount="1"),
                "Unexpected TEST queue activation.")
    else:
        require(mode == "standby" and not dapr.get("enabled") and scale.get("rules") in (None, []),
                "Unexpected standby activation.")
    print(f"PASS - {mode} preview matched the reviewed images and activation settings.")


def candidate():
    output = os.environ.get("CHECKED_IMAGE")
    if os.environ["OPERATION"] == "validate-direct":
        require(not output, "Unexpected release for model validation.")
        return "docker.io/niobiumnz/intelliman@sha256:" + "0" * 64
    record = json.loads(Path(__file__).with_name("direct-release.json").read_bytes(),
                        object_pairs_hook=bindings.unique)
    require(output == record["image"] and bindings.matches(
        r"docker\.io/niobiumnz/intelliman@sha256:[0-9a-f]{64}", output), "Expected the verified release.")
    return output


def run(directory):
    operation = os.environ.get("OPERATION")
    require(operation in ("validate-direct", "inspect-release") and not os.environ.get("QUEUE_RUN"),
            "Expected Direct validation with no queue run.")
    image = candidate()
    release = operation == "inspect-release"
    path = host.template(directory, TEMPLATE)
    scope = host.checked_scope()
    host.verify(scope + host.BUS, host.BUS)
    require(azure_state.inventory()[1], "Both application tables must exist.")
    before = snapshot(scope)

    # This operation deliberately accepts no deployment values or private destination.
    args = dict(serverDigest=image.split(":")[-1], configurationVersion=VERSION, destinationAliases=["dryrun"],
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
                bindings.check(bindings.read(stream), mode=mode, version=VERSION, image=image)
            validation = host.az("deployment", "group", "validate", *options)
            require(not validation.get("error") and not validation["properties"].get("error")
                    and validation["properties"].get("provisioningState") in (None, "Succeeded"),
                    "Provider rejected Direct configuration.")
            print(f"PASS - TEST validated the synthetic {mode} model.")
            if mode == "worker" or (release and mode == "standby"):
                result = host.az("deployment", "group", "what-if", *options, "--no-pretty-print",
                                 "--no-prompt", "--result-format", "FullResourcePayloads")
                inspect_changes(result, scope)
                if release:
                    vendor = json.loads(Path(path).read_bytes())["variables"]["vendor"]
                    inspect_release(result, scope, mode, image, vendor)
    require(snapshot(scope) == before, "TEST sender revision changed during validation.")
    if release:
        print("Inspection only. Before any cutover, detach and verify absent ingress on the live resource.")
    print("PASS - existing mount verified. Only Dapr component and sender would change. Revision unchanged at zero.")


if __name__ == "__main__":
    try:
        run(Path(sys.argv[1]))
    except Exception:
        sys.exit("STOP - Direct TEST validation failed. Inspect the model and target privately.")
