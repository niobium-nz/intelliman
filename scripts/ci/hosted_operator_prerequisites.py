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
from types import SimpleNamespace

import azure_test as azure
from azure_onboarding_window import require_scope
from hosted_operator_policy import (APP_API, AUTH_API, PERMANENT_HOSTS, canonical_host, guid,
                                    operator_ids, same_name, selected_host, westus2)

TABLE_READER = "76199698-9eea-4c19-bc75-cec21354c6b6"
TABLE_CONTRIBUTOR = "0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3"


class PrerequisiteFailure(ValueError):
    pass


def require(condition, reason="UnexpectedMetadata"):
    if not condition:
        raise PrerequisiteFailure(reason)


def read_step(name, operation):
    try:
        return operation()
    except (ValueError, RuntimeError, KeyError, TypeError, AttributeError, OSError) as error:
        # Name comes from a fixed operation label, not a provider payload.
        raise PrerequisiteFailure(name) from error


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
    require(app["id"].lower() == app_id.lower() and same_name(app["name"], name) and westus2(app["location"]),
            "OperatorScopeMismatch")
    require(p["environmentId"].lower() == env_id.lower() and environment["id"].lower() == env_id.lower()
            and westus2(environment["location"]) and p["workloadProfileName"] == "Consumption",
            "OperatorEnvironmentMismatch")
    require(app["identity"]["type"] == "UserAssigned" and len(assigned) == 1
            and next(iter(assigned)).lower() == identity_id.lower() and identity["id"].lower() == identity_id.lower()
            and guid(next(iter(assigned.values()))["clientId"]) == guid(identity["properties"]["clientId"]),
            "OperatorManagedIdentityMismatch")
    domain = environment["properties"]["defaultDomain"]
    require(isinstance(domain, str) and re.fullmatch(r"[a-z0-9-]+\.westus2\.azurecontainerapps\.io", domain),
            "ManagedEnvironmentDomainUnverified")
    host = name + "." + domain
    seen, active, replicas = set(), 0, 0
    for revision in revisions:
        row_name, state = revision["name"], revision["properties"]
        require(re.fullmatch(re.escape(name) + r"--[a-z0-9-]+", row_name) and row_name not in seen
                and revision["id"].lower() == (app_id + "/revisions/" + row_name).lower()
                and type(state["active"]) is bool and type(state["replicas"]) is int and state["replicas"] >= 0,
                "RevisionMetadataUnverified")
        seen.add(row_name)
        active += int(state["active"])
        replicas += state["replicas"]
    # This is an inventory, not install admission. Report observed counts
    # instead of declaring an otherwise readable stopped app unavailable.
    stopped = p["runningStatus"] == "Stopped" and replicas == 0 and p["template"]["scale"]["minReplicas"] == 0
    secrets = p["configuration"].get("secrets", [])
    return {"host": host, "stopped": stopped, "replicas": replicas, "activeRevisions": active, "ingressConfigured": p["configuration"].get("ingress") is not None,
            "nativeSecretPresent": isinstance(secrets, list) and any(isinstance(item, dict)
                and item.get("name") == "onboarding-entra-client" for item in secrets)}


def scoped_auth_properties(auth, app_id):
    if (isinstance(auth, dict) and isinstance(auth.get("id"), str)
            and auth["id"].lower() == (app_id + "/authConfigs/current").lower()
            and isinstance(auth.get("properties"), dict)):
        return auth["properties"]
    return None


