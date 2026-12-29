"""Pure supplied v3 stopped sender model verifier.

Only fictional/already supplied private sender binding, sender policy, app,
revision rows and selected active-revision shape. No provider calls, CLI,
actual secret reads, queue reads or writer admission. A positive supplied
model does not establish exhaustive/current native inventory, effective
authorization, secret values, policy continuity or activation.
"""
import re
import catalog_worker_inputs as catalog
from independent_sender_policy import CONTRACT, policy
from hosted_operator_policy import exact_env, secret, value
from prepared_sender_standby import (FALSE_STRINGS, RUNTIME_FALSE_FLAGS, canonical,
    native_template, require, scoped_app, secret_inventory)
from azure_direct_preview import check_activation


def keys(row, known):
    # Exact fields this verifier interprets only; no generic recursive scan.
    require(isinstance(row, dict) and all(isinstance(k, str) for k in row))
    known = set(known)
    folded = {k.casefold() for k in known}
    require(all(k.casefold() not in folded or k in known for k in row))


def resource(row, expected_type, known):
    keys(row, set(known) | {"id", "name", "type", "error"})
    require(row.get("error") is None)
    if "type" in row:
        require(isinstance(row["type"], str) and row["type"].casefold() == expected_type.casefold())


def template_keys(t):
    keys(t, {"scale", "containers", "volumes", "terminationGracePeriodSeconds", "initContainers", "serviceBinds"})
    keys(t["scale"], {"minReplicas", "maxReplicas", "rules"})
    require(isinstance(t["containers"], list) and isinstance(t["volumes"], list))
    for c in t["containers"]:
        keys(c, {"name", "image", "resources", "command", "args", "volumeMounts", "env"})
        keys(c["resources"], {"cpu", "memory", "ephemeralStorage"})
        require(isinstance(c["env"], list))
        for entry in c["env"]:
            keys(entry, {"name", "value", "secretRef"})
        for mount in c.get("volumeMounts") or []:
            keys(mount, {"volumeName", "mountPath", "subPath"})
    for volume in t["volumes"]:
        keys(volume, {"name", "storageType", "storageName", "secrets", "mountOptions"})


def app_keys(app):
    resource(app, "Microsoft.App/containerApps", {"location", "identity", "properties", "etag"})
    identity = app["identity"]
    keys(identity, {"type", "userAssignedIdentities"})
    assigned = identity["userAssignedIdentities"]
    require(isinstance(assigned, dict))
    for v in assigned.values():
        keys(v, {"clientId"})
    p = app["properties"]
    keys(p, {"environmentId", "workloadProfileName", "provisioningState", "provisioningError", "runningStatus",
             "latestRevisionName", "latestReadyRevisionName", "configuration", "template"})
    require(p.get("provisioningError") in (None, ""))
    cfg = p["configuration"]
    keys(cfg, {"activeRevisionsMode", "ingress", "dapr", "identitySettings", "registries", "secrets"})
    if cfg.get("dapr") is not None:
        keys(cfg["dapr"], {"enabled", "appHealth", "enableApiLogging"})
        if cfg["dapr"].get("appHealth") is not None:
            keys(cfg["dapr"]["appHealth"], {"enabled"})
    template_keys(p["template"])


def revision_keys(row, *, point=False):
    resource(row, "Microsoft.App/containerApps/revisions", {"properties"})
    p = row["properties"]
    keys(p, {"active", "replicas", "provisioningState", "provisioningError", "healthState", "runningState", "template"})
    if point:
        template_keys(p["template"])


