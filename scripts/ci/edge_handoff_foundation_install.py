"""One protected, stopped installation of the reviewed Edge foundation.

The prior successful read-only model preview is authenticated and bound to
the current installer-only source extension. No role creation outside the
six exact unchanged compiled Bicep resources; no credential, network, account,
route, data-plane or workload operation. An uncertain attempt never repeats.
Only generic operation markers are public. Independent readback is a separate
protected job, not a deployment acknowledgement.
"""
from contextlib import redirect_stdout
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from uuid import uuid5

import azure_test as azure
from azure_onboarding_window import require_scope
from azure_prepared_sender import Native
from edge_handoff_foundation_inventory import ArmReader, CONTRIBUTOR, IDENTITY_API, READER, ROLE_API, STORAGE_API, deployment_principal, guid, resource, storage_policy
from edge_handoff_foundation_preview import (
    ARM_GUID_NAMESPACE, ASSIGNMENT, BLOB_KIND, CONTAINER_KIND, EDGE_KIND, REPOSITORY,
    SOURCE_SHA256, STORAGE_KIND, checked_context, checked_model, checked_what_if,
    current_main, expected_resources, what_if_once,
)
from prepared_routing import require, unique

PREVIEW_PATH = ".github/workflows/preview-edge-handoff-foundation.yml"
PREVIEW_WORKFLOW = 469286436
INSTALL_PATH = ".github/workflows/install-edge-handoff-foundation.yml"
INSTALL_JOB = "Install only the reviewed stopped foundation"
READBACK_JOB = "Independently verify the reviewed foundation and stopped state"
REVIEWER = ("5he11", 965517)
ONLY_ADDITIONS = {INSTALL_PATH, "scripts/ci/edge_handoff_foundation_install.py",
                  "scripts/ci/test_edge_handoff_foundation_install.py"}
NUMBER = re.compile(r"[1-9][0-9]{0,17}")
SHA = re.compile(r"[a-f0-9]{40}")
MAX_REPLY = 1024 * 1024


def command(args):
    result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=45, check=False)
    require(result.returncode == 0 and len(result.stdout) <= MAX_REPLY)
    return result.stdout


def api(path):
    # Fixed same-repository metadata reads only. Never print raw responses.
    return json.loads(command(["gh", "api", "repos/" + REPOSITORY + "/" + path]), object_pairs_hook=unique)


def checked_run(value, run, source, stage, *, preview):
    title = ("Read-only Edge foundation model preview" if preview else "Install reviewed stopped Edge foundation") + f" ({stage.lower()})"
    require(isinstance(value, dict) and type(value["id"]) is int and value["id"] == int(run)
            and type(value["run_attempt"]) is int and value["run_attempt"] == 1
            and value["event"] == "workflow_dispatch" and value["head_branch"] == "main"
            and value["head_sha"] == source and value["display_title"] == title
            and value["repository"]["full_name"] == REPOSITORY and value["head_repository"]["full_name"] == REPOSITORY
            and value["path"] == (PREVIEW_PATH if preview else INSTALL_PATH)
            and type(value["workflow_id"]) is int and value["workflow_id"] > 0
            and type(value["actor"]["id"]) is int and value["actor"]["id"] > 0
            and value["actor"]["id"] != REVIEWER[1] and value["actor"]["login"] != REVIEWER[0])
    if preview:
        require(value["workflow_id"] == PREVIEW_WORKFLOW and value["status"] == "completed" and value["conclusion"] == "success")
    else:
        require(value["status"] in ("in_progress", "queued", "waiting", "pending") and value.get("conclusion") is None)
    return value["workflow_id"]


def checked_jobs(value, source, *, preview):
    require(isinstance(value, dict) and isinstance(value["jobs"], list)
            and type(value["total_count"]) is int and value["total_count"] == len(value["jobs"]))
    names = {}
    for row in value["jobs"]:
        require(isinstance(row, dict) and row["head_sha"] == source and type(row["run_attempt"]) is int
                and row["run_attempt"] == 1 and isinstance(row["name"], str) and row["name"] not in names)
        names[row["name"]] = (row["status"], row["conclusion"])
    passed = ("completed", "success")
    if preview:
        require(names == {"validate": passed, "Verify the expected missing-foundation model with one read-only what-if": passed})
    else:
        require(set(names) == {"validate", INSTALL_JOB, READBACK_JOB}
                and names["validate"] == names[INSTALL_JOB] == passed
                and names[READBACK_JOB] in (("in_progress", None), ("queued", None)))


