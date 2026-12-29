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
from azure_direct_preview import check_application as check_legacy_application, check_activation


# Fixed public metadata only; never include raw Azure errors or private values.
OPTIONAL_QUEUE_STATES = frozenset(("PresentEmpty", "VerifiedAbsent"))
SENDER_WHAT_IF_CHANGES = frozenset(("Deploy", "Modify", "NoChange"))
CURRENT_MODEL_STATES = frozenset(("VerifiedMatched", "VerifiedDifferent"))
COMPILED_CONTRACT = Path(__file__).with_name("prepared-sender-compiled-contract.json")
IMAGE = re.compile(r"docker\.io/niobiumnz/intelliman@sha256:[a-f0-9]{64}")
REVISION = re.compile(r"r-[a-f0-9]{64}")
HASH = re.compile(r"[a-f0-9]{64}")
RUNTIME_FALSE_FLAGS = frozenset(("Intelliman__WhatsApp__Runtime__Enabled", "Intelliman__Dispatch__Enabled"))
FALSE_STRINGS = frozenset(("false", "False"))
LEGACY_UNBOUND = {"prod-standby-unbound-v1": ("PROD", "direct-sender-prod"),
                  "synthetic-check": ("TEST", "im102-sender")}
# Exact existing historical standby proof: protected successful inspection
# 51269412108, public artifact 17635731635, independently reopened pinned
# intelliman-direct.json SHA256 84111fc79e6d63fc9caf50d6b42e59f292fb67ac0156cf18b2309ac465887682.
LEGACY_IMAGE = "docker.io/niobiumnz/intelliman@sha256:e71f939781cc88ea596f32db2e340792e5721a5d5375d7c4c86bcdb70b89e747"
LEGACY_GUARD_SHA256 = "52ff45f994b8940d61fd58b933e25bb81836666942ac2b392ab7da10598f427d"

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
    "stopped-readback-unconfirmed", "stopped-revision-unchanged",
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


def native_template(template, stage, *, independent=False):
    """Private normalized supplied runtime shape. The old callers retain legacy semantics."""
    require(type(independent) is bool)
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
            and not mount.get("subPath")
            and all(not val or field in ("name","storageType","storageName") for field,val in volume.items())
            and all(not val or field in ("volumeName","mountPath") for field,val in mount.items()))
    env, side = exact_env(dispatcher), exact_env(supervisor)
    require(value(env, "Intelliman__Environment") == stage and value(env, "Intelliman__Role") == "Dispatcher"
            and all(value(env, name) in FALSE_STRINGS for name in RUNTIME_FALSE_FLAGS))
    secret(env, "WHATSAPP_SENDER_GUARD_KEY", "guard-key")
    secret(env, "WHATSAPP_SENDER_OPERATOR_KEY", "operator-key")
    secret(side, "WHATSAPP_SENDER_GUARD_KEY", "guard-key")
    mode = value(side, "INTELLIMAN_SENDER_MODE")
    if independent:
        # Explicit role-local v3 branch. Neither these names nor the retained
        # legacy sub-map is a historical combined deployment revision.
        require("Intelliman__RoutingRevision" not in env and "Intelliman__ConfigurationVersion" not in env
                and value(env, "Intelliman__Relay__QueueContract") == "SourcePublicationV3")
        revision = value(env, "Intelliman__SenderRoutingRevision")
        require(re.fullmatch(r"[0-9A-Za-z_.-]{1,128}", revision) and mode == "standby"
                and storage == "onboarding-sender-" + stage.lower())
    elif "Intelliman__RoutingRevision" in env:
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
                scalar = value(fields, name)
                # Only the two generated string(false) ARM flags have
                # evidenced case variants; keep all other values exact.
                if name in RUNTIME_FALSE_FLAGS:
                    require(scalar in FALSE_STRINGS);scalar = "false"
                result[name] = ("value", scalar)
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
            "cpu": cpu, "memory": memory, "ephemeralStorage": resources[2], "command": part.get("command") or [], "args": part.get("args") or []}
    grace = template.get("terminationGracePeriodSeconds")
    require(grace is None or (type(grace) is int and grace in (30, 60)))
    return {"image": image, "revision": revision, "storage": storage, "containers": projections,
            "grace": 30 if grace is None else grace}


