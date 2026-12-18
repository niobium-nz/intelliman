"""IM-111 (#17). Bootstrap only the two Direct application tables in existing TEST storage."""
import os
from pathlib import Path
import sys

import azure_test as host
from azure_test import require

TEMPLATE = ("state", "22cf1ff971e2702ab80ffde89c82a04cd67853716272240acf69174193082116")
TABLES = ("SourceObservations", "FacebookPollProgress")
VERSION = "2024-01-01"
OPERATIONS = ("check-state", "validate-state", "provision-state")


def inventory():
    account = host.checked_scope() + host.STORAGE
    host.verify(account, host.STORAGE)
    collection = account + "/tableServices/default/tables"
    expected = {f"{collection}/{table}".lower() for table in TABLES}
    found = set()
    for item in host.get_list(collection, VERSION):
        name = item["name"].split("/")[-1]
        identity = item["id"].lower()
        require(identity == f"{collection}/{name}".lower(), "Unexpected table identity.")
        if identity in expected:
            require(name in TABLES and identity not in found, "Unexpected table case or duplicate.")
            found.add(identity)

    print(f"Found {len(found)} of {len(TABLES)} Direct application tables in TEST.")
    require(not found or found == expected, "Partial table set. Reconcile it without a new deployment.")
    return expected, bool(found)


def preview(options, expected):
    result = host.az("deployment", "group", "what-if", *options,
                     "--no-pretty-print", "--no-prompt", "--result-format", "FullResourcePayloads")
    require(result.get("status") == "Succeeded" and not result.get("error"),
            "TEST state preview was inconclusive.")
    creates = []
    for change in result["changes"]:
        if change["changeType"] == "Create":
            creates.append(change["resourceId"].lower())
        else:
            require(change["changeType"] in ("Ignore", "NoChange"), "Unexpected TEST state change.")
    require(len(creates) == len(expected) and set(creates) == expected,
            "Preview did not show exactly the two expected creates.")
    print("PASS - ARM preview would create both application tables with no other changes.")


def run(operation, directory):
    require(operation in OPERATIONS and os.environ.get("QUEUE_RUN", "") == "",
            "Use a state operation with no queue run.")
    require(operation != "provision-state" or os.environ.get("ATTEMPT") == "1",
            "Never rerun a table write. Use check-state and inspect deployment history.")
    host.template(directory, TEMPLATE)
    expected, present = inventory()
    if present:
        print("PASS - both Direct tables already exist. No changes requested.")
        return
    require(operation != "check-state", "Both Direct tables are absent.")
    options = host.validate(directory, TEMPLATE)
    preview(options, expected)
    if operation == "validate-state":
        return

    # Never submit an update to a table or reuse a name from an uncertain deployment.
    prior = host.az("deployment", "group", "list", "--resource-group", host.GROUP,
                    "--query", "[?name=='intelliman-test-state'].name")
    require(prior == [], "An earlier state deployment exists. Inspect it before proceeding.")
    require(inventory() == (expected, False), "The target changed after validation.")
    host.template(directory, TEMPLATE)
    try:
        deployment = host.az("deployment", "group", "create", *options, "--no-prompt")
        require(deployment["properties"]["provisioningState"] == "Succeeded",
                "Deployment did not report success.")
        require(inventory() == (expected, True), "Table readback did not match.")
    except Exception:
        raise RuntimeError("State deployment unconfirmed. Use check-state and inspect history. Do not retry.") from None
    print("PASS - both TEST application tables verified after one incremental deployment.")


if __name__ == "__main__":
    try:
        run(os.environ["OPERATION"], Path(sys.argv[1]))
    except RuntimeError as error:
        sys.exit(f"STOP - {error}")
    except Exception:
        sys.exit("STOP - unexpected state response. Inspect TEST without retrying a write.")
