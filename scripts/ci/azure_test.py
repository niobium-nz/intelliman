"""IM-103: validate and provision only the reviewed TEST AppHost templates."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

GROUP = "rg-intelliman-test"
REGION = "westus2"
BUS = "Microsoft.ServiceBus/namespaces/intelliman-sb-test"
STORAGE = "Microsoft.Storage/storageAccounts/intellimanstdtest"
QUEUES = ("dispatchpostcommand", "preprocesspostcommand")
# Exact Linux Bicep 0.49.2 outputs for this PoC. Review any model change before repinning.
TEMPLATES = {
    BUS: ("servicebus", "ec9e7d82fe9ff4e4ba4a7457af8147ccc0d6545cc8cd8a473d33f94e5d8006ad"),
    STORAGE: ("storage", "d18eaac4104bdc73d82f054b93b9ce1ca6f3d18d9579cc6ed82f6db286dc5f4c"),
}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def az(*args):
    """Keep account identifiers, resource responses and raw errors out of public logs."""
    result = subprocess.run(["az", *args, "--only-show-errors", "--output", "json"],
                            capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if result.returncode:
        codes = re.findall(r'(?:\(|[Cc]ode["\s]*:\s*"?)([A-Z][A-Za-z0-9]{2,60})\b', result.stderr)
        reason = ", ".join(dict.fromkeys(codes[:5])) or "no error code"
        raise RuntimeError(f"Azure CLI failed during {args[0]} ({reason}).")
    return json.loads(result.stdout)


def checked_scope():
    tenant = os.environ["EXPECTED_TENANT"]
    subscription = os.environ["EXPECTED_SUBSCRIPTION"]
    require(tenant and subscription and os.environ["RESOURCE_GROUP"] == GROUP
            and os.environ["LOCATION"] == REGION and os.environ["AZURE_RESOURCE_PREFIX"] == "intelliman",
            "Unexpected TEST configuration.")
    account = az("account", "show")
    require(account["environmentName"] == "AzureCloud" and account["tenantId"] == tenant
            and account["id"] == subscription, "Wrong Azure cloud, tenant or subscription.")
    scope = f"/subscriptions/{subscription}/resourceGroups/{GROUP}"
    group = az("group", "show", "--name", GROUP)
    require(group["id"].lower() == scope.lower() and group["location"] == REGION, "Wrong TEST group or location.")
    print(f"PASS — verified {GROUP} in {REGION}.")
    return scope + "/providers/"


def template(directory, service):
    name, digest = TEMPLATES[service]
    path = directory / f"intelliman-{name}.json"
    require(not path.is_symlink() and hashlib.sha256(path.read_bytes()).hexdigest() == digest,
            f"Unexpected {name} template. Review the AppHost output before deployment.")
    return str(path)


def read_resource(resource_id, version):
    url = f"https://management.azure.com{resource_id}?api-version={version}"
    item = az("rest", "--method", "get", "--url", url)
    require(item["id"].lower() == resource_id.lower(), "Unexpected Azure resource ID.")
    return item


def verify(resource_id, service):
    version = "2024-01-01" if service == BUS else "2026-06-01"
    item = read_resource(resource_id, version)
    props = item["properties"]
    # The Service Bus API can return a display name such as "West US 2".
    require(item["location"].lower().replace(" ", "") == REGION and props["provisioningState"] == "Succeeded",
            "Unexpected location or provisioning state.")
    if service == BUS:
        require(item["sku"]["name"] == "Basic" and props["disableLocalAuth"] is True,
                "Expected Service Bus Basic with local authentication disabled.")
        for name in QUEUES:
            queue = read_resource(f"{resource_id}/queues/{name}", version)["properties"]
            require(queue["status"] == "Active" and not queue.get("requiresSession")
                    and not queue.get("requiresDuplicateDetection") and not queue.get("forwardTo")
                    and not queue.get("forwardDeadLetteredMessagesTo"), f"Unexpected settings on {name}.")
            print(f"PASS — {name} active on Basic, local authentication disabled.")
    else:
        require(item["sku"]["name"] == "Standard_LRS" and item["kind"] == "StorageV2"
                and props["allowBlobPublicAccess"] is False and props["allowSharedKeyAccess"] is False
                and props["minimumTlsVersion"] == "TLS1_2" and props["supportsHttpsTrafficOnly"] is True,
                "Storage account settings do not match TEST.")
        media = read_resource(resource_id + "/blobServices/default/containers/intelliman-media", version)
        require(media["properties"].get("publicAccess") in (None, "None"), "Unexpected container public access.")
        print("PASS — Standard LRS, HTTPS, TLS 1.2 minimum, shared keys off and private intelliman-media.")


def inventory():
    return {r["id"].lower() for r in az("resource", "list", "--resource-group", GROUP)}


def run(operation, directory):
    require(operation in ("validate", "provision"), "Unknown TEST operation.")
    for service in TEMPLATES:
        template(directory, service)
    scope = checked_scope()
    existing = inventory()
    pending = {}
    # Verify existing services without redeploying. Validate every missing template before any write.
    for service, (name, _) in TEMPLATES.items():
        resource_id = scope + service
        if resource_id.lower() in existing:
            verify(resource_id, service)
            continue
        print(f"Validating {name} with Azure Resource Manager.")
        options = ["--resource-group", GROUP, "--name", f"intelliman-test-{name}",
                   "--mode", "Incremental", "--validation-level", "Provider",
                   "--template-file", template(directory, service)]
        validation = az("deployment", "group", "validate", *options)
        require(isinstance(validation, dict) and not validation.get("error"), f"Validation failed for {name}.")
        print(f"PASS — Azure validated {name}.")
        pending[service] = options

    if operation == "validate":
        print("Validation only. No deployment requested.")
        return
    for service, options in pending.items():
        resource_id = scope + service
        require(resource_id.lower() not in inventory(), "Resource appeared during validation. Recheck before continuing.")
        template(directory, service)
        print(f"Provisioning {TEMPLATES[service][0]} in TEST.")
        result = az("deployment", "group", "create", *options)
        require(result["properties"]["provisioningState"] == "Succeeded", "Deployment did not succeed.")
        verify(resource_id, service)
    print("PASS — verified both TEST services through the Azure management API.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["validate", "provision"])
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        run(args.operation, args.directory)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        sys.exit(f"Missing or invalid input or Azure response ({type(exc).__name__}).")
    except RuntimeError as exc:
        sys.exit(str(exc))
