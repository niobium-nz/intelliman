"""IM-111 (#17). Read-only TEST preview of the reviewed Direct model with synthetic inputs."""
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile

import azure_direct
import azure_sender as sender
import azure_state
import azure_test as host
from azure_test import require
import check_worker_parameters as bindings

TEMPLATE = ("direct", "bc0c2a7294d62dc4a51fd6ad5bebc65ac1f172683495f86f61764e38544d4380")
APP = sender.RESOURCE
COMPONENT = host.ENVIRONMENT + "/daprComponents/intelliman-sender-test-bus"
QUEUE = host.BUS + "/queues/dispatchpostcommand"
VERSION = "synthetic-check"


def operator_replica_ready(item, path, revision):
    containers = item["properties"]["containers"]
    return (bindings.matches(revision + "-[a-z0-9-]+", item["name"])
            and item["id"].lower() == (path + "/" + item["name"]).lower()
            and sorted(c["name"] for c in containers) == ["dispatcher", "supervisor"]
            and all(c["ready"] is True for c in containers))


def snapshot(scope, *, application=None, replicas=0, stopped=False):
    props = host.read_resource(scope + QUEUE, "2024-01-01")["properties"]
    azure_direct.check_broker(props)
    azure_direct.check_empty_queue(props)
    sender.check_storage(scope)
    if application is None:
        application = host.read_resource(scope + APP, host.APP_VERSION)
    current = application["properties"]
    require(current["environmentId"].lower() == (scope + host.ENVIRONMENT).lower(),
            "Unexpected sender environment.")
    sender.check_sender_volume(current["template"])
    require(not stopped or (current.get("runningStatus") == "Stopped" and replicas == 0),
            "A stopped TEST sender must have zero replicas.")
    base = scope + APP + "/revisions"
    rows = host.get_list(base)
    require(type(replicas) is int and replicas in (0, 1) and all(
        type(r["properties"]["active"]) is bool and type(r["properties"]["replicas"]) is int
        and r["properties"]["replicas"] == (replicas if r["properties"]["active"] else 0) for r in rows),
        "Unexpected live or draining sender replicas.")
    active = [r for r in rows if r["properties"]["active"]]
    name = current["latestReadyRevisionName"]
    require(name == current["latestRevisionName"], "The mounted sender revision changed or is unready.")
    ready = [r for r in rows if r["name"] == name]
    require(len(ready) == 1, "The mounted sender revision changed or is unready.")
    require((active == ready or (stopped and not active))
            and ready[0]["id"].lower() == (base + "/" + name).lower(), "Inconsistent TEST sender inventory.")
    path = ready[0]["id"] + "/replicas"
    running = host.get_list(path)
    require(len(running) == replicas, "Inconsistent TEST replica inventory.")
    if replicas:
        item, = running
        require(operator_replica_ready(item, path, name), "Operator replica is unready.")
    return ready[0]["id"]


def inspect_changes(result, scope, *, installed=False):
    require(result.get("status") == "Succeeded" and not result.get("error") and not result.get("diagnostics")
            and not result.get("potentialChanges"), "Inconclusive worker preview.")
    expected = {(scope + COMPONENT).lower(): "Modify", (scope + APP).lower(): "Modify"}
    changes = {}
    for change in result["changes"]:
        name = change["resourceId"].lower()
        require(not change.get("unsupportedReason"), "Incomplete resource preview.")
        if name not in expected and change["changeType"] in ("Ignore", "NoChange"):
            continue
        require(name not in changes, "Unexpected repeated change in worker preview.")
        changes[name] = change["changeType"]
    if installed and changes.get((scope + COMPONENT).lower()) == "NoChange":
        expected[(scope + COMPONENT).lower()] = "NoChange"
    require(changes == expected, "Worker preview differs from the reviewed resources.")


def check_environment(container, values, references):
    entries = container["env"]
    actual = {e["name"]: e.get("value") for e in entries if e.get("secretRef") is None}
    refs = {e["name"]: e.get("secretRef") for e in entries if e.get("value") is None}
    require(len(entries) == len(values) + len(references) and actual == values and refs == references,
            "Unexpected release values or secret references.")


