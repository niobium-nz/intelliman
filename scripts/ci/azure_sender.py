"""IM-102 #8 and IM-103 #9. Manage the isolated TEST sender without sign-in or submission."""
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

TEMPLATE = ("sender", "bb35f43d4569826e2a6fbce754f8eb13cef73edda9398b85ee563873c2119001")
SELECTION_SCRIPT = "cec22d95444336b8a3f76419639d994e92fa150aff511389c39b890e5abae092"
SELECTION_OPERATIONS = ("prepare-selection-sender", "check-selection-sender", "retire-selection-sender")
SCRIPT = "794267d16749574578a8d2f7a4fe8ff5647a7e423682ed2e681ddc14a4ddaf51"
ADAPTER_SCRIPT = "c2be2ac368a22eaa80a68329f90b94fafb4803b3ef5d859de80214d880027353"
ADAPTER_SERVER = "docker.io/niobiumnz/intelliman@sha256:86f1c1887234d00dd6ab18b5becff79272e93a3224194eba9ed6945845501985"
TRIAL_SCRIPT = "bae618f4b240ebc4f9c848f9d1a75d74eaa7d261fd8b91d30b96781f55cee922"
# Accept the deployed #79 pair only for observation and retirement.
LEGACY_TRIAL_SCRIPT = "284393649f9f65600629dea51eba18e250213bf17d68cc227b1964f2e5dc5ccc"
TRIAL_SERVER = "docker.io/niobiumnz/intelliman@sha256:39ca94b3c292e214df39c43c7753fbcbe72aac45e5b7f593e9c79a5e7555cd47"
DIRECT_SCRIPT = "1fe72099298671cf42a203b028b1280640c58c054143b098fbc7bf7468575bd9"
CONSENT_SCRIPT = "758ed1fb4c446f97ad186111f03af5d26c434438ad8e61551e0429055cfc5952"
QUEUE_SERVER = "docker.io/niobiumnz/intelliman@sha256:46aa10ca41d6f68a214e63b65e612ddc0bd650ddd78f5e0ed373e938869f5f31"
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


class SenderScalePending(RuntimeError):
    """A valid revision is still handing off replicas during a known TEST transition."""


def selection_image():
    value = json.loads(Path(__file__).with_name("direct-release.json").read_bytes())["image"]
    require(re.fullmatch(r"docker\.io/niobiumnz/intelliman@sha256:[0-9a-f]{64}", value), "Missing TEST release.")
    return value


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


def queue_id(value):
    pattern = r"[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}"
    require(isinstance(value, str) and re.fullmatch(pattern, value), "Expected the exact public TEST queue UUID.")
    return value


def consent_run(supervisor):
    entries = [e for e in supervisor["env"] if e["name"] == "INTELLIMAN_QUEUE_RUN"]
    require(len(entries) == 1 and not entries[0].get("secretRef"), "Unexpected TEST queue run reference.")
    return queue_id(entries[0].get("value"))


def check_network(config, scale, scope, domain, *, direct, detached):
    ingress = config.get("ingress")
    dapr = config.get("dapr") or {}
    rules = scale.get("rules") or []
    require(config["activeRevisionsMode"] == "Single" and scale["minReplicas"] == 0 and scale["maxReplicas"] == 1,
            "Unexpected scaling or revision mode.")
    if direct:
        require(not detached and ingress is None and dapr.get("enabled") is True and dapr["appId"] == APP
                and dapr["appPort"] == 8080 and dapr["appProtocol"] == "http"
                and len(rules) == 1 and rules[0].get("name") == "queue", "Unexpected paired worker network.")
        custom = rules[0]["custom"]
        require(custom["type"] == "azure-servicebus" and custom["identity"].lower() == (scope + IDENTITY).lower()
                and not custom.get("auth") and custom.get("metadata") == {
                    "queueName": host.QUEUES[0], "namespace": "intelliman-sb-test", "messageCount": "1"},
                "Unexpected paired queue scaler.")
        return
    require(not dapr.get("enabled"), "Unexpected sender ingress or Dapr.")
    if detached:
        require(ingress is None and scale.get("rules") in (None, []),
                "Expected a detached TEST intermediate without ingress or scale rules.")
        return
    # TestSender.bicep uses only implicit HTTP scaling while attached. Check both
    # the desired template and the live revision before any network transition.
    require(scale.get("rules") in (None, []), "Unexpected scale rule on the attached TEST sender.")
    require(ingress and ingress["external"] is True and ingress["targetPort"] == 8080 and ingress["allowInsecure"] is False
            and ingress["fqdn"] == domain and ingress["transport"].lower() == "auto"
            and not ingress.get("additionalPortMappings") and not ingress.get("customDomains")
            and ingress.get("ipSecurityRestrictions") in (None, [])
            and ingress.get("clientCertificateMode") in (None, "ignore", "Ignore")
            and not ingress.get("corsPolicy") and not ingress.get("exposedPort")
            and (ingress.get("stickySessions") or {}).get("affinity") in (None, "none", "None")
            and len(ingress["traffic"]) == 1 and ingress["traffic"][0].get("latestRevision") is True
            and not ingress["traffic"][0].get("label")
            and ingress["traffic"][0]["weight"] == 100, "Unexpected sender ingress or Dapr.")


