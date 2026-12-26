"""Stopped Dispatcher installation from private prepared routing bindings.

No route activation, account wake, provider call, Edge start or publication.
Only the selected same-environment sender template and its existing private
runtime keys are used; the native Edge handoff remains a separate controller.
"""
import re
import json
import hashlib
from copy import deepcopy
from pathlib import Path

from catalog_test_models import selected_sender, replace_one
from hosted_operator_policy import VENDOR_IMAGE, checked_resources, exact_env, guid, same_name, secret, value, westus2
from prepared_routing import unique


# Fixed public metadata only; never include raw Azure errors or private values.
OPTIONAL_QUEUE_STATES = frozenset(("PresentEmpty", "VerifiedAbsent"))
SENDER_WHAT_IF_CHANGES = frozenset(("Deploy", "Modify", "NoChange"))
CURRENT_MODEL_STATES = frozenset(("VerifiedMatched", "VerifiedDifferent"))
COMPILED_CONTRACT = Path(__file__).with_name("prepared-sender-compiled-contract.json")
IMAGE = re.compile(r"docker\.io/niobiumnz/intelliman@sha256:[a-f0-9]{64}")
REVISION = re.compile(r"r-[a-f0-9]{64}")
HASH = re.compile(r"[a-f0-9]{64}")
LEGACY_UNBOUND = {"prod-standby-unbound-v1": ("PROD", "direct-sender-prod"),
                  "synthetic-check": ("TEST", "im102-sender")}

SENDER_WHAT_IF_FAILURES = frozenset((
    "sender-what-if-response-unconfirmed", "sender-what-if-analysis-unconfirmed",
    "sender-what-if-scope-unconfirmed", "sender-what-if-change-unconfirmed",
))
SENDER_ADMISSION_CODES = frozenset((
    "scope-unconfirmed", "direct-revision-unconfirmed", "sender-stopped-unconfirmed",
    "onboarding-stopped-unconfirmed", "dispatch-queue-unconfirmed",
    "optional-queue-state-unconfirmed", "optional-queue-changed",
    "existing-runtime-keys-unconfirmed", "prepared-template-unconfirmed",
    "sender-what-if-unconfirmed", "sender-what-if-cli-unconfirmed",
    "sender-what-if-changed", "sender-what-if-current-model-unconfirmed", "sender-current-model-changed",
    "stopped-deployment-unconfirmed",
    "stopped-readback-unconfirmed",
)) | SENDER_WHAT_IF_FAILURES


def require(condition):
    if not condition:
        raise ValueError("Exact stopped prepared sender admission or readback failed.")


def template(source, stage):
    require(stage in ("TEST", "PROD"))
    if stage == "PROD":
        stopped = replace_one(source, "@allowed(['standby', 'operator', 'worker'])", "@allowed(['standby'])")
        return replace_one(stopped, "var consuming = mode == 'worker'", "var consuming = false")
    test = selected_sender(source)
    stopped = replace_one(test, "@allowed(['standby', 'operator'])", "@allowed(['standby'])")
    return replace_one(stopped, "var senderName = 'intelliman-catalog-smoke-test'", "var senderName = 'intelliman-sender-test'")


class WhatIfRefused(ValueError):
    """An allowlisted result category only, never raw ARM details."""
    def __init__(self, code):
        require(code in SENDER_WHAT_IF_FAILURES)
        self.code = code
        super().__init__(code)


def no_analysis_metadata(value):
    return (value.get("error") is None and value.get("diagnostics") in (None, [])
            and value.get("potentialChanges") in (None, [])
            and value.get("unsupportedReason") in (None, "")
            and value.get("nextLink") is None)


