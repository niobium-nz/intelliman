"""IM-111 (#17). Inspect the isolated, opt-in administrator templates offline."""
import json
from pathlib import Path
import sys

import azure_direct_access as access
from azure_test import require, template

TYPE = "Microsoft.Authorization/roleAssignments"
VERSION = "2022-04-01"
TEST = ("direct-access", "0f119eaff350ce12e49f0bee65f20058ea19ae291ef44dddb7c3872944113342")
PROD = ("direct-access", "736074b1301ad207c5764f587f5235982de70717958ab17b47ff8b69ba97e414")


def resource_id(path, stage):
    # Only the bus, storage account and three identity names change between stages.
    provider, *parts = path.split("/")
    names = parts[1::2]
    names[0] = names[0].replace("test", stage.lower())
    kind = "/".join([provider, *parts[::2]])
    return "resourceId(" + ", ".join(f"'{s}'" for s in [kind, *names]) + ")"


def check(model, stage):
    grants = access.grants("")
    paths = access.identity_paths("")
    switches = {k: {"type": "bool", "defaultValue": False} for k in grants}
    require(len(grants) == 6 and model["parameters"] == switches and not model.get("outputs"),
            "Expected six disabled switches and no outputs.")
    roles = {access.activation.SENDER: "sender", access.activation.RECEIVER: "receiver",
             access.activation.BLOB_READER: "blobReader", access.BLOB_WRITER: "blobWriter",
             access.TABLE_WRITER: "tableWriter"}
    require(model["variables"] == {
        name: f"[subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '{role}')]"
        for role, name in roles.items()}, "Unexpected role definitions.")
    expected = []
    for switch, grant in grants.items():
        target = resource_id(grant.path, stage)
        owner = resource_id(paths[grant.purpose], stage)
        role = f"variables('{roles[grant.role]}')"
        expected.append({
            "condition": f"[parameters('{switch}')]",
            "type": TYPE, "apiVersion": VERSION,
            "scope": f"[{target}]",
            "name": f"[guid({target}, {owner}, {role})]",
            "properties": {
                "roleDefinitionId": f"[{role}]",
                "principalId": f"[reference({owner}, '{access.edge.VERSION}').principalId]",
                "principalType": "ServicePrincipal",
            },
        })
    require(model["resources"] == expected, "Unexpected Direct role assignment model.")


if __name__ == "__main__":
    for env, spec in (("TEST", TEST), ("PROD", PROD)):
        file = template(Path(sys.argv[1]) / env, spec)
        check(json.loads(Path(file).read_bytes()), env)
        print(f"PASS - {env} administrator template has six disabled, resource-scoped assignments.")