def check_sender_volume(template, *, storage_name="im102-sender"):
    require(not template.get("initContainers") and len(template["containers"]) == 2, "Unexpected scaling or containers.")
    server, supervisor = sorted(template["containers"], key=lambda c: c["name"])
    volume, = template["volumes"]
    mounted, = supervisor["volumeMounts"]
    require(server["name"] == "dispatcher" and supervisor["name"] == "supervisor"
            and volume["name"] == mounted["volumeName"] == "sender" and volume["storageType"] == "AzureFile"
            and volume["storageName"] == storage_name and mounted["mountPath"] == "/mnt/sender"
            and not mounted.get("subPath") and not server.get("volumeMounts"), "Unexpected sender volume.")
    return server, supervisor


def check_app(item, scope, domain, identity, *, allowed_scripts=None, expected_run=None, detached=False):
    props = item["properties"]
    require(item["location"].lower().replace(" ", "") == host.REGION and item["tags"]["purpose"] == PURPOSE
            and item["identity"]["type"] == "UserAssigned"
            and [k.lower() for k in item["identity"]["userAssignedIdentities"]] == [(scope + IDENTITY).lower()]
            and props["environmentId"].lower() == (scope + host.ENVIRONMENT).lower()
            and props["provisioningState"] == "Succeeded" and props["workloadProfileName"] == "Consumption"
            and props["latestRevisionName"] and props["latestRevisionName"] == props["latestReadyRevisionName"],
            "Unexpected sender deployment, identity or revision readiness.")
    template = props["template"]
    server, supervisor = check_sender_volume(template)
    require(supervisor["name"] == "supervisor" and supervisor["image"] == VENDOR
            and supervisor["command"] == ["/usr/local/bin/node"] and len(supervisor["args"]) == 2
            and supervisor["args"][0] == "--eval", "Unexpected WAHA supervisor.")
    revision = hashlib.sha256(supervisor["args"][1].encode()).hexdigest()
    require(revision in (allowed_scripts or (SCRIPT,)), "Unexpected WAHA supervisor script.")
    selection = revision == SELECTION_SCRIPT
    adapter = revision == ADAPTER_SCRIPT
    trial = revision in (TRIAL_SCRIPT, LEGACY_TRIAL_SCRIPT)
    direct = revision == DIRECT_SCRIPT
    consent = revision == CONSENT_SCRIPT
    require(not direct or expected_run is not None, "The paired worker requires an explicit TEST run.")
    check_network(props["configuration"], template["scale"], scope, domain, direct=direct, detached=detached)
    private = [e for e in supervisor["env"] if e["name"] == "INTELLIMAN_OBSERVER"]
    require(len(supervisor["env"]) == (2 if consent or direct else 1) and len(private) == 1
            and private[0].get("secretRef") == "observer" and not private[0].get("value"),
            "Unexpected WAHA supervisor.")
    run_id = consent_run(supervisor) if consent or direct else None
    require(expected_run is None or run_id == expected_run, "The active TEST queue run differs.")
    prefix = "Intelliman__SenderSignIn__"
    values = {"Intelliman__Environment": "TEST", "Intelliman__Role": "Dispatcher",
              "AllowedHosts": "localhost;127.0.0.1;" + domain, prefix+"Enabled": "true", prefix+"Host": domain,
              prefix+"TenantId": os.environ["EXPECTED_TENANT"], prefix+"ManagedIdentityClientId": identity}
    if consent:
        values[prefix+"QueueTrialRunId"] = run_id
    elif selection:
        values[prefix+"SelectionTransfer"] = "true"
    elif adapter:
        values[prefix+"AdapterTrial"] = "true"
    else:
        values[prefix+("DeliveryTrial" if trial else "ChooseDestination")] = "true"
    refs = {prefix+"ClientId": "client", prefix+"OperatorId": "operator", prefix+"WahaKey": "observer"}
    if direct:
        values = {"Intelliman__Environment": "TEST", "Intelliman__Role": "Dispatcher",
                  "Intelliman__DirectProbe__RunId": run_id}
        refs = {"Intelliman__DirectProbe__Key": "observer"}
    image = (selection_image() if selection else QUEUE_SERVER if consent or direct else
             ADAPTER_SERVER if adapter else TRIAL_SERVER if trial else SERVER)
    require(server["name"] == "dispatcher" and server["image"] == image
            and not server.get("command")
            and not server.get("args") and len(server["env"]) == len(values)+len(refs)
            and {e["name"]: e.get("value") for e in server["env"] if not e.get("secretRef")} == values
            and {e["name"]: e["secretRef"] for e in server["env"] if e.get("secretRef") and not e.get("value")} == refs,
            "Unexpected Dispatcher image or settings.")
    return trial or adapter