def checked_policy(environment, branches, stage):
    require(isinstance(environment, dict) and type(environment["id"]) is int and environment["id"] > 0
            and environment["name"] == stage.lower() and environment["can_admins_bypass"] is False
            and environment["deployment_branch_policy"] == {"protected_branches": False, "custom_branch_policies": True})
    rules = [r for r in environment["protection_rules"] if r["type"] == "required_reviewers"]
    require(len(rules) == 1 and rules[0]["prevent_self_review"] is True
            and len(rules[0]["reviewers"]) == 1)
    r = rules[0]["reviewers"][0]
    require(r["type"] == "User" and (r["reviewer"]["login"], r["reviewer"]["id"]) == REVIEWER
            and branches["total_count"] == 1 and len(branches["branch_policies"]) == 1
            and branches["branch_policies"][0]["type"] == "branch" and branches["branch_policies"][0]["name"] == "main")
    return environment["id"]


def checked_approvals(rows, environment, stage, *, multiple=False):
    require(isinstance(rows, list) and (1 <= len(rows) <= 2 if multiple else len(rows) == 1))
    for row in rows:
        require(row["state"] == "approved" and (row["user"]["login"], row["user"]["id"]) == REVIEWER
                and isinstance(row["environments"], list) and len(row["environments"]) == 1
                and row["environments"][0]["id"] == environment and row["environments"][0]["name"] == stage.lower())


def checked_first_run(value, run, source, stage, workflow):
    # A distinct prior or concurrent install dispatch in the same environment
    # is held, irrespective of its outcome or commit. No re-run after unknown
    # write, no alternate branch, no automatic retry. Listing must be complete.
    require(isinstance(value, dict) and isinstance(value["workflow_runs"], list)
            and type(value["total_count"]) is int and 1 <= value["total_count"] == len(value["workflow_runs"]) <= 100)
    title = f"Install reviewed stopped Edge foundation ({stage.lower()})"
    matches = [row for row in value["workflow_runs"] if row.get("display_title") == title]
    require(len(matches) == 1 and matches[0]["id"] == int(run)
            and matches[0]["head_sha"] == source and matches[0]["workflow_id"] == workflow
            and matches[0]["run_attempt"] == 1 and matches[0]["event"] == "workflow_dispatch")
    # An unknown historical title cannot silently evade the one-run guard.
    allowed = {"Install reviewed stopped Edge foundation (test)", "Install reviewed stopped Edge foundation (prod)"}
    require(all(row.get("display_title") in allowed and row.get("workflow_id") == workflow
                and row.get("event") == "workflow_dispatch" for row in value["workflow_runs"]))


def source_extension(prior, source):
    require(SHA.fullmatch(prior) and SHA.fullmatch(source) and prior != source)
    command(["git", "merge-base", "--is-ancestor", prior, source])
    rows = command(["git", "diff", "--name-status", "--no-renames", "--no-relative", prior, source]).decode("utf-8").splitlines()
    require(len(rows) == len(ONLY_ADDITIONS) and set(rows) == {"A\t" + name for name in ONLY_ADDITIONS})


def custody(env, *, phase, get=api, extension=source_extension, main=current_main):
    require(phase in ("validate", "install", "readback") and env["GITHUB_REPOSITORY"] == REPOSITORY
            and env["GITHUB_REF"] == "refs/heads/main" and env["GITHUB_REF_PROTECTED"] == "true"
            and env["GITHUB_EVENT_NAME"] == "workflow_dispatch" and env["GITHUB_RUN_ATTEMPT"] == "1")
    stage, source, run, prior_run = (env[k] for k in ("STAGE", "GITHUB_SHA", "GITHUB_RUN_ID", "PREVIEW_RUN"))
    require(stage in ("TEST", "PROD") and SHA.fullmatch(source) and NUMBER.fullmatch(run)
            and NUMBER.fullmatch(prior_run) and prior_run != run)
    main(source)
    prior = get("actions/runs/" + prior_run)
    prior_source = prior["head_sha"]
    checked_run(prior, prior_run, prior_source, stage, preview=True)
    extension(prior_source, source)
    checked_jobs(get("actions/runs/" + prior_run + "/jobs?per_page=100"), prior_source, preview=True)
    environment = checked_policy(get("environments/" + stage.lower()),
                                 get("environments/" + stage.lower() + "/deployment-branch-policies?per_page=100"), stage)
    checked_approvals(get("actions/runs/" + prior_run + "/approvals"), environment, stage)
    current = get("actions/runs/" + run)
    workflow = checked_run(current, run, source, stage, preview=False)
    checked_first_run(get(f"actions/workflows/{workflow}/runs?event=workflow_dispatch&per_page=100"),
                      run, source, stage, workflow)
    if phase != "validate":
        checked_approvals(get("actions/runs/" + run + "/approvals"), environment, stage,
                          multiple=phase == "readback")
    if phase == "readback":
        checked_jobs(get("actions/runs/" + run + "/jobs?per_page=100"), source, preview=False)
    return prior_source


