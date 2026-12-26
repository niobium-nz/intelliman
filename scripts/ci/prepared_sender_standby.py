"""Stopped Dispatcher installation from private prepared routing bindings.

No route activation, account wake, provider call, Edge start or publication.
Only the selected same-environment sender template and its existing private
runtime keys are used; the native Edge handoff remains a separate controller.
"""
import re

from catalog_test_models import selected_sender, replace_one
from hosted_operator_policy import VENDOR_IMAGE, exact_env, guid, same_name, secret, value, westus2


# Fixed public metadata only; never include raw Azure errors or private values.
OPTIONAL_QUEUE_STATES = frozenset(("PresentEmpty", "VerifiedAbsent"))
SENDER_WHAT_IF_CHANGES = frozenset(("Deploy", "Modify", "NoChange"))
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
    "sender-what-if-changed", "sender-what-if-current-model-unconfirmed",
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
    # Native nullable result fields may be omitted; only their documented
    # empty forms qualify, never an empty malformed object/string as error.
    return (value.get("error") is None and value.get("diagnostics") in (None, [])
            and value.get("potentialChanges") in (None, [])
            and value.get("unsupportedReason") in (None, "")
            and value.get("nextLink") is None)


def changed_sender(preview, expected_id):
    if not (isinstance(preview, dict) and preview.get("status") == "Succeeded"
            and isinstance(preview.get("changes"), list)):
        raise WhatIfRefused("sender-what-if-response-unconfirmed")
    if not no_analysis_metadata(preview):
        raise WhatIfRefused("sender-what-if-analysis-unconfirmed")
    matched = []
    seen = set()
    scope = expected_id.lower().rsplit("/providers/", 1)[0] + "/providers/"
    for item in preview["changes"]:
        if not (isinstance(item, dict) and isinstance(item.get("resourceId"), str)
                and isinstance(item.get("changeType"), str)):
            raise WhatIfRefused("sender-what-if-response-unconfirmed")
        if not no_analysis_metadata(item):
            raise WhatIfRefused("sender-what-if-analysis-unconfirmed")
        resource = item["resourceId"].lower()
        if resource in seen or not resource.startswith(scope):
            raise WhatIfRefused("sender-what-if-scope-unconfirmed")
        seen.add(resource)
        change = item["changeType"]
        if change in ("Ignore", "NoChange") and resource != expected_id.lower():
            continue
        if resource != expected_id.lower():
            raise WhatIfRefused("sender-what-if-scope-unconfirmed")
        # ResourceIdOnly intentionally cannot report property-level changes.
        # Deploy means this existing, exact scoped resource is in the
        # reviewed template. It does not prove a property-level Modify.
        if change not in SENDER_WHAT_IF_CHANGES:
            raise WhatIfRefused("sender-what-if-change-unconfirmed")
        matched.append(change)
    if len(matched) != 1:
        raise WhatIfRefused("sender-what-if-scope-unconfirmed")
    return matched[0]


def checked_sender_model(model, stage, params):
    """Bound a resource-ID-only preview to the compiled one-app standby model."""
    require(stage in ("TEST", "PROD") and isinstance(model, dict)
            and set(model) <= {"$schema", "contentVersion", "metadata", "parameters", "variables", "resources"}
            and isinstance(model["resources"], list) and len(model["resources"]) == 1
            and model["parameters"]["mode"] == {"type": "string", "defaultValue": "standby", "allowedValues": ["standby"]}
            and params["parameters"]["mode"] == {"value": "standby"})
    variables = model["variables"]
    require(variables["stage"] == stage and variables["suffix"] == "[toLower(variables('stage'))]"
            and variables["location"] == "westus2" and variables["consuming"] is False
            and variables["senderName"] in ("intelliman-sender-" + stage.lower(),
                                           "[format('intelliman-sender-{0}', variables('suffix'))]"))
    app = model["resources"][0]
    require(set(app) == {"type", "apiVersion", "name", "location", "identity", "properties"}
            and app["type"] == "Microsoft.App/containerApps" and app["apiVersion"] == "2025-07-01"
            and app["name"] == "[variables('senderName')]" and app["location"] == "[variables('location')]"
            and app["identity"] == {"type": "UserAssigned", "userAssignedIdentities": {
                "[format('{0}', resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', format('intelliman-dispatcher-{0}-identity', variables('suffix'))))]": {}}})
    props = app["properties"]
    require(props["environmentId"] == "[resourceId('Microsoft.App/managedEnvironments', format('intelliman-aca-{0}', variables('suffix')))]"
            and props["workloadProfileName"] == "Consumption")
    configuration = props["configuration"]
    scale = props["template"]["scale"]
    require(configuration["activeRevisionsMode"] == "Single" and configuration["ingress"] is None
            and configuration["dapr"] == "[if(variables('consuming'), createObject('enabled', true(), 'appId', variables('senderName'), 'appPort', 8080, 'appProtocol', 'http'), null())]"
            and scale["minReplicas"] == "[if(equals(parameters('mode'), 'operator'), 1, 0)]"
            and type(scale["maxReplicas"]) is int and scale["maxReplicas"] == 1
            and scale["rules"] == "[if(variables('consuming'), createArray(createObject('name', 'queue', 'custom', createObject('type', 'azure-servicebus', 'identity', resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', format('intelliman-dispatcher-{0}-identity', variables('suffix'))), 'metadata', createObject('namespace', variables('bus'), 'queueName', variables('queue'), 'messageCount', '1')))), createArray())]")
    require([c["name"] for c in props["template"]["containers"]] == ["dispatcher", "supervisor"])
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


def verify_model(scope, stage, app, revisions, managed_client, plan, image, worker_bundle, keys, read_secrets, *, stopped):
    state = scoped_app(scope, stage, "sender", app, revisions, managed_client, stopped=stopped)
    p = app["properties"]
    cfg, t = p["configuration"], p["template"]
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
    require(read_secrets(list(expected)) == expected)
    return state


def existing_keys(read_secrets):
    seen = read_secrets(["guard-key", "operator-key"])
    require(isinstance(seen, dict) and set(seen) == {"guard-key", "operator-key"})
    return {"guardKey": seen["guard-key"], "operatorKey": seen["operator-key"]}
