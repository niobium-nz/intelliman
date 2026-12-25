"""Read-only prerequisite report for one existing stopped hosted operator.

No directory registration, credential, role, ingress, app, route or account
is created/changed. The report explains which one-time prerequisites have
been verified before a guarded hosted installation is attempted.
"""
from base64 import urlsafe_b64decode
import json
import os
import re
import sys

import azure_test as azure
from azure_onboarding_window import require_scope
from hosted_operator_policy import APP_API, AUTH_API, guid

TABLE_READER = "76199698-9eea-4c19-bc75-cec21354c6b6"
TABLE_CONTRIBUTOR = "0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3"


def require(condition):
    if not condition:
        raise ValueError("Exact existing onboarding platform prerequisites were not verified.")


def object_id(token, tenant, client):
    # ARM has already authenticated the CLI session. Decode only the object
    # identifier of that same workload, never output the token, names or claims.
    require(isinstance(token, str) and len(token) <= 64 * 1024)
    parts = token.split(".")
    require(len(parts) == 3 and re.fullmatch(r"[A-Za-z0-9_-]+", parts[1]))
    claims = json.loads(urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
    require(guid(claims["tid"]) == guid(tenant)
            and guid(claims.get("appid", claims.get("azp"))) == guid(client))
    return guid(claims["oid"])


def host_state(scope, stage, app, environment, identity, revisions):
    name = f"intelliman-onboarding-{stage.lower()}"
    app_id = scope + "Microsoft.App/containerApps/" + name
    env_id = scope + "Microsoft.App/managedEnvironments/intelliman-aca-" + stage.lower()
    identity_id = scope + "Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-dispatcher-" + stage.lower() + "-identity"
    p = app["properties"]
    assigned = app["identity"]["userAssignedIdentities"]
    require(app["id"].lower() == app_id.lower() and app["name"] == name and app["location"].lower() == "westus2"
            and p["environmentId"].lower() == env_id.lower() and environment["id"].lower() == env_id.lower()
            and environment["location"].lower() == "westus2" and p["workloadProfileName"] == "Consumption"
            and app["identity"]["type"] == "UserAssigned" and len(assigned) == 1
            and next(iter(assigned)).lower() == identity_id.lower() and identity["id"].lower() == identity_id.lower()
            and guid(next(iter(assigned.values()))["clientId"]) == guid(identity["properties"]["clientId"]))
    domain = environment["properties"]["defaultDomain"]
    require(isinstance(domain, str) and re.fullmatch(r"[a-z0-9-]+\.westus2\.azurecontainerapps\.io", domain))
    host = name + "." + domain
    seen, active, replicas = set(), 0, 0
    for revision in revisions:
        row_name, state = revision["name"], revision["properties"]
        require(re.fullmatch(re.escape(name) + r"--[a-z0-9-]+", row_name) and row_name not in seen
                and revision["id"].lower() == (app_id + "/revisions/" + row_name).lower()
                and type(state["active"]) is bool and type(state["replicas"]) is int and state["replicas"] >= 0)
        seen.add(row_name)
        active += int(state["active"])
        replicas += state["replicas"]
    require(active == 1)
    stopped = p["runningStatus"] == "Stopped" and replicas == 0 and p["template"]["scale"]["minReplicas"] == 0
    secrets = p["configuration"].get("secrets", [])
    require(isinstance(secrets, list))
    return {"host": host, "stopped": stopped, "replicas": replicas, "ingressConfigured": p["configuration"].get("ingress") is not None,
            "nativeSecretPresent": any(item.get("name") == "onboarding-entra-client" for item in secrets)}


def known_read(rows, principal, table_scope):
    require(isinstance(rows, list))
    for row in rows:
        if not isinstance(row, dict):
            continue
        target = row.get("scope", "").lower()
        definition = row.get("roleDefinitionId", "").split("/")[-1].lower()
        if row.get("principalId", "").lower() == principal.lower() and target and (
                table_scope.lower() == target or table_scope.lower().startswith(target.rstrip("/") + "/")):
            if definition in (TABLE_READER, TABLE_CONTRIBUTOR) and not row.get("condition"):
                return "KnownReadGrant"
    return "ReadGrantNotVerified"


def registration_status(records, host, configured_client=None):
    require(isinstance(records, list))
    if not records:
        return "NoMatchingRegistration"
    if len(records) != 1:
        return "AmbiguousRegistration"
    row = records[0]
    require(isinstance(row, dict))
    expected = "https://" + host + "/.auth/login/aad/callback"
    if configured_client and guid(row["appId"]) != guid(configured_client):
        return "ConfiguredRegistrationMismatch"
    if row.get("signInAudience") != "AzureADMyOrg" or expected not in (row.get("web", {}).get("redirectUris") or []):
        return "RegistrationNeedsExactCallback"
    return "TenantAndCallbackVerified"


def run(stage):
    scope = require_scope(stage)
    short = stage.lower()
    app_id = scope + "Microsoft.App/containerApps/intelliman-onboarding-" + short
    env_id = scope + "Microsoft.App/managedEnvironments/intelliman-aca-" + short
    identity_id = scope + "Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-dispatcher-" + short + "-identity"
    app, environment, identity = (azure.read_resource(app_id, APP_API), azure.read_resource(env_id, APP_API),
                                  azure.read_resource(identity_id, "2024-11-30"))
    observed = host_state(scope, stage, app, environment, identity, azure.get_list(app_id + "/revisions", APP_API))
    native = "UnknownOrAbsent"
    try:
        auth = azure.read_resource(app_id + "/authConfigs/current", AUTH_API)
        native = "Enabled" if auth.get("properties", {}).get("platform", {}).get("enabled") is True else "Disabled"
    except (ValueError, RuntimeError, KeyError, TypeError):
        pass
    client = os.environ.get("ONBOARDING_ENTRA_CLIENT_ID") or None
    principal = os.environ.get("ONBOARDING_OPERATOR_OBJECT_ID") or None
    if client:
        client = guid(client)
    if principal:
        principal = guid(principal)
    registration = "DirectoryReadUnavailable"
    try:
        if client:
            rows = [azure.az("ad", "app", "show", "--id", client, "--query", "{appId:appId,signInAudience:signInAudience,web:web}")]
        else:
            name = "intelliman-onboarding-" + short
            rows = azure.az("ad", "app", "list", "--filter", "displayName eq '" + name + "'",
                            "--query", "[].{appId:appId,signInAudience:signInAudience,web:web}")
        registration = registration_status(rows, observed["host"], client)
    except (ValueError, RuntimeError, KeyError, TypeError):
        pass
    deployer = None
    try:
        token = azure.az("account", "get-access-token", "--resource", "https://management.azure.com/",
                         "--subscription", os.environ["EXPECTED_SUBSCRIPTION"], "--query", "accessToken")
        deployer = object_id(token, os.environ["EXPECTED_TENANT"], os.environ["EXPECTED_CLIENT"])
    except (ValueError, RuntimeError, KeyError, TypeError):
        pass
    dispatcher = guid(identity["properties"]["principalId"])
    roles = {}
    for role, catalog, oid in (("operatorReader", "Reader", dispatcher), ("deploymentSender", "Sender", deployer),
                               ("deploymentReader", "Reader", deployer)):
        table = scope + "Microsoft.Storage/storageAccounts/intellimanstd" + short + "/tableServices/default/tables/WhatsApp" + catalog + "Onboarding"
        status = "AccessReadbackUnavailable"
        if oid:
            try:
                azure.read_resource(table, "2024-01-01")
                assignments = azure.az("role", "assignment", "list", "--scope", table, "--assignee-object-id", oid,
                    "--all", "--include-inherited", "--fill-principal-name", "false", "--fill-role-definition-name", "false")
                status = known_read(assignments, oid, table)
            except (ValueError, RuntimeError, KeyError, TypeError, AttributeError):
                pass
        roles[role] = status
    # Keep the bookmark, principals, registration IDs and other private data
    # out of the public run. Directory readback failure is unknown, not proof
    # a broad role is required. Operator-only input is a one-time setup.
    return {"environment": stage, "stopped": observed["stopped"], "replicas": observed["replicas"],
            "existingIngressConfigured": observed["ingressConfigured"], "nativeSecretPresent": observed["nativeSecretPresent"],
            "nativeAuthentication": native, "registration": registration, "operatorPrincipalConfigured": principal is not None,
            "applicationClientConfigured": client is not None, "scopedCatalogReads": roles, "resourceWrites": 0}


def main():
    require(os.environ["GITHUB_REPOSITORY"] == "niobium-nz/intelliman" and os.environ["GITHUB_REF"] == "refs/heads/main"
            and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch" and os.environ["GITHUB_RUN_ATTEMPT"] == "1"
            and os.environ["STAGE"] in ("TEST", "PROD"))
    value = json.dumps(run(os.environ["STAGE"]), sort_keys=True)
    print(value, flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
        stream.write("\n~~~json\n" + value + "\n~~~\n")


if __name__ == "__main__":
    try:
        main()
    except (KeyError, ValueError, RuntimeError, OSError, TypeError, AttributeError):
        sys.exit("STOP - exact existing operator prerequisite inventory unavailable. No change or runtime start.")
