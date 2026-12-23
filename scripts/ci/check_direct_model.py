"""IM-111. Inspect the Direct Bicep exports without a deployment or credentials."""
from copy import deepcopy
import json
import sys
from pathlib import Path


def require(matched, stage):
    if not matched:
        raise ValueError(f"Direct model rejected at {stage}")


def check_bindings(resources):
    # Verify consumers too. An unused existing resource can still have the right name.
    def resource_id(key):
        ref = resources[key]
        return f"resourceId('{ref['type']}', {ref['name'][1:-1]})"

    sender = resources["sender"]
    props = sender["properties"]
    identity = resource_id("identity")
    require(props["environmentId"] == "[" + resource_id("environment") + "]", "sender environment")
    require(sender["identity"] == {"type": "UserAssigned",
                                   "userAssignedIdentities": {"[format('{0}', " + identity + ")]": {}}},
            "sender identity")
    template = props["template"]
    rules = template["scale"]["rules"]
    require(rules.count("'identity',") == 1 and "'identity', " + identity + ", 'metadata'" in rules,
            "queue scaler identity")
    env = template["containers"][0]["env"]
    client = "reference('identity').clientId"
    require(env.count("'AZURE_CLIENT_ID'") == 1
            and "createObject('name', 'AZURE_CLIENT_ID', 'value', " + client + ")" in env, "Server identity")
    metadata = resources["component"]["properties"]["metadata"]
    require([m["value"] for m in metadata if m["name"] == "azureClientId"] == ["[" + client + "]"],
            "Dapr identity")


def check_hosting(model, worker):
    """Check the compiled PROD prerequisites against the separately compiled worker."""
    require(model["parameters"] == {"provision": {"type": "bool", "defaultValue": False}}
            and not model.get("outputs") and model["variables"] == {"location": "westus2"}, "hosting defaults")
    resources = model["resources"]
    require(len(resources) == 5 and all(r["condition"] == "[parameters('provision')]" for r in resources),
            "hosting opt-in")
    env, identity, files, share, mount = resources
    names = worker["resources"]
    require(worker["variables"]["stage"] == "PROD"
            and worker["variables"]["suffix"] == "[toLower(variables('stage'))]", "worker stage")
    for key, resource, expected in (("environment", env, "intelliman-aca-{0}"),
                                    ("identity", identity, "intelliman-dispatcher-{0}-identity")):
        ref = names[key]
        require(ref["existing"] is True and ref["type"] == resource["type"]
                and ref["name"] == f"[format('{expected}', variables('suffix'))]"
                and resource["name"] == expected.format("prod"), "worker " + key)
    check_bindings(names)
    require(all(r["location"] == "[variables('location')]" for r in (env, identity, files))
            and env["type"] == "Microsoft.App/managedEnvironments"
            and env["properties"] == {"appLogsConfiguration": {}, "workloadProfiles": [
                {"name": "Consumption", "workloadProfileType": "Consumption"}]}
            and identity["type"] == "Microsoft.ManagedIdentity/userAssignedIdentities", "private hosting")
    account = "intellimansendprod"
    require(files["type"] == "Microsoft.Storage/storageAccounts" and files["name"] == account
            and files["kind"] == "StorageV2" and files["sku"]["name"] == "Standard_LRS"
            and files["properties"] == {"allowSharedKeyAccess": True, "allowBlobPublicAccess": False,
                                        "allowCrossTenantReplication": False, "minimumTlsVersion": "TLS1_2",
                                        "supportsHttpsTrafficOnly": True}, "dedicated sender account")
    require(share["type"] == files["type"] + "/fileServices/shares"
            and share["name"] == "[format('{0}/{1}/{2}', 'intellimansendprod', 'default', 'sender')]"
            and share["properties"] == {"enabledProtocols": "SMB", "shareQuota": 1,
                                        "accessTier": "TransactionOptimized"}, "sender share")
    binding = names["sender"]["properties"]["template"]["volumes"][0]["storageName"]
    key = "[if(parameters('provision'), listKeys(resourceId('Microsoft.Storage/storageAccounts', " \
          "'intellimansendprod'), '2024-01-01').keys[0].value, '')]"
    require(mount["type"] == "Microsoft.App/managedEnvironments/storages" and binding == "direct-sender-prod"
            and names["mount"]["name"] == "[format('{0}/{1}', format('intelliman-aca-{0}', variables('suffix')), 'direct-sender-prod')]"
            and mount["name"] == "[format('{0}/{1}', 'intelliman-aca-prod', 'direct-sender-prod')]"
            and mount["properties"] == {"azureFile": {"accessMode": "ReadWrite", "accountName": account,
                                                       "accountKey": key, "shareName": "sender"}}
            and json.dumps(model).lower().count("listkeys(") == 1, "sender registration")


def check_pairing(standby, pairing):
    """Compare the separate, authorized pairing shape against the unbound standby."""
    expected = deepcopy(standby)
    require(expected["variables"]["stage"] == "PROD"
            and expected["parameters"]["mode"] == {"type": "string", "defaultValue": "standby",
                                                    "allowedValues": ["standby"]}
            and expected["parameters"].get("destinationAliases") ==
                {"type": "array", "items": {"type": "string"}, "allowedValues": [[]]}, "pairing baseline")
    # Pairing is a later, separately approved operation; unlike initial standby,
    # its model requires an approved destination inventory and configures Direct.
    expected["parameters"]["destinationAliases"] = {"type": "array", "items": {"type": "string"}, "minLength": 1}
    expected["metadata"]["_generator"]["templateHash"] = pairing["metadata"]["_generator"]["templateHash"]
    expected["parameters"]["mode"]["allowedValues"].append("bootstrap")
    expected["variables"]["consuming"] = False
    template = expected["resources"]["sender"]["properties"]["template"]
    template["scale"]["minReplicas"] = "[if(equals(parameters('mode'), 'bootstrap'), 1, 0)]"
    server, = [c for c in template["containers"] if c["name"] == "dispatcher"]
    disabled = "'name', 'Intelliman__Direct__Enabled', 'value', 'false'"
    require(server["env"].count(disabled) == 1, "unbound standby Direct setting")
    server["env"] = server["env"].replace(disabled, disabled.replace("'false'", "'true'"))
    supervisor, = [c for c in template["containers"] if c["name"] == "supervisor"]
    mode, = [e for e in supervisor["env"] if e["name"] == "INTELLIMAN_SENDER_MODE"]
    mode["value"] = "[if(equals(parameters('mode'), 'bootstrap'), 'bootstrap', 'operator')]"
    require(json.dumps(expected, sort_keys=True) == json.dumps(pairing, sort_keys=True), "pairing drift")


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
    check_hosting(json.loads((folder / "hosting/intelliman-prod-hosting.json").read_bytes()),
                  json.loads((folder / "PROD/intelliman-direct.json").read_bytes()))
    print("PASS - PROD hosting defaults off and matches the private Dispatcher model.")
    check_pairing(json.loads((folder / "standby/intelliman-direct.json").read_bytes()),
                  json.loads((folder / "pairing/intelliman-direct.json").read_bytes()))
    print("PASS - separate PROD first pairing defaults to standby and disables consumption.")
