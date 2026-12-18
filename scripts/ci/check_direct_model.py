"""IM-111. Inspect the two local Bicep exports without a deployment or credentials."""
import json
import sys
from pathlib import Path


def require(matched, stage):
    if not matched:
        raise ValueError(f"Direct model rejected at {stage}")


def check(root, stage):
    path = root / stage

    def read(name):
        return json.loads((path / f"intelliman-{name}.json").read_bytes())

    namespace, queue = read("servicebus")["resources"]
    require(namespace["sku"]["name"] == "Basic" and namespace["name"] == f"intelliman-sb-{stage.lower()}",
            "Service Bus")
    require(queue["type"] == "Microsoft.ServiceBus/namespaces/queues"
            and "'dispatchpostcommand'" in queue["name"], "queue")
    account, _, container = read("storage")["resources"]
    require(account["name"] == "intellimanstd" + stage.lower()
            and account["properties"]["allowBlobPublicAccess"] is False
            and "'intelliman-media'" in container["name"], "media")
    worker = read("direct")
    options = worker["parameters"]
    settings = worker["variables"]
    resources = worker["resources"]
    writes = {key: item["type"] for key, item in resources.items() if item.get("existing") is not True}
    require(writes == {
        "component": "Microsoft.App/managedEnvironments/daprComponents",
        "sender": "Microsoft.App/containerApps",
    }, "worker resource boundaries")
    require(settings["stage"] == stage and settings["queue"] == "dispatchpostcommand"
            and settings["consuming"] == "[equals(parameters('mode'), 'worker')]"
            and options["mode"]["defaultValue"] == "standby", "activation")
    require(not worker.get("outputs") and all(options[k]["type"].lower() == "securestring"
            for k in ("guardKey", "operatorKey")) and options["destinationGroups"]["type"].lower() == "secureobject",
            "private configuration")
    app = resources["sender"]["properties"]
    config = app["configuration"]
    template = app["template"]
    mount = resources["mount"]
    name = "im102-sender" if stage == "TEST" else "direct-sender-prod"
    require(mount["type"] == "Microsoft.App/managedEnvironments/storages" and mount["existing"] is True
            and "listkeys(" not in json.dumps(worker).lower()
            and template["volumes"] == [{"name": "sender", "storageType": "AzureFile", "storageName": name}],
            "existing sender storage")
    scale = template["scale"]
    require(config["ingress"] is None and config["activeRevisionsMode"] == "Single"
            and config["dapr"].startswith("[if(variables('consuming'),")
            and scale["maxReplicas"] == 1 and scale["rules"].startswith("[if(variables('consuming'),")
            and "'azure-servicebus'" in scale["rules"], "private queue activation")
    component = resources["component"]["properties"]
    metadata = {item["name"]: item["value"] for item in component["metadata"]}
    require(component["componentType"] == "pubsub.azure.servicebus.queues"
            and component["scopes"] == ["[variables('senderName')]"]
            and metadata["disableEntityManagement"] == "true"
            and metadata["maxConcurrentHandlers"] == "1", "component")
    server, supervisor = template["containers"]
    require("'Intelliman__Dapr__PublisherAppId', 'value', format('intelliman-edge-{0}', variables('suffix'))" in server["env"]
            and "'Intelliman__Dapr__PublisherComponent', 'value', 'intelliman-edge-queues'" in server["env"],
            "Edge publisher binding")
    require(server["name"] == "dispatcher" and not server.get("volumeMounts")
            and "intelliman@sha256:" in server["image"] and supervisor["name"] == "supervisor"
            and supervisor["volumeMounts"] == [{"volumeName": "sender", "mountPath": "/mnt/sender"}],
            "sender isolation")
    guard = (path / "direct-guard.cjs").read_bytes()
    require(supervisor["args"] == ["--eval", "[variables('script')]"]
            and settings["script"].encode() == guard, "supervisor bundle")
    return guard


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    require(check(folder, "TEST") == check(folder, "PROD"), "supervisor parity")
    print("Both private Direct models passed offline verification.")