def secret_inventory(config, expected):
    inventory = config["secrets"]
    require(isinstance(inventory, list) and len(inventory) == len(expected)
            and all(isinstance(item, dict) and set(item) <= {"name","value","keyVaultUrl","identity"}
                and isinstance(item.get("name"), str) and not item.get("keyVaultUrl") and not item.get("identity")
                for item in inventory)
            and {item["name"] for item in inventory} == set(expected))
    # Only exact references; no historical old destination values are read.
    return expected


def catalog_metadata(app, stage, managed_client, worker):
    """Validate the exact modern stopped catalog shape before any difference."""
    props = app["properties"]
    cfg, t = props["configuration"], props["template"]
    identity, = app["identity"]["userAssignedIdentities"]
    check_activation(cfg, t["scale"], "standby", identity)
    by_name = {item["name"]: item for item in t["containers"]}
    dispatcher, supervisor = by_name["dispatcher"], by_name["supervisor"]
    require(supervisor.get("args") == ["--eval", worker])
    env, side = exact_env(dispatcher), exact_env(supervisor)
    alias = value(env, "Intelliman__WhatsApp__AccountAlias")
    revision = value(env, "Intelliman__RoutingRevision")
    require(re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", alias) and REVISION.fullmatch(revision))
    prefix = "Intelliman__Destinations__"
    targets = [name for name in env if name.startswith(prefix)]
    aliases = []
    for name in targets:
        match = re.fullmatch(re.escape(prefix) + r"([a-z0-9][a-z0-9._-]{0,63})__GroupId", name)
        require(match is not None);aliases.append(match.group(1))
    require(aliases and len(set(aliases)) == len(aliases))
    direct = {"AZURE_CLIENT_ID": managed_client, "Intelliman__Environment": stage, "Intelliman__Role": "Dispatcher",
              "Intelliman__Relay__Enabled": "true", "Intelliman__RoutingRevision": revision,
              "Intelliman__Storage__Media": "https://intellimanstd" + stage.lower() + ".blob.core.windows.net/",
              "Intelliman__WhatsApp__AccountAlias": alias, "Intelliman__WhatsApp__Catalog__Enabled": "true",
              "Intelliman__WhatsApp__Runtime__Enabled": "false", "Intelliman__Dispatch__Enabled": "false",
              "Intelliman__Dapr__PubSubName": "intelliman-sender-" + stage.lower() + "-bus",
              "Intelliman__Dapr__PublisherAppId": "intelliman-edge-" + stage.lower(),
              "Intelliman__Dapr__PublisherComponent": "intelliman-edge-queues"}
    require(set(env) == set(direct) | {"WHATSAPP_SENDER_GUARD_KEY", "WHATSAPP_SENDER_OPERATOR_KEY"} | set(targets)
            and all(value(env, name) in FALSE_STRINGS if name in RUNTIME_FALSE_FLAGS
                    else value(env, name) == expected for name, expected in direct.items())
            and set(side) == {"INTELLIMAN_SENDER_MODE", "WHATSAPP_SENDER_GUARD_KEY", "INTELLIMAN_CATALOG_SLOT",
                              "INTELLIMAN_CATALOG_ACCOUNT_FINGERPRINT"}
            and value(side, "INTELLIMAN_SENDER_MODE") == "standby")
    secret(env, "WHATSAPP_SENDER_GUARD_KEY", "guard-key")
    secret(env, "WHATSAPP_SENDER_OPERATOR_KEY", "operator-key")
    secret(side, "WHATSAPP_SENDER_GUARD_KEY", "guard-key")
    secret(side, "INTELLIMAN_CATALOG_SLOT", "catalog-slot")
    secret(side, "INTELLIMAN_CATALOG_ACCOUNT_FINGERPRINT", "catalog-account-fingerprint")
    expected = {"guard-key", "operator-key", "catalog-slot", "catalog-account-fingerprint"}
    for index, destination in enumerate(sorted(aliases)):
        ref = f"destination-{index}"
        secret(env, f"{prefix}{destination}__GroupId", ref)
        expected.add(ref)
    secret_inventory(cfg, expected)
    require(t.get("terminationGracePeriodSeconds") == 60)
    return alias, revision, sorted(aliases)


def recognized_model(scope, stage, app, managed_client, worker):
    # Always validate the full runtime topology and actual scope separately.
    projection = native_template(app["properties"]["template"], stage)
    if projection["revision"] in LEGACY_UNBOUND:
        # The old unbound image/runtime is admitted only against the exact
        # historical checked release and guard (not arbitrary old JS or an
        # "unbound" string). The existing complete historical model check
        # independently confirms NO destinations/extra refs, proper mount,
        # all env values, keys' metadata, known runtime-off and location.
        old_script = projection["containers"]["supervisor"]["args"][1]
        require(projection["image"] == LEGACY_IMAGE
                and hashlib.sha256(old_script.encode()).hexdigest() == LEGACY_GUARD_SHA256)
        # The historical comparator expects ARM's observed capitalized
        # string(False). Normalize only the two already validated false
        # strings in this private comparison copy, never runtime settings.
        comparable = deepcopy(app)
        dispatcher = next(c for c in comparable["properties"]["template"]["containers"] if c["name"] == "dispatcher")
        for entry in dispatcher["env"]:
            if entry["name"] in RUNTIME_FALSE_FLAGS:
                entry["value"] = "False"
        check_legacy_application(comparable, scope, "standby", LEGACY_IMAGE, VENDOR_IMAGE, old_script,
            projection["revision"], [], managed_client, f"https://intellimanstd{stage.lower()}.blob.core.windows.net/",
            live=True, production=(stage == "PROD"))
        secret_inventory(app["properties"]["configuration"], {"guard-key", "operator-key"})
    else:
        # A current-generation predecessor must have the exact checked
        # bundled public worker and well-formed existing catalog projection.
        # If an earlier unknown bundle changed, require a verified release
        # receipt first; never infer that arbitrary executable state is safe.
        catalog_metadata(app, stage, managed_client, worker)
    return projection


def active_sender_app(scope, stage, app, revisions, managed_client, observed, worker, *, stopped):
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
        # The stable Get Revision sample can omit provisioningState and
        # healthState. Latest-ready/Succeeded app, exact active point,
        # runningState/template and replica readback are mandatory.
        # An explicitly reported malformed, unhealthy or failed value holds.
        require(row["active"] is True and type(row["replicas"]) is int and row["replicas"] == active["properties"]["replicas"]
                and ("provisioningState" not in row or row["provisioningState"] == "Provisioned")
                and row.get("provisioningError") in (None, "")
                and ("healthState" not in row or row["healthState"] in ("Healthy", "None"))
                and row["runningState"] in (("Stopped",) if stopped else ("Stopped", "Running")))
    active_app = dict(app, properties=dict(p, template=observed["properties"]["template"]))
    desired = recognized_model(scope, stage, app, managed_client, worker)
    actual = recognized_model(scope, stage, active_app, managed_client, worker)
    # Allow omission of provider-readonly ephemeralStorage on either view;
    # contradictory two explicit quantities are not a same-model readback.
    for name in ("dispatcher", "supervisor"):
        left = desired["containers"][name].pop("ephemeralStorage")
        right = actual["containers"][name].pop("ephemeralStorage")
        require(left is None or right is None or left == right)
    require(canonical(desired) == canonical(actual))
    etag = app.get("etag")
    require(etag is None or isinstance(etag, str) and 0 < len(etag) <= 256)
    fingerprint = hashlib.sha256(canonical(["intelliman/stopped-current-model/v1", stage, active["name"],
                                            desired["image"], desired["revision"], etag]).encode()).hexdigest()
    return state, desired, fingerprint, active_app


def verify_model(scope, stage, app, revisions, managed_client, plan, image, worker_bundle, keys, read_secrets, *, stopped):
    state = scoped_app(scope, stage, "sender", app, revisions, managed_client, stopped=stopped)
    p = app["properties"]
    cfg = p["configuration"]
    require(cfg["activeRevisionsMode"] == "Single" and cfg.get("ingress") is None
            and (cfg.get("dapr") is None or cfg["dapr"].get("enabled") is False)
            and cfg.get("identitySettings") in (None, []) and cfg.get("registries") in (None, []))
    projection = native_template(p["template"], stage)
    require(projection["image"] == image and projection["revision"] == plan["revision"] and projection["grace"] == 60)
    alias, revision, aliases = catalog_metadata(app, stage, managed_client, worker_bundle)
    binding = plan["binding"]
    require(alias == binding["accountAlias"] and revision == plan["revision"] and aliases == sorted(binding["destinationGroups"]))
    expected = {"guard-key": keys["guardKey"], "operator-key": keys["operatorKey"],
                "catalog-slot": binding["slot"], "catalog-account-fingerprint": binding["accountFingerprint"]}
    for index, destination in enumerate(aliases):
        expected[f"destination-{index}"] = binding["destinationGroups"][destination]
    # A private scoped listSecrets read proves the actual selected binding,
    # not old recipient data and not a public log or artifact.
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