def group_resource(resource, group_scope):
    """Only a fully formed ARM resource ID in this exact resource group."""
    if not isinstance(resource, str) or len(resource) > 2048:
        return False
    resource = resource.lower()
    if not resource.startswith(group_scope):
        return False
    parts = resource[len(group_scope):].split("/")
    # Fully qualified provider namespace/type/name pairs; extension providers
    # may themselves qualify a resource. No URLs or encoded path separators.
    while parts:
        if not re.fullmatch(r"[a-z][a-z0-9]*(?:\.[a-z][a-z0-9]*)+", parts.pop(0)):
            return False
        pairs = 0
        while parts and parts[0] != "providers":
            if len(parts) < 2 or not re.fullmatch(r"[a-z][a-z0-9._-]{0,127}", parts[0])                     or not re.fullmatch(r"[a-z0-9][a-z0-9._()-]{0,259}", parts[1])                     or parts[1] in (".", ".."):
                return False
            del parts[:2]
            pairs += 1
        if not pairs:
            return False
        if parts:
            parts.pop(0)
            if not parts:
                return False
    return True


def changed_sender(preview, expected_id, deployment_id=None):
    # Azure CLI --no-pretty-print returns its flattened SDK result; the
    # REST properties envelope and arbitrary extra metadata are not this
    # selected contract. No property payload is expected for ResourceIdOnly.
    allowed = {"status", "changes", "error", "diagnostics", "potentialChanges", "nextLink"}
    fields = {"resourceId", "changeType", "before", "after", "delta", "extension", "identifiers",
              "deploymentId", "symbolicName", "unsupportedReason"}
    if not (isinstance(preview, dict) and preview.get("status") == "Succeeded"
            and isinstance(preview.get("changes"), list)):
        raise WhatIfRefused("sender-what-if-response-unconfirmed")
    if set(preview) - allowed or not no_analysis_metadata(preview):
        raise WhatIfRefused("sender-what-if-analysis-unconfirmed")
    matched = []
    seen = set()
    scope = expected_id.lower().rsplit("/providers/", 1)[0] + "/providers/"
    for item in preview["changes"]:
        if not (isinstance(item, dict) and isinstance(item.get("resourceId"), str)
                and isinstance(item.get("changeType"), str)):
            raise WhatIfRefused("sender-what-if-response-unconfirmed")
        if (set(item) - fields or not no_analysis_metadata(item)
                or any(item.get(k) not in (None, {}) for k in ("before", "after", "identifiers"))
                or item.get("delta") not in (None, []) or item.get("extension") is not None):
            raise WhatIfRefused("sender-what-if-analysis-unconfirmed")
        resource = item["resourceId"].lower()
        origin = item.get("deploymentId")
        if (resource in seen or not group_resource(resource, scope)
                or origin is not None and (not isinstance(origin, str) or deployment_id is None
                                           or origin.lower() != deployment_id.lower())
                or item.get("symbolicName") not in ((None, "sender") if resource == expected_id.lower() else (None,))):
            raise WhatIfRefused("sender-what-if-scope-unconfirmed")
        seen.add(resource)
        change = item["changeType"]
        if change in ("Ignore", "NoChange") and resource != expected_id.lower():
            continue
        if resource != expected_id.lower():
            raise WhatIfRefused("sender-what-if-scope-unconfirmed")
        # Deploy reports the exact existing resource in a ResourceIdOnly
        # template; never confuse it with observed property-level change.
        if change not in SENDER_WHAT_IF_CHANGES:
            raise WhatIfRefused("sender-what-if-change-unconfirmed")
        matched.append(change)
    if len(matched) != 1:
        raise WhatIfRefused("sender-what-if-scope-unconfirmed")
    return matched[0]


def canonical(value):
    # Strict JSON comparison (e.g. true is not the integer one).
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def compiled_contract(model, worker):
    """Complete unbound compiler projection; omit only verified script/hash."""
    actual = deepcopy(model)
    script = actual["variables"].pop("script")
    require(isinstance(script, str) and script == worker)
    generator = actual["metadata"]["_generator"]
    require(isinstance(generator.get("templateHash"), str) and bool(generator["templateHash"]))
    generator.pop("templateHash")
    return actual


