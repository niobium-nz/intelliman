"""IM-111 (#17). Local administrator what-if for TEST. There is no apply operation."""
import os
from pathlib import Path
import sys
from uuid import UUID

import azure_direct_access as access
import azure_test as host
import check_access_model as model
from azure_test import require


def check_changes(result, scope, owners, missing):
    require(result.get("status") == "Succeeded" and not result.get("error")
            and not result.get("potentialChanges") and not result.get("diagnostics")
            and isinstance(result.get("changes"), list), "Inconclusive TEST access preview.")
    paths = access.identity_paths(scope)
    prefix = f"/subscriptions/{os.environ['EXPECTED_SUBSCRIPTION']}/providers/Microsoft.Authorization/roleDefinitions/"
    remaining = {(g.path.lower(), (prefix + g.role).lower()): g.purpose for g in missing.values()}
    seen = set()
    for item in result["changes"]:
        require(not item.get("unsupportedReason"), "Unsupported TEST preview entry.")
        # NoChange would still redeploy an existing grant. Only Ignore leaves it outside the plan.
        if item["changeType"] == "Ignore":
            continue
        require(item["changeType"] == "Create" and item.get("before") is None, "Unexpected TEST change.")
        after = item["after"]
        name = after["name"].lower()
        path, _, suffix = item["resourceId"].lower().rpartition(f"/providers/{model.TYPE.lower()}/")
        require(path and suffix == name and str(UUID(name)) == name and UUID(name).int and name not in seen
                and after["type"] == model.TYPE and after["apiVersion"] == model.VERSION
                and after["resourceGroup"] == host.GROUP and after["id"].lower() == item["resourceId"].lower(),
                "Invalid or repeated role assignment.")
        seen.add(name)
        props = after["properties"]
        purpose = remaining.pop((path, props["roleDefinitionId"].lower()), None)
        # ARM may omit principalType and leave reference() unevaluated. The pinned
        # template fixes ServicePrincipal. Accept only the exact managed identity.
        require(purpose and set(props) <= {"roleDefinitionId", "principalId", "principalType"}
                and props.get("principalType", "ServicePrincipal") == "ServicePrincipal"
                and props["principalId"] in (owners[purpose],
                    f"[reference('{paths[purpose]}', '{access.edge.VERSION}').principalId]"),
                "Wrong scope, role or identity in preview.")
    require(not remaining and len(seen) == len(missing), "Expected role assignments missing.")


def inventory(scope):
    owners, _ = access.identities(scope, {})
    checks = access.assignments(scope, owners)
    require(checks[access.RESTRICTED], "Unexpected assignment for a named principal.")
    return owners, checks


def preview(directory):
    host.template(directory, model.TEST)
    scope = host.checked_scope()
    require(host.az("account", "show")["user"]["type"] == "user", "Use the operator Azure CLI.")
    host.verify(scope + host.BUS, host.BUS)
    require(access.state.inventory()[1], "Missing application tables.")
    owners, checks = inventory(scope)
    missing = {key: g for key, g in access.grants(scope).items() if not checks[g.label]}
    selections = [{}, missing] if missing else [{}]
    for selection in selections:
        options = ["--subscription", os.environ["EXPECTED_SUBSCRIPTION"], "--resource-group", host.GROUP,
                   "--name", "intelliman-test-direct-access", "--mode", "Incremental",
                   "--validation-level", "Provider", "--template-file", host.template(directory, model.TEST)]
        if selection:
            options += ["--parameters", *(key + "=true" for key in selection)]
        result = host.az("deployment", "group", "what-if", *options, "--no-pretty-print",
                         "--no-prompt", "--result-format", "FullResourcePayloads")
        check_changes(result, scope, owners, selection)
    require(host.checked_scope() == scope and inventory(scope) == (owners, checks),
            "Principal or assignment inventory changed during preview.")
    print("PASS - default TEST template proposed no changes.")
    for key, grant in access.grants(scope).items():
        print(("PROPOSED - " if key in missing else "PRESENT - ") + grant.label)
    if not checks[access.QUEUE_POLICY]:
        print("BLOCKED - additional visible Service Bus data grants require separate review.")
    print("Preview only. No assignments applied. Federation and cutover require separate verification.")


if __name__ == "__main__":
    try:
        require(len(sys.argv) == 2, "Supply only the compiled TEST directory.")
        preview(Path(sys.argv[1]))
    except Exception:
        sys.exit("STOP - TEST access preview inconclusive. Check configuration and permissions privately.")
