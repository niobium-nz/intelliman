"""IM-111 (#17). Pinned production hosting prerequisites, without a worker, roles or session."""
import json
from uuid import UUID

import azure_test as host
from azure_test import require
from check_worker_parameters import unique
import standby_candidate as standby

NAME = "intelliman-prod-direct-hosting"
PIN = "513fd74d1c698741483244d377f5bce6822028ff6050e37189f952cfeb9a90b7"
ENVIRONMENT = "Microsoft.App/managedEnvironments/intelliman-aca-prod"
IDENTITY = "Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-dispatcher-prod-identity"
ACCOUNT = "intellimansendprod"
FILES = "Microsoft.Storage/storageAccounts/" + ACCOUNT
SHARES = FILES + "/fileServices/default/shares"
MOUNTS = ENVIRONMENT + "/storages"
SHARE = SHARES + "/sender"
MOUNT = MOUNTS + "/direct-sender-prod"
ROOTS = {ENVIRONMENT, IDENTITY, FILES}
TARGETS = ROOTS | {SHARE, MOUNT}
APP_API = "2025-07-01"
STORAGE_API = "2024-01-01"
IDENTITY_API = "2024-11-30"


def template(files):
    arm = json.loads(files["intelliman-prod-hosting.json"], object_pairs_hook=unique)
    arm.pop("metadata", None)
    require(standby.sha(standby.canonical(arm).encode()) == PIN and len(arm["resources"]) == len(TARGETS)
            and arm["parameters"] == {"provision": {"type": "bool", "defaultValue": False}},
            "Unexpected production hosting template.")
    return arm


def verify(scope, tenant, edge_identities):
    def regional(path, version):
        item = host.read_resource(scope + path, version)
        require(item["location"].lower().replace(" ", "") == host.REGION, "Unexpected hosting region.")
        return item

    def only(collection, path, version):
        row, = host.get_list(scope + collection, version)
        require(row["id"].lower() == (scope + path).lower(), "Unexpected hosting child.")
        return host.read_resource(scope + path, version)["properties"]

    env = regional(ENVIRONMENT, APP_API)
    props = env["properties"]
    profile, = props["workloadProfiles"]
    require(props["provisioningState"] == "Succeeded"
            and profile["name"] == profile["workloadProfileType"] == "Consumption"
            and not (props.get("appLogsConfiguration") or {}).get("destination")
            and not props.get("daprAIConnectionString") and not props.get("daprAIInstrumentationKey")
            and (env.get("identity") or {}).get("type", "None") == "None"
            and host.get_list(scope + ENVIRONMENT + "/daprComponents", APP_API) == [],
            "Unexpected managed environment or components.")
    identity = regional(IDENTITY, IDENTITY_API)["properties"]
    pair = UUID(identity["clientId"]), UUID(identity["principalId"])
    identifiers = {v for ids in edge_identities.values() for v in ids} | set(pair)
    require(identity["tenantId"].lower() == tenant and len(identifiers) == 6 and all(v.int for v in pair)
            and host.get_list(scope + IDENTITY + "/federatedIdentityCredentials", IDENTITY_API) == [],
            "Unexpected Dispatcher identity or external trust.")

    item = regional(FILES, STORAGE_API)
    storage = item["properties"]
    require(item["kind"] == "StorageV2" and item["sku"]["name"] == "Standard_LRS"
            and item["tags"] == {"purpose": "intelliman-direct-sender"}
            and storage["provisioningState"] == "Succeeded" and storage["allowSharedKeyAccess"] is True
            and storage["allowBlobPublicAccess"] is False and storage["allowCrossTenantReplication"] is False
            and storage["minimumTlsVersion"] == "TLS1_2" and storage["supportsHttpsTrafficOnly"] is True,
            "Unexpected sender account.")
    share = only(SHARES, SHARE, STORAGE_API)
    require(share["enabledProtocols"] == "SMB" and share["shareQuota"] == 1
            and share["accessTier"] == "TransactionOptimized" and share["signedIdentifiers"] == []
            and not share.get("deleted"), "Unexpected sender share.")
    # Inspect only management metadata. ARM resolves the account key inside the pinned template.
    mount = only(MOUNTS, MOUNT, APP_API)
    require(mount == {"azureFile": {"accountName": ACCOUNT, "shareName": "sender", "accessMode": "ReadWrite"}},
            "Unexpected environment storage registration.")
    stamps = env["systemData"]["createdAt"], storage["creationTime"], share["lastModifiedTime"]
    require(all(isinstance(v, str) and v for v in stamps), "Missing hosting metadata.")
    return pair, stamps
