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
SENDER_ADMISSION_CODES = frozenset((
    "scope-unconfirmed", "direct-revision-unconfirmed", "sender-stopped-unconfirmed",
    "onboarding-stopped-unconfirmed", "dispatch-queue-unconfirmed",
    "optional-queue-state-unconfirmed", "optional-queue-changed",
    "existing-runtime-keys-unconfirmed", "prepared-template-unconfirmed",
    "sender-what-if-unconfirmed", "stopped-deployment-unconfirmed",
    "stopped-readback-unconfirmed",
))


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


def changed_sender(preview, expected_id):
    require(isinstance(preview, dict) and preview.get("status") == "Succeeded" and not preview.get("error")
            and not preview.get("diagnostics") and not preview.get("potentialChanges")
            and isinstance(preview.get("changes"), list))
    matched = []
    for item in preview["changes"]:
        require(isinstance(item, dict) and isinstance(item.get("resourceId"), str))
        change = item.get("changeType")
        if change in ("Ignore", "NoChange") and item["resourceId"].lower() != expected_id.lower():
            continue
        require(item["resourceId"].lower() == expected_id.lower() and change in ("Modify", "NoChange")
                and not item.get("unsupportedReason"))
        matched.append(change)
    require(len(matched) == 1)
    return matched[0]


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
