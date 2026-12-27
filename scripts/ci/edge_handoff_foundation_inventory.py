"""Management-only inventory of the existing private Edge handoff foundation.

Inspect fixed resource names and four expected container-scoped assignments
using the existing protected deployment identity. Do not read Blob contents,
make data-plane requests, list unrelated principals, change permissions, or
emit resource/principal identifiers, tokens, raw responses or errors.
"""
import base64
from contextlib import redirect_stdout
import http.client
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlencode
from uuid import UUID

import azure_test as azure
from azure_onboarding_window import require_scope
from prepared_routing import require, unique

REPOSITORY = "niobium-nz/intelliman"
STORAGE_API = "2024-01-01"
IDENTITY_API = "2024-11-30"
ROLE_API = "2022-04-01"
READER = "2a2b9908-6ea1-4ae2-8e65-a410df84e7d1"
CONTRIBUTOR = "ba92f5b4-2d11-453d-a403-e96b0029c9fe"
OWNER = "b7e6dc6d-f1e8-4753-8033-0f276bb0955b"
BLOB_ROLES = (READER, CONTRIBUTOR, OWNER)
MAX_BODY = 512 * 1024
UNKNOWN = "Unconfirmed"


def guid(value):
    require(isinstance(value, str) and re.fullmatch(r"[0-9a-fA-F-]{36}", value))
    parsed = UUID(value)
    require(parsed.int != 0 and str(parsed) == value.lower())
    return str(parsed)


def object_json(raw):
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_BODY)
    result = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(result, dict))
    return result


def deployment_principal(token, tenant, client, now):
    """Identify only the authenticated caller's own Entra object claim.

    The token is never emitted and the claims are not independently signed here.
    The caller must first use this exact bearer in a successful verified ARM
    resource GET before relying on the identifier for role inventory.
    """
    require(isinstance(token, str) and len(token) <= 32768)
    parts = token.split(".")
    require(len(parts) == 3 and all(re.fullmatch(r"[a-zA-Z0-9_-]+", part) for part in parts))
    claims = object_json(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    require(guid(claims.get("tid")) == tenant
            and any(name in claims for name in ("appid", "azp"))
            and all(guid(claims[name]) == client for name in ("appid", "azp") if name in claims)
            and type(claims.get("exp")) is int and claims["exp"] > now
            and type(claims.get("nbf")) is int and claims["nbf"] <= now
            and claims.get("idtyp", "app") == "app")
    principal = guid(claims.get("oid"))
    require(principal != client)
    return principal


class ArmReader:
    """One bounded GET per fixed management endpoint, without redirects/retries."""
    def __init__(self, token, connect=http.client.HTTPSConnection):
        require(isinstance(token, str) and 0 < len(token) <= 32768 and "\r" not in token and "\n" not in token)
        self._token, self._connect = token, connect

    def get(self, scope, version, *, principal=None):
        require(scope.startswith("/subscriptions/") and "?" not in scope and "#" not in scope)
        parameters = {"api-version": version}
        if principal is not None:
            require(scope.endswith("/providers/Microsoft.Authorization/roleAssignments") and version == ROLE_API)
            # Azure RBAC expects an OData string literal. Validate before quoting.
            parameters["$filter"] = f"principalId eq '{guid(principal)}'"
        connection = None
        try:
            connection = self._connect("management.azure.com", timeout=25)
            connection.request("GET", scope + "?" + urlencode(parameters),
                               headers={"Authorization": "Bearer " + self._token, "Accept": "application/json"})
            with connection.getresponse() as response:
                if response.status in (401, 403):
                    return "ManagementAccessDenied", None
                if response.status not in (200, 404):
                    return UNKNOWN, None
                raw = response.read(MAX_BODY + 1)
                length = response.getheader("Content-Length")
                require(response.getheader("Content-Range") is None and (
                    length is None or (re.fullmatch(r"[0-9]{1,7}", length) and int(length) == len(raw))))
                body = object_json(raw)
                if response.status == 404:
                    error = body.get("error", {})
                    return ("NotFound", None) if error.get("code") in (
                        "ResourceNotFound", "ContainerNotFound") else (UNKNOWN, None)
                require("error" not in body)
                return "Read", body
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, AttributeError):
            return UNKNOWN, None
        finally:
            if connection is not None:
                try:
                    connection.close()
                except (OSError, http.client.HTTPException):
                    pass


