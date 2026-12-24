"""Offline receipt for the isolated dashboard fixture; never runs Azure commands."""
import argparse
import json
import re
from pathlib import Path
from uuid import UUID

TABLES = ("SourceObservations", "FacebookPollProgress", "PublicationIntents",
          "TargetDeliveries", "SessionRecoveryNotices", "RecoveryControl")
TABLE_ROLE = "0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3"
BLOB_ROLE = "ba92f5b4-2d11-453d-a403-e96b0029c9fe"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def expected(subscription, resource_group, nonce):
    require(isinstance(nonce, str) and re.fullmatch(r"[0-9a-f]{16}", nonce), "Invalid fixture nonce.")
    require(resource_group == "rg-imdashfx-" + nonce, "Dedicated fixture resource group required.")
    require(str(UUID(subscription)) == subscription.lower() and UUID(subscription).int != 0, "Invalid TEST subscription.")
    root = f"/subscriptions/{subscription}/resourceGroups/{resource_group}/providers/"
    account = root + "Microsoft.Storage/storageAccounts/imdashfx" + nonce
    identity = root + "Microsoft.ManagedIdentity/userAssignedIdentities/imdashfx-" + nonce
    table_service = account + "/tableServices/default"
    blob_service = account + "/blobServices/default"
    tables = [table_service + "/tables/" + name for name in TABLES]
    container = blob_service + "/containers/dashboard-fixture"
    return {"creates": [account, identity, table_service, blob_service, *tables, container],
            "roleScopes": {**{table: TABLE_ROLE for table in tables}, container: BLOB_ROLE}}


def check_compiled(model):
    resources = model["resources"]
    types = [r["type"] for r in resources]
    require(types == ["Microsoft.Storage/storageAccounts",
        "Microsoft.Storage/storageAccounts/tableServices",
        "Microsoft.Storage/storageAccounts/tableServices/tables",
        "Microsoft.Storage/storageAccounts/blobServices",
        "Microsoft.Storage/storageAccounts/blobServices/containers",
        "Microsoft.ManagedIdentity/userAssignedIdentities",
        "Microsoft.Authorization/roleAssignments",
        "Microsoft.Authorization/roleAssignments"], "Unexpected fixture resource graph.")
    require(list(model["variables"]["tableNames"]) == list(TABLES), "Fixture table scope differs.")
    account = resources[0]
    require(account["name"] == "[variables('accountName')]" and model["variables"]["accountName"] == "[format('imdashfx{0}', parameters('nonce'))]", "Account differs.")
    props = account["properties"]
    require(account["sku"] == {"name":"Standard_LRS"} and account["kind"] == "StorageV2", "Storage cost class differs.")
    require(props["supportsHttpsTrafficOnly"] is True and props["minimumTlsVersion"] == "TLS1_2"
            and props["allowBlobPublicAccess"] is False and props["allowSharedKeyAccess"] is False
            and props["defaultToOAuthAuthentication"] is True, "Fixture data-plane security differs.")
    require(resources[4]["properties"]["publicAccess"] == "None", "Unexpected public blob.")
    require(resources[5]["name"] == "[format('imdashfx-{0}', parameters('nonce'))]", "Fixture identity differs.")
    require(resources[2]["copy"]["count"] == "[length(variables('tableNames'))]", "Fixture table count differs.")
    roles = resources[6:]
    require(roles[0]["copy"]["count"] == "[length(variables('tableNames'))]"
            and "storageAccounts/tableServices/tables" in roles[0]["scope"]
            and "variables('tableNames')[copyIndex()]" in roles[0]["scope"], "Table role assignment scope differs.")
    require("storageAccounts/blobServices/containers" in roles[1]["scope"]
            and "'dashboard-fixture'" in roles[1]["scope"], "Blob role assignment scope differs.")
    for role, name, guid in zip(roles, ("tableContributor", "blobContributor"), (TABLE_ROLE, BLOB_ROLE)):
        require(role["properties"]["roleDefinitionId"] == f"[variables('{name}')]"
                and guid in model["variables"][name], "Role definition differs.")
        require("resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', format('imdashfx-{0}', parameters('nonce')))" in role["properties"]["principalId"]
                and role["properties"]["principalType"] == "ServicePrincipal", "Role principal differs.")
    output = model["outputs"]["fixture"]["value"]
    require(output["environment"] == "TEST" and output["maximumRunSeconds"] == 240
            and output["appIngress"] is False and output["providerEnabled"] is False, "Fixture output differs.")
    return {"resources": 11 + 7, "tables": len(TABLES), "container": 1, "scopeLimitedRoles": 7}


def check_what_if(receipt, plan):
    """Refuse every non-Create change and any widened/missing/unknown scope.
    Actual Azure what-if may omit automatically created children; if so STOP and
    independently review its exact model, never silently accept a subset.
    """
    changes = receipt.get("changes")
    require(isinstance(changes, list), "Missing What-if changes.")
    expected_resources = {x.lower() for x in plan["creates"]}
    expected_roles = {k.lower(): v for k, v in plan["roleScopes"].items()}
    resources, roles = set(), set()
    for change in changes:
        require(change.get("changeType") == "Create", "Non-create change in disposable fixture.")
        resource = change.get("resourceId", "").lower()
        if resource in expected_resources:
            require(resource not in resources, "Duplicate fixture resource.")
            resources.add(resource)
        else:
            suffix = "/providers/microsoft.authorization/roleassignments/"
            require(suffix in resource, "Unexpected fixture resource.")
            scope, assignment = resource.rsplit(suffix, 1)
            require(scope in expected_roles and scope not in roles and str(UUID(assignment)) == assignment,
                    "Role scope or identifier differs.")
            definition = change.get("after", {}).get("properties", {}).get("roleDefinitionId", "")
            require(definition.lower().endswith("/providers/microsoft.authorization/roledefinitions/" + expected_roles[scope]),
                    "What-if role definition differs.")
            roles.add(scope)
    require(resources == expected_resources and roles == set(expected_roles), "Incomplete What-if receipt.")
    return {"resources":len(resources), "scopeLimitedRoles":len(roles)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiled", type=Path)
    parser.add_argument("--subscription")
    parser.add_argument("--resource-group")
    parser.add_argument("--nonce")
    parser.add_argument("--what-if", type=Path)
    args = parser.parse_args()
    print(json.dumps(check_compiled(json.loads(args.compiled.read_text())), indent=2))
    if any((args.subscription,args.resource_group,args.nonce,args.what_if)):
        plan = expected(args.subscription,args.resource_group,args.nonce)
        print(json.dumps(check_what_if(json.loads(args.what_if.read_text()),plan) if args.what_if else plan,indent=2))