def checked_sender_model(model, stage, params, worker):
    """Check every compiled expression/field of the reviewed one-app template."""
    expected = json.loads(COMPILED_CONTRACT.read_bytes(), object_pairs_hook=unique)
    require(stage in ("TEST", "PROD") and set(expected) == {"TEST", "PROD"}
            and canonical(compiled_contract(model, worker)) == canonical(expected[stage]))
    variables = model["variables"]
    require(variables["stage"] == stage and variables["consuming"] is False
            and model["parameters"]["mode"] == {"type": "string", "defaultValue": "standby", "allowedValues": ["standby"]}
            and len(model["resources"]) == 1 and model["resources"][0]["type"] == "Microsoft.App/containerApps")
    require(set(params["parameters"]) == set(model["parameters"])
            and all(isinstance(row, dict) and set(row) == {"value"} for row in params["parameters"].values())
            and params["parameters"]["mode"] == {"value": "standby"})
    return model


def scoped_app(scope, stage, role, app, revisions, managed_client, *, stopped):
    require(stage in ("TEST", "PROD") and role in ("sender", "onboarding"))
    short = stage.lower()
    name = f"intelliman-{role}-{short}"
    app_id = scope + "Microsoft.App/containerApps/" + name
    environment_id = scope + "Microsoft.App/managedEnvironments/intelliman-aca-" + short
    identity_id = scope + "Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-dispatcher-" + short + "-identity"
    p = app["properties"]
    owner = app["identity"]
    assigned = owner["userAssignedIdentities"]
    require(app["id"].lower() == app_id.lower() and same_name(app["name"], name) and westus2(app["location"])
            and p["environmentId"].lower() == environment_id.lower() and p["workloadProfileName"] == "Consumption"
            and p["provisioningState"] == "Succeeded" and owner["type"] == "UserAssigned" and len(assigned) == 1
            and next(iter(assigned)).lower() == identity_id.lower()
            and guid(next(iter(assigned.values()))["clientId"]) == guid(managed_client))
    names = set()
    active, replicas = 0, 0
    require(isinstance(revisions, list) and revisions)
    for row in revisions:
        rid, props = row["name"], row["properties"]
        require(re.fullmatch(re.escape(name) + r"--[a-z0-9-]+", rid) and rid not in names
                and row["id"].lower() == (app_id + "/revisions/" + rid).lower()
                and type(props["active"]) is bool and type(props["replicas"]) is int and props["replicas"] >= 0)
        names.add(rid)
        active += int(props["active"])
        replicas += props["replicas"]
    require(active == 1)
    if stopped:
        require(p["runningStatus"] == "Stopped" and replicas == 0 and p["template"]["scale"]["minReplicas"] == 0)
    else:
        require(p["runningStatus"] in ("Running", "Stopped") and replicas <= 1)
    return p["runningStatus"]