def install_admission_metadata(app, auth, observed, environment_id, stage, configured_stable_host):
    """Classify only existing metadata against the actual installer predicates.

    No values, secret names, provider payload, hostnames, or identifiers are
    returned. This is diagnostic evidence, not installation authorization.
    """
    cfg=app["properties"]["configuration"]
    entries=cfg.get("secrets")
    shape=isinstance(entries,list) and all(isinstance(x,dict) and isinstance(x.get("name"),str) for x in entries)
    names={x["name"] for x in entries} if shape else set()
    unique=shape and len(names)==len(entries)
    default_host=observed["host"]
    old_alias = PERMANENT_HOSTS[stage]
    # At the present legacy -> common migration boundary the installed and
    # target selection must match. Reuse the actual TLS host selection routine,
    # with only its three relevant verified metadata fields.
    expected=SimpleNamespace(valid_host=re.compile(re.escape("intelliman-onboarding-"+stage.lower())+
                            r"\.[a-z0-9-]+\.westus2\.azurecontainerapps\.io"),
                            stable_host=old_alias, environment_id=environment_id)
    configured = canonical_host(configured_stable_host) and not expected.valid_host.fullmatch(configured_stable_host)
    current=cfg.get("ingress")
    ingress_scope = (isinstance(current, dict) and current.get("fqdn") == default_host
                     and current.get("external") is True and current.get("targetPort") == 8080
                     and current.get("allowInsecure") is False
                     and current.get("additionalPortMappings") in (None, []))
    selected = "Absent" if current is None else "Unverified"
    host = None
    if ingress_scope:
        try:
            host=selected_host(current, expected)
            if configured:
                target=SimpleNamespace(valid_host=expected.valid_host,stable_host=configured_stable_host,
                                       environment_id=environment_id)
                same_selection=selected_host(current,target)==host
            else:
                same_selection=False
            if host==default_host:
                selected="Default"
            elif host==old_alias:
                selected="Stable"
        except (ValueError, TypeError, AttributeError, KeyError):
            host = None
            same_selection = False
    else:
        same_selection=False
    redirects = "Unverified"
    auth_properties = scoped_auth_properties(auth, app["id"])
    auth_scope = auth_properties is not None
    if auth_scope:
        login = auth_properties.get("login")
        if isinstance(login,dict):
            actual=login.get("allowedExternalRedirectUrls")
            if actual in (None,[]):
                redirects="Absent"
            elif host is not None and actual==["https://"+host]:
                redirects="ExactSelectedCanonical"
            elif host is None:
                redirects = "Unverified"
            elif actual in (["https://"+default_host],["https://"+old_alias]):
                redirects = "OtherSameEnvironmentOrigin"
            else:
                redirects="OtherOrMalformed"
    return {"secretReferenceShapeVerified":shape,"secretReferenceNamesUnique":unique,
            "operatorRuntimeReferencesPresent":shape and {"onboarding-operator","onboarding-runtime"}<=names,
            "nativeClientReferencePresent":shape and "onboarding-entra-client" in names,
            "configuredStableHostValid":configured,
            "configuredStableHostMatchesLegacy":configured and configured_stable_host == old_alias,
            "establishedIngressScopeAndShapeVerified": ingress_scope,
            "nativeAuthResourceScopeVerified": auth_scope,
            "legacyAndConfiguredSelectionMatch":same_selection,"selectedIngressHost":selected,
            "nativeRedirectClassification":redirects}