def stopped_boundary(scope, stage, tenant, reader):
    identity = scope + EDGE_KIND + "/intelliman-dispatcher-" + stage.lower() + "-identity"
    state, item = resource(reader, identity, IDENTITY_API, EDGE_KIND, True)
    require(state == "VerifiedPresent" and item["location"].lower().replace(" ", "") == "westus2"
            and guid(item["properties"]["tenantId"]) == tenant)
    managed = guid(item["properties"]["clientId"])
    # The existing boundary method is only management point/list reads. It
    # independently requires the exact two stopped apps, zero replica lists,
    # dispatch queue empty and optional queue present-empty or verified absent.
    # Do NOT call Native.secrets, current_sender, anything that mutates.
    return Native(scope, stage, managed).boundary(0)


def role_bindings(context):
    handoff, receipts = context["containers"]
    values = {}
    for target, identity, principal, role in (
        (handoff, context["edgePath"], context["edge"], READER),
        (handoff, context["deploy"], context["deploy"], CONTRIBUTOR),
        (receipts, context["edgePath"], context["edge"], CONTRIBUTOR),
        (receipts, context["deploy"], context["deploy"], READER)):
        definition = context["subscription"] + "/providers/Microsoft.Authorization/roleDefinitions/" + role
        name = str(uuid5(ARM_GUID_NAMESPACE, "-".join((target, identity, definition))))
        path = target + "/providers/" + ASSIGNMENT + "/" + name
        values[path] = (target, principal, definition)
    require(len(values) == 4 and {path.lower() for path in values} ==
            expected_resources(context) - {path.lower() for path in context["containers"]})
    return values


def installed_context(scope, stage, tenant, client, token, reader, now):
    # Separate independent management-only presence qualification. Unlike the
    # earlier absence admission, this never converts a missing/denied read to
    # success. Re-verify both owning identities instead of reusing write output.
    group = scope.removesuffix("/providers/")
    require(stage in ("TEST", "PROD") and scope == group + "/providers/"
            and group.lower().endswith("/resourcegroups/rg-intelliman-" + stage.lower()))
    subscription = "/subscriptions/" + guid(group.split("/")[2])
    storage = scope + STORAGE_KIND + "/intellimanstd" + stage.lower()
    blobs = storage + "/blobServices/default"
    edge_path = scope + EDGE_KIND + "/intelliman-edge-storage-" + stage.lower() + "-identity"
    state, account = resource(reader, storage, STORAGE_API, STORAGE_KIND, True)
    require(state == "VerifiedPresent" and account["location"].lower().replace(" ", "") == "westus2"
            and account["kind"] == "StorageV2" and account["sku"]["name"] == "Standard_LRS")
    policy = storage_policy(account)
    require(policy["allowBlobPublicAccess"] is False and policy["allowSharedKeyAccess"] is False
            and policy["httpsOnly"] is True and policy["minimumTlsVersion"] == "TLS1_2"
            and policy["provisioningState"] == "Succeeded")
    deploy = deployment_principal(token, tenant, client, now)
    state, identity = resource(reader, edge_path, IDENTITY_API, EDGE_KIND, True)
    require(state == "VerifiedPresent" and identity["location"].lower().replace(" ", "") == "westus2")
    p = identity["properties"]
    edge = guid(p["principalId"])
    require(guid(p["tenantId"]) == tenant and guid(p["clientId"]) != client
            and edge != deploy and edge != guid(p["clientId"]))
    require(resource(reader, blobs, STORAGE_API, BLOB_KIND, True)[0] == "VerifiedPresent")
    containers = tuple(blobs + "/containers/" + name for name in ("routing-edge-handoffs", "edge-control-receipts"))
    for target in containers:
        state, row = resource(reader, target, STORAGE_API, CONTAINER_KIND, True)
        require(state == "VerifiedPresent" and row["properties"].get("publicAccess") == "None")
    context = {"subscription": subscription, "group": group, "deploy": deploy, "edge": edge,
               "edgePath": edge_path, "containers": containers}
    for path, (target, principal, definition) in role_bindings(context).items():
        state, item = resource(reader, path, ROLE_API, ASSIGNMENT, True)
        require(state == "VerifiedPresent")
        role = item["properties"]
        require(role["scope"].lower() == target.lower() and guid(role["principalId"]) == principal
                and role["principalType"] == "ServicePrincipal" and role["roleDefinitionId"].lower() == definition.lower()
                and all(role.get(k) in (None, "") for k in ("condition", "conditionVersion", "delegatedManagedIdentityResourceId")))
    return context