def check_activation(config, scale, mode, identity):
    worker = mode == "worker"
    require(type(scale["minReplicas"]) is int and scale["minReplicas"] == int(mode == "operator")
            and type(scale["maxReplicas"]) is int and scale["maxReplicas"] == 1, "Unexpected TEST scale bounds.")
    dapr = config.get("dapr")
    if isinstance(dapr, dict):
        # Azure merges nested Dapr settings. An existing health probe can suspend subscriptions.
        health = dapr.get("appHealth")
        logging = dapr.get("enableApiLogging")
        require((health is None or (isinstance(health, dict) and health.get("enabled") is False))
                and (logging is None or logging is False), "Unexpected Dapr health probe or API logging.")
    if not worker:
        disabled = dapr is None or (isinstance(dapr, dict) and dapr.get("enabled") is False)
        require(disabled and scale.get("rules") in (None, []),
                "Unexpected activation outside worker mode.")
        return
    rule, = scale["rules"]
    custom = rule["custom"]
    require(isinstance(dapr, dict) and dapr.get("enabled") is True and dapr["appId"] == sender.APP
            and dapr["appProtocol"] == "http" and dapr["appPort"] == 8080
            and rule["name"] == "queue" and all(rule.get(k) is None for k in ("http", "tcp", "azureQueue"))
            and custom["type"] == "azure-servicebus"
            and custom["identity"].lower() == identity.lower() and not custom.get("auth")
            and custom["metadata"] == dict(namespace="intelliman-sb-test",
                                           queueName="dispatchpostcommand", messageCount="1"),
            "Unexpected TEST queue activation.")


def inspect_release(result, scope, mode, image, vendor, script, *, version=VERSION, aliases=("dryrun",),
                    installed_client=None):
    """Inspect the release plan without exposing any proposed values."""
    require(mode in ("standby", "operator", "worker"), "Unknown TEST mode.")
    app, = (c["after"] for c in result["changes"] if c["resourceId"].lower() == (scope + APP).lower())
    bus, = (c for c in result["changes"] if c["resourceId"].lower() == (scope + COMPONENT).lower())
    identity = scope + sender.IDENTITY
    # ARM what-if preserves these reference() expressions. Bind both to their TEST resource IDs.
    client = f"[reference('{identity}', '2024-11-30').clientId]"
    storage = f"[reference('{scope}{host.STORAGE}', '2024-01-01').primaryEndpoints.blob]"
    # Reject drift visible only during a preview, even if ARM proposes to correct it.
    if installed_client and bus.get("before") is not None:
        azure_direct.check_component(bus["before"]["properties"], installed_client)
    if installed_client and bus["changeType"] == "NoChange":
        if bus.get("after") is not None:
            azure_direct.check_component(bus["after"]["properties"], installed_client)
    else:
        azure_direct.check_component(bus["after"]["properties"], client)
    check_application(app, scope, mode, image, vendor, script, version, aliases, client, storage, live=False)
    print(f"PASS - {mode} preview matched the reviewed images, bindings and activation settings.")