def scoped_role_assignments(table, principal, read=None):
    # Azure CLI rejects --all together with an explicit resource scope.
    # --include-inherited on the exact scope retains parent-scope grants.
    read = azure.az if read is None else read
    return read("role", "assignment", "list", "--scope", table, "--assignee-object-id", guid(principal),
                "--include-inherited", "--fill-principal-name", "false", "--fill-role-definition-name", "false")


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
    account = read_step("AzureAccountReadUnavailable", lambda: azure.az("account", "show"))
    account_user = account.get("user") or {}
    print(json.dumps({"phase": "DeploymentIdentityRead",
        "azureCloud": account.get("environmentName") == "AzureCloud",
        "enabled": account.get("state") == "Enabled",
        "expectedTenant": str(account.get("tenantId", "")).lower() == os.environ["EXPECTED_TENANT"].lower(),
        "expectedSubscription": str(account.get("id", "")).lower() == os.environ["EXPECTED_SUBSCRIPTION"].lower(),
        "servicePrincipal": account_user.get("type") == "servicePrincipal",
        "expectedClient": str(account_user.get("name", "")).lower() == os.environ["EXPECTED_CLIENT"].lower()
    }, sort_keys=True), flush=True)
    scope = read_step("DeploymentIdentityScopeUnverified", lambda: require_scope(stage))
    require(scope.endswith("/providers/"), "DeploymentResourceScopeUnverified")
    short = stage.lower()
    app_id = scope + "Microsoft.App/containerApps/intelliman-onboarding-" + short
    env_id = scope + "Microsoft.App/managedEnvironments/intelliman-aca-" + short
    identity_id = scope + "Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-dispatcher-" + short + "-identity"
    app = read_step("OperatorAppReadUnavailable", lambda: azure.read_resource(app_id, APP_API))
    environment = read_step("ManagedEnvironmentReadUnavailable", lambda: azure.read_resource(env_id, APP_API))
    identity = read_step("ManagedIdentityReadUnavailable", lambda: azure.read_resource(identity_id, "2024-11-30"))
    revisions = read_step("OperatorRevisionListUnavailable", lambda: azure.get_list(app_id + "/revisions", APP_API))
    # A small diagnostic of only safe state/counts and field existence.
    # It makes a real SDK/API shape mismatch distinguishable from denied
    # access without exposing principal, hostname, app ID or private values.
    p = app.get("properties") or {}
    identity_fields = (app.get("identity") or {}).get("userAssignedIdentities")
    print(json.dumps({"phase": "OperatorMetadataRead",
        "powerKnown": p.get("runningStatus") in ("Stopped", "Running", "Progressing"),
        "isStopped": p.get("runningStatus") == "Stopped",
        "appIdMatches": str(app.get("id", "")).lower() == app_id.lower(),
        "appNameMatches": same_name(app.get("name"), "intelliman-onboarding-" + short),
        "appRegionMatches": westus2(app.get("location")),
        "environmentRegionMatches": westus2(environment.get("location")),
        "hasEnvironmentId": isinstance(p.get("environmentId"), str),
        "consumption": p.get("workloadProfileName") == "Consumption",
        "hasManagedDomain": isinstance((environment.get("properties") or {}).get("defaultDomain"), str),
        "assignedIdentityCount": len(identity_fields) if isinstance(identity_fields, dict) else None,
        "revisionCount": len(revisions) if isinstance(revisions, list) else None,
        "activeRevisionCount": sum(item.get("properties", {}).get("active") is True for item in revisions) if isinstance(revisions, list) else None,
        "revisionReplicasKnown": isinstance(revisions, list) and all(type(item.get("properties", {}).get("replicas")) is int for item in revisions)
    }, sort_keys=True), flush=True)
    try:
        observed = host_state(scope, stage, app, environment, identity, revisions)
    except PrerequisiteFailure:
        raise
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise PrerequisiteFailure("UnexpectedOperatorMetadataShape") from error
    native = "UnknownOrAbsent"
    auth = None
    try:
        auth = azure.read_resource(app_id + "/authConfigs/current", AUTH_API)
        auth_properties = scoped_auth_properties(auth, app_id)
        platform = auth_properties.get("platform") if auth_properties is not None else None
        if isinstance(platform, dict) and type(platform.get("enabled")) is bool:
            native = "Enabled" if platform["enabled"] else "Disabled"
    except (ValueError, RuntimeError, KeyError, TypeError, AttributeError):
        pass
    client = os.environ.get("ONBOARDING_ENTRA_CLIENT_ID") or None
    principals = os.environ.get("ONBOARDING_OPERATOR_OBJECT_IDS") or None
    if client:
        client = guid(client)
    if principals:
        principals = operator_ids(principals)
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
                assignments = scoped_role_assignments(table, oid)
                status = known_read(assignments, oid, table)
            except (ValueError, RuntimeError, KeyError, TypeError, AttributeError):
                pass
        roles[role] = status
    # Keep the bookmark, principals, registration IDs and other private data
    # out of the public run. Directory readback failure is unknown, not proof
    # a broad role is required. Operator-only input is a one-time setup.
    return {"environment": stage, "stopped": observed["stopped"], "replicas": observed["replicas"], "activeRevisions": observed["activeRevisions"],
            "existingIngressConfigured": observed["ingressConfigured"], "nativeSecretPresent": observed["nativeSecretPresent"],
            "nativeAuthentication": native, "registration": registration, "operatorPrincipalConfigured": principals is not None,
            "installAdmissionMetadata": install_admission_metadata(app,auth,observed,env_id,stage,
                os.environ.get("ONBOARDING_STABLE_HOSTNAME")),
            "configuredOperatorCount": len(principals) if principals else 0,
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
    except PrerequisiteFailure as error:
        sys.exit("STOP - " + str(error) + ". No change or runtime start.")
    except (KeyError, ValueError, RuntimeError, OSError, TypeError, AttributeError):
        sys.exit("STOP - unexpected prerequisite report metadata shape. No change or runtime start.")