def native_template(template, stage):
    """Private normalized current runtime shape, not a claim of selected match."""
    require(isinstance(template, dict) and template.get("initContainers") in (None, [])
            and template.get("serviceBinds") in (None, []))
    scale = template["scale"]
    require(type(scale["minReplicas"]) is int and scale["minReplicas"] == 0
            and type(scale["maxReplicas"]) is int and scale["maxReplicas"] == 1 and scale.get("rules") in (None, []))
    containers = template["containers"]
    require(isinstance(containers, list) and len(containers) == 2)
    by_name = {item["name"]: item for item in containers}
    require(set(by_name) == {"dispatcher", "supervisor"})
    dispatcher, supervisor = by_name["dispatcher"], by_name["supervisor"]
    image = dispatcher["image"]
    require(isinstance(image, str) and IMAGE.fullmatch(image) and supervisor["image"] == VENDOR_IMAGE
            and dispatcher.get("command") in (None, []) and dispatcher.get("args") in (None, [])
            and dispatcher.get("volumeMounts") in (None, []) and supervisor.get("command") == ["/usr/local/bin/node"]
            and isinstance(supervisor.get("args"), list) and len(supervisor["args"]) == 2
            and supervisor["args"][0] == "--eval" and isinstance(supervisor["args"][1], str) and bool(supervisor["args"][1]))
    volume, = template["volumes"]
    mount, = supervisor["volumeMounts"]
    storage = volume["storageName"]
    require(volume["name"] == "sender" and volume["storageType"] == "AzureFile" and not volume.get("secrets")
            and not volume.get("mountOptions") and mount["volumeName"] == "sender" and mount["mountPath"] == "/mnt/sender"
            and not mount.get("subPath"))
    env, side = exact_env(dispatcher), exact_env(supervisor)
    require(value(env, "Intelliman__Environment") == stage and value(env, "Intelliman__Role") == "Dispatcher"
            and value(env, "Intelliman__WhatsApp__Runtime__Enabled") == "false"
            and value(env, "Intelliman__Dispatch__Enabled") == "false")
    secret(env, "WHATSAPP_SENDER_GUARD_KEY", "guard-key")
    secret(env, "WHATSAPP_SENDER_OPERATOR_KEY", "operator-key")
    secret(side, "WHATSAPP_SENDER_GUARD_KEY", "guard-key")
    mode = value(side, "INTELLIMAN_SENDER_MODE")
    if "Intelliman__RoutingRevision" in env:
        revision = value(env, "Intelliman__RoutingRevision")
        require(REVISION.fullmatch(revision) and mode == "standby"
                and storage == "onboarding-sender-" + stage.lower()
                and ("Intelliman__ConfigurationVersion" not in env
                     or value(env, "Intelliman__ConfigurationVersion") == revision))
    else:
        # Exact documented historical unbound/validation shapes, not an
        # unknown or malformed revision treated as a changed selected one.
        revision = value(env, "Intelliman__ConfigurationVersion")
        require(mode == "operator" and LEGACY_UNBOUND.get(revision) == (stage, storage))
    def bindings(part):
        result = {}
        fields = exact_env(part)
        for name, entry in fields.items():
            require(set(entry) <= {"name", "value", "secretRef"})
            ref = entry.get("secretRef")
            if ref in (None, ""):
                result[name] = ("value", value(fields, name))
            else:
                require(isinstance(ref, str) and bool(ref))
                secret(fields, name, ref)
                result[name] = ("secretRef", ref)
        return result
    projections = {}
    for part, cpu, memory in ((dispatcher, 0.5, "1Gi"), (supervisor, 1, "2Gi")):
        require(all(not val or field in ("name", "image", "resources", "command", "args", "volumeMounts", "env")
                    for field, val in part.items()))
        resources = checked_resources(part["resources"])
        require(resources[:2] == (cpu, memory))
        projections[part["name"]] = {"image": part["image"], "bindings": bindings(part),
            "cpu": cpu, "memory": memory, "command": part.get("command") or [], "args": part.get("args") or []}
    grace = template.get("terminationGracePeriodSeconds")
    require(grace is None or (type(grace) is int and grace in (30, 60)))
    return {"image": image, "revision": revision, "storage": storage, "containers": projections,
            "grace": 30 if grace is None else grace}