def replica_state(scope, domain, identity, *, allowed_scripts=None, expected_run=None, detached=False, stopped=False):
    # Read-only inspection can identify any reviewed revision, including after an uncertain update.
    allowed = allowed_scripts or (SCRIPT, PREVIOUS_SCRIPT, TRIAL_SCRIPT, LEGACY_TRIAL_SCRIPT, ADAPTER_SCRIPT, CONSENT_SCRIPT)
    app_path = scope + RESOURCE
    revisions = app_path + "/revisions"

    def snapshot():
        app = host.read_resource(app_path, host.APP_VERSION)
        check_app(app, scope, domain, identity, allowed_scripts=allowed, expected_run=expected_run, detached=detached)
        props = app["properties"]
        name = props["latestReadyRevisionName"]
        require(props.get("runningStatus") == ("Stopped" if stopped else "Running")
                and re.fullmatch(re.escape(APP) + r"--[a-z0-9-]+", name),
                "Unexpected TEST sender power or revision state.")
        rows = host.get_list(revisions)
        require(all(type(row["properties"].get("active")) is bool for row in rows),
                "Unknown sender revision state.")
        for row in rows:
            if not row["properties"]["active"]:
                remaining = row["properties"].get("replicas")
                require(type(remaining) is int and remaining >= 0, "Cannot rule out a draining sender revision.")
                if remaining:
                    raise SenderScalePending("Cannot rule out a draining sender revision.")
        ready = [row for row in rows if row["name"] == name]
        require(len(ready) == 1 and ready[0]["id"].lower() == (revisions + "/" + name).lower()
                and (stopped or ready[0]["properties"]["active"]),
                "Expected only the ready TEST sender revision to be active.")
        if any(row["name"] != name and row["properties"]["active"] for row in rows):
            raise SenderScalePending("Expected only the ready TEST sender revision to be active.")
        count = ready[0]["properties"]["replicas"]
        require(type(count) is int and count in (0, 1) and (not stopped or count == 0),
                "Unexpected sender replica count.")
        return name, count, app

    name, count, first = snapshot()
    path = revisions + "/" + name + "/replicas"
    replicas = host.get_list(path)
    require(len(replicas) <= 1 and all(re.fullmatch(re.escape(name) + r"-[a-z0-9-]+", row["name"])
            and row["id"].lower() == (path + "/" + row["name"]).lower() for row in replicas),
            "Unexpected TEST sender replica inventory.")
    if len(replicas) != count:
        raise SenderScalePending("Sender replica inventory and revision disagree. Check again after scaling settles.")
    last_name, last_count, last = snapshot()
    require(name == last_name and first["properties"]["template"] == last["properties"]["template"],
            "Sender revision or configuration changed during inspection.")
    if count != last_count:
        raise SenderScalePending("Sender replica count changed during inspection.")
    return last, count


