"""IM-111 (#17). Pinned production hosting prerequisites, without a worker, roles or session."""
from datetime import datetime
import json
from uuid import UUID

import azure_test as host
from azure_test import require
from check_worker_parameters import matches, unique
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
APP = "Microsoft.App/containerApps/intelliman-sender-prod"
COMPONENT = ENVIRONMENT + "/daprComponents/intelliman-sender-prod-bus"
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


def stamp(value, *, system=False):
    # Container Apps can omit the UTC suffix on systemData. Storage returns it explicitly.
    suffix = "Z?" if system else "Z"
    require(matches(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.][0-9]{1,7})?" + suffix, value),
            "Unexpected hosting timestamp.")
    datetime.fromisoformat(value)
    return value


def verify(scope, tenant, edge_identities, *, standby_installed=False):
    def regional(path, version):
        item = host.read_resource(scope + path, version)
        require(item["location"].lower().replace(" ", "") == host.REGION, "Unexpected hosting region.")
        return item

    def only(collection, path, version):
        row, = host.get_list(scope + collection, version)
        require(row["id"].lower() == (scope + path).lower(), "Unexpected hosting child.")
        return host.read_resource(scope + path, version)

    components = host.get_list(scope + ENVIRONMENT + "/daprComponents", APP_API)
    expected = [(scope + COMPONENT).lower()] if standby_installed else []
    env = regional(ENVIRONMENT, APP_API)
    props = env["properties"]
    profile, = props["workloadProfiles"]
    require(props["provisioningState"] == "Succeeded"
            and profile["name"] == profile["workloadProfileType"] == "Consumption"
            and not (props.get("appLogsConfiguration") or {}).get("destination")
            and not props.get("daprAIConnectionString") and not props.get("daprAIInstrumentationKey")
            and (env.get("identity") or {}).get("type", "None") == "None"
            and [c["id"].lower() for c in components] == expected,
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
    file_share = only(SHARES, SHARE, STORAGE_API)
    share = file_share["properties"]
    require(matches(r'"0x[0-9A-Fa-f]+"', file_share["etag"]) and share["enabledProtocols"] == "SMB"
            and type(share["shareQuota"]) is int and share["shareQuota"] == 1
            and share["accessTier"] == "TransactionOptimized" and share["signedIdentifiers"] == []
            and not share.get("deleted"), "Unexpected sender share.")
    # Inspect only management metadata. ARM resolves the account key inside the pinned template.
    mount = only(MOUNTS, MOUNT, APP_API)
    require(mount["properties"] == {"azureFile": {"accountName": ACCOUNT, "shareName": "sender", "accessMode": "ReadWrite"}},
            "Unexpected environment storage registration.")
    system = env["systemData"]
    # The 2025-07-01 registration response can omit both systemData and etag.
    # Compare any supplied versions without assuming identical metadata proves continuity.
    versions = mount.get("systemData") or {}
    times = tuple(stamp(versions[k], system=True) if k in versions else None
                  for k in ("createdAt", "lastModifiedAt"))
    return (pair, stamp(system["createdAt"], system=True), stamp(system["lastModifiedAt"], system=True),
            stamp(storage["creationTime"]), stamp(share["lastModifiedTime"]), file_share["etag"],
            mount.get("etag"), times)