def active_sender_app(scope, stage, app, revisions, managed_client, observed, *, stopped):
    """Exact ready revision point proof + private desired/active agreement."""
    state = scoped_app(scope, stage, "sender", app, revisions, managed_client, stopped=stopped)
    p = app["properties"]
    config = p["configuration"]
    require(config["activeRevisionsMode"] == "Single" and config.get("ingress") is None
            and (config.get("dapr") is None or config["dapr"].get("enabled") is False)
            and config.get("identitySettings") in (None, []) and config.get("registries") in (None, []))
    active, = [row for row in revisions if row["properties"]["active"] is True]
    require(p["latestRevisionName"] == p["latestReadyRevisionName"] == active["name"]
            and observed["id"].lower() == active["id"].lower() and observed["name"] == active["name"]
            and ("type" not in observed or observed["type"].lower() == "microsoft.app/containerapps/revisions"))
    for row in (active["properties"], observed["properties"]):
        require(row["active"] is True and type(row["replicas"]) is int and row["replicas"] == active["properties"]["replicas"]
                and row["provisioningState"] == "Provisioned" and not row.get("provisioningError")
                and row["healthState"] in ("Healthy", "None")
                and row["runningState"] in (("Stopped",) if stopped else ("Stopped", "Running")))
    desired = native_template(p["template"], stage)
    actual = native_template(observed["properties"]["template"], stage)
    require(canonical(desired) == canonical(actual))
    # Fence the exact immutable active revision, public image and logical
    # revision. No group/alias, secret or raw native payload is in this hash.
    fingerprint = hashlib.sha256(canonical(["intelliman/stopped-current-model/v1", stage, active["name"],
                                            desired["image"], desired["revision"]]).encode()).hexdigest()
    active_app = dict(app, properties=dict(p, template=observed["properties"]["template"]))
    return state, desired, fingerprint, active_app


