"""IM-111 (#17). Install or inspect one approved PROD stage, foundation, tables or hosting."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from typing import NamedTuple, Optional
from uuid import UUID

import azure_direct
from azure_direct_standby import write_once
import azure_state as tables
import azure_test as host
from azure_test import require
from check_worker_parameters import matches, unique
import prod_hosting as hosting
import prod_package as pack
import prod_preview as preview
import standby_candidate as standby

NAME = "intelliman-prod-direct-foundation"
VERSION = "2025-04-01"
DEPLOYMENTS = "Microsoft.Resources/deployments"
TARGETS = set.union(*preview.PLANS.values())
PIN = "8db1ce92cb340f3ba8d1a8ac2f354895b455f42d9855ea3c72c4eed15f20df72"
TABLE_NAME = "intelliman-prod-direct-tables"
STANDBY_NAME = "intelliman-prod-direct-standby"
STANDBY_EXPORT_TYPES = {
    "configurationVersion": ("String", "string"),
    "destinationAliases": ("Array", "array"),
    "destinationGroups": ("SecureObject", "secureObject"),
    "guardKey": ("SecureString", "securestring"),
    "mode": ("String", "string"),
    "operatorKey": ("SecureString", "securestring"),
    "serverDigest": ("String", "string"),
}
COLLECTION = preview.ACCOUNT + "/tableServices/default/tables"
TABLES = {COLLECTION + "/" + k for k in tables.TABLES}
TABLE_PIN = "e59b85572b290db3ffb11ffa445c9593828a40a677c55559a0d7ff2721e929ba"


class Stage(NamedTuple):
    name: str
    arm: dict
    targets: set
    foundation: Optional[dict] = None
    tables: Optional[dict] = None

    @property
    def parameters(self):
        return {"provision": {"value": True}} if self.name == hosting.NAME else {}


def table_template(files):
    arm = json.loads(files["intelliman-state.json"], object_pairs_hook=unique)
    arm.pop("metadata", None)
    require(standby.sha(standby.canonical(arm).encode()) == TABLE_PIN and len(arm["resources"]) == len(TABLES) == 2,
            "Unexpected production tables.")
    return arm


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
    require(operation in (preview.INSPECT, preview.INSTALL, *preview.TABLE_OPERATIONS,
                          *preview.HOSTING_OPERATIONS)
            and env["OPERATION"] == operation, "Unexpected production operation.")
    install = operation in preview.INSTALLATIONS
    require(not install or env["RELEASE_REVISION"] == env["GITHUB_SHA"], "Release revision mismatch.")
    preview.settings(env)
    files = preview.package(env)
    arm = template(files)
    require(preview.policy(install=install) == env["APPROVAL_POLICY"], "Protection changed.")
    if operation in preview.HOSTING_OPERATIONS:
        return Stage(hosting.NAME, hosting.template(files), hosting.TARGETS, arm, table_template(files))
    if operation in preview.TABLE_OPERATIONS:
        return Stage(TABLE_NAME, table_template(files), TABLES, arm)
    return Stage(NAME, arm, TARGETS)


def history(scope, name):
    rows = host.get_list(scope + DEPLOYMENTS, VERSION)
    return [r for r in rows if r["name"].lower() == name]


def check_tables(scope, *, installed):
    # Child tables are absent from the ordinary resource group inventory.
    rows = host.get_list(scope + COLLECTION, tables.VERSION)
    require(sorted(r["id"].lower() for r in rows) ==
            (sorted((scope + p).lower() for p in TABLES) if installed else []), "Unexpected table inventory.")
    if installed:
        for path in sorted(TABLES):
            item = host.read_resource(scope + path, tables.VERSION)
            name = path.split("/")[-1]
            require(item["name"].split("/")[-1] == name and item["properties"]["tableName"] == name
                    and item["type"].lower() == "microsoft.storage/storageaccounts/tableservices/tables"
                    and item["properties"]["signedIdentifiers"] == [], "Unexpected table or access policy.")


def ready(env, stage):
    if stage.foundation is None:
        scope = preview.empty_group(env)
        previous = None
    else:
        scope = preview.checked_group(env)
        previous = check_foundation(env, scope, stage.foundation)
        if stage.tables is not None:
            previous = previous, table_record(env, scope, stage.tables)
        else:
            check_tables(scope, installed=False)
    require(not history(scope, stage.name), "Previous production attempt.")
    return scope, previous


def plan(env, scope, stage):
    with TemporaryDirectory() as folder:
        path = Path(folder) / "stage.json"
        path.write_text(standby.canonical(stage.arm))
        parameters = ["--parameters", "provision=true"] if stage.parameters else []
        result = host.az("deployment", "group", "what-if", "--subscription", env["EXPECTED_SUBSCRIPTION"],
                         "--resource-group", preview.GROUP, "--template-file", str(path), *parameters,
                         "--mode", "Incremental", "--validation-level", "Provider",
                         "--no-pretty-print", "--no-prompt", "--result-format", "FullResourcePayloads")
        existing = set() if stage.foundation is None else TARGETS
        if stage.tables is not None:
            existing = existing | TABLES
        preview.changes(result, scope, stage.targets, existing=existing)


def verify_resources(scope, tenant, *, hosted=False, standby_installed=False):
    def ids(resources):
        return sorted(r["id"].lower() for r in resources)

    roots = {preview.BUS, preview.ACCOUNT, *preview.PLANS["intelliman-edge-identities.json"]}
    allowed = TARGETS
    if hosted:
        roots |= hosting.ROOTS
        allowed = TARGETS | hosting.TARGETS | TABLES
        if standby_installed:
            roots.add(hosting.APP)
            allowed.update((hosting.APP, hosting.COMPONENT))
    inventory = ids(host.get_list(scope.removesuffix("/providers/") + "/resources", "2021-04-01"))
    require({(scope + p).lower() for p in roots} <= set(inventory) <= {(scope + p).lower() for p in allowed}
            and len(set(inventory)) == len(inventory), "Unexpected resource group inventory.")
    account = host.verify(scope + preview.ACCOUNT, preview.ACCOUNT)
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
    # Deployment history alone cannot identify a live replacement under the same ARM name.
    created = (account["creationTime"], bus["properties"]["createdAt"], queue["createdAt"])
    require(all(matches(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:[.][0-9]{1,7})?Z", value)
                for value in created), "Unexpected resource timestamps.")
    identities = {}
    for identity in sorted(preview.PLANS["intelliman-edge-identities.json"]):
        path = scope + identity
        item = host.read_resource(path, "2024-11-30")
        props = item["properties"]
        require(item["location"].lower().replace(" ", "") == host.REGION and props["tenantId"].lower() == tenant
                and item["tags"] == {"purpose": identity.split("/")[-1].removesuffix("-identity")}
                and host.get_list(path + "/federatedIdentityCredentials", "2024-11-30") == [],
                "Unexpected identity or external trust.")
        identities[identity] = UUID(props["clientId"]), UUID(props["principalId"])
    distinct = {identifier for pair in identities.values() for identifier in pair}
    require(len(distinct) == 4 and all(v.int for v in distinct), "Unexpected identity identifier.")
    return created, identities


def exported_template_matches(stage, exported):
    """Compare the full deployed template except for confirmed ARM export formatting."""
    spellings = {}
    if stage.name == hosting.NAME:
        spellings = {"provision": ("Bool", "bool")}
    elif stage.name == STANDBY_NAME:
        spellings = STANDBY_EXPORT_TYPES
    expected = stage.arm
    if spellings and isinstance(exported, dict):
        params = exported.get("parameters")
        if isinstance(params, dict):
            params = params.copy()
            for name, (wire, compiler) in spellings.items():
                value = params.get(name)
                if isinstance(value, dict) and value.get("type") == wire:
                    params[name] = dict(value, type=compiler)
            aliases = params.get("destinationAliases")
            if stage.name == STANDBY_NAME and isinstance(aliases, dict):
                items = aliases.get("items")
                if isinstance(items, dict) and items.get("type") == "String":
                    params["destinationAliases"] = dict(aliases, items=dict(items, type="string"))
            exported = dict(exported, parameters=params)
        # ARM omits Bicep's compiler provenance from the deployed standby export.
        # The package still pins the original bytes, including this metadata.
        metadata = expected.get("metadata")
        if (stage.name == STANDBY_NAME and "metadata" not in exported
                and isinstance(metadata, dict) and set(metadata) == {"_generator"}):
            expected = {key: value for key, value in expected.items() if key != "metadata"}
    return standby.canonical(exported) == standby.canonical(expected)


def deployment(env, scope, stage):
    row, = history(scope, stage.name)
    name = scope + DEPLOYMENTS + "/" + stage.name
    require(row["id"].lower() == name.lower(), "Unexpected deployment history.")
    first = host.read_resource(name, VERSION)["properties"]
    require(first["provisioningState"] == "Succeeded" and first["mode"] == "Incremental"
            and sorted(r["id"].lower() for r in first["outputResources"]) ==
            sorted((scope + path).lower() for path in stage.targets), "Unconfirmed deployment.")
    if stage.parameters:
        params = first["parameters"]
        require(set(params) == {"provision"} and params["provision"]["value"] is True,
                "Hosting was not explicitly enabled.")
    exported = host.az("deployment", "group", "export", "--subscription", env["EXPECTED_SUBSCRIPTION"],
                       "--resource-group", preview.GROUP, "--name", stage.name)
    require(exported_template_matches(stage, exported), "Different installed template.")
    return name, first


def check_foundation(env, scope, arm, *, hosted=False):
    record = deployment(env, scope, Stage(NAME, arm, TARGETS))
    return record, verify_resources(scope, env["EXPECTED_TENANT"], hosted=hosted)


def table_record(env, scope, arm):
    record = deployment(env, scope, Stage(TABLE_NAME, arm, TABLES))
    check_tables(scope, installed=True)
    return record


def inspect(env, scope, stage, previous=None):
    hosted = stage.tables is not None
    record, observed = check_foundation(env, scope, stage.foundation or stage.arm, hosted=hosted)
    records = [record]
    if stage.foundation is not None:
        tables = table_record(env, scope, stage.tables or stage.arm)
        records.append(tables)
        baseline = ((record, observed), tables) if hosted else (record, observed)
        require(previous is None or previous == baseline, "Prerequisites changed during installation.")
    if hosted:
        records.append(deployment(env, scope, stage))
        current = hosting.verify(scope, env["EXPECTED_TENANT"], observed[1])
    require(admitted(env, env["OPERATION"]) == stage and preview.checked_group(env) == scope
            and verify_resources(scope, env["EXPECTED_TENANT"], hosted=hosted) == observed
            and all(host.read_resource(name, VERSION)["properties"] == first for name, first in records),
            "Deployment changed during readback.")
    if hosted:
        check_tables(scope, installed=True)
        require(hosting.verify(scope, env["EXPECTED_TENANT"], observed[1]) == current,
                "Hosting changed during readback.")
    print("PASS - verified the initial PROD deployment, seven resources, empty queue and unbound Edge identities.")
    if stage.foundation is not None:
        print("PASS - verified the separate two-table deployment and exact application table inventory.")
    if hosted:
        print("PASS - verified the separate five hosting resources. No worker deployed.")


def planned(env, stage):
    operation = env["OPERATION"]
    scope, previous = ready(env, stage)
    plan(env, scope, stage)
    require(admitted(env, operation) == stage and ready(env, stage) == (scope, previous),
            "Production inputs changed.")
    return scope, previous


def install(env, stage):
    operation, followup = {
        NAME: (preview.INSTALL, preview.INSPECT),
        TABLE_NAME: (preview.TABLE_INSTALL, preview.TABLE_INSPECT),
        hosting.NAME: (preview.HOSTING_INSTALL, preview.HOSTING_INSPECT),
    }[stage.name]
    require(env["OPERATION"] == operation, "Installation not requested.")
    scope, previous = planned(env, stage)
    submit(scope, stage, stage.parameters, followup)
    inspect(env, scope, stage, previous)


def submit(scope, stage, parameters, followup):
    name = scope + DEPLOYMENTS + "/" + stage.name
    print(f"Submitting {stage.name} once. Reconcile any uncertainty with {followup}.", flush=True)
    status = write_once("PUT", name, VERSION, {"mode": "Incremental", "template": stage.arm,
                                              "parameters": parameters})
    require(status == 201, "Unconfirmed first deployment.")
    for _ in range(60):
        state = host.read_resource(name, VERSION)["properties"]["provisioningState"]
        if state == "Succeeded":
            return
        require(state in ("Accepted", "Running", "Creating"), "Failed deployment.")
        time.sleep(10)
    raise RuntimeError("Deployment still pending.")


def main(args):
    try:
        if len(args) == 2 and args[0] == "check":
            files = pack.prerequisites(Path(args[1]))
            template(files)
            table_template(files)
            hosting.template(files)
            print("PASS - seven reviewed AppHost resources match the single PROD foundation template offline.")
            print("PASS - both PROD application tables match their separate template offline.")
            print("PASS - five PROD hosting resources match their disabled template offline.")
            return 0
        env = os.environ
        actions = {"inspect": (preview.INSPECT, preview.TABLE_INSPECT, preview.HOSTING_INSPECT),
                   "install": preview.INSTALLATIONS, "preview": (preview.TABLE_PREVIEW, preview.HOSTING_PREVIEW)}
        operation = env["OPERATION"]
        require(len(args) == 1 and (args[0] == "preflight" or operation in actions.get(args[0], ())),
                "Unexpected stage.")
        stage = admitted(env, operation)
        if args == ["preflight"]:
            print("PASS - production settings, protection, package and TEST inspection checked before sign-in.")
        elif args == ["preview"]:
            planned(env, stage)
            if operation == preview.HOSTING_PREVIEW:
                print("PASS - preview confirmed five hosting creates. No deployment.")
            else:
                print("PASS - preview confirmed two application table creates. No deployment.")
        elif args == ["inspect"]:
            inspect(env, preview.checked_group(env), stage)
        else:
            install(env, stage)
        return 0
    except Exception:
        print("STOP - production stage unconfirmed. Inspect privately. Do not retry an installation.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
