"""Validate a real, credential-free compiled common group-admin model.

This is a source/ARM contract check, not Azure what-if or installed role proof.
The selected account, group, identity, topology, and grant remain unverified.
"""
import hashlib
import json
from pathlib import Path
import sys

APP = "Microsoft.App/containerApps"
IDENTITY = "Microsoft.ManagedIdentity/userAssignedIdentities"
TABLE = "Microsoft.Storage/storageAccounts/tableServices/tables"
GRANT = "Microsoft.Authorization/roleAssignments"
REQUIRED = {"owningScope", "owningAppName", "managedEnvironmentName",
            "applicationStateStorageName", "senderMountName", "location",
            "guardKey", "operatorKey", "binding", "administration", "serverDigest",
            "routingRevision", "mode"}
CUSTODY = {"owningScope", "owningAppName", "managedEnvironmentName",
           "applicationStateStorageName", "senderMountName", "location"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def encoded(value):
    return json.dumps(value, sort_keys=True)


def check(model):
    parameters = model["parameters"]
    require(set(parameters) == REQUIRED, "exact common inputs")
    require(parameters["owningScope"] == {"type": "string", "allowedValues": ["TEST", "PROD"]}
            and all("defaultValue" not in parameters[key] for key in CUSTODY),
            "protected environment-owned input instead of a physical-name default")
    require(parameters["mode"] == {"type": "string", "defaultValue": "standby",
                                     "allowedValues": ["standby", "operator"]},
            "operator mode and default idle behavior")
    require(all(parameters[key]["type"].lower() == kind for key, kind in
                (("guardKey", "securestring"), ("operatorKey", "securestring"),
                 ("binding", "secureobject"), ("administration", "secureobject"))),
            "selected account and administrator inputs stay protected")
    variables = model["variables"]
    require(variables["senderName"] == "[parameters('owningAppName')]"
            and variables["enabled"] == "[equals(parameters('mode'), 'operator')]",
            "resource and activation derive from their own inputs")
    require("0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3" in variables["tableContributor"],
            "exact data-plane audit-table contributor role")
    resources = model["resources"]
    require(len(resources) == 4 and {item["type"] for item in resources} == {APP, IDENTITY, TABLE, GRANT},
            "exact private app, identity, table and one scoped grant")
    by_type = {item["type"]: item for item in resources}
    app, identity, table, grant = (by_type[k] for k in (APP, IDENTITY, TABLE, GRANT))
    require(app["name"] in ("[variables('senderName')]", "[parameters('owningAppName')]")
            and app["location"] == identity["location"] == "[parameters('location')]"
            and "senderName" in identity["name"] and "-identity" in identity["name"],
            "explicit common app/location and derived role identity")
    require("applicationStateStorageName" in encoded(table["name"])
            and "GroupAdminAudits" in encoded(table["name"]),
            "exact environment-owned audit table")
    require("GroupAdminAudits" in encoded(grant["scope"])
            and "applicationStateStorageName" in encoded(grant["scope"])
            and grant["properties"]["principalType"] == "ServicePrincipal"
            and "Microsoft.ManagedIdentity/userAssignedIdentities" in grant["properties"]["principalId"]
            and "senderName" in grant["properties"]["principalId"]
            and grant["properties"]["roleDefinitionId"] == "[variables('tableContributor')]",
            "one table-scoped grant, no subscription/resource-group role")
    p = app["properties"]
    require("managedEnvironmentName" in p["environmentId"] and p["workloadProfileName"] == "Consumption",
            "use the explicit existing Consumption environment")
    require(app["identity"]["type"] == "UserAssigned"
            and len(app["identity"]["userAssignedIdentities"]) == 1
            and "Microsoft.ManagedIdentity/userAssignedIdentities" in encoded(app["identity"])
            and "senderName" in encoded(app["identity"]),
            "private app identity only")
    config = p["configuration"]
    require(config["activeRevisionsMode"] == "Single" and config["ingress"] is None and config["dapr"] is None,
            "single private revision, no ingress or Dapr")
    template = p["template"]
    require(template["scale"] == {"minReplicas": "[if(variables('enabled'), 1, 0)]",
                                    "maxReplicas": 1, "rules": []},
            "explicitly selected mode controls replicas; no auto-wake")
    require(len(template["volumes"]) == 1
            and template["volumes"][0]["name"] == "sender"
            and template["volumes"][0]["storageType"] == "AzureFile"
            and "senderMountName" in encoded(template["volumes"][0]["storageName"]),
            "use existing environment-owned exclusive account mount")
    containers = {item["name"]: item for item in template["containers"]}
    require(len(template["containers"]) == 2 and set(containers) == {"admin", "supervisor"},
            "exact same guarded app and sidecar")
    admin, supervisor = containers["admin"], containers["supervisor"]
    require("serverDigest" in admin["image"] and supervisor["image"] == "[variables('vendor')]"
            and variables["vendor"].startswith("docker.io/devlikeapro/waha@sha256:"),
            "both images immutable by digest")
    admin_env = encoded(admin["env"])
    require(all(value in admin_env for value in ("Intelliman__Environment", "owningScope",
            "Intelliman__GroupAdministration__Enabled", "Intelliman__GroupAdministration__OwningAppName",
            "Intelliman__Storage__ApplicationState", "applicationStateStorageName"))
            and "Intelliman__GroupAdministration__TableEndpoint" not in admin_env
            and admin_env.count("parameters('owningScope')") == 1
            and encoded(model).count("parameters('owningScope')") == 1,
            "common role and canonical single state endpoint, scope is only a label")
    supervisor_env = encoded(supervisor["env"])
    require("INTELLIMAN_SENDER_MODE" in supervisor_env and "administration" in supervisor_env
            and "standby" in supervisor_env and "enabled" in supervisor_env
            and supervisor["volumeMounts"] == [{"volumeName": "sender", "mountPath": "/mnt/sender"}],
            "same selectable role and sole existing mount")
    # No real deployment names or environment-specific paths, and no output
    # of protected parameter contents. Ignore the embedded worker JS source
    # (verified independently with Node tests) when checking ARM literals.
    public_model = {**model, "variables": {k: v for k, v in variables.items() if k != "script"}}
    require(not model.get("outputs") and all(name not in encoded(public_model) for name in
            ("intelliman-group-admin-test", "intelliman-group-admin-prod", "intellimanstdtest",
             "intellimanstdprod", "onboarding-sender-test", "onboarding-sender-prod",
             "intelliman-aca-test", "intelliman-aca-prod")), "no special environment or output")
    print("PASS exactly one common private group-admin model; no Azure access")


def compiled_contract(model, bundle_text):
    """Retain only public template expressions, never an evaluated deployment.

    Verify that the embedded supervisor is byte-identical to the independently
    bundled repository code; omit its large string from the receipt. No
    parameter file, environment inputs, Azure response or real secret enters
    this operation.
    """
    variables = dict(model["variables"])
    script = variables.pop("script")
    require(isinstance(script, str) and script == bundle_text,
            "compiled supervisor bundle differs from checked source")
    return {"parameters": model["parameters"], "variables": variables,
            "resources": model["resources"], "outputs": model.get("outputs", {}),
            "otherTemplateKeys": sorted(set(model) - {"$schema", "contentVersion", "metadata",
                 "parameters", "variables", "resources", "outputs"}),
            "checkedSupervisorBundleSha256": hashlib.sha256(script.encode("utf-8")).hexdigest()}


if __name__ == "__main__":
    model = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    if len(sys.argv) == 4:
        # Temporary source-only compiler receipt for the independently reviewed
        # exact contract baseline. Existing CI artifact scope; never deployment.
        contract = compiled_contract(model, Path(sys.argv[2]).read_text(encoding="utf-8"))
        Path(sys.argv[3]).write_text(json.dumps(contract, sort_keys=True, indent=2)+"\n", encoding="utf-8")
    check(model)
