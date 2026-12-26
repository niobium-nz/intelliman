"""One guarded management-only what-if of the existing Edge foundation model.

No deployment, role grant, data-plane operation, key access, account or worker
change. The only public result is generic expected-model verified/unconfirmed.
All native ARM responses, identities and access-policy observations stay in
process memory. A successful preview is NOT authorization to install.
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
from uuid import UUID, uuid5

import azure_test as azure
from azure_onboarding_window import require_scope
from edge_handoff_foundation_inventory import (
    ArmReader, CONTRIBUTOR, IDENTITY_API, READER, STORAGE_API, deployment_principal,
    guid, resource, storage_policy,
)
from prepared_routing import require, unique

REPOSITORY = "niobium-nz/intelliman"
MODEL_SHA256 = "d1900dbd9568f8b335669a8740af6ac4415f5b4a006ff523dc7ee27007d18369"
SOURCE_SHA256 = "0ac2228b3cd4a24b51a5767effc98a73b9a039d0fa8a6506b75e2dfd816380c1"
STORAGE_KIND = "Microsoft.Storage/storageAccounts"
BLOB_KIND = STORAGE_KIND + "/blobServices"
CONTAINER_KIND = BLOB_KIND + "/containers"
EDGE_KIND = "Microsoft.ManagedIdentity/userAssignedIdentities"
ASSIGNMENT = "Microsoft.Authorization/roleAssignments"
MAX_TEMPLATE = 32768
ARM_GUID_NAMESPACE = UUID("11fb06fb-712d-4ddd-98c7-e71bbd588830")


def checked_model(raw):
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_TEMPLATE)
    model = json.loads(raw, object_pairs_hook=unique)
    # The complete normalized JSON from the existing pinned Bicep compiler
    # commits parameters, variables, exact six resource definitions, scopes,
    # role IDs/principal types, dependencies and private container settings.
    # No caller supplied template or alternative resource is permitted.
    require(hashlib.sha256(json.dumps(model, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            == MODEL_SHA256)
    return model


def checked_context(scope, stage, tenant, client, token, reader, now):
    require(stage in ("TEST", "PROD"))
    group = scope.removesuffix("/providers/")
    require(scope == group + "/providers/" and group.lower().endswith("/resourcegroups/rg-intelliman-" + stage.lower()))
    subscription = "/subscriptions/" + guid(group.split("/")[2])
    storage = scope + STORAGE_KIND + "/intellimanstd" + stage.lower()
    blobs = storage + "/blobServices/default"
    edge_path = scope + EDGE_KIND + "/intelliman-edge-storage-" + stage.lower() + "-identity"
    state, account = resource(reader, storage, STORAGE_API, STORAGE_KIND, True)
    require(state == "VerifiedPresent" and account["location"].lower().replace(" ", "") == "westus2"
            and account["kind"] == "StorageV2" and account["sku"]["name"] == "Standard_LRS")
    # Accepted exact ARM GET binds the existing token before reading its
    # own deployment-object claim; no directory enumeration or new token scope.
    deploy = deployment_principal(token, tenant, client, now)
    policy = storage_policy(account)
    require(policy["allowBlobPublicAccess"] is False and policy["allowSharedKeyAccess"] is False
            and policy["httpsOnly"] is True and policy["minimumTlsVersion"] == "TLS1_2"
            and policy["provisioningState"] == "Succeeded")
    state, identity = resource(reader, edge_path, IDENTITY_API, EDGE_KIND, True)
    require(state == "VerifiedPresent" and identity["location"].lower().replace(" ", "") == "westus2")
    properties = identity["properties"]
    edge = guid(properties["principalId"])
    require(guid(properties["tenantId"]) == tenant and guid(properties["clientId"]) != client
            and edge != deploy and edge != guid(properties["clientId"]))
    require(resource(reader, blobs, STORAGE_API, BLOB_KIND, True)[0] == "VerifiedPresent")
    handoff = blobs + "/containers/routing-edge-handoffs"
    receipts = blobs + "/containers/edge-control-receipts"
    for target in (handoff, receipts):
        # No grant/absence inference from a denied read, an incomplete result,
        # or an existing container. This lane previews the exact missing model.
        require(resource(reader, target, STORAGE_API, CONTAINER_KIND, True) == ("VerifiedAbsent", None))
    return {"subscription": subscription, "group": group, "deploy": deploy, "edge": edge,
            "edgePath": edge_path, "containers": (handoff, receipts)}


def expected_resources(context):
    """Independently reproduce the six fixed compiled resource identifiers.

    ARM guid uses RFC 4122 v5 and concatenates the string parameters with
    hyphens: https://learn.microsoft.com/azure/azure-resource-manager/templates/template-functions-string#guid
    Preserve exact template resource-ID casing for the deterministic name;
    compare only the final ARM resource IDs case-insensitively. The full pinned
    compiled model separately binds every resource property and dependency.
    """
    handoff, receipts = context["containers"]
    result = {handoff.lower(), receipts.lower()}
    for target, identity, role in (
            (handoff, context["edgePath"], READER), (handoff, context["deploy"], CONTRIBUTOR),
            (receipts, context["edgePath"], CONTRIBUTOR), (receipts, context["deploy"], READER)):
        definition = context["subscription"] + "/providers/Microsoft.Authorization/roleDefinitions/" + role
        assignment = str(uuid5(ARM_GUID_NAMESPACE, "-".join((target, identity, definition))))
        result.add((target + "/providers/" + ASSIGNMENT + "/" + assignment).lower())
    require(len(result) == 6)
    return result


def checked_what_if(result, context):
    """Accept exactly six new identifiers, with no ambiguous/other changes.

    ResourceIdOnly deliberately does not disclose/resolve property values.
    Compiled-template hash plus exact bound identities proves planned role
    definitions and private access, not current data-plane authorization.
    """
    require(isinstance(result, dict) and result.get("status") == "Succeeded" and not result.get("error")
            and not result.get("diagnostics") and not result.get("potentialChanges")
            and isinstance(result.get("changes"), list) and len(result["changes"]) == 6)
    remaining = expected_resources(context)
    for row in result["changes"]:
        require(isinstance(row, dict) and row.get("changeType") == "Create"
                and row.get("before") is None and row.get("after") is None
                and not row.get("unsupportedReason") and row.get("delta") in (None, [])
                and not row.get("identifiers") and isinstance(row.get("resourceId"), str))
        target = row["resourceId"].lower()
        require(target in remaining)
        remaining.remove(target)
    require(not remaining)
    return True


def current_main(source):
    result = subprocess.run(["gh", "api", "repos/niobium-nz/intelliman/git/ref/heads/main", "--jq", ".object.sha"],
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=30, check=False)
    require(result.returncode == 0 and result.stdout.strip() == source.encode("ascii"))


def what_if_once(ctx, stage, template, run, az=azure.az):
    require(stage in ("TEST", "PROD") and re.fullmatch(r"[1-9][0-9]{0,17}", run))
    # Azure's documented ProviderNoRbac preview is explicitly read-only:
    # this does not certify the deployment identity's write permissions.
    # Do not issue a deployment create or retry a refused/incomplete preview.
    return az("deployment", "group", "what-if", "--resource-group", ctx["group"].rsplit("/", 1)[1],
              "--subscription", ctx["subscription"].rsplit("/", 1)[1],
              "--name", "intelliman-edge-foundation-preview-" + run,
              "--mode", "Incremental", "--validation-level", "ProviderNoRbac",
              "--template-file", str(template), "--parameters", "stage=" + stage.lower(),
              "deploymentObjectId=" + ctx["deploy"], "--result-format", "ResourceIdOnly",
              "--exclude-change-types", "Ignore", "--no-pretty-print", "--no-prompt")


def main():
    env = os.environ
    require(env["GITHUB_REPOSITORY"] == REPOSITORY and env["GITHUB_REF"] == "refs/heads/main"
            and env["GITHUB_REF_PROTECTED"] == "true" and env["GITHUB_EVENT_NAME"] == "workflow_dispatch"
            and env["GITHUB_RUN_ATTEMPT"] == "1" and re.fullmatch(r"[a-f0-9]{40}", env["GITHUB_SHA"])
            and re.fullmatch(r"[1-9][0-9]{0,17}", env["GITHUB_RUN_ID"]))
    stage = env["STAGE"]
    require(stage in ("TEST", "PROD"))
    source = Path(__file__).resolve().parents[2] / "src/Intelliman.AppHost/EdgeRoutingHandoff.bicep"
    template = Path(env["RUNNER_TEMP"]).resolve(strict=True) / "edge-handoff-foundation-preview.json"
    require(not source.is_symlink() and source.is_file() and not template.is_symlink() and template.is_file()
            and hashlib.sha256(source.read_bytes()).hexdigest() == SOURCE_SHA256)
    raw = template.read_bytes()
    checked_model(raw)
    current_main(env["GITHUB_SHA"])
    tenant, client = guid(env["EXPECTED_TENANT"]), guid(env["EXPECTED_CLIENT"])
    with open(os.devnull, "w", encoding="utf-8") as sink, redirect_stdout(sink):
        scope = require_scope(stage)
    token = azure.az("account", "get-access-token", "--resource", "https://management.azure.com/",
                     "--subscription", env["EXPECTED_SUBSCRIPTION"], "--query", "accessToken")
    ctx = checked_context(scope, stage, tenant, client, token, ArmReader(token), int(time.time()))
    current_main(env["GITHUB_SHA"])
    require(template.read_bytes() == raw and hashlib.sha256(source.read_bytes()).hexdigest() == SOURCE_SHA256
            and ctx["group"].rsplit("/", 1)[1] == env["RESOURCE_GROUP"]
            and ctx["subscription"].rsplit("/", 1)[1] == guid(env["EXPECTED_SUBSCRIPTION"]))
    result = what_if_once(ctx, stage, template, env["GITHUB_RUN_ID"])
    require(checked_what_if(result, ctx) and template.read_bytes() == raw)
    current_main(env["GITHUB_SHA"])
    # All exact resource IDs, role assignments, identity values, network and
    # access-policy observations remain private to this protected process.
    with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
        stream.write("ExpectedModelVerified — read-only model preview; no deployment or permission change.\n")
    print("PASS — expected reviewed model preview verified; no deployment or permission change.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, AttributeError, RuntimeError, OSError, subprocess.SubprocessError):
        sys.exit("STOP - expected reviewed model preview unconfirmed; no deployment or permission change.")
