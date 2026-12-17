"""IM-102 #8. Provision, observe or refresh the isolated TEST sender without copying session data."""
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

TEMPLATE = ("sender", "ca1510463a25a16daa9f4ca43bc340413035b757792e1fd8983831f2bd659ab5")
SCRIPT = "2d59f1b0f88619d8da9b85ca06c3d6e8c3708eb62a6e6a1ce589ecd52ed3a98b"
# The live pairing revision from #74 remains valid for inspection until the next controlled upgrade.
PREVIOUS_SCRIPT = "d168e601809f6f332126a8ce4734a86245374ebb4e04a21ce87ff52afeea915f"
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


def check_app(item, scope, domain, identity, *, allowed_scripts=None):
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
            and hashlib.sha256(supervisor["args"][1].encode()).hexdigest() in (allowed_scripts or (SCRIPT,))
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


def replica_state(scope, domain, identity, *, before_refresh=False):
    # Inspection can identify either reviewed revision, including after an uncertain update.
    allowed = (PREVIOUS_SCRIPT,) if before_refresh else (SCRIPT, PREVIOUS_SCRIPT)
    app_path = scope + RESOURCE
    revisions = app_path + "/revisions"

    def snapshot():
        app = host.read_resource(app_path, host.APP_VERSION)
        check_app(app, scope, domain, identity, allowed_scripts=allowed)
        props = app["properties"]
        name = props["latestReadyRevisionName"]
        require(props.get("runningStatus") == "Running" and re.fullmatch(re.escape(APP) + r"--[a-z0-9-]+", name),
                "Expected a running TEST sender with a ready revision.")
        rows = host.get_list(revisions)
        require(all(type(row["properties"].get("active")) is bool for row in rows),
                "Unknown sender revision state.")
        for row in rows:
            if not row["properties"]["active"]:
                remaining = row["properties"].get("replicas")
                require(type(remaining) is int and remaining == 0, "Cannot rule out a draining sender revision.")
        active = [row for row in rows if row["properties"]["active"]]
        require(len(active) == 1 and active[0]["name"] == name
                and active[0]["id"].lower() == (revisions + "/" + name).lower(),
                "Expected only the ready TEST sender revision to be active.")
        count = active[0]["properties"]["replicas"]
        require(type(count) is int and count in (0, 1), "Unexpected sender replica count.")
        return name, count, app

    name, count, first = snapshot()
    path = revisions + "/" + name + "/replicas"
    replicas = host.get_list(path)
    require(len(replicas) == count and all(
        re.fullmatch(re.escape(name) + r"-[a-z0-9-]+", row["name"])
        and row["id"].lower() == (path + "/" + row["name"]).lower() for row in replicas),
        "Sender replica inventory and revision disagree. Check again after scaling settles.")
    last_name, last_count, last = snapshot()
    require((name, count) == (last_name, last_count) and
            first["properties"]["template"] == last["properties"]["template"],
            "Sender revision, configuration or count changed during inspection.")
    return last, count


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


def refresh(scope, domain, identity, directory):
    """One transition from the prior pinned observer. Keep all secrets, storage and ingress in place."""
    template = json.loads(Path(host.template(directory, TEMPLATE)).read_bytes())
    script = template["variables"]["script"]
    require(hashlib.sha256(script.encode()).hexdigest() == SCRIPT, "Unexpected exported supervisor.")
    item, count = replica_state(scope, domain, identity, before_refresh=True)
    require(count == 0, "Sender is active. Close the operator page and wait for zero. No update requested.")
    old = item["properties"]["latestReadyRevisionName"]
    # ARM merge-patch replaces the containers array. Change only the checked supervisor's script.
    containers = item["properties"]["template"]["containers"]
    supervisor, = [c for c in containers if c["name"] == "supervisor"]
    supervisor["args"][1] = script
    path = scope + RESOURCE
    with tempfile.TemporaryDirectory() as folder:
        body = Path(folder) / "patch.json"
        body.write_text(json.dumps({"properties": {"template": {"containers": containers}}}))
        command = ["az", "rest", "--method", "patch", "--url",
                   f"https://management.azure.com{path}?api-version={host.APP_VERSION}",
                   "--body", "@" + str(body), "--headers", "Content-Type=application/json"]
        if item.get("etag"):
            command.append("If-Match=" + item["etag"])
        try:
            result = subprocess.run([*command, "--only-show-errors", "--output", "none"], timeout=120,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (subprocess.TimeoutExpired, OSError):
            raise RuntimeError("Uncertain sender update. Inspect before any further write.") from None
        require(result.returncode == 0, "Sender patch failed. Inspect before any further write.")
    for _ in range(60):
        time.sleep(5)
        updated = host.read_resource(path, host.APP_VERSION)
        props = updated["properties"]
        require(props["provisioningState"] not in ("Failed", "Canceled"), "Sender revision failed. Inspect TEST.")
        if (props["provisioningState"] == "Succeeded" and props.get("latestReadyRevisionName")
                and props["latestReadyRevisionName"] != old
                and props["latestReadyRevisionName"] == props["latestRevisionName"]):
            check_app(updated, scope, domain, identity)
            print("PASS — observed zero before the update and verified a new TEST supervisor revision.")
            return
    raise RuntimeError("Sender update not confirmed. Inspect TEST without replaying the patch.")


def run(operation, directory):
    require(operation in ("validate-sender", "provision-sender", "refresh-sender", "check-sender")
            and os.environ["ATTEMPT"] == "1",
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
    if operation == "refresh-sender":
        check_storage(scope)
        refresh(scope, domain, identity, directory)
    elif operation != "check-sender":
        vacant(scope)
        deploy(directory, scope, validate, client, user)
    if not validate:
        check_storage(scope)
        item = host.read_resource(scope + RESOURCE, host.APP_VERSION)
        # Only a read-only check can accept either version. A write must produce the new one.
        allowed = (PREVIOUS_SCRIPT, SCRIPT) if operation == "check-sender" else (SCRIPT,)
        check_app(item, scope, domain, identity, allowed_scripts=allowed)
        print("PASS — dedicated sender storage, digest-pinned TEST containers and C# ingress only.")
        check_https(domain, tenant, client)


if __name__ == "__main__":
    try:
        run(sys.argv[1], Path(sys.argv[2]))
    except (KeyError, TypeError, ValueError, OSError, IndexError, subprocess.TimeoutExpired, http.client.HTTPException) as exc:
        sys.exit(f"Missing or invalid input or Azure response ({type(exc).__name__}).")
    except RuntimeError as exc:
        sys.exit(str(exc))
