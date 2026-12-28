"""IM-103: validate and provision only the reviewed TEST AppHost templates."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import unquote

QUEUE_ADMIN_SETTING = "TEST_QUEUE_ADMIN_GRANT"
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
# The independent hosting operation never creates or updates the queue or storage resources.
HOSTING = ("hosting", "79b0c6f7b6c552d30a308ea88c29698706f51685a18ec4966d521b5cea48d53d")
OPERATIONS = ("validate", "provision", "validate-hosting", "provision-hosting", "check-hosting")
ENVIRONMENT = "Microsoft.App/managedEnvironments/intelliman-aca-test"
APP_VERSION = "2025-07-01"
MAX_REVISION_PAGES = 100
IMAGE = "docker.io/niobiumnz/intelliman@sha256:bac2eec4977957499b04f30eb48cb430aea084302ddffdbd7d317bf7ed3cfbcc"
PROBE = "2f4699e8-bf28-4fa1-99ed-a7985b3b105b"
ROLES = {"Dispatcher": QUEUES[0], "Preprocessor": QUEUES[1]}
HANDLER_SECONDS = 60
RENEWAL_SECONDS = 20
# Only these public schema names can be included as hints. Never print the corresponding values.
VALIDATION_FIELDS = (
    "appLogsConfiguration", "logAnalyticsConfiguration", "workloadProfiles", "workloadProfileName",
    "daprComponents", "componentType", "appId", "userAssignedIdentities", "environmentId",
    "containers", "scale", "managedEnvironments", "containerApps",
)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def az(*args):
    """Keep account identifiers, resource responses and raw errors out of public logs."""
    # This protected comparison input is not needed by Azure CLI or its children.
    env = {key: value for key, value in os.environ.items() if key != QUEUE_ADMIN_SETTING}
    result = subprocess.run(["az", *args, "--only-show-errors", "--output", "json"],
                            capture_output=True, text=True, stdin=subprocess.DEVNULL, env=env)
    if result.returncode:
        codes = re.findall(r'(?:\(|[Cc]ode["\s]*:\s*"?)([A-Z][A-Za-z0-9]{2,60})\b', result.stderr)
        reason = ", ".join(dict.fromkeys(codes[:5])) or "no error code"
        if args[:3] == ("deployment", "group", "validate"):
            fields = [name for name in VALIDATION_FIELDS if re.search(rf"\b{name}\b", result.stderr, re.IGNORECASE)]
            if fields:
                reason += ". Azure mentioned " + ", ".join(fields)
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


def template(directory, spec):
    name, digest = spec
    path = directory / f"intelliman-{name}.json"
    require(not path.is_symlink() and hashlib.sha256(path.read_bytes()).hexdigest() == digest,
            f"Unexpected {name} template. Review the AppHost output before deployment.")
    return str(path)


def validate(directory, spec):
    name, _ = spec
    print(f"Validating {name} with Azure Resource Manager.")
    options = ["--resource-group", GROUP, "--name", f"intelliman-test-{name}",
               "--mode", "Incremental", "--validation-level", "Provider",
               "--template-file", template(directory, spec)]
    validation = az("deployment", "group", "validate", *options)
    require(isinstance(validation, dict) and not validation.get("error")
            and isinstance(validation.get("properties"), dict)
            and not validation["properties"].get("error")
            and validation["properties"].get("provisioningState") in (None, "Succeeded"),
            f"Validation failed for {name}.")
    print(f"PASS — Azure validated {name}.")
    return options


def read_resource(resource_id, version):
    url = f"https://management.azure.com{resource_id}?api-version={version}"
    item = az("rest", "--method", "get", "--url", url)
    require(item["id"].lower() == resource_id.lower(), "Unexpected Azure resource ID.")
    return item


def complete_inventory(page):
    return ("error" not in page
            and not any(isinstance(row, dict) and "error" in row for row in page["value"]))


def get_list(path, version=APP_VERSION, observe_incomplete=None, *, phase=lambda _: None):
    url = f"https://management.azure.com{path}?api-version={version}"
    phase("first-read")
    response = az("rest", "--method", "get", "--url", url)
    phase("first-envelope")
    require(isinstance(response, dict) and isinstance(response.get("value"), list), "Unexpected TEST inventory.")
    if not complete_inventory(response):
        if observe_incomplete is not None:
            observe_incomplete(response["value"])
        raise RuntimeError("Incomplete inventory.")
    if response.get("nextLink") is None:
        return response["value"]
    # Only the reviewed Container Apps revision list can span multiple pages.
    app = re.fullmatch(r"/subscriptions/[A-Za-z0-9-]+/resourceGroups/" + re.escape(GROUP)
                       + r"/providers/Microsoft\.App/containerApps/(intelliman-(?:sender|dispatcher|preprocessor|onboarding)-test)/revisions",
                       path)
    phase("paged-resource")
    require(app and version == APP_VERSION, "Unexpected paged inventory.")
    rows = []
    try:
        return revision_pages(url, path, app[1], response, rows, phase)
    except (Exception, KeyboardInterrupt, SystemExit):
        # A later failure cannot erase positive observations. Only the installer
        # consumes incomplete rows and it must independently scope each one.
        if observe_incomplete is not None:
            observe_incomplete(rows)
        raise


def revision_page_failure(page, size, full_prefix):
    """Return a fixed category only. A failure never contributes a complete page."""
    if not isinstance(page, dict):
        return "page-not-object"
    if "error" in page:
        return "page-error"
    if "value" not in page:
        return "page-missing-list"
    values = page["value"]
    if not isinstance(values, list):
        return "page-invalid-list"
    if not values:
        if size is None:
            return "page-empty-first"
        if page.get("nextLink") is not None:
            return "page-empty-continuing"
        return "page-empty-after-full" if full_prefix else "page-empty-after-short"
    if not complete_inventory(page):
        return "page-row-error"
    if size is not None and len(values) > size:
        return "page-oversized"
    return None


def revision_pages(url, path, app, page, rows, phase):
    """Keep the original resource and API version. Never pass an arbitrary nextLink to az."""
    names = set()
    seen = set()
    size = None
    full_prefix = True
    continuation = re.compile(re.escape(url) + r"&pageSize=([1-9][0-9]{0,3})&skipToken="
                              r"((?:[A-Za-z0-9_=+/-]|%2[BbFf]|%3[Dd]){1,2048})")
    while True:
        values = page.get("value") if isinstance(page, dict) else None
        if isinstance(values, list):
            # Preserve even a valid sibling after a malformed row. Never
            # return the accumulated inventory until every page passes.
            rows.extend(values)
        failure = revision_page_failure(page, size, full_prefix)
        if failure is not None:
            phase(failure)
            raise RuntimeError("Invalid TEST revision page.")
        phase("revision-identity")
        for item in values:
            name = item.get("name") if isinstance(item, dict) else None
            require(isinstance(name, str) and re.fullmatch(re.escape(app) + r"--[a-z0-9-]+", name)
                    and name not in names and isinstance(item.get("id"), str)
                    and item["id"].lower() == (path + "/" + name).lower(),
                    "Invalid or repeated TEST revision.")
            names.add(name)
        link = page.get("nextLink")
        if link is None:
            return rows
        phase("continuation-resource")
        if isinstance(link, str) and link[:len(url) + 1].lower() == url.lower() + "&":
            phase("continuation-case")
        require(isinstance(link, str) and link.startswith(url + "&"), "Invalid TEST revision continuation.")
        phase("continuation-format")
        match = continuation.fullmatch(link)
        require(match, "Invalid TEST revision continuation.")
        phase("continuation-size")
        require(len(values) <= int(match[1]) and size in (None, int(match[1])),
                "Invalid TEST revision continuation.")
        # Normalize escape spelling for loop detection only. Preserve the wire token for Azure.
        cursor = unquote(match[2])
        phase("continuation-limit")
        require(cursor not in seen, "Invalid TEST revision continuation.")
        require(len(seen) + 1 < MAX_REVISION_PAGES, "Too many TEST revision pages.")
        size = int(match[1])
        full_prefix = full_prefix and len(values) == size
        seen.add(cursor)
        phase("continuation-read")
        page = az("rest", "--method", "get", "--url", url + "&pageSize=" + match[1] + "&skipToken=" + match[2])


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
    return props


def inventory():
    return {r["id"].lower() for r in az("resource", "list", "--resource-group", GROUP)}


def hosting_ids(role):
    app = "intelliman-" + role.lower() + "-test"
    return (app, "Microsoft.App/containerApps/" + app,
            "Microsoft.ManagedIdentity/userAssignedIdentities/" + app + "-identity")


def check_server(role, spec):
    # An administratively stopped app may have no active revision. Check its actual start template too.
    require(len(spec["containers"]) == 1 and not spec.get("initContainers") and not spec.get("volumes"),
            f"Unexpected {role} containers or volumes.")
    server = spec["containers"][0]
    expected = {
        "Intelliman__Environment": "TEST", "Intelliman__Role": role, "Intelliman__PipelineMode": "Direct",
        "Intelliman__TransportProbeRunId": PROBE, "Intelliman__Watchers__WhatsApp__Enabled": "false",
        "Intelliman__Watchers__FacebookPage__Enabled": "false"
    }
    require(server.get("name") == "server" and server["image"] == IMAGE and not server.get("command")
            and not server.get("args") and not server.get("volumeMounts")
            and len(server["env"]) == len(expected) and not any(v.get("secretRef") for v in server["env"])
            and {v["name"]: v.get("value") for v in server["env"]} == expected,
            f"Unexpected {role} executable, image or configuration.")


def check_hosting(scope):
    env = read_resource(scope + ENVIRONMENT, APP_VERSION)
    props = env["properties"]
    require(env["location"].lower().replace(" ", "") == REGION and props["provisioningState"] == "Succeeded"
            and any(p["workloadProfileType"] == "Consumption" for p in props["workloadProfiles"]),
            "Expected the TEST Consumption environment.")
    # Record the control-plane version alongside the cold checks. Never emit arbitrary resource text.
    dapr = props.get("daprConfiguration")
    version = dapr.get("version") if isinstance(dapr, dict) else None
    if isinstance(version, str) and re.fullmatch(r"v?[0-9]{1,3}(?:\.[0-9]{1,4}){1,3}(?:-msft\.[0-9]{1,6})?", version):
        print(f"TEST managed environment reports Dapr {version}.")
    else:
        print("TEST managed Dapr version unconfirmed.")
    principals = set()
    for role, queue in ROLES.items():
        app, resource, identity = hosting_ids(role)
        owner = read_resource(scope + identity, "2024-11-30")["properties"]
        require(owner["tenantId"].lower() == os.environ["EXPECTED_TENANT"].lower()
                and owner["clientId"] and owner["principalId"] and owner["principalId"] not in principals,
                f"Unexpected {role} identity.")
        principals.add(owner["principalId"])
        bus = read_resource(scope + ENVIRONMENT + "/daprComponents/" + app + "-bus", APP_VERSION)["properties"]
        metadata = {entry["name"]: entry.get("value") for entry in bus["metadata"]}
        expected = {"azureClientId": owner["clientId"], "namespaceName": "intelliman-sb-test.servicebus.windows.net",
                    "maxActiveMessages": "1", "maxConcurrentHandlers": "1", "lockRenewalInSec": str(RENEWAL_SECONDS),
                    "handlerTimeoutInSec": str(HANDLER_SECONDS), "disableEntityManagement": "true"}
        require(bus["componentType"] == "pubsub.azure.servicebus.queues" and bus["version"] == "v1"
                and bus["scopes"] == [app] and metadata == expected, f"Unexpected {role} Dapr component.")
        item = read_resource(scope + resource, APP_VERSION)
        props = item["properties"]
        config, spec = props["configuration"], props["template"]
        require(props.get("provisioningState") == "Succeeded", f"Cannot confirm {role} provisioning. Inspect TEST.")
        require(props["environmentId"].lower() == env["id"].lower()
                and props["workloadProfileName"] == "Consumption" and config["activeRevisionsMode"] == "Single"
                and not config.get("ingress") and not config.get("registries") and not config.get("secrets")
                and item["identity"]["type"] == "UserAssigned"
                and [key.lower() for key in item["identity"]["userAssignedIdentities"]] == [(scope + identity).lower()],
                f"Unexpected {role} hosting or identity.")
        dapr = config["dapr"]
        require(dapr["enabled"] is True and dapr["appId"] == app and dapr["appPort"] == 8080
                and dapr["appProtocol"] == "http", f"Unexpected {role} Dapr target.")
        check_server(role, spec)
        scale = spec["scale"]
        rule, = scale["rules"]
        custom = rule["custom"]
        require(scale["minReplicas"] == 0 and scale["maxReplicas"] == 1
                and custom["type"] == "azure-servicebus" and custom["identity"].lower() == (scope + identity).lower()
                and custom["metadata"] == {"queueName": queue, "namespace": "intelliman-sb-test", "messageCount": "1"},
                f"Unexpected {role} scaler.")
        print(f"PASS — {role} has its own identity, Dapr bus and 0–1 scaler for {queue}. No ingress or watchers.")
    print(f"PASS — checked TEST hosting for synthetic run {PROBE}. Runtime access and activation require live checks.")


def provision_hosting(scope, directory):
    # This first experiment creates the whole host set once. Never overwrite an occupied target.
    targets = {(scope + ENVIRONMENT).lower()}
    for role in ROLES:
        _, resource, identity = hosting_ids(role)
        targets.update(((scope + resource).lower(), (scope + identity).lower()))

    existing = targets & inventory()
    if existing == targets:
        print("All hosting targets already exist. Checking them without redeployment.")
        check_hosting(scope)
        return
    require(not existing, "Some hosting targets already exist. Inspect the partial deployment before continuing.")
    options = validate(directory, HOSTING)
    for name in QUEUES:
        props = read_resource(scope + BUS + "/queues/" + name, "2024-01-01")["properties"]
        require(props["status"] == "Active" and props.get("messageCount") == 0
                and not any(props.get("countDetails", {}).values()), f"Cannot confirm {name} is empty and active.")
    require(not targets.intersection(inventory()), "Hosting target appeared during validation.")
    template(directory, HOSTING)
    print("Provisioning the TEST environment, two identities, two Dapr components and two Container Apps.", flush=True)
    result = az("deployment", "group", "create", *options)
    require(result["properties"]["provisioningState"] == "Succeeded", "Hosting deployment failed.")
    check_hosting(scope)


def run(operation, directory):
    require(operation in OPERATIONS, "Unknown TEST operation.")
    for spec in TEMPLATES.values():
        template(directory, spec)
    if operation.endswith("-hosting"):
        template(directory, HOSTING)
        scope = checked_scope()
        for service in TEMPLATES:
            verify(scope + service, service)
        if operation == "provision-hosting":
            provision_hosting(scope, directory)
        elif operation == "check-hosting":
            check_hosting(scope)
        else:
            validate(directory, HOSTING)
            print("Hosting validation only. No deployment or queue access requested.")
        return

    scope = checked_scope()
    existing = inventory()
    pending = {}
    # Verify existing services without redeploying. Validate every missing template before any write.
    for service, spec in TEMPLATES.items():
        resource_id = scope + service
        if resource_id.lower() in existing:
            verify(resource_id, service)
            continue
        pending[service] = validate(directory, spec)

    if operation == "validate":
        print("Validation only. No deployment requested.")
        return
    for service, options in pending.items():
        resource_id = scope + service
        require(resource_id.lower() not in inventory(), "Resource appeared during validation. Recheck before continuing.")
        template(directory, TEMPLATES[service])
        print(f"Provisioning {TEMPLATES[service][0]} in TEST.")
        result = az("deployment", "group", "create", *options)
        require(result["properties"]["provisioningState"] == "Succeeded", "Deployment did not succeed.")
        verify(resource_id, service)
    print("PASS — verified both TEST services through the Azure management API.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=OPERATIONS)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        run(args.operation, args.directory)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        sys.exit(f"Missing or invalid input or Azure response ({type(exc).__name__}).")
    except RuntimeError as exc:
        sys.exit(str(exc))
