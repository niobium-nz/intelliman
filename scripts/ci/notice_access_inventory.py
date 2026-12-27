"""IM-111 (#17), #178. Observe normal TEST notice and control grants via ARM.

Read only the two existing managed identities, the two expected tables and
four principal-filtered assignment lists. This proves no data-plane rights,
runtime wiring, partition ownership or permission to create a test record.
"""
from contextlib import redirect_stdout
import json
import os
import re
import sys
import time

import azure_direct_access as access
import azure_test as azure
from azure_onboarding_window import require_scope
from edge_handoff_foundation_inventory import (
    ArmReader, IDENTITY_API, REPOSITORY, ROLE_API, STORAGE_API, UNKNOWN, resource,
)
from hosted_operator_policy import guid, westus2

WORKFLOW = REPOSITORY + "/.github/workflows/azure-test-feature.yml@refs/heads/main"
TABLE_TYPE = "Microsoft.Storage/storageAccounts/tableServices/tables"
ASSIGNMENT_TYPE = "Microsoft.Authorization/roleAssignments"
WRITERS = {"SessionRecoveryNotices": ("storage", "dispatcher"), "RecoveryControl": ("dispatcher",)}
MATCH = "ExpectedDirectAssignmentsObserved"


def require(condition):
    if not condition:
        raise ValueError("TEST notice access metadata is unconfirmed.")


def same(value, expected):
    return isinstance(value, str) and value.isascii() and value.lower() == expected.lower()


def check_assignment(page, table, principal, subscription, expected, seen):
    # Only a single unconditional direct writer is expected. An incomplete
    # page, inherited access or another grant cannot fill that slot. Edge
    # must have an explicitly empty filtered list for the control table.
    rows = page["value"]
    require(page.get("nextLink") in (None, "") and isinstance(rows, list) and len(rows) == int(expected))
    if not expected:
        return
    row = rows[0]
    assignment = guid(row["name"])
    require(assignment not in seen and same(row["type"], ASSIGNMENT_TYPE)
            and same(row["id"], table + "/providers/" + ASSIGNMENT_TYPE + "/" + assignment))
    seen.add(assignment)
    props = row["properties"]
    role = "/providers/Microsoft.Authorization/roleDefinitions/" + access.TABLE_WRITER
    require(same(props["scope"], table) and guid(props["principalId"]) == principal
            and props["principalType"] == "ServicePrincipal"
            and any(same(props["roleDefinitionId"], prefix + role) for prefix in ("", subscription))
            and all(props.get(key) in (None, "") for key in (
                "condition", "conditionVersion", "delegatedManagedIdentityResourceId")))


def observe(reader, scope, tenant, deployment_client, *, now=time.monotonic):
    match = re.fullmatch(r"/subscriptions/([a-fA-F0-9-]{36})/resourceGroups/" + azure.GROUP + "/providers/", scope)
    require(match)
    subscription = "/subscriptions/" + guid(match.group(1))
    tenant, deployment_client = guid(tenant), guid(deployment_client)
    deadline = now() + 60

    def metadata(path, version, kind):
        require(now() < deadline)
        status, item = resource(reader, path, version, kind)
        require(status == "VerifiedPresent" and now() < deadline
                and all(item[key].isascii() for key in ("name", "id", "type")))
        return item

    paths = access.identity_paths(scope)
    principals = {}
    seen = {deployment_client}
    for owner in ("storage", "dispatcher"):
        item = metadata(paths[owner], IDENTITY_API, access.edge.TYPE)
        if owner == "storage":
            # Preserve the existing Direct ownership check on the Edge UAMI.
            require(item["tags"] == {"purpose": paths[owner].split("/")[-1].removesuffix("-identity")})
        props = item["properties"]
        client, principal = guid(props["clientId"]), guid(props["principalId"])
        require(westus2(item["location"]) and guid(props["tenantId"]) == tenant
                and client != principal and client not in seen and principal not in seen)
        seen.update((client, principal))
        principals[owner] = principal

    assignments = set()
    for name, writers in WRITERS.items():
        table = scope + azure.STORAGE + "/tableServices/default/tables/" + name
        item = metadata(table, STORAGE_API, TABLE_TYPE)
        require(item["name"] == name and item["properties"]["tableName"] == name
                and item["properties"]["signedIdentifiers"] == [])
        for owner, principal in principals.items():
            require(now() < deadline)
            state, page = reader.get(table + "/providers/" + ASSIGNMENT_TYPE, ROLE_API, principal=principal)
            require(state == "Read" and now() < deadline)
            check_assignment(page, table, principal, subscription, owner in writers, assignments)
    return MATCH


def report(env):
    source = env["GITHUB_SHA"]
    require(env["GITHUB_REPOSITORY"] == REPOSITORY and env["GITHUB_REPOSITORY_ID"] == "1495945697"
            and env["GITHUB_EVENT_NAME"] == "workflow_run"
            and env["GITHUB_REF"] == "refs/heads/main" and env["GITHUB_REF_PROTECTED"] == "true"
            and env["GITHUB_WORKFLOW_REF"] == WORKFLOW and env["GITHUB_WORKFLOW_SHA"] == source
            and env["GITHUB_RUN_ATTEMPT"] == env["CI_ATTEMPT"] == "1"
            and env["VERIFIED_LANE"] == "main" and env["VERIFIED_SHA"] == source
            and re.fullmatch(r"[a-f0-9]{40}", source)
            and env["GITHUB_RUN_ID"] != env["CI_RUN"]
            and all(re.fullmatch(r"[1-9][0-9]{0,17}", env[k]) for k in ("GITHUB_RUN_ID", "CI_RUN")))
    subscription = guid(env["EXPECTED_SUBSCRIPTION"])
    with open(os.devnull, "w", encoding="utf-8") as sink, redirect_stdout(sink):
        scope = require_scope("TEST")
    require(same(scope, f"/subscriptions/{subscription}/resourceGroups/{azure.GROUP}/providers/"))
    # This optional capability is independent of the mandatory Direct
    # services check. Suppress details of all management discrepancies.
    try:
        token = azure.az("account", "get-access-token", "--resource", "https://management.azure.com/",
                         "--subscription", env["EXPECTED_SUBSCRIPTION"], "--query", "accessToken")
        result = observe(ArmReader(token), scope, env["EXPECTED_TENANT"], env["EXPECTED_CLIENT"])
    except (ValueError, KeyError, TypeError, AttributeError, RuntimeError, OSError):
        result = UNKNOWN
    return {"schema": 1, "environment": "TEST", "source": source, "run": int(env["GITHUB_RUN_ID"]),
            "ciRun": int(env["CI_RUN"]), "attempt": 1, "ciAttempt": 1, "noticeAndControlModel": result,
            "dataPlaneRead": False, "effectiveAccessVerified": False, "runtimeVerified": False,
            "partitionOwnershipVerified": False, "resourceMutation": False}


if __name__ == "__main__":
    try:
        print(json.dumps(report(os.environ), sort_keys=True, separators=(",", ":")))
    except (ValueError, KeyError, TypeError, AttributeError, RuntimeError, OSError):
        sys.exit("STOP - trusted TEST inventory scope unavailable. No change requested.")
