"""IM-111 (#17). Read back a promotion package and optionally preview an empty PROD group."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import UUID

import azure_test as host
from azure_test import require
from check_worker_parameters import matches
import prod_package as pack
import standby_candidate as standby

GROUP = "rg-intelliman-prod"
PREVIEW = "preview-foundation"
INSTALL = "install-foundation"
INSPECT = "inspect-foundation"
TABLE_PREVIEW = "preview-tables"
TABLE_INSTALL = "install-tables"
TABLE_INSPECT = "inspect-tables"
TABLE_OPERATIONS = (TABLE_PREVIEW, TABLE_INSTALL, TABLE_INSPECT)
HOSTING_PREVIEW = "preview-hosting"
HOSTING_INSTALL = "install-hosting"
HOSTING_INSPECT = "inspect-hosting"
HOSTING_OPERATIONS = (HOSTING_PREVIEW, HOSTING_INSTALL, HOSTING_INSPECT)
STANDBY_PREVIEW = "preview-standby"
STANDBY_INSTALL = "install-standby"
STANDBY_INSPECT = "inspect-standby"
STANDBY_OPERATIONS = (STANDBY_PREVIEW, STANDBY_INSTALL, STANDBY_INSPECT)
INSTALLATIONS = (INSTALL, TABLE_INSTALL, HOSTING_INSTALL, STANDBY_INSTALL)
BUS = "Microsoft.ServiceBus/namespaces/intelliman-sb-prod"
ACCOUNT = "Microsoft.Storage/storageAccounts/intellimanstdprod"
BLOB = ACCOUNT + "/blobServices/default"
IDENTITY = "Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-edge-"
PLANS = {
    "intelliman-servicebus.json": {BUS, BUS + "/queues/dispatchpostcommand"},
    "intelliman-storage.json": {ACCOUNT, BLOB, BLOB + "/containers/intelliman-media"},
    "intelliman-edge-identities.json": {IDENTITY + role + "-prod-identity" for role in ("storage", "publisher")},
}


def policy(*, install=False):
    # Check before scheduling any job that names the environment. Recheck after its approval.
    target = pack.api("environments/prod")
    require(target["name"] == "prod" and target["can_admins_bypass"] is False
            and target["deployment_branch_policy"] == {"protected_branches": False, "custom_branch_policies": True},
            "Expected a protected PROD environment.")
    review, = [rule for rule in target["protection_rules"] if rule["type"] == "required_reviewers"]
    require(not install or review["prevent_self_review"] is True, "Production installation requires independent review.")
    branches = pack.api("environments/prod/deployment-branch-policies")
    branch, = branches["branch_policies"]
    require(review["reviewers"] and branches["total_count"] == 1
            and branch["type"] == "branch" and branch["name"] == "main", "Expected reviewed main only.")
    reviewers = sorted((r["type"], r["reviewer"]["id"]) for r in review["reviewers"])
    return standby.sha(standby.canonical([target["id"], target["updated_at"], branch["id"], review["id"],
                                         review["prevent_self_review"], reviewers]).encode())


def package(env):
    revision, inspection = pack.context(env)
    run = int(env["GITHUB_RUN_ID"])
    digest = env["PACKAGE_DIGEST"].removeprefix("sha256:")
    require(matches("[1-9][0-9]{0,17}", env["PACKAGE_ID"]) and matches("[0-9a-f]{64}", digest),
            "Expected upload outputs.")
    artifact = int(env["PACKAGE_ID"])
    item = pack.api(f"actions/artifacts/{artifact}")
    origin = item["workflow_run"]
    require(item["id"] == artifact and item["name"] == f"prod-standby-{revision}-{run}"
            and item["expired"] is False and item["digest"] == "sha256:" + digest
            and 0 < item["size_in_bytes"] <= pack.LIMIT and origin["id"] == run
            and origin["head_sha"] == revision and origin["head_branch"] == "main"
            and origin["head_repository_id"] == origin["repository_id"] == int(env["GITHUB_REPOSITORY_ID"]),
            "Unexpected package metadata.")
    pins = {Path(path).name: value for path, value in pack.PREREQUISITES.items()}
    files = pack.archive_files({"artifact": artifact, "size": item["size_in_bytes"], "digest": item["digest"]},
                               set(pins) | {"candidate.json", standby.WORKER, "manifest.json"})
    manifest = files.pop("manifest.json")
    record = standby.publication(Path(__file__).with_name("direct-release.json").read_bytes())
    source = pack.inspection(revision, inspection)
    evidence = source["testEvidence"]
    require(env["OPERATION"] not in INSTALLATIONS or evidence == "installed",
            "Production installation requires the installed TEST release.")
    require(all(standby.sha(files[name]) == pin for name, pin in pins.items())
            and files["candidate.json"] == standby.receipt(files[standby.WORKER], record, revision, inspection, evidence)
            and manifest == pack.manifest_bytes(files, env, record, source),
            "Unmatched package.")
    files["manifest.json"] = manifest
    return files


def verify(directory, env):
    operation = env["OPERATION"]
    require(operation in ("prepare", PREVIEW, INSTALL, INSPECT, *TABLE_OPERATIONS, *HOSTING_OPERATIONS,
                          *STANDBY_OPERATIONS), "Unexpected operation.")
    if operation in INSTALLATIONS:
        require(env["RELEASE_REVISION"] == env["GITHUB_SHA"], "Missing exact release revision.")
    files = package(env)
    require(all((directory / name).read_bytes() == data for name, data in files.items()),
            "Uploaded templates differ from the build.")
    print("PASS - the downloaded package matches this build and the current TEST inspection.")
    if operation != "prepare":
        fingerprint = policy(install=operation in INSTALLATIONS)
        with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            print("policy=" + fingerprint, file=output)


def settings(env):
    require(env["RESOURCE_GROUP"] == GROUP and env["LOCATION"] == host.REGION, "Unexpected PROD location.")
    identifiers = [env["EXPECTED_" + key] for key in ("TENANT", "SUBSCRIPTION", "CLIENT")]
    require(len(set(identifiers)) == 3 and all(UUID(i).int and str(UUID(i)) == i for i in identifiers),
            "Unexpected deployment identity.")
    return identifiers


def checked_group(env):
    tenant, subscription, client = settings(env)
    account = host.az("account", "show")
    require(account["environmentName"] == "AzureCloud" and account["state"] == "Enabled"
            and account["tenantId"] == tenant and account["id"] == subscription
            and account["user"]["type"] == "servicePrincipal" and account["user"]["name"] == client,
            "Unexpected Azure login.")
    scope = f"/subscriptions/{subscription}/resourceGroups/{GROUP}"
    group = host.az("group", "show", "--name", GROUP, "--subscription", subscription)
    require(group["id"].lower() == scope.lower() and group["location"] == host.REGION
            and group["properties"]["provisioningState"] == "Succeeded", "Unexpected PROD group.")
    return scope + "/providers/"


def empty_group(env):
    scope = checked_group(env)
    require(host.get_list(scope.removesuffix("/providers/") + "/resources", "2021-04-01") == [],
            "Expected an empty group.")
    return scope


def changes(result, scope, targets, *, existing=()):
    require(result["status"] == "Succeeded" and not result.get("error") and not result.get("diagnostics")
            and not result.get("potentialChanges") and isinstance(result["changes"], list), "Incomplete preview.")
    remaining = {(scope + path).lower() for path in targets}
    ignored = {(scope + path).lower() for path in existing}
    for change in result["changes"]:
        path = change["resourceId"].lower()
        if path in ignored and change["changeType"] == "Ignore" and not change.get("unsupportedReason"):
            ignored.remove(path)
            continue
        require(path in remaining and change["changeType"] == "Create" and change.get("before") is None
                and not change.get("unsupportedReason") and change["after"]["id"].lower() == path,
                "Unexpected change.")
        remaining.remove(path)
    require(not remaining, "Missing changes.")


def preview(env, *, preflight):
    require(env["OPERATION"] == PREVIEW, "No preview requested.")
    settings(env)
    files = package(env)
    require(env["APPROVAL_POLICY"] == policy(), "Protection changed.")
    if preflight:
        print("PASS - production protection, settings and source checks passed before sign-in.")
        return
    scope = empty_group(env)
    with TemporaryDirectory() as folder:
        for name, targets in PLANS.items():
            template = Path(folder) / name
            template.write_bytes(files[name])
            result = host.az("deployment", "group", "what-if", "--subscription", env["EXPECTED_SUBSCRIPTION"],
                             "--resource-group", GROUP, "--template-file", str(template),
                             "--mode", "Incremental", "--validation-level", "Provider",
                             "--no-pretty-print", "--no-prompt", "--result-format", "FullResourcePayloads")
            changes(result, scope, targets)
    require(empty_group(env) == scope and env["APPROVAL_POLICY"] == policy(), "Target changed.")
    branch = pack.api("branches/main")
    require(branch["protected"] is True and branch["commit"]["sha"] == env["GITHUB_SHA"], "Revision changed.")
    print("PASS - seven proposed creates across Service Bus, Blob storage and Edge identities. No deployment.")


def main(args):
    try:
        if len(args) == 2 and args[0] == "verify":
            verify(Path(args[1]), os.environ)
        else:
            require(args in (["preflight"], ["preview"]), "Unknown stage.")
            preview(os.environ, preflight=args == ["preflight"])
        return 0
    except Exception:
        print("STOP - PROD package or preview check failed. No deployment requested.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