def resource(reader, path, version, kind, parent_verified=False):
    status, body = reader.get(path, version)
    if status == "NotFound":
        return ("VerifiedAbsent" if parent_verified else UNKNOWN), None
    if status != "Read":
        return status, None
    try:
        require(isinstance(body, dict) and body["id"].lower() == path.lower()
                and body["type"].lower() == kind.lower()
                and body["name"].lower() == path.rsplit("/", 1)[1].lower()
                and isinstance(body["properties"], dict))
        return "VerifiedPresent", body
    except (ValueError, KeyError, TypeError, AttributeError):
        return UNKNOWN, None


def known(value, allowed):
    return value if type(value) is str and value in allowed else UNKNOWN


def storage_policy(body):
    p = body["properties"]
    acl = p.get("networkAcls")
    return {
        "publicNetworkAccess": known(p.get("publicNetworkAccess"), ("Enabled", "Disabled", "SecuredByPerimeter")),
        "defaultNetworkAction": known(acl.get("defaultAction") if isinstance(acl, dict) else None, ("Allow", "Deny")),
        "allowBlobPublicAccess": p["allowBlobPublicAccess"] if type(p.get("allowBlobPublicAccess")) is bool else UNKNOWN,
        "allowSharedKeyAccess": p["allowSharedKeyAccess"] if type(p.get("allowSharedKeyAccess")) is bool else UNKNOWN,
        "httpsOnly": p["supportsHttpsTrafficOnly"] if type(p.get("supportsHttpsTrafficOnly")) is bool else UNKNOWN,
        "minimumTlsVersion": known(p.get("minimumTlsVersion"), ("TLS1_0", "TLS1_1", "TLS1_2", "TLS1_3")),
        "provisioningState": known(p.get("provisioningState"), ("Succeeded", "Creating", "ResolvingDNS", "Updating", "Deleting")),
    }


def role_projection(reader, container, principal, expected_role, ancestors, subscription):
    empty = {"expectedExactGrant": UNKNOWN, "directInheritedBlobRolePresent": UNKNOWN, "otherDirectExactBlobRolePresent": UNKNOWN}
    status, body = reader.get(container + "/providers/Microsoft.Authorization/roleAssignments", ROLE_API, principal=principal)
    if status != "Read":
        return dict(empty, observation=status if status == "ManagementAccessDenied" else UNKNOWN)
    try:
        require(isinstance(body, dict) and body.get("nextLink") in (None, "")
                and isinstance(body.get("value"), list) and len(body["value"]) <= 150)
        exact, inherited, other, seen = [], [], [], set()
        scopes = {path.lower() for path in ancestors}
        for item in body["value"]:
            p = item["properties"]
            scope = p["scope"].lower()
            require(scope == container.lower() or scope in scopes)
            assignment = guid(item["name"])
            require(item["id"].lower() == scope + "/providers/microsoft.authorization/roleassignments/" + assignment
                    and assignment not in seen and guid(p["principalId"]) == principal
                    and p.get("principalType") == "ServicePrincipal")
            seen.add(assignment)
            definition = p["roleDefinitionId"]
            prefix = "/providers/microsoft.authorization/roledefinitions/"
            require(isinstance(definition, str))
            definition = definition.lower()
            # Validate the complete path before attempting to extract the
            # terminal identifier. A malformed non-path string is uncertainty,
            # not an uncaught IndexError or absence evidence.
            match = re.fullmatch(r"(?:" + re.escape(subscription.lower()) + r")?" +
                                 re.escape(prefix) + r"([a-f0-9-]{36})", definition)
            require(match is not None)
            role = guid(match.group(1))
            condition = p.get("condition")
            require(condition is None or isinstance(condition, str))
            unrestricted = condition in (None, "") and p.get("conditionVersion") in (None, "")
            if role in BLOB_ROLES:
                if scope != container.lower():
                    inherited.append(unrestricted)
                elif role != expected_role:
                    other.append(unrestricted)
                else:
                    exact.append(unrestricted)
        grant = ("VerifiedAbsent" if not exact else "ExactPresent" if exact == [True]
                 else "ConditionalOrMultiple")
        return {"observation": "VerifiedComplete", "expectedExactGrant": grant,
                "directInheritedBlobRolePresent": bool(inherited), "otherDirectExactBlobRolePresent": bool(other)}
    except (ValueError, KeyError, TypeError, AttributeError):
        return dict(empty, observation=UNKNOWN)