def verify_model(scope, stage, app, revisions, managed_client, plan, image, worker_bundle, keys, read_secrets, *, stopped):
    state = scoped_app(scope, stage, "sender", app, revisions, managed_client, stopped=stopped)
    p = app["properties"]
    cfg, t = p["configuration"], p["template"]
    projection = native_template(t, stage)
    require(projection["image"] == image and projection["revision"] == plan["revision"]
            and projection["grace"] == 60)
    require(cfg["activeRevisionsMode"] == "Single" and cfg.get("ingress") is None
            and (cfg.get("dapr") is None or cfg["dapr"].get("enabled") is False)
            and t["scale"]["minReplicas"] == 0 and t["scale"]["maxReplicas"] == 1 and t["scale"].get("rules") in (None, []))
    containers = {item["name"]: item for item in t["containers"]}
    require(len(t["containers"]) == 2 and set(containers) == {"dispatcher", "supervisor"}
            and containers["dispatcher"]["image"] == image and containers["supervisor"]["image"] == VENDOR_IMAGE)
    dispatcher, supervisor = containers["dispatcher"], containers["supervisor"]
    require(supervisor.get("command") == ["/usr/local/bin/node"] and supervisor.get("args") == ["--eval", worker_bundle]
            and not dispatcher.get("volumeMounts"))
    volume = t.get("volumes")
    mounts = supervisor.get("volumeMounts")
    require(isinstance(volume, list) and len(volume) == 1 and volume[0].get("name") == "sender"
            and volume[0].get("storageType") == "AzureFile" and volume[0].get("storageName") == "onboarding-sender-" + stage.lower()
            and isinstance(mounts, list) and len(mounts) == 1 and mounts[0].get("volumeName") == "sender"
            and mounts[0].get("mountPath") == "/mnt/sender" and not mounts[0].get("subPath"))
    env, side = exact_env(dispatcher), exact_env(supervisor)
    binding = plan["binding"]
    direct = {"AZURE_CLIENT_ID": managed_client, "Intelliman__Environment": stage, "Intelliman__Role": "Dispatcher",
              "Intelliman__Relay__Enabled": "true", "Intelliman__RoutingRevision": plan["revision"],
              "Intelliman__Storage__Media": "https://intellimanstd" + stage.lower() + ".blob.core.windows.net/",
              "Intelliman__WhatsApp__AccountAlias": binding["accountAlias"], "Intelliman__WhatsApp__Catalog__Enabled": "true",
              "Intelliman__WhatsApp__Runtime__Enabled": "false", "Intelliman__Dispatch__Enabled": "false",
              "Intelliman__Dapr__PubSubName": "intelliman-sender-" + stage.lower() + "-bus",
              "Intelliman__Dapr__PublisherAppId": "intelliman-edge-" + stage.lower(),
              "Intelliman__Dapr__PublisherComponent": "intelliman-edge-queues"}
    targets = {f"Intelliman__Destinations__{alias}__GroupId" for alias in binding["destinationGroups"]}
    require(set(env) == set(direct) | {"WHATSAPP_SENDER_GUARD_KEY", "WHATSAPP_SENDER_OPERATOR_KEY"} | targets
            and all(value(env, name) == expected for name, expected in direct.items())
            and set(side) == {"INTELLIMAN_SENDER_MODE", "WHATSAPP_SENDER_GUARD_KEY", "INTELLIMAN_CATALOG_SLOT",
                              "INTELLIMAN_CATALOG_ACCOUNT_FINGERPRINT"})
    require(value(env, "Intelliman__Environment") == stage and value(env, "Intelliman__Role") == "Dispatcher"
            and value(env, "Intelliman__RoutingRevision") == plan["revision"]
            and value(env, "Intelliman__WhatsApp__AccountAlias") == binding["accountAlias"]
            and value(env, "Intelliman__WhatsApp__Catalog__Enabled") == "true"
            and value(env, "Intelliman__WhatsApp__Runtime__Enabled") == "false"
            and value(env, "Intelliman__Dispatch__Enabled") == "false"
            and value(side, "INTELLIMAN_SENDER_MODE") == "standby")
    secret(env, "WHATSAPP_SENDER_GUARD_KEY", "guard-key")
    secret(env, "WHATSAPP_SENDER_OPERATOR_KEY", "operator-key")
    secret(side, "WHATSAPP_SENDER_GUARD_KEY", "guard-key")
    secret(side, "INTELLIMAN_CATALOG_SLOT", "catalog-slot")
    secret(side, "INTELLIMAN_CATALOG_ACCOUNT_FINGERPRINT", "catalog-account-fingerprint")
    aliases = sorted(binding["destinationGroups"])
    expected = {"guard-key": keys["guardKey"], "operator-key": keys["operatorKey"],
                "catalog-slot": binding["slot"], "catalog-account-fingerprint": binding["accountFingerprint"]}
    observed = {name for name in env if name.startswith("Intelliman__Destinations__")}
    require(observed == {f"Intelliman__Destinations__{alias}__GroupId" for alias in aliases})
    for index, alias in enumerate(aliases):
        name = f"destination-{index}"
        secret(env, f"Intelliman__Destinations__{alias}__GroupId", name)
        expected[name] = binding["destinationGroups"][alias]
    # A private ARM listSecrets read of only the exact required values confirms
    # actual recipient/slot/key binding. It is never emitted in an Actions log.
    inventory = cfg["secrets"]
    require(isinstance(inventory, list) and len(inventory) == len(expected)
            and {item["name"] for item in inventory} == set(expected)
            and all(not item.get("keyVaultUrl") and not item.get("identity") for item in inventory))
    require(read_secrets(list(expected)) == expected)
    return state


def existing_keys(read_secrets):
    seen = read_secrets(["guard-key", "operator-key"])
    require(isinstance(seen, dict) and set(seen) == {"guard-key", "operator-key"})
    return {"guardKey": seen["guard-key"], "operatorKey": seen["operator-key"]}


if __name__ == "__main__":
    import sys
    require(len(sys.argv) == 4)
    stage, compiled_path, bundle_path = sys.argv[1:]
    model = json.loads(Path(compiled_path).read_bytes(), object_pairs_hook=unique)
    # Fictional unbound parameter wrappers solely exercise the complete
    # offline compiler contract; no actual parameter or credential is used.
    params = {"parameters": {key: {"value": "standby" if key == "mode" else None} for key in model["parameters"]}}
    checked_sender_model(model, stage, params, Path(bundle_path).read_text(encoding="utf-8"))
    print("PASS exact complete pinned compiled standby sender contract; no Azure access")
