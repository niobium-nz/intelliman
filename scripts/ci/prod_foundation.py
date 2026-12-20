"""IM-111 (#17). One incremental installation of the seven reviewed PROD foundation resources."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from uuid import UUID

import azure_direct
from azure_direct_standby import write_once
import azure_test as host
from azure_test import require
from check_worker_parameters import unique
import prod_package as pack
import prod_preview as preview
import standby_candidate as standby

NAME = "intelliman-prod-direct-foundation"
VERSION = "2025-04-01"
DEPLOYMENTS = "Microsoft.Resources/deployments"
TARGETS = set.union(*preview.PLANS.values())
PIN = "8db1ce92cb340f3ba8d1a8ac2f354895b455f42d9855ea3c72c4eed15f20df72"


def template(files):
    # The three pinned AppHost exports are parameter-free. Preserve each resource and
    # its dependencies literally. Do not merge their colliding, unused diagnostic outputs.
    arm = {"$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentTemplate.json#",
           "contentVersion": "1.0.0.0", "resources": []}
    for name in preview.PLANS:
        source = json.loads(files[name], object_pairs_hook=unique)
        require(source.keys() <= {"$schema", "contentVersion", "metadata", "resources", "outputs"}
                and all(arm[k] == source[k] for k in ("$schema", "contentVersion")), "Unexpected AppHost input.")
        arm["resources"].extend(source["resources"])
    require(len(arm["resources"]) == len(TARGETS) == 7 and standby.sha(standby.canonical(arm).encode()) == PIN,
            "Unexpected production resource set.")
    return arm


def admitted(env, operation):
    require(operation in (preview.INSPECT, preview.INSTALL) and env["OPERATION"] == operation,
            "Unexpected production operation.")
    install = operation == preview.INSTALL
    require(not install or env["RELEASE_REVISION"] == env["GITHUB_SHA"], "Release revision mismatch.")
    preview.settings(env)
    arm = template(preview.package(env))
    require(preview.policy(install=install) == env["APPROVAL_POLICY"], "Protection changed.")
    return arm


def history(scope):
    rows = host.get_list(scope + DEPLOYMENTS, VERSION)
    return [r for r in rows if r["name"].lower() == NAME]


def ready(env):
    scope = preview.empty_group(env)
    require(not history(scope), "Previous production attempt.")
    return scope


def plan(env, scope, arm):
    with TemporaryDirectory() as folder:
        path = Path(folder) / "foundation.json"
        path.write_text(standby.canonical(arm))
        result = host.az("deployment", "group", "what-if", "--subscription", env["EXPECTED_SUBSCRIPTION"],
                         "--resource-group", preview.GROUP, "--template-file", str(path),
                         "--mode", "Incremental", "--validation-level", "Provider",
                         "--no-pretty-print", "--no-prompt", "--result-format", "FullResourcePayloads")
        preview.changes(result, scope, TARGETS)


def verify_resources(scope, tenant):
    def ids(resources):
        return sorted(r["id"].lower() for r in resources)

    roots = {preview.BUS, preview.ACCOUNT, *preview.PLANS["intelliman-edge-identities.json"]}
    inventory = ids(host.get_list(scope.removesuffix("/providers/") + "/resources", "2021-04-01"))
    require({(scope + p).lower() for p in roots} <= set(inventory) <= {(scope + p).lower() for p in TARGETS}
            and len(set(inventory)) == len(inventory), "Unexpected resource group inventory.")
    host.verify(scope + preview.ACCOUNT, preview.ACCOUNT)
    host.read_resource(scope + preview.BLOB, "2026-06-01")
    bus = host.read_resource(scope + preview.BUS, "2024-01-01")
    require(bus["sku"]["name"] == "Basic" and bus["properties"]["disableLocalAuth"] is True
            and bus["properties"]["provisioningState"] == "Succeeded"
            and bus["location"].lower().replace(" ", "") == host.REGION, "Unexpected namespace.")
    queues = scope + preview.BUS + "/queues"
    require(ids(host.get_list(queues, "2024-01-01")) == [(queues + "/dispatchpostcommand").lower()],
            "Unexpected queue inventory.")
    queue = host.read_resource(queues + "/dispatchpostcommand", "2024-01-01")["properties"]
    azure_direct.check_broker(queue)
    azure_direct.check_empty_queue(queue)
    require(not any(queue.get(k) for k in ("requiresSession", "requiresDuplicateDetection", "forwardTo",
                                          "forwardDeadLetteredMessagesTo")), "Unexpected queue state.")
    seen = set()
    for identity in sorted(preview.PLANS["intelliman-edge-identities.json"]):
        path = scope + identity
        item = host.read_resource(path, "2024-11-30")
        props = item["properties"]
        require(item["location"].lower().replace(" ", "") == host.REGION and props["tenantId"].lower() == tenant
                and item["tags"] == {"purpose": identity.split("/")[-1].removesuffix("-identity")}
                and host.get_list(path + "/federatedIdentityCredentials", "2024-11-30") == [],
                "Unexpected identity or external trust.")
        for field in ("clientId", "principalId"):
            identifier = UUID(props[field])
            require(identifier.int and identifier not in seen, "Unexpected identity identifier.")
            seen.add(identifier)


def inspect(env, scope, arm):
    row, = history(scope)
    name = scope + DEPLOYMENTS + "/" + NAME
    require(row["id"].lower() == name.lower(), "Unexpected deployment history.")
    first = host.read_resource(name, VERSION)["properties"]
    require(first["provisioningState"] == "Succeeded" and first["mode"] == "Incremental"
            and sorted(r["id"].lower() for r in first["outputResources"]) ==
            sorted((scope + path).lower() for path in TARGETS), "Unconfirmed deployment.")
    exported = host.az("deployment", "group", "export", "--subscription", env["EXPECTED_SUBSCRIPTION"],
                       "--resource-group", preview.GROUP, "--name", NAME)
    require(standby.canonical(exported) == standby.canonical(arm), "Different installed template.")
    verify_resources(scope, env["EXPECTED_TENANT"])
    require(admitted(env, env["OPERATION"]) == arm and preview.checked_group(env) == scope
            and host.read_resource(name, VERSION)["properties"] == first,
            "Deployment changed during readback.")
    print("PASS - verified the initial PROD deployment, seven resources, empty queue and unbound Edge identities.")


def install(env, arm):
    scope = ready(env)
    plan(env, scope, arm)
    require(admitted(env, preview.INSTALL) == arm and ready(env) == scope, "Production inputs changed.")
    name = scope + DEPLOYMENTS + "/" + NAME
    print("Submitting the first PROD foundation once. Reconcile any uncertainty with inspect-foundation.", flush=True)
    status = write_once("PUT", name, VERSION, {"mode": "Incremental", "template": arm, "parameters": {}})
    require(status == 201, "Unconfirmed first deployment.")
    for _ in range(60):
        state = host.read_resource(name, VERSION)["properties"]["provisioningState"]
        if state == "Succeeded":
            inspect(env, scope, arm)
            return
        require(state in ("Accepted", "Running", "Creating"), "Failed deployment.")
        time.sleep(10)
    raise RuntimeError("Deployment still pending.")


def main(args):
    try:
        if len(args) == 2 and args[0] == "check":
            template(pack.prerequisites(Path(args[1])))
            print("PASS - seven reviewed AppHost resources match the single PROD foundation template offline.")
            return 0
        env = os.environ
        require(args in (["preflight"], ["inspect"], ["install"]), "Unexpected stage.")
        operation = env["OPERATION"] if args == ["preflight"] else (
            preview.INSTALL if args == ["install"] else preview.INSPECT)
        arm = admitted(env, operation)
        if args == ["preflight"]:
            print("PASS - production settings, protection, package and TEST inspection checked before sign-in.")
        elif args == ["inspect"]:
            inspect(env, preview.checked_group(env), arm)
        else:
            install(env, arm)
        return 0
    except Exception:
        print("STOP - production foundation unconfirmed. Inspect privately. Do not retry an installation.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