def inspect(scope, stage, tenant, client, token, reader, now):
    require(stage in ("TEST", "PROD"))
    group = scope.removesuffix("/providers/")
    require(scope == group + "/providers/" and group.lower().endswith("/resourcegroups/rg-intelliman-" + stage.lower()))
    subscription = "/subscriptions/" + guid(group.split("/")[2])
    storage = scope + "Microsoft.Storage/storageAccounts/intellimanstd" + stage.lower()
    blobs = storage + "/blobServices/default"
    identity = scope + "Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-edge-storage-" + stage.lower() + "-identity"
    status, account = resource(reader, storage, STORAGE_API, "Microsoft.Storage/storageAccounts", True)
    result = {"storageAccount": status, "storagePolicy": None, "blobService": UNKNOWN,
              "deploymentIdentityVerified": False, "edgeStorageIdentity": UNKNOWN, "containers": {}}
    # Even a management-denied or absent result is never a data-plane denial/absence proof.
    if account is None:
        return result
    location = account.get("location")
    if not isinstance(location, str) or location.lower().replace(" ", "") != "westus2":
        result["storageAccount"] = UNKNOWN
        return result
    result["storagePolicy"] = storage_policy(account)
    try:
        deploy = deployment_principal(token, tenant, client, now)
    except (ValueError, KeyError, TypeError, AttributeError):
        return result
    result["deploymentIdentityVerified"] = True
    identity_status, edge_id = resource(reader, identity, IDENTITY_API, "Microsoft.ManagedIdentity/userAssignedIdentities", True)
    result["edgeStorageIdentity"] = identity_status
    edge = None
    if edge_id is not None:
        try:
            p = edge_id["properties"]
            require(edge_id.get("location", "").lower().replace(" ", "") == "westus2"
                    and guid(p["tenantId"]) == tenant and guid(p["clientId"]) != client
                    and guid(p["principalId"]) != deploy
                    and guid(p["principalId"]) != guid(p["clientId"]))
            edge = guid(p["principalId"])
        except (ValueError, KeyError, TypeError, AttributeError):
            result["edgeStorageIdentity"] = UNKNOWN
    blob_status, blob = resource(reader, blobs, STORAGE_API, "Microsoft.Storage/storageAccounts/blobServices", True)
    result["blobService"] = blob_status
    if blob is None:
        return result
    for name, deployment_role, edge_role in (("routing-edge-handoffs", CONTRIBUTOR, READER),
                                               ("edge-control-receipts", READER, CONTRIBUTOR)):
        target = blobs + "/containers/" + name
        state, row = resource(reader, target, STORAGE_API, "Microsoft.Storage/storageAccounts/blobServices/containers", True)
        report = {"observation": state, "private": UNKNOWN, "deploymentGrant": None, "edgeGrant": None}
        result["containers"][name] = report
        if row is None:
            continue
        access = row["properties"].get("publicAccess")
        report["private"] = True if access == "None" else False if access in ("Blob", "Container") else UNKNOWN
        ancestors = (blobs, storage, group, subscription)
        report["deploymentGrant"] = role_projection(reader, target, deploy, deployment_role, ancestors, subscription)
        if edge is not None:
            report["edgeGrant"] = role_projection(reader, target, edge, edge_role, ancestors, subscription)
    return result


def observations_complete(result):
    # Completeness of these direct management observations, never effective
    # RBAC data access. Group-derived/custom roles, deny assignments, network
    # reachability and identity propagation are not inferred by this report.
    if (result["storageAccount"] != "VerifiedPresent" or not result["deploymentIdentityVerified"]
            or result["edgeStorageIdentity"] not in ("VerifiedPresent", "VerifiedAbsent")
            or not isinstance(result["storagePolicy"], dict)
            or UNKNOWN in result["storagePolicy"].values()
            or result["blobService"] != "VerifiedPresent" or len(result["containers"]) != 2):
        return False
    for row in result["containers"].values():
        if row["observation"] == "VerifiedAbsent":
            continue
        if (row["observation"] != "VerifiedPresent" or row["private"] == UNKNOWN
                or not isinstance(row["deploymentGrant"], dict)
                or row["deploymentGrant"]["observation"] != "VerifiedComplete"):
            return False
        if result["edgeStorageIdentity"] == "VerifiedPresent" and (
                not isinstance(row["edgeGrant"], dict) or row["edgeGrant"]["observation"] != "VerifiedComplete"):
            return False
    return True


