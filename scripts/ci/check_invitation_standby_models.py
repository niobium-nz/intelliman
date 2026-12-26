"""Check real local Bicep snapshots for the common, inert invitation model.

No Azure CLI, network, credentials, resource discovery or deployment.
All scope, storage, messaging, app and deployment context values are fictional.
"""
from copy import deepcopy
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2] / "src/Intelliman.AppHost"
CONTRACT = Path(__file__).with_name("invitation-standby-compiled-contract.json")
STATE = "InvitationStandbyState"
PROJECTION = "InvitationStandbyProjection"
QUEUE = "invitewhatsappgroupmembercommand"
AUDIT = "InvitationAudits"
PROFILES = (
    dict(scope="TEST", namespace="fictional-orchid-bus", storage="fictionalorchidstate",
         app="fictional-orchid", rg="fictional-qa-rg",
         subscription="11111111-1111-1111-1111-111111111111"),
    dict(scope="PROD", namespace="fictional-maple-bus", storage="fictionalmaplestate",
         app="fictional-maple", rg="fictional-production-rg",
         subscription="22222222-2222-2222-2222-222222222222"),
)
QUEUE_TYPE = "Microsoft.ServiceBus/namespaces/queues"
AUDIT_TYPE = "Microsoft.Storage/storageAccounts/tableServices/tables"
QUEUE_PROPERTIES = {
    "status": "Disabled", "defaultMessageTimeToLive": "PT15M", "maxDeliveryCount": 3,
    "lockDuration": "PT1M", "deadLetteringOnMessageExpiration": False,
    "enablePartitioning": False, "requiresSession": False,
    "requiresDuplicateDetection": False, "maxSizeInMegabytes": 1024,
}
WORKER = {
    "role": "Dispatcher", "invitationEnabled": False, "ordinaryRelayEnabled": False,
    "ordinaryDispatchEnabled": False, "supervisorMode": "standby",
    "supervisorInvitationEnabled": False,
    "scale": {"minReplicas": 0, "maxReplicas": 1, "rules": []},
    "queue": QUEUE, "auditTable": AUDIT,
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate compiler/snapshot property")
        result[key] = value
    return result


def read(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def template_contract(template):
    # Pin the complete unbound compiler envelope and resources. Only the
    # compiler's derived numeric template hash is not a semantic field.
    normalized = deepcopy(template)
    try:
        stamp = normalized["metadata"]["_generator"].pop("templateHash")
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("incomplete compiler envelope") from error
    require(isinstance(stamp, str) and re.fullmatch(r"[0-9]{1,20}", stamp),
            "unexpected compiler hash")
    return normalized


def check_templates(state, projection):
    expected = read(CONTRACT)
    require(canonical({STATE: template_contract(state), PROJECTION: template_contract(projection)})
            == canonical(expected), "complete unbound invitation compiler contract differs")
    require(set(state["parameters"]) ==
            {"applicationStateStorageName", "messagingNamespaceName", "provision"},
            "exact environment-owned state input schema")
    require(state["parameters"]["provision"] == {"type": "bool", "defaultValue": False},
            "provision defaults off")
    require(all("defaultValue" not in state["parameters"][k]
                for k in ("applicationStateStorageName", "messagingNamespaceName")),
            "no inferred environment resource names")
    resources = state["resources"]
    require(len(resources) == 2 and {r["type"] for r in resources} == {QUEUE_TYPE, AUDIT_TYPE},
            "only disabled queue and audit table can be provisioned")
    require(all(r.get("condition") == "[parameters('provision')]" for r in resources),
            "every possible state change must require explicit provision")
    require(set(projection["parameters"]) == {"owningScope", "owningAppName"}
            and projection["parameters"]["owningScope"] ==
            {"type": "string", "allowedValues": ["TEST", "PROD"]}
            and "defaultValue" not in projection["parameters"]["owningAppName"],
            "exact common scope and owning app configuration")
    require(projection["resources"] == [], "output-only role model")
    require(projection["outputs"] == {"worker": {"type": "object", "value": {
        **WORKER, "environment": "[parameters('owningScope')]",
        "owningAppName": "[parameters('owningAppName')]",
    }}}, "identical disabled role contract, only scope and app are inputs")


def check_snapshot_envelope(snapshot):
    require(isinstance(snapshot, dict)
            and set(snapshot) == {"diagnostics", "outputs", "predictedResources"}
            and isinstance(snapshot["predictedResources"], list)
            and isinstance(snapshot["outputs"], dict)
            and canonical(snapshot["diagnostics"]) == "[]",
            "unexpected snapshot envelope or unresolved diagnostics")


def check_state(snapshot, profile, provision):
    check_snapshot_envelope(snapshot)
    require(canonical(snapshot["outputs"]) == "{}", "inert state emits no output")
    predicted = snapshot["predictedResources"]
    if not provision:
        require(predicted == [], "default/no-provision profile cannot change resources")
        return []
    require(len(predicted) == 2 and all(isinstance(r, dict) and set(r) ==
            {"type", "name", "id", "apiVersion", "properties"} for r in predicted),
            "exact two predicted state resources and property shape")
    resources = {r["type"]: r for r in predicted}
    require(set(resources) == {QUEUE_TYPE, AUDIT_TYPE}, "no additional state/grant/host resources")
    root = f"/subscriptions/{profile['subscription']}/resourceGroups/{profile['rg']}/providers/"
    queue, table = resources[QUEUE_TYPE], resources[AUDIT_TYPE]
    expected = {
        QUEUE_TYPE: root + f"Microsoft.ServiceBus/namespaces/{profile['namespace']}/queues/{QUEUE}",
        AUDIT_TYPE: root + f"Microsoft.Storage/storageAccounts/{profile['storage']}/tableServices/default/tables/{AUDIT}",
    }
    require(all(r["id"] == expected[k] for k, r in resources.items()), "exact resource custody")
    require(queue["apiVersion"] == table["apiVersion"] == "2024-01-01"
            and canonical(queue["properties"]) == canonical(QUEUE_PROPERTIES)
            and canonical(table["properties"]) == "{}",
            "exact inert queue settings and empty audit table properties")
    # Normalize only the already verified explicitly permitted names and
    # subscription/resource-group context, never resource type or properties.
    normal = []
    for k, r in sorted(resources.items()):
        item = deepcopy(r)
        item["id"] = "<owning-scope>/" + k
        permitted_name = (f"{profile['namespace']}/{QUEUE}" if k == QUEUE_TYPE
                          else f"{profile['storage']}/default/{AUDIT}")
        short_name = QUEUE if k == QUEUE_TYPE else AUDIT
        require(item["name"] == permitted_name, "exact pinned compiler child resource name")
        item["name"] = short_name
        normal.append(item)
    return normal


def check_projection(snapshot, profile):
    check_snapshot_envelope(snapshot)
    require(snapshot["predictedResources"] == [],
            "role projection cannot create resources")
    require(set(snapshot["outputs"]) == {"worker"}, "exact output keys")
    worker = snapshot["outputs"]["worker"]
    require(canonical(worker) == canonical({**WORKER, "environment": profile["scope"], "owningAppName": profile["app"]}),
            "exact evaluated common idle worker projection")
    return {k: v for k, v in worker.items() if k not in ("environment", "owningAppName")}


def snapshot(bicep, workspace, model, profile, suffix, parameters):
    name = workspace / f"{model}-{profile['scope']}-{suffix}.bicepparam"
    # Parameter values below are fixed fictional strings or the literal
    # boolean false/true. Never accept operator inputs or real identities.
    lines = [f"using './{model}.bicep'"] + [
        f"param {key} = {str(value).lower() if type(value) is bool else repr(value)}"
        for key, value in parameters.items()
    ]
    name.write_text("\n".join(lines) + "\n", encoding="utf-8")
    command = [str(bicep), "snapshot", str(name), "--mode", "overwrite",
               "--subscription-id", profile["subscription"],
               "--resource-group", profile["rg"], "--location", "westus2"]
    subprocess.run(command, check=True, timeout=60)
    return read(name.with_suffix(".snapshot.json"))


def main(bicep, workspace):
    workspace.mkdir(mode=0o700, parents=False, exist_ok=False)
    for name in (STATE, PROJECTION):
        shutil.copyfile(ROOT / (name + ".bicep"), workspace / (name + ".bicep"))
    state, projection = (json.loads(subprocess.check_output(
        [str(bicep), "build", str(workspace / (name + ".bicep")), "--stdout", "--no-restore"],
        timeout=60), object_pairs_hook=unique) for name in (STATE, PROJECTION))
    check_templates(state, projection)
    state_results, worker_results = [], []
    for profile in PROFILES:
        names = dict(messagingNamespaceName=profile["namespace"],
                     applicationStateStorageName=profile["storage"])
        no_change = snapshot(bicep, workspace, STATE, profile, "default", names)
        check_state(no_change, profile, False)
        inert = snapshot(bicep, workspace, STATE, profile, "inert",
                         {**names, "provision": True})
        state_results.append(check_state(inert, profile, True))
        role = snapshot(bicep, workspace, PROJECTION, profile, "disabled",
                        dict(owningScope=profile["scope"], owningAppName=profile["app"]))
        worker_results.append(check_projection(role, profile))
    require(canonical(state_results[0]) == canonical(state_results[1])
            and canonical(worker_results[0]) == canonical(worker_results[1]),
            "non-identity QA/PROD model divergence")
    print("PASS common invitation standby: 2 default-off + 2 inert state + 2 output-only role snapshots; no Azure access")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]))
