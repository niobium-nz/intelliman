"""IM-111 (#17). Create only the two TEST Edge identities, without trust or assignments."""
import os
from pathlib import Path
import sys
from uuid import UUID

import azure_test as host
from azure_test import require

TEMPLATE = ("edge-identities", "27b1950647c8efdaa258d36492736abf4a72828d58cc1def131433f41ce4b7dd")
TYPE = "Microsoft.ManagedIdentity/userAssignedIdentities"
VERSION = "2024-11-30"
NAMES = ("intelliman-edge-storage-test-identity", "intelliman-edge-publisher-test-identity")
OPERATIONS = ("check-identities", "validate-identities", "provision-identities")


def inventory():
    collection = host.checked_scope() + TYPE
    expected = {f"{collection}/{name}".lower() for name in NAMES}
    found = set()
    identifiers = set()
    for item in host.get_list(collection, VERSION):
        name = item["name"]
        identity = item["id"].lower()
        require(identity == f"{collection}/{name}".lower(), "Unexpected identity path.")
        if identity not in expected:
            continue
        require(name in NAMES and identity not in found and item["type"].lower() == TYPE.lower()
                and item["location"].lower().replace(" ", "") == host.REGION
                and item.get("tags") == {"purpose": name.removesuffix("-identity")},
                "Unexpected Edge identity. Reconcile TEST manually.")
        props = item["properties"]
        require(props["tenantId"].lower() == os.environ["EXPECTED_TENANT"].lower(),
                "Unexpected Edge tenant.")
        for key in ("clientId", "principalId"):
            value = UUID(props[key])
            require(value.int and value not in identifiers, "Invalid or shared Edge identifier.")
            identifiers.add(value)
        require(not host.get_list(f"{collection}/{name}/federatedIdentityCredentials", VERSION),
                "Unexpected federation on an Edge identity. Inspect TEST without changing it.")
        found.add(identity)
    require(not found or found == expected, "Partial Edge identity set. Reconcile without a new deployment.")
    return expected, bool(found)


def preview(options, expected):
    result = host.az("deployment", "group", "what-if", *options,
                     "--no-pretty-print", "--no-prompt", "--result-format", "FullResourcePayloads")
    require(result.get("status") == "Succeeded" and not result.get("error"),
            "TEST identity preview was inconclusive.")
    creates = []
    for change in result["changes"]:
        if change["changeType"] == "Create":
            creates.append(change["resourceId"].lower())
        else:
            require(change["changeType"] in ("Ignore", "NoChange"), "Unexpected TEST identity change.")
    require(len(creates) == len(expected) and set(creates) == expected,
            "Preview did not show exactly the two expected Edge identities.")
    print("PASS - ARM preview would create only the two TEST Edge identities.")


def run(operation, directory):
    require(operation in OPERATIONS and os.environ.get("QUEUE_RUN", "") == "",
            "Use an identity operation with no queue run.")
    require(operation != "provision-identities" or os.environ.get("ATTEMPT") == "1",
            "Never rerun a write. Use check-identities and inspect deployment history.")
    host.template(directory, TEMPLATE)
    expected, present = inventory()
    if present:
        print("PASS - both TEST Edge identities exist without federation. No changes requested.")
        return
    require(operation != "check-identities", "Both TEST Edge identities are absent.")
    options = host.validate(directory, TEMPLATE)
    preview(options, expected)
    if operation == "validate-identities":
        return

    prior = host.az("deployment", "group", "list", "--resource-group", host.GROUP,
                    "--query", "[?name=='intelliman-test-edge-identities'].name")
    require(prior == [], "An earlier identity deployment exists. Inspect it before proceeding.")
    require(inventory() == (expected, False), "TEST identities changed after validation.")
    host.template(directory, TEMPLATE)
    try:
        deployment = host.az("deployment", "group", "create", *options, "--no-prompt")
        require(deployment["properties"]["provisioningState"] == "Succeeded"
                and not deployment["properties"].get("error") and not deployment.get("error"),
                "Identity deployment failed.")
        require(inventory() == (expected, True), "Identity readback did not match.")
    except Exception:
        raise RuntimeError("Deployment unconfirmed. Use check-identities and inspect history. Do not retry.") from None
    print("PASS - both distinct TEST Edge identities verified without federation after one deployment.")


if __name__ == "__main__":
    try:
        run(os.environ["OPERATION"], Path(sys.argv[1]))
    except RuntimeError as error:
        sys.exit(f"STOP - {error}")
    except Exception:
        sys.exit("STOP - unexpected response. Inspect TEST without retrying a write.")