def deployment_options(ctx, stage, template, run):
    require(stage in ("TEST", "PROD") and NUMBER.fullmatch(run))
    return ("--resource-group", ctx["group"].rsplit("/", 1)[1], "--subscription", ctx["subscription"].rsplit("/", 1)[1],
            "--name", "intelliman-edge-foundation-install-" + run, "--mode", "Incremental",
            "--template-file", str(template), "--parameters", "stage=" + stage.lower(), "deploymentObjectId=" + ctx["deploy"])


def provider_validate(ctx, stage, template, run, az=azure.az):
    value = az("deployment", "group", "validate", *deployment_options(ctx, stage, template, run),
               "--validation-level", "Provider")
    require(isinstance(value, dict) and not value.get("error") and not value.get("diagnostics")
            and isinstance(value.get("properties"), dict) and not value["properties"].get("error")
            and value["properties"].get("provisioningState") in (None, "Succeeded"))


def deploy_once(ctx, stage, template, run, az=azure.az):
    # Exactly one logical ARM deployment invocation. SDK polling is ordinary
    # native completion, not a second caller-side deployment attempt.
    value = az("deployment", "group", "create", *deployment_options(ctx, stage, template, run), "--no-prompt")
    name = "intelliman-edge-foundation-install-" + run
    expected = ctx["group"] + "/providers/Microsoft.Resources/deployments/" + name
    require(isinstance(value, dict) and value["id"].lower() == expected.lower() and value["name"] == name
            and not value.get("error") and value["properties"]["provisioningState"] == "Succeeded"
            and not value["properties"].get("error"))
    return True


def model_files():
    source = Path(__file__).resolve().parents[2] / "src/Intelliman.AppHost/EdgeRoutingHandoff.bicep"
    template = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True) / "edge-handoff-foundation-preview.json"
    require(source.is_file() and not source.is_symlink() and template.is_file() and not template.is_symlink()
            and hashlib.sha256(source.read_bytes()).hexdigest() == SOURCE_SHA256)
    raw = template.read_bytes()
    checked_model(raw)
    return source, template, raw


def main(phase):
    env = os.environ
    intent = False
    try:
        custody(env, phase=phase)
        if phase == "validate":
            print("PASS — authenticated exact prior reviewed preview and current installer source.")
            return
        stage, run = env["STAGE"], env["GITHUB_RUN_ID"]
        source, template, raw = model_files()
        tenant, client = guid(env["EXPECTED_TENANT"]), guid(env["EXPECTED_CLIENT"])
        with open(os.devnull, "w", encoding="utf-8") as sink, redirect_stdout(sink):
            scope = require_scope(stage)
        token = azure.az("account", "get-access-token", "--resource", "https://management.azure.com/",
                         "--subscription", env["EXPECTED_SUBSCRIPTION"], "--query", "accessToken")
        reader = ArmReader(token)
        if phase == "readback":
            installed_context(scope, stage, tenant, client, token, reader, int(time.time()))
            stopped_boundary(scope, stage, tenant, reader)
            current_main(env["GITHUB_SHA"])
            print("PASS — independent expected-model and stopped-state management readback verified; no activation.")
            return
        ctx = checked_context(scope, stage, tenant, client, token, reader, int(time.time()))
        boundary = stopped_boundary(scope, stage, tenant, reader)
        provider_validate(ctx, stage, template, run)
        require(checked_context(scope, stage, tenant, client, token, reader, int(time.time())) == ctx
                and template.read_bytes() == raw and hashlib.sha256(source.read_bytes()).hexdigest() == SOURCE_SHA256)
        require(checked_what_if(what_if_once(ctx, stage, template, run), ctx))
        require(checked_context(scope, stage, tenant, client, token, reader, int(time.time())) == ctx
                and stopped_boundary(scope, stage, tenant, reader) == boundary
                and template.read_bytes() == raw and hashlib.sha256(source.read_bytes()).hexdigest() == SOURCE_SHA256)
        custody(env, phase="install")
        # Reconfirm the one authorized exact template immediately before the
        # single logical write. No raw scope/roles/identity/secret is emitted.
        require(template.read_bytes() == raw and hashlib.sha256(source.read_bytes()).hexdigest() == SOURCE_SHA256)
        print("INTENT — one reviewed stopped foundation operation; never repeat an uncertain attempt.", flush=True)
        intent = True
        require(deploy_once(ctx, stage, template, run))
        print("PASS — reviewed foundation operation accepted; independent readback required.")
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, RuntimeError, OSError, subprocess.SubprocessError):
        if phase == "install" and intent:
            sys.exit("STOP - protected operation outcome unconfirmed; do not repeat.")
        sys.exit("STOP - expected reviewed operation unconfirmed; no new write attempted.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("STOP - invalid operation; no write.")
    main(sys.argv[1])