def expected_bindings(stage, managed_client, binding, selected):
    # Bicep uses the already validated sorted catalog aliases and indexed
    # refs; items(retainedLegacy.destinationGroups) is alphabetical. No
    # actual group value, account fingerprint, slot or runtime key is read
    # from the supplied ARM metadata or emitted here.
    short = stage.lower()
    direct = {"AZURE_CLIENT_ID": managed_client, "Intelliman__Environment": stage, "Intelliman__Role": "Dispatcher",
              "Intelliman__Relay__Enabled": "true", "Intelliman__Relay__QueueContract": CONTRACT,
              "Intelliman__SenderRoutingRevision": selected["revision"],
              "Intelliman__Storage__Media": "https://intellimanstd" + short + ".blob.core.windows.net/",
              "Intelliman__WhatsApp__AccountAlias": binding["accountAlias"], "Intelliman__WhatsApp__Catalog__Enabled": "true",
              "Intelliman__WhatsApp__Runtime__Enabled": "false", "Intelliman__Dispatch__Enabled": "false",
              "Intelliman__Dapr__PubSubName": "intelliman-sender-" + short + "-bus",
              "Intelliman__Dapr__PublisherAppId": "intelliman-edge-" + short,
              "Intelliman__Dapr__PublisherComponent": "intelliman-edge-queues"}
    refs = {"WHATSAPP_SENDER_GUARD_KEY": "guard-key", "WHATSAPP_SENDER_OPERATOR_KEY": "operator-key"}
    for i, alias in enumerate(sorted(binding["destinationGroups"])):
        refs[f"Intelliman__Destinations__{alias}__GroupId"] = f"destination-{i}"
    for route in selected["routes"]:
        prefix = f"Intelliman__SenderRoutes__{route['provider']}__{route['sourceId']}__Destinations__"
        for i, alias in enumerate(route["destinations"]):
            direct[prefix + str(i)] = alias
    legacy = selected["retainedLegacy"]
    if legacy is not None:
        direct["Intelliman__LegacyDispatch__RoutingRevision"] = legacy["routingRevision"]
        direct["Intelliman__LegacyDispatch__AccountAlias"] = legacy["accountAlias"]
        for i, alias in enumerate(sorted(legacy["destinationGroups"])):
            refs[f"Intelliman__LegacyDispatch__Destinations__{alias}__GroupId"] = f"legacy-destination-{i}"
    side_values = {"INTELLIMAN_SENDER_MODE": "standby"}
    side_refs = {"WHATSAPP_SENDER_GUARD_KEY": "guard-key",
                 "INTELLIMAN_CATALOG_SLOT": "catalog-slot",
                 "INTELLIMAN_CATALOG_ACCOUNT_FINGERPRINT": "catalog-account-fingerprint"}
    return direct, refs, side_values, side_refs


def exact_bindings(container, direct, refs):
    env = exact_env(container)
    require(set(env) == set(direct) | set(refs) and not (set(direct) & set(refs)))
    for name, expected in direct.items():
        actual = value(env, name)
        require(actual in FALSE_STRINGS if name in RUNTIME_FALSE_FLAGS else actual == expected)
    for name, ref in refs.items():
        secret(env, name, ref)


def selected_projection(app, stage, managed_client, binding, selected, image, worker):
    p = app["properties"]
    cfg, t = p["configuration"], p["template"]
    identity, = app["identity"]["userAssignedIdentities"]
    require(cfg["activeRevisionsMode"] == "Single" and cfg.get("ingress") is None
            and cfg.get("identitySettings") in (None, []) and cfg.get("registries") in (None, []))
    check_activation(cfg, t["scale"], "standby", identity)
    projection = native_template(t, stage, independent=True)
    require(projection["image"] == image and projection["revision"] == selected["revision"] and projection["grace"] == 60)
    by_name = {c["name"]: c for c in t["containers"]}
    require(by_name["supervisor"]["args"] == ["--eval", worker])
    direct, refs, side_values, side_refs = expected_bindings(stage, managed_client, binding, selected)
    exact_bindings(by_name["dispatcher"], direct, refs)
    exact_bindings(by_name["supervisor"], side_values, side_refs)
    secret_inventory(cfg, set(refs.values()) | set(side_refs.values()))
    return projection