def check_application(app, scope, mode, image, vendor, script, version, aliases, client, storage, *,
                      live, production=False):
    """Share activation, identity, destination and container checks across plan and ARM readback."""
    require(not production or (mode == "standby" and not aliases),
            "Production only admits an unbound standby.")
    suffix = "prod" if production else "test"
    identity = scope + f"Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-dispatcher-{suffix}-identity"
    environment = scope + f"Microsoft.App/managedEnvironments/intelliman-aca-{suffix}"
    proposed = app["properties"]
    require(app["identity"]["type"] == "UserAssigned"
            and [k.lower() for k in app["identity"]["userAssignedIdentities"]] == [identity.lower()]
            and proposed["environmentId"].lower() == environment.lower()
            and proposed["workloadProfileName"] == "Consumption", "Unexpected TEST identity or environment.")
    config = proposed["configuration"]
    # ARM can expand null ingress to defaults. A preview cannot establish detachment.
    ingress = config.get("ingress")
    require(config["activeRevisionsMode"] == "Single" and (ingress is None or (not live and
        ingress.get("external") is False and not ingress.get("targetPort") and not ingress.get("fqdn")
        and not ingress.get("exposedPort") and not ingress.get("additionalPortMappings")
        and not ingress.get("customDomains"))), "Unexpected preview ingress or revision policy.")
    require(config.get("identitySettings") in (None, []), "Unexpected identity lifecycle override.")
    destinations = {f"Intelliman__Destinations__{alias}__GroupId": f"destination-{index}"
                    for index, alias in enumerate(aliases)}
    require(not config.get("registries") and not any(item.get("keyVaultUrl") for item in config["secrets"])
            and sorted(item["name"] for item in config["secrets"])
            == sorted(["guard-key", "operator-key", *destinations.values()]),
            "Unexpected TEST release secret inventory.")
    template = proposed["template"]
    mount = "direct-sender-prod" if production else "im102-sender"
    server, supervisor = sender.check_sender_volume(template, storage_name=mount)
    grace = template.get("terminationGracePeriodSeconds")
    # Azure uses 30 seconds when omitted. Immediate termination can strand the ownership claim.
    require(grace is None or (type(grace) is int and grace == 30), "Unexpected sender shutdown grace period.")
    require(template["volumes"][0].get("mountOptions") in (None, ""), "Unexpected sender mount options.")
    revision_suffix = template.get("revisionSuffix")
    image_hash = image.rsplit(":", 1)[-1]
    digest = image_hash[:16]
    recovered_suffix = isinstance(revision_suffix, str) and bindings.matches("b-" + digest + "-[a-f0-9]{12}", revision_suffix)
    refreshed = (live and not production and mode == "standby"
                 and bindings.matches("[a-f0-9]{64}", image_hash)
                 and (revision_suffix == "r-" + digest or recovered_suffix)
                 and proposed.get("latestRevisionName") == proposed.get("latestReadyRevisionName")
                 == sender.APP + "--" + revision_suffix)
    require(not template.get("serviceBinds") and (not revision_suffix or refreshed),
            "Unexpected service binding or fixed revision suffix.")
    for container, cpu, memory in ((server, 0.5, "1Gi"), (supervisor, 1, "2Gi")):
        resources = container["resources"]
        require(type(resources["cpu"]) in (int, float) and resources["cpu"] == cpu and resources["memory"] == memory,
                "Unexpected container resources.")
        # Container arrays are replaced as a whole. Reject extra executable settings.
        require(all(not value or key in ("name", "image", "resources", "command", "args", "volumeMounts", "env")
                    for key, value in container.items()), "Unexpected container setting.")
        for entry in container["env"]:
            require(entry.keys() <= {"name", "secretRef", "value"}, "Unexpected variable setting.")
    require(server["image"] == image and not server.get("command") and not server.get("args")
            and supervisor["image"] == vendor and supervisor["command"] == ["/usr/local/bin/node"]
            and supervisor["args"] == ["--eval", script], "Unexpected TEST images or startup commands.")
    worker = mode == "worker"
    check_environment(supervisor, {"INTELLIMAN_SENDER_MODE": "worker" if worker else "operator"},
                      {"WHATSAPP_SENDER_GUARD_KEY": "guard-key"})
    check_environment(server, {
        "AZURE_CLIENT_ID": client, "Intelliman__Environment": suffix.upper(), "Intelliman__Role": "Dispatcher",
        "Intelliman__Direct__Enabled": "false" if production else "true",
        "Intelliman__ConfigurationVersion": version,
        "Intelliman__Storage__Media": storage, "Intelliman__WhatsApp__AccountAlias": "sender",
        "Intelliman__WhatsApp__Runtime__Enabled": str(mode != "standby"),
        "Intelliman__Dispatch__Enabled": str(worker),
        "Intelliman__Dapr__PubSubName": f"intelliman-sender-{suffix}-bus",
        "Intelliman__Dapr__PublisherAppId": f"intelliman-edge-{suffix}",
        "Intelliman__Dapr__PublisherComponent": "intelliman-edge-queues",
    }, {"WHATSAPP_SENDER_GUARD_KEY": "guard-key", "WHATSAPP_SENDER_OPERATOR_KEY": "operator-key",
        **destinations})
    check_activation(config, template["scale"], mode, identity)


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


def run(directory, *, installed_client=None):
    operation = os.environ.get("OPERATION")
    require(operation in ("validate-direct", "inspect-release", "detach-resolver") and not os.environ.get("QUEUE_RUN"),
            "Expected Direct validation with no queue run.")
    require(installed_client is None or (installed_client and operation == "inspect-release"),
            "Only the installed TEST inspection can accept an unchanged component.")
    image = candidate()
    release = operation != "validate-direct"
    path = host.template(directory, TEMPLATE)
    model = json.loads(Path(path).read_bytes())["variables"] if release else None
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
            if release or mode == "worker":
                result = host.az("deployment", "group", "what-if", *options, "--no-pretty-print",
                                 "--no-prompt", "--result-format", "FullResourcePayloads")
                inspect_changes(result, scope, installed=installed_client is not None)
                if release:
                    inspect_release(result, scope, mode, image, model["vendor"], model["script"],
                                    installed_client=installed_client)
    require(snapshot(scope) == before, "TEST sender revision changed during validation.")
    if operation == "inspect-release" and installed_client is None:
        print("Inspection only. Before any cutover, detach and verify absent ingress on the live resource.")
    print("PASS - existing mount verified. Preview confined to Dapr and sender. Revision unchanged at zero.")


if __name__ == "__main__":
    try:
        run(Path(sys.argv[1]))
    except Exception:
        sys.exit("STOP - Direct TEST validation failed. Inspect the model and target privately.")
