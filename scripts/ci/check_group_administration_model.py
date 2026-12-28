"""IM-111 #185. Check the common group-admin template and fictional standby bindings.

The baseline is the independently matched, unbound ARM expressions from the
reviewed hosted compiler runs. It covers the complete parameter, variables,
resource, role/identity, secret-reference, and app/sidecar model and compiler
envelope; only the derived template hash and the separately verified public
worker bundle are excluded.
No Azure what-if, environment value, credential or real provider input is read.
"""
from copy import deepcopy
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid

from check_common_hosting_foundation import canonical, check_parameters

EXPECTED = Path(__file__).with_name("group-admin-compiled-contract.json")
TEMPLATE = Path(__file__).resolve().parents[2] / "src/Intelliman.AppHost/GroupAdministrationHost.bicep"
PROFILES = {
    "TEST": ("aster", "11111111-1111-1111-1111-111111111111"),
    "PROD": ("maple", "22222222-2222-2222-2222-222222222222"),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate compiler contract property")
        result[key] = value
    return result


def read(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def compiled_contract(model, bundle_text):
    # Preserve the exact generated ARM envelope and all keys. Only the
    # derived compiler hash can change when the verified bundle changes.
    normalized = deepcopy(model)
    try:
        generator = normalized["metadata"]["_generator"]
        stamp = generator.pop("templateHash")
        require(isinstance(stamp, str) and re.fullmatch(r"[0-9]{1,20}", stamp),
                "unexpected compiler hash")
        script = normalized["variables"].pop("script")
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("incomplete compiler contract") from error
    require(isinstance(script, str) and script == bundle_text,
            "compiled supervisor bundle differs from checked bundled source")
    return normalized


def check(model, bundle_text):
    expected = read(EXPECTED)
    actual = compiled_contract(model, bundle_text)
    # Exact expression and collection equality, not substring membership.
    # This detects different scope/identity/permission, altered parameter
    # defaults, secret bindings, group references, mode, images, startup
    # command, mounts, and outputs even if the old literal still occurs.
    # Canonical JSON also preserves type distinctions Python equality alone
    # does not (e.g. true is not the expected one replica).
    require(canonical(actual) == canonical(expected),
            "compiled common group-admin contract differs; review intended source and compiled changes")
    print("PASS exact common private group-admin ARM contract and bundled source; no Azure access")


def parameters(scope, explicit):
    label, _ = PROFILES[scope]
    name = f"fictional-{label}"
    # The opaque tokens exercise the parameter schema only. None can identify
    # an account, group, operator or real image. Exercise two distinct aliases.
    return {
        "owningScope": scope, "owningAppName": name, "location": "westus2",
        "managedEnvironmentName": name + "-hosting", "senderMountName": name + "-mount",
        "applicationStateStorageName": "fictional" + label,
        "guardKey": name + "-guard", "operatorKey": name + "-operator",
        "routingRevision": name + "-revision", "serverDigest": "d" * 64,
        "binding": {
            "slot": name + "-slot", "accountAlias": name + "-alias",
            "accountFingerprint": name + "-fingerprint",
            "destinationGroups": {"west": name + "-west", "east": name + "-east"},
        },
        "administration": {
            "senderId": name + "-sender", "operatorTenantId": name + "-tenant",
            "operatorSubjectId": name + "-subject",
            "groups": {key: {"ownerAdminIds": [f"{name}-{key}-one", f"{name}-{key}-two"]}
                       for key in ("east", "west")},
        },
        **({"mode": "standby"} if explicit else {}),
    }


def standby_snapshot(scope, bundle_text):
    """Expected pinned Bicep projection. Derive ownership independently of the actual snapshot."""
    label, subscription = PROFILES[scope]
    name = f"fictional-{label}"
    storage = "fictional" + label
    sub = f"/subscriptions/{subscription}"
    root = f"{sub}/resourceGroups/{name}-rg/providers/"
    account = root + "Microsoft.Storage/storageAccounts/" + storage
    table = account + "/tableServices/default/tables/GroupAdminAudits"
    identity = root + "Microsoft.ManagedIdentity/userAssignedIdentities/" + name + "-identity"
    role = sub + "/providers/Microsoft.Authorization/roleDefinitions/0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3"
    # ARM guid(audit.id, identity.id, tableContributor) uses this fixed namespace.
    grant = str(uuid.uuid5(uuid.UUID("11fb06fb-712d-4ddd-98c7-e71bbd588830"), "-".join((table, identity, role))))

    # Bicep leaves secure values and Azure references symbolic. Predict the
    # exact remaining expressions from the reviewed contract, never by
    # evaluating code or removing @secure from a copy of the template.
    contract = read(EXPECTED)
    variables = contract["variables"]
    aliases = variables["aliases"][1:-1]
    unbound = contract["resources"][3]["properties"]

    def symbolic(expression):
        return (expression.replace("variables('groupSecrets')", "unknown()")
                .replace("variables('ownerPairs')", variables["ownerPairs"][1:-1])
                .replace("length(variables('aliases'))", f"length({aliases})")
                .replace("map(variables('aliases'),", f"map({aliases},")
                .replace("string(variables('enabled'))", "'False'")
                .replace("parameters('owningScope')", repr(scope))
                .replace("parameters('routingRevision')", repr(name + "-revision"))
                .replace("resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', "
                         "format('{0}-identity', variables('senderName')))", repr(identity))
                .replace("resourceId('Microsoft.Storage/storageAccounts', "
                         "parameters('applicationStateStorageName'))", repr(account))
                .replace("variables('senderName')", repr(name)))

    admin, supervisor = unbound["template"]["containers"]
    supervisor["args"] = ["--eval", bundle_text]
    supervisor["image"] = variables["vendor"]
    supervisor["env"][1] = {"name": "INTELLIMAN_SENDER_MODE", "value": "standby"}
    return {"diagnostics": [], "outputs": {}, "predictedResources": [
        {"id": table, "type": "Microsoft.Storage/storageAccounts/tableServices/tables",
         "name": storage + "/default/GroupAdminAudits", "apiVersion": "2024-01-01"},
        {"id": identity, "type": "Microsoft.ManagedIdentity/userAssignedIdentities",
         "name": name + "-identity", "location": "westus2", "apiVersion": "2024-11-30"},
        {"id": table + "/providers/Microsoft.Authorization/roleAssignments/" + grant,
         "name": grant, "type": "Microsoft.Authorization/roleAssignments", "apiVersion": "2022-04-01",
         "properties": {"principalId": f"[reference('{identity}', '2024-11-30').principalId]",
                        "principalType": "ServicePrincipal", "roleDefinitionId": role}},
        {"id": root + "Microsoft.App/containerApps/" + name, "name": name,
         "type": "Microsoft.App/containerApps", "apiVersion": "2025-07-01", "location": "westus2",
         "identity": {"type": "UserAssigned", "userAssignedIdentities": {identity: {}}},
         "properties": {
             "environmentId": root + "Microsoft.App/managedEnvironments/" + name + "-hosting",
             "workloadProfileName": "Consumption",
             "configuration": {"activeRevisionsMode": "Single", "ingress": None, "dapr": None,
                               "secrets": symbolic(unbound["configuration"]["secrets"])},
             "template": {
                 "terminationGracePeriodSeconds": 60,
                 "scale": {"minReplicas": 0, "maxReplicas": 1, "rules": []},
                 "volumes": [{"name": "sender", "storageType": "AzureFile", "storageName": name + "-mount"}],
                 "containers": [{"name": "admin", "resources": {"cpu": 0.5, "memory": "1Gi"},
                                 "image": "docker.io/niobiumnz/intelliman@sha256:" + "d" * 64,
                                 "env": symbolic(admin["env"])}, supervisor],
             },
         }},
    ]}


def check_standby(snapshot, scope, bundle_text):
    require(canonical(snapshot) == canonical(standby_snapshot(scope, bundle_text)),
            "group administration standby snapshot differs from the expected owning scope")


def verify_pair(compiler, directory):
    template = directory / TEMPLATE.name
    shutil.copyfile(TEMPLATE, template)
    bundle_text = (directory / "catalog-worker-bundle.cjs").read_text(encoding="utf-8")
    compiled = subprocess.check_output([compiler, "build", template, "--stdout", "--no-restore"], timeout=60)
    check(json.loads(compiled, object_pairs_hook=unique), bundle_text)
    for scope, (label, subscription) in PROFILES.items():
        for explicit in (False, True):
            path = directory / f"{scope}-{'standby' if explicit else 'default'}.bicepparam"
            values = parameters(scope, explicit)
            lines = [f"using './{TEMPLATE.name}'"]
            for key, value in values.items():
                encoded = canonical(value)
                require(not any(marker in encoded for marker in ("'", "\\", "${")),
                        "unexpected fictional parameter literal")
                lines.append(f"param {key} = json('{encoded}')")
            with path.open("x", encoding="utf-8") as handle:
                handle.write("\n".join(lines) + "\n")
            # Validate all inputs, including the ones the snapshot masks.
            subprocess.run([compiler, "build-params", path, "--no-restore"], check=True, timeout=60)
            check_parameters(read(path.with_suffix(".json")), values)
            subprocess.run([compiler, "snapshot", path, "--mode", "overwrite", "--subscription-id", subscription,
                            "--resource-group", f"fictional-{label}-rg", "--location", "westus2"],
                           check=True, timeout=60)
            check_standby(read(path.with_suffix(".snapshot.json")), scope, bundle_text)
    print("PASS common group administration: default and explicit standby in fictional TEST and PROD")


if __name__ == "__main__":
    try:
        if len(sys.argv) == 4 and sys.argv[1] == "--paired":
            verify_pair(Path(sys.argv[2]).resolve(strict=True), Path(sys.argv[3]).resolve(strict=True))
        elif len(sys.argv) == 3 and sys.argv[1] != "--paired":
            check(read(Path(sys.argv[1])), Path(sys.argv[2]).read_text(encoding="utf-8"))
        else:
            raise SystemExit("Expected COMPILED_JSON BUNDLE or --paired BICEP FRESH_BUNDLE_DIRECTORY")
    except (OSError, ValueError, subprocess.SubprocessError):
        raise SystemExit("Offline group administration verification failed.") from None