def selection_zero(scope, domain, identity, expected, *, after_update):
    # A new ready revision can appear before Azure deactivates the old revision and scales to zero.
    # Re-read only after our own confirmed update. Unrecognized state still fails immediately.
    deadline = time.monotonic() + 360
    while True:
        try:
            _, count = replica_state(scope, domain, identity, allowed_scripts=(expected,))
        except SenderScalePending:
            if not after_update:
                raise
        else:
            if count == 0:
                return
        remaining = deadline - time.monotonic()
        require(after_update and remaining > 0,
                "The TEST sender is not at zero. Check again after scaling; do not repeat the update.")
        time.sleep(min(10, remaining))


def get(domain, path, *, post=False):
    # The host was obtained from the expected Azure environment. No redirects, cookies, tokens or body logging.
    conn = http.client.HTTPSConnection(domain, timeout=45)
    try:
        if post:
            conn.request("POST", path, b"{}", {"Content-Type": "application/json"})
        else:
            conn.request("GET", path)
        response = conn.getresponse()
        return response.status, response.headers, response.read(1024)
    finally:
        conn.close()


def check_https(domain, tenant, client, *, trial=False, consent=False):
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
    posts = ("/preview", "/authorize", "/deliver") if consent else ("/preview", "/deliver") if trial else ()
    for path in ("", "/status", "/qr", "/groups", *posts):
        status, headers, body = get(domain, "/operator/whatsapp/sender" + path, post=path in posts)
        absent = ((trial or consent) and path == "/groups") or (consent and path == "/deliver")
        expected = 404 if absent else 403
        require(status == expected and not body and "no-store" in headers.get("Cache-Control", ""),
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
    print("No redirect followed. Human sign-in and delivery require separate operator actions.")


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


def patch_app(scope, item, properties):
    """Issue one bounded patch. Never replay an uncertain response."""
    path = scope + RESOURCE
    with tempfile.TemporaryDirectory() as folder:
        body = Path(folder) / "patch.json"
        body.write_text(json.dumps({"properties": properties}))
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


def transitions():
    # Allowed source hashes, source setting, and the pinned AppHost target tuple.
    observer = (SCRIPT, "script", "server", "ChooseDestination")
    delivery = (TRIAL_SCRIPT, "trialScript", "trialServer", "DeliveryTrial")
    adapter = (ADAPTER_SCRIPT, "adapterScript", "adapterServer", "AdapterTrial")
    approval = (CONSENT_SCRIPT, "consentScript", "queueServer", "QueueTrialRunId")
    selection = (SELECTION_SCRIPT, "selectionScript", None, "SelectionTransfer")
    return {
        "refresh-sender": ((PREVIOUS_SCRIPT,), "ChooseDestination", observer),
        "trial-sender": ((PREVIOUS_SCRIPT,), "ChooseDestination", delivery),
        "retire-trial-sender": ((TRIAL_SCRIPT, LEGACY_TRIAL_SCRIPT), "DeliveryTrial", observer),
        "prepare-adapter-sender": ((SCRIPT,), "ChooseDestination", adapter),
        "retire-adapter-sender": ((ADAPTER_SCRIPT,), "AdapterTrial", observer),
        "prepare-queue-sender": ((SCRIPT,), "ChooseDestination", approval),
        "retire-queue-sender": ((CONSENT_SCRIPT,), "QueueTrialRunId", observer),
        "prepare-selection-sender": ((SCRIPT,), "ChooseDestination", selection),
        "retire-selection-sender": ((SELECTION_SCRIPT,), "SelectionTransfer", observer),
    }


def refresh(scope, domain, identity, directory, operation, run_id=None):
    """At observed zero update only the two containers. Keep storage, secrets and ingress in place."""
    sources, before, (target, script_name, image_name, after) = transitions()[operation]
    variables = json.loads(Path(host.template(directory, TEMPLATE)).read_bytes())["variables"]
    script = variables[script_name]
    require(hashlib.sha256(script.encode()).hexdigest() == target, "Unexpected exported supervisor.")
    item, count = replica_state(scope, domain, identity, allowed_scripts=sources, expected_run=run_id)
    require(count == 0, "Sender is active. Close the operator page and wait for zero. No update requested.")
    old = item["properties"]["latestReadyRevisionName"]
    containers = item["properties"]["template"]["containers"]
    server, supervisor = sorted(containers, key=lambda c: c["name"])
    supervisor["args"][1] = script
    if target == SELECTION_SCRIPT:
        image = selection_image()
        require(os.environ.get("CHECKED_IMAGE") == image, "The selection image was not verified for this run.")
        server["image"] = image
    else:
        server["image"] = variables[image_name]
    prefix = "Intelliman__SenderSignIn__"
    mode, = [e for e in server["env"] if e["name"] == prefix+before]
    mode["name"] = prefix+after
    # Preparation cannot reuse a run chosen by a caller or a previous approval.
    expected = str(uuid4()) if target == CONSENT_SCRIPT else None
    mode["value"] = expected or "true"
    if expected:
        supervisor["env"].append({"name": "INTELLIMAN_QUEUE_RUN", "value": expected})
    elif before == "QueueTrialRunId":
        supervisor["env"] = [e for e in supervisor["env"] if e["name"] != "INTELLIMAN_QUEUE_RUN"]
    check_app(item, scope, domain, identity, allowed_scripts=(target,), expected_run=expected)
    patch_app(scope, item, {"template": {"containers": containers}})
    path = scope + RESOURCE
    for _ in range(60):
        time.sleep(5)
        updated = host.read_resource(path, host.APP_VERSION)
        props = updated["properties"]
        require(props["provisioningState"] not in ("Failed", "Canceled"), "Sender revision failed. Inspect TEST.")
        if (props["provisioningState"] == "Succeeded" and props.get("latestReadyRevisionName")
                and props["latestReadyRevisionName"] != old
                and props["latestReadyRevisionName"] == props["latestRevisionName"]):
            check_app(updated, scope, domain, identity, allowed_scripts=(target,), expected_run=expected)
            print("PASS — observed zero before the update and verified a new TEST supervisor revision.")
            return expected
    raise RuntimeError("Sender update not confirmed. Inspect TEST without replaying the patch.")


def run(operation, directory):
    updates = transitions()
    require(operation in ("validate-sender", "provision-sender", "check-sender", "check-queue-sender", *SELECTION_OPERATIONS, *updates)
            and os.environ["ATTEMPT"] == "1",
            "Expected a fresh TEST sender operation.")
    run_id = os.environ.get("QUEUE_RUN", "")
    if operation in ("check-queue-sender", "retire-queue-sender"):
        queue_id(run_id)
    else:
        require(not run_id, "Leave the TEST queue run blank for this operation.")
        run_id = None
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
    if operation in updates:
        check_storage(scope)
        run_id = refresh(scope, domain, identity, directory, operation, run_id)
    elif operation not in ("check-sender", "check-queue-sender", "check-selection-sender"):
        vacant(scope)
        deploy(directory, scope, validate, client, user)
    if not validate:
        check_storage(scope)
        if operation in SELECTION_OPERATIONS:
            expected = SCRIPT if operation == "retire-selection-sender" else SELECTION_SCRIPT
            selection_zero(scope, domain, identity, expected, after_update=operation in updates)
            print("PASS — TEST sender selection revision verified at zero. No operator page opened or messages sent.")
            return
        item = host.read_resource(scope + RESOURCE, host.APP_VERSION)
        consent = operation in ("prepare-queue-sender", "check-queue-sender")
        if operation in updates:
            allowed = (updates[operation][2][0],)
        elif operation == "check-queue-sender":
            allowed = (CONSENT_SCRIPT,)
        elif operation == "check-sender":
            allowed = (PREVIOUS_SCRIPT, SCRIPT, TRIAL_SCRIPT, LEGACY_TRIAL_SCRIPT, ADAPTER_SCRIPT)
        else:
            allowed = (SCRIPT,)
        trial = check_app(item, scope, domain, identity, allowed_scripts=allowed, expected_run=run_id)
        print("PASS — dedicated sender storage, digest-pinned TEST containers and C# ingress only.")
        if consent:
            print(f"Public TEST queue run — {run_id}. No approval issued or subscriber enabled by this operation.")
        check_https(domain, tenant, client, trial=trial, consent=consent)


if __name__ == "__main__":
    try:
        run(sys.argv[1], Path(sys.argv[2]))
    except (KeyError, TypeError, ValueError, OSError, IndexError, subprocess.TimeoutExpired, http.client.HTTPException) as exc:
        sys.exit(f"Missing or invalid input or Azure response ({type(exc).__name__}).")
    except RuntimeError as exc:
        sys.exit(str(exc))
