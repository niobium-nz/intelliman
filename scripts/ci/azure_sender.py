"""IM-102 #8. First deployment of the isolated TEST sender observer. Never overwrite a running account."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import time
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

import azure_test as host
from azure_test import require

TEMPLATE = ("sender", "0055adf40ea8e260e8c9b8013f5d0e30e0d48bc9850c03b70eaf5ae88bbde78c")
SCRIPT = "bdef617cb667a78ae30bca3e9df9961755ccb012779da4f63cc51ef5acb7f983"
SERVER = "docker.io/niobiumnz/intelliman@sha256:9e75e1f1be345ee9158ae3df3867376d91ba4d8b749eb2d0c9076facb2f00f82"
VENDOR = "docker.io/devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf"
APP = "intelliman-sender-test"
RESOURCE = "Microsoft.App/containerApps/" + APP
ACCOUNT = "intellimansendtest"
FILES = "Microsoft.Storage/storageAccounts/" + ACCOUNT
SHARE = FILES + "/fileServices/default/shares/sender"
MOUNT = host.ENVIRONMENT + "/storages/im102-sender"
IDENTITY = host.hosting_ids("Dispatcher")[2]
PURPOSE = "intelliman-im102-sender"
STORAGE_API = "2024-01-01"


def identifier(value):
    parsed = UUID(value)
    require(parsed.int and str(parsed) == value.lower(), "Invalid TEST identifier.")
    return str(parsed)


def context(scope):
    env = host.read_resource(scope + host.ENVIRONMENT, host.APP_VERSION)
    props = env["properties"]
    domain = props["defaultDomain"]
    require(env["location"].lower().replace(" ", "") == host.REGION and props["provisioningState"] == "Succeeded"
            and re.fullmatch(r"[a-z0-9-]{1,63}\.westus2\.azurecontainerapps\.io", domain)
            and any(p["workloadProfileType"] == "Consumption" for p in props["workloadProfiles"]),
            "Unexpected TEST hosting environment.")
    identity = host.read_resource(scope + IDENTITY, "2024-11-30")["properties"]
    require(identifier(identity["tenantId"]) == identifier(os.environ["EXPECTED_TENANT"]), "Wrong TEST identity.")
    return APP + "." + domain, identifier(identity["clientId"])


def vacant(scope):
    occupied = host.inventory()
    require(not any((scope + item).lower() in occupied for item in (RESOURCE, FILES)),
            "Sender app or storage already exists. Inspect without overwriting it.")
    mounts = host.az("rest", "--method", "get", "--url",
                     f"https://management.azure.com{scope}{host.ENVIRONMENT}/storages?api-version={host.APP_VERSION}")
    require(not mounts.get("nextLink") and all(item["id"].lower() != (scope + MOUNT).lower()
                                              for item in mounts["value"]), "Sender mount already exists or inventory incomplete.")


def check_storage(scope):
    account = host.read_resource(scope + FILES, STORAGE_API)
    props = account["properties"]
    require(account["location"].lower().replace(" ", "") == host.REGION and account["tags"]["purpose"] == PURPOSE
            and props["provisioningState"] == "Succeeded" and account["sku"]["name"] == "Standard_LRS"
            and props["allowSharedKeyAccess"] is True and props["allowBlobPublicAccess"] is False
            and props["supportsHttpsTrafficOnly"] is True and props["minimumTlsVersion"] == "TLS1_2",
            "Unexpected sender account or security settings.")
    share = host.read_resource(scope + SHARE, STORAGE_API)["properties"]
    mount = host.read_resource(scope + MOUNT, host.APP_VERSION)["properties"]["azureFile"]
    require(share["shareQuota"] == 1 and share["enabledProtocols"] == "SMB" and mount["accountName"] == ACCOUNT
            and mount["shareName"] == "sender" and mount["accessMode"] == "ReadWrite", "Unexpected sender share.")


def check_app(item, scope, domain, identity):
    props = item["properties"]
    require(item["location"].lower().replace(" ", "") == host.REGION and item["tags"]["purpose"] == PURPOSE
            and item["identity"]["type"] == "UserAssigned"
            and [k.lower() for k in item["identity"]["userAssignedIdentities"]] == [(scope + IDENTITY).lower()]
            and props["environmentId"].lower() == (scope + host.ENVIRONMENT).lower()
            and props["provisioningState"] == "Succeeded" and props["workloadProfileName"] == "Consumption"
            and props["latestRevisionName"] and props["latestRevisionName"] == props["latestReadyRevisionName"],
            "Unexpected sender deployment, identity or revision readiness.")
    config = props["configuration"]
    ingress = config["ingress"]
    require(config["activeRevisionsMode"] == "Single" and not (config.get("dapr") or {}).get("enabled")
            and ingress["external"] is True and ingress["targetPort"] == 8080 and ingress["allowInsecure"] is False
            and ingress["fqdn"] == domain and ingress["transport"].lower() == "auto"
            and not ingress.get("additionalPortMappings") and not ingress.get("customDomains")
            and len(ingress["traffic"]) == 1 and ingress["traffic"][0].get("latestRevision") is True
            and ingress["traffic"][0]["weight"] == 100, "Unexpected sender ingress or Dapr.")
    template = props["template"]
    scale = template["scale"]
    require(scale["minReplicas"] == 0 and scale["maxReplicas"] == 1
            and not any(rule.get("custom") for rule in scale.get("rules") or [])
            and not template.get("initContainers") and len(template["containers"]) == 2,
            "Unexpected scaling or containers.")
    server, supervisor = sorted(template["containers"], key=lambda c: c["name"])
    volume, = template["volumes"]
    mounted, = supervisor["volumeMounts"]
    require(volume["name"] == mounted["volumeName"] == "sender" and volume["storageType"] == "AzureFile"
            and volume["storageName"] == "im102-sender" and mounted["mountPath"] == "/mnt/sender"
            and not mounted.get("subPath") and not server.get("volumeMounts"), "Unexpected sender volume.")
    require(supervisor["name"] == "supervisor" and supervisor["image"] == VENDOR
            and supervisor["command"] == ["/usr/local/bin/node"] and len(supervisor["args"]) == 2
            and supervisor["args"][0] == "--eval"
            and hashlib.sha256(supervisor["args"][1].encode()).hexdigest() == SCRIPT
            and len(supervisor["env"]) == 1 and supervisor["env"][0]["name"] == "INTELLIMAN_OBSERVER"
            and supervisor["env"][0]["secretRef"] == "observer" and not supervisor["env"][0].get("value"),
            "Unexpected WAHA supervisor.")
    prefix = "Intelliman__SenderSignIn__"
    values = {"Intelliman__Environment": "TEST", "Intelliman__Role": "Dispatcher",
              prefix+"ChooseDestination": "true",
              "AllowedHosts": "localhost;127.0.0.1;" + domain, prefix+"Enabled": "true", prefix+"Host": domain,
              prefix+"TenantId": os.environ["EXPECTED_TENANT"], prefix+"ManagedIdentityClientId": identity}
    refs = {prefix+"ClientId": "client", prefix+"OperatorId": "operator", prefix+"WahaKey": "observer"}
    require(server["name"] == "dispatcher" and server["image"] == SERVER and not server.get("command")
            and not server.get("args") and len(server["env"]) == len(values)+len(refs)
            and {e["name"]: e.get("value") for e in server["env"] if not e.get("secretRef")} == values
            and {e["name"]: e["secretRef"] for e in server["env"] if e.get("secretRef") and not e.get("value")} == refs,
            "Unexpected Dispatcher image or settings.")


def get(domain, path):
    # The host was obtained from the expected Azure environment. No redirects, cookies, tokens or body logging.
    conn = http.client.HTTPSConnection(domain, timeout=45)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        return response.status, response.headers, response.read(1024)
    finally:
        conn.close()


def check_https(domain, tenant, client):
    for attempt in range(10):
        try:
            status, _, _ = get(domain, "/health")
            if status == 200:
                break
            require(status in (404, 502, 503, 504), "Unexpected sender health response.")
        except (OSError, http.client.HTTPException):
            pass
        if attempt == 9:
            raise RuntimeError("Sender HTTPS health unavailable.")
        time.sleep(6)
    for path in ("", "/status", "/qr", "/groups"):
        status, headers, body = get(domain, "/operator/whatsapp/sender" + path)
        require(status == 403 and not body and "no-store" in headers.get("Cache-Control", ""),
                "Unexpected anonymous sender response.")
    status, headers, _ = get(domain, "/operator/login")
    location = urlsplit(headers.get("Location", ""))
    query = parse_qs(location.query)
    require(status == 302 and location.scheme == "https" and location.netloc == "login.microsoftonline.com"
            and location.path == f"/{tenant}/oauth2/v2.0/authorize" and query.get("client_id") == [client]
            and query.get("redirect_uri") == [f"https://{domain}/operator/signin"]
            and query.get("response_mode") == ["form_post"] and query.get("response_type") == ["code"]
            and query.get("code_challenge_method") == ["S256"] and all(query.get(k) for k in ("state", "nonce", "code_challenge")),
            "Unexpected TEST sign-in challenge.")
    print("PASS — HTTPS health, empty uncached anonymous denials and tenant-specific PKCE challenge.")
    print("Human sign-in and WhatsApp pairing are separate operator actions. No redirect followed.")


def deploy(directory, scope, validate, client, user):
    # Keep the dynamic inputs out of the uploaded model, command line and deployment outputs.
    inputs = {"clientId": {"value": client}, "operatorId": {"value": user}, "wahaKey": {"value": secrets.token_hex(32)}}
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "parameters.json"
        path.write_text(json.dumps(inputs))
        options = ["--resource-group", host.GROUP, "--name", "intelliman-test-sender", "--mode", "Incremental",
                   "--validation-level", "Provider", "--template-file", host.template(directory, TEMPLATE),
                   "--parameters", "@" + str(path)]
        result = host.az("deployment", "group", "validate", *options)
        require(not result.get("error") and not result["properties"].get("error")
                and result["properties"].get("provisioningState") in (None, "Succeeded"), "Sender validation failed.")
        if validate:
            print("PASS — ARM validation with synthetic inputs only. No deployment requested.")
            return
        vacant(scope)
        host.template(directory, TEMPLATE)
        result = host.az("deployment", "group", "create", *options)
        require(result["properties"]["provisioningState"] == "Succeeded", "Sender deployment failed.")


def run(operation, directory):
    require(operation in ("validate-sender", "provision-sender", "check-sender") and os.environ["ATTEMPT"] == "1",
            "Expected a fresh TEST sender operation.")
    validate = operation == "validate-sender"
    flag = os.environ["CLIENT_PRESENT"]
    require(flag in ("true", "false"), "Invalid client presence flag.")
    print("TEST web client setting — " + ("available." if flag == "true" else "unavailable."))
    client = str(uuid4()) if validate else identifier(os.environ.pop("WEB_CLIENT"))
    user = identifier(os.environ.pop("SELECTED_OPERATOR")) if operation == "provision-sender" else str(uuid4())
    deployment = identifier(os.environ.pop("DEPLOYMENT_CLIENT"))
    tenant = identifier(os.environ["EXPECTED_TENANT"])
    host.template(directory, TEMPLATE)
    scope = host.checked_scope()
    domain, identity = context(scope)
    require(len({client, user, deployment, tenant, identity}) == 5, "Expected independent TEST identities.")
    if operation != "check-sender":
        vacant(scope)
        deploy(directory, scope, validate, client, user)
    if not validate:
        check_storage(scope)
        item = host.read_resource(scope + RESOURCE, host.APP_VERSION)
        check_app(item, scope, domain, identity)
        print("PASS — dedicated sender storage, digest-pinned TEST containers and C# ingress only.")
        check_https(domain, tenant, client)


if __name__ == "__main__":
    try:
        run(sys.argv[1], Path(sys.argv[2]))
    except (KeyError, TypeError, ValueError, OSError, IndexError, subprocess.TimeoutExpired, http.client.HTTPException) as exc:
        sys.exit(f"Missing or invalid input or Azure response ({type(exc).__name__}).")
    except RuntimeError as exc:
        sys.exit(str(exc))