def public_projection(result):
    """Public Actions output is deliberately non-diagnostic.

    Detailed live management observations stay only in process memory.
    There is no private custody destination on this public-repository lane.
    Never expose actual role, resource or network/security-policy values,
    failure substage, identity claims, or a distinction between discrepancies.
    The only positive claim is the expected known built-in *direct model*,
    not effective access, custom/group-derived or management-group roles,
    a reachable storage endpoint, or a verified data-plane handoff.
    """
    matched = observations_complete(result) and result["edgeStorageIdentity"] == "VerifiedPresent"
    if matched:
        policy = result["storagePolicy"]
        matched = (policy["allowBlobPublicAccess"] is False and policy["allowSharedKeyAccess"] is False
                   and policy["httpsOnly"] is True
                   and policy["minimumTlsVersion"] in ("TLS1_2", "TLS1_3")
                   and policy["provisioningState"] == "Succeeded")
    if matched:
        for row in result["containers"].values():
            if row["observation"] != "VerifiedPresent" or row["private"] is not True or any(
                    row[label]["expectedExactGrant"] != "ExactPresent"
                    or row[label]["directInheritedBlobRolePresent"] is not False
                    or row[label]["otherDirectExactBlobRolePresent"] is not False
                    for label in ("deploymentGrant", "edgeGrant")):
                matched = False
                break
    return "ExpectedModelVerified" if matched else UNKNOWN


def main():
    env = os.environ
    require(env["GITHUB_REPOSITORY"] == REPOSITORY and env["GITHUB_REF"] == "refs/heads/main"
            and env["GITHUB_REF_PROTECTED"] == "true" and env["GITHUB_EVENT_NAME"] == "workflow_dispatch"
            and env["GITHUB_RUN_ATTEMPT"] == "1" and re.fullmatch(r"[a-f0-9]{40}", env["GITHUB_SHA"])
            and re.fullmatch(r"[1-9][0-9]{0,17}", env["GITHUB_RUN_ID"]))
    stage = env["STAGE"]
    require(stage in ("TEST", "PROD"))
    tenant, client = guid(env["EXPECTED_TENANT"]), guid(env["EXPECTED_CLIENT"])
    with open(os.devnull, "w", encoding="utf-8") as sink, redirect_stdout(sink):
        scope = require_scope(stage)
    token = azure.az("account", "get-access-token", "--resource", "https://management.azure.com/",
                     "--subscription", env["EXPECTED_SUBSCRIPTION"], "--query", "accessToken")
    observed = inspect(scope, stage, tenant, client, token, ArmReader(token), int(time.time()))
    result = {"schema": 1, "environment": stage, "source": env["GITHUB_SHA"],
              "run": int(env["GITHUB_RUN_ID"]), "foundationModel": public_projection(observed),
              "readOnly": True, "dataPlaneRead": False, "roleChanges": False, "activated": False}
    # The public receipt never contains the individual finite role or
    # network/security policy fields either. An independent private authorized
    # management path must be established before using the detailed projection
    # to diagnose a live discrepancy.
    raw = (json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n").encode()
    path = Path(env["RUNNER_TEMP"]).resolve(strict=True) / "edge-foundation-inventory.json"
    require(not path.exists() and not path.is_symlink())
    with path.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    require(path.read_bytes() == raw)
    with open(env["GITHUB_OUTPUT"], "a", encoding="ascii") as stream:
        stream.write("receiptWritten=true\n")
    with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
        stream.write("\n~~~json\n" + raw.decode("utf-8") + "~~~\n")
    if result["foundationModel"] != "ExpectedModelVerified":
        sys.exit("STOP - expected foundation model not independently confirmed; no change.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, AttributeError, RuntimeError, OSError, http.client.HTTPException):
        sys.exit("STOP - exact protected management inventory unconfirmed; no change.")