def _verify_supplied_stopped(scope, stage, app, revisions, observed, managed_client, binding, sender_policy, image, worker):
    """Verify the exact selected v3 desired/active model on supplied observations.

    This is not current provider acquisition or completeness proof. The
    caller must independently qualify exhaustive revision/replica evidence,
    private account/recipient/key values and existing scope before actual use.
    """
    require(stage in ("TEST", "PROD") and isinstance(scope, str)
            and re.fullmatch(r"/subscriptions/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
                             + r"/resourcegroups/rg-intelliman-" + stage.lower() + r"/providers/", scope.lower()))
    selected_binding, _ = catalog.binding(binding, stage)
    selected = policy(sender_policy, selected_binding, stage)
    app_keys(app)
    require(isinstance(revisions, list) and bool(revisions))
    inactive_stopped = 0
    for row in revisions:
        revision_keys(row)
        props = row["properties"]
        # The fixed 2025-07-01 API lists Running, Processing, Stopped,
        # Degraded, Failed and Unknown. Only its canonical Stopped value
        # positively supports this stopped supplied-model check. A genuine
        # omission remains unobserved, not Stopped or complete inventory.
        if props.get("active") is False and "runningState" in props:
            require(props["runningState"] == "Stopped")
            inactive_stopped += 1
    revision_keys(observed, point=True)
    require(scoped_app(scope, stage, "sender", app, revisions, managed_client, stopped=True) == "Stopped")
    p = app["properties"]
    active, = [row for row in revisions if row["properties"]["active"] is True]
    require(p["latestRevisionName"] == p["latestReadyRevisionName"] == active["name"]
            and observed["id"].lower() == active["id"].lower() and observed["name"] == active["name"])
    for row in (active["properties"], observed["properties"]):
        require(row["active"] is True and type(row["replicas"]) is int and row["replicas"] == 0
                and ("provisioningState" not in row or row["provisioningState"] == "Provisioned")
                and row.get("provisioningError") in (None, "")
                and ("healthState" not in row or row["healthState"] in ("Healthy", "None"))
                and row["runningState"] == "Stopped")
    # The point's own template is independently compared, never the desired
    # template copied into both projections. Configuration supplies only the
    # same application's reference metadata; no secret values are observed.
    active_app = dict(app, properties=dict(p, template=observed["properties"]["template"]))
    desired = selected_projection(app, stage, managed_client, selected_binding, selected, image, worker)
    actual = selected_projection(active_app, stage, managed_client, selected_binding, selected, image, worker)
    projections = [desired, actual]
    has_list_template = "template" in active["properties"]
    if has_list_template:
        listed_template = active["properties"]["template"]
        # A supplied selected list template cannot silently disappear. Only
        # genuine field omission is allowed; explicit malformed/partial or
        # differently configured evidence refuses the same-model check.
        template_keys(listed_template)
        listed_app = dict(app, properties=dict(p, template=listed_template))
        projections.append(selected_projection(listed_app, stage, managed_client, selected_binding, selected, image, worker))
    for name in ("dispatcher", "supervisor"):
        # Omission on any view is allowed for provider-readonly storage
        # metadata, but every explicit observed quantity must agree across
        # *all* supplied views, not merely pairwise with an absent value.
        storage = [item["containers"][name].pop("ephemeralStorage") for item in projections]
        require(len({value for value in storage if value is not None}) <= 1)
    require(all(canonical(item) == canonical(desired) for item in projections[1:]))
    etag = app.get("etag")
    require(etag is None or isinstance(etag, str) and 0 < len(etag) <= 256)
    return {"suppliedSelectedSenderStoppedModelMatches": True, "suppliedReadyRevisionMatches": True,
            "suppliedRevisionReplicaCountsZero": True, "suppliedActiveListTemplateObserved": has_list_template,
            "suppliedInactiveStoppedStateCount": inactive_stopped, "selectedSecretReferenceNamesMatch": True, "completeNativeInventoryVerified": False,
            "currentNativeStateVerified": False, "actualSecretValuesVerified": False,
            "actualSenderAuthorityVerified": False, "policyContinuityVerified": False,
            "installationAuthorized": False, "activationAuthorized": False}

def verify_supplied_stopped(scope, stage, app, revisions, observed, managed_client, binding, sender_policy, image, worker):
    """Fixed-error public pure seam; never return private raw model fields."""
    try:
        return _verify_supplied_stopped(scope, stage, app, revisions, observed, managed_client, binding, sender_policy, image, worker)
    except (KeyError, TypeError, AttributeError, IndexError, RuntimeError):
        raise ValueError("Supplied independent sender model is malformed or unconfirmed.") from None
