"""Plan a one-time hosted operator upgrade without replacing its saved mount.

The planner has no cloud side effects. A native installer must install the
single client-secret reference and verify the separate auth policy before
submitting the planned external-ingress patch; the normal window controller
then remains responsible for bounded runtime access.
"""
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import re

from azure_onboarding_window import power
from hosted_operator_policy import VENDOR_IMAGE, allowed_hosts, exact_env, native_policy, onboarding_namespace, require, secret, selected_host, validate, value, westus2
from onboarding_release_schema import COMMON, LEGACY

SDK_IMAGE = "mcr.microsoft.com/dotnet/sdk@sha256:cfc63bfc6fbaab90db58e073df75f84b89b19fae78dcd685e4f4ab60a2de1e17"
CLIENT_SECRET = "onboarding-entra-client"


def policy(model, host):
    require(isinstance(host, str) and (host == model.stable_host or model.valid_host.fullmatch(host)))
    return {"properties": {
        "platform": {"enabled": True},
        "globalValidation": {"unauthenticatedClientAction": "RedirectToLoginPage",
                             "redirectToProvider": "azureactivedirectory", "excludedPaths": []},
        "httpSettings": {"requireHttps": True},
        "identityProviders": {"azureActiveDirectory": {
            "enabled": True, "registration": {"clientId": model.application_client,
                "clientSecretSettingName": CLIENT_SECRET,
                "openIdIssuer": f"https://login.microsoftonline.com/{model.tenant}/v2.0"},
            "validation": {"allowedAudiences": [model.application_client],
                "defaultAuthorizationPolicy": {"allowedPrincipals": {"identities": list(model.operator_principals)}}}}},
        "login": {"tokenStore": {"enabled": False}, "allowedExternalRedirectUrls": ["https://" + host]},
    }}


@dataclass(frozen=True)
class Plan:
    patch: dict
    policy: dict
    host: str
    previous_revision: str
    needs_secret: bool
    needs_native_policy: bool
    canonical_origin_repair: bool = False

    def summary(self):
        # No raw account, group, hostname, principal, credential, secret bearer,
        # environmental token or previous private revision is a public receipt.
        return {"requiresClientSecretSetup": self.needs_secret, "requiresNativeAuthSetup": self.needs_native_policy,
                "operatorPatchPrepared": bool(self.patch), "runtimeStarted": False}


def plan(app, auth, revisions, managed_environment, tags, model, bootstrap, *, reader_catalog, current_model=None,
         legacy_bootstrap=False, allow_canonical_origin_repair=False, report_phase=lambda _: None):
    report_phase("plan-target-provenance")
    require(type(reader_catalog) is bool and isinstance(bootstrap, str)
            and hashlib.sha256(bootstrap.encode()).hexdigest() == model.vendor_bootstrap_sha256)
    old_model = current_model or model
    require(current_model is not None or model.schema == LEGACY)
    require(all(getattr(old_model, field) == getattr(model, field) for field in (
        "scope", "stage", "tenant", "application_client", "operator_principals", "managed_client", "stable_host")))
    require(not (old_model.schema == COMMON and model.schema == LEGACY))
    schema_change = old_model.schema != model.schema
    report_phase("plan-stopped-power")
    state, replicas, previous = power(app, revisions, model)
    require(state == "Stopped" and replicas == 0 and isinstance(tags, dict)
            and not any(key.lower().startswith("intelliman-operator-") for key in tags))
    p = app["properties"]
    cfg, template = p["configuration"], p["template"]
    require(cfg["activeRevisionsMode"] == "Single" and (cfg.get("dapr") is None or cfg["dapr"].get("enabled") is False)
            and template["scale"]["minReplicas"] == 0 and template["scale"]["maxReplicas"] == 1
            and template["scale"].get("rules") in ([], None))
    require(managed_environment.get("id", "").lower() == model.environment_id.lower()
            and westus2(managed_environment.get("location")))
    report_phase("plan-managed-domain")
    domain = managed_environment.get("properties", {}).get("defaultDomain")
    require(isinstance(domain, str))
    default_host = model.name + "." + domain
    require(model.valid_host.fullmatch(default_host))
    host = default_host

    report_phase("plan-current-native-ingress")
    current_ingress = cfg.get("ingress")
    current_native = False
    if auth is not None:
        try:
            native_policy(auth, old_model, report_phase=report_phase)
            current_native = True
        except (ValueError, KeyError, TypeError, AttributeError):
            current_native = False
    if current_ingress is not None:
        # An already exposed app must retain its verified native policy;
        # this upgrade cannot repair an unrelated or unexpectedly open ingress.
        # Keep a failed native-policy phase visible; only move to an ingress
        # diagnostic once that existing policy was independently verified.
        require(current_native)
        report_phase("plan-existing-ingress-shape")
        require(current_ingress.get("fqdn") == default_host and current_ingress.get("external") is True
                and current_ingress.get("targetPort") == 8080 and current_ingress.get("allowInsecure") is False
                and current_ingress.get("additionalPortMappings") in (None, []))
        report_phase("plan-current-canonical-host")
        host = selected_host(current_ingress, old_model)
        require(selected_host(current_ingress, model) == host)
    # A same-stage canonical origin is required by native cookie-backed writes.
    # Permit only absent or the previously selected same-stage origin during this
    # one-time stopped migration; do not silently override unrelated redirects.
    current_exact = False
    redirects = None
    if current_native:
        report_phase("plan-current-native-redirect")
        redirects = auth["properties"].get("login", {}).get("allowedExternalRedirectUrls")
        require(redirects in (None, [], ["https://" + default_host], ["https://" + model.stable_host]))
        current_exact = redirects == ["https://" + host]
    report_phase("plan-existing-secret-reference-shape")
    names = cfg.get("secrets")
    require(isinstance(names, list) and all(isinstance(x, dict) and isinstance(x.get("name"), str) for x in names)
            and len({x["name"] for x in names}) == len(names))
    present = {x["name"] for x in names}
    report_phase("plan-existing-operator-runtime-references")
    require({"onboarding-operator", "onboarding-runtime"} <= present)
    report_phase("plan-existing-native-client-reference")
    needs_secret = CLIENT_SECRET not in present
    require(current_ingress is None or not needs_secret)
    repairing_origin = False
    projected_current_auth = auth
    if current_model is not None:
        if legacy_bootstrap:
            report_phase("plan-legacy-bootstrap-boundary")
            require(not schema_change and old_model.schema == LEGACY and current_ingress is None)
        else:
            # Every established installed model, including same-schema upgrades
            # and repairs, must independently verify its real active revision
            # and native scope before any mutation. Do not compare only desired
            # template or plan from a drifting live/previous revision.
            report_phase("plan-established-exact-canonical-origin")
            if allow_canonical_origin_repair:
                # A separate, protected, repair-only operation is admitted
                # exclusively for the observed legacy -> common transition
                # where the selected bound stable origin alone is missing.
                # No unrelated redirect, name, permission or native policy
                # drift is repairable. The app's actual stopped model and
                # existing auth excluding this single field were verified.
                report_phase("plan-missing-stable-origin-repair")
                require(schema_change and old_model.schema == LEGACY and model.schema == COMMON
                        and current_native and current_ingress is not None and not needs_secret
                        and host == model.stable_host and redirects in (None, [])
                        and isinstance(auth["properties"].get("login"), dict))
                repairing_origin = True
                projected_current_auth = deepcopy(auth)
                projected_current_auth["properties"]["login"]["allowedExternalRedirectUrls"] = ["https://" + host]
                # This is a projection of a one-field repair, never evidence
                # that the actual current native return origin is correct.
                report_phase("plan-current-active-template-with-only-canonical-origin-projected")
            else:
                require(current_ingress is not None and current_exact and not needs_secret)
                report_phase("plan-current-active-template")
            validate(app, projected_current_auth, revisions, old_model, stopped=True,
                     report_phase=lambda phase: report_phase("current-" + phase))
    require(not allow_canonical_origin_repair or repairing_origin)
    if schema_change:
        report_phase("plan-legacy-to-common-exact-migration")
        require(current_model is not None and not legacy_bootstrap and (current_exact or repairing_origin)
                and not needs_secret and current_ingress is not None)

    report_phase("plan-existing-container-images")
    containers = template["containers"]
    require(isinstance(containers, list) and len(containers) == 2)
    current = {item["name"]: item for item in containers}
    require(set(current) == {"operator", "onboarding-waha"})
    operator, waha = current["operator"], current["onboarding-waha"]
    old_image = operator.get("image")
    require(isinstance(old_image, str) and waha.get("image") == VENDOR_IMAGE and not operator.get("volumeMounts"))
    if current_model is not None:
        require(old_image == old_model.server_image)
    else:
        # Historical pre-hosted setup only. The native entrypoint supplies an
        # independently verified current_model for all installed releases.
        require(not schema_change and (re.fullmatch(r"docker\.io/niobiumnz/intelliman@sha256:[a-f0-9]{64}", old_image)
                or model.stage == "TEST" and old_image == SDK_IMAGE))
    report_phase("plan-existing-mounted-state")
    volumes, mounts = template.get("volumes"), waha.get("volumeMounts")
    require(isinstance(volumes, list) and len(volumes) == 1 and volumes[0].get("name") == "onboarding-auth"
            and volumes[0].get("storageType") == "AzureFile"
            and volumes[0].get("storageName") == "onboarding-sender-" + model.stage.lower()
            and not volumes[0].get("secrets") and isinstance(mounts, list) and len(mounts) == 1
            and mounts[0].get("volumeName") == "onboarding-auth" and mounts[0].get("mountPath") == "/mnt/onboarding"
            and not mounts[0].get("subPath"))

    report_phase("plan-existing-configuration-schema")
    old_env = exact_env(operator)
    old_prefix = onboarding_namespace(old_env, old_model)
    prefix = model.prefix
    require(value(old_env, "Intelliman__Environment") == model.stage and value(old_env, "Intelliman__Role") == "Dispatcher"
            and value(old_env, old_prefix + "ClientId") == model.managed_client)
    secret(old_env, old_prefix + "OperatorKey", "onboarding-operator")
    secret(old_env, old_prefix + "RuntimeKey", "onboarding-runtime")
    require(value(old_env, old_prefix + "TableEndpoint").rstrip("/") == f"https://intellimanstd{model.stage.lower()}.table.core.windows.net")
    # No source of arbitrary environment overrides. Preserve the historical
    # existing TEST logical links exactly, but not SDK build-time variables.
    values = {
        "ASPNETCORE_ENVIRONMENT": "Production", "ASPNETCORE_URLS": "http://0.0.0.0:8080", "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
        "AllowedHosts": allowed_hosts(host),
        "Intelliman__Environment": model.stage, "Intelliman__Role": "Dispatcher", "Intelliman__WhatsAppOnboarding__Enabled": "true",
        prefix + "TableEndpoint": value(old_env, old_prefix + "TableEndpoint"), prefix + "ClientId": model.managed_client,
        prefix + "HostedAccess__Enabled": "true", prefix + "HostedAccess__Host": host,
        prefix + "HostedAccess__OperatorPrincipals": ",".join(model.operator_principals), prefix + "RoutingDrafts__Enabled": "true",
        prefix + "RoutingDrafts__ReaderCatalogEnabled": "true" if reader_catalog else "false",
    }
    report_phase("plan-saved-link-configuration")
    legacy = old_prefix + "LegacyLinksJson"
    structured = [name for name in old_env if name.startswith(old_prefix+"LegacyLinks__")]
    require(not (legacy in old_env and structured) and len(structured) <= 1024)
    if legacy in old_env:
        values[prefix + "LegacyLinksJson"] = value(old_env, legacy)
    for name in structured:
        suffix = name[len(old_prefix):]
        require(re.fullmatch(r"LegacyLinks__[A-Za-z0-9_.-]{1,128}__(?:VerifiedAtUtc|GroupAliases__[0-9]{1,4})", suffix))
        values[prefix + suffix] = value(old_env,name)
    # AI queue routing is exposed only with a verified installed capability.
    # The first hosted upgrade does not install or activate that optional role.
    require(value(old_env, old_prefix + "RoutingDrafts__PreprocessingEnabled") == "false"
            if old_prefix + "RoutingDrafts__PreprocessingEnabled" in old_env else True)
    require(not any(name.startswith(old_prefix + "RoutingDrafts__RewriteProfiles__") for name in old_env))
    # Idempotence is based on the actual installed model, not a previous
    # command response. Already installed stopped hosted state needs no patch.
    if current_exact and not needs_secret and current_ingress is not None and not schema_change and old_image == model.server_image:
        try:
            validate(app, auth, revisions, model, stopped=True)
            if value(old_env, prefix + "RoutingDrafts__Enabled") == "true" and value(
                    old_env, prefix + "RoutingDrafts__ReaderCatalogEnabled") == values[prefix + "RoutingDrafts__ReaderCatalogEnabled"]:
                return Plan({}, policy(model, host), host, previous, False, False)
        except (ValueError, KeyError, TypeError, AttributeError):
            pass
    report_phase("plan-target-template-projection")
    operator_new = {"name": "operator", "image": model.server_image,
        "env": [{"name": k, "value": v} for k, v in values.items()] +
               [{"name": prefix + suffix, "secretRef": target} for suffix, target in (
                   ("OperatorKey", "onboarding-operator"), ("RuntimeKey", "onboarding-runtime"))],
        "resources": {"cpu": 1.0, "memory": "2Gi"}}
    vendor_new = {"name": "onboarding-waha", "image": VENDOR_IMAGE, "command": ["/usr/local/bin/node"],
        "args": ["--eval", bootstrap],
        "env": [{"name": k, "value": v} for k, v in {
            "WHATSAPP_API_PORT": "3108", "WHATSAPP_DEFAULT_ENGINE": "NOWEB", "WHATSAPP_SWAGGER_ENABLED": "False",
            "WAHA_DASHBOARD_ENABLED": "False", "WAHA_PRINT_QR": "False"}.items()] +
            [{"name": "WAHA_API_KEY", "secretRef": "onboarding-runtime"}],
        "probes": [
            {"type": "Startup", "tcpSocket": {"port": 3108}, "periodSeconds": 2, "timeoutSeconds": 1, "failureThreshold": 30},
            {"type": "Readiness", "tcpSocket": {"port": 3108}, "periodSeconds": 3, "timeoutSeconds": 1, "failureThreshold": 3}],
        "volumeMounts": deepcopy(mounts), "resources": {"cpu": 0.5, "memory": "1Gi"}}
    ingress = {"external": True, "allowInsecure": False, "targetPort": 8080, "transport": "auto",
               "additionalPortMappings": []}
    if current_ingress is not None and current_ingress.get("customDomains"):
        # Ingress is a non-versioned property. Carry the existing binding
        # through each app-template installation instead of losing TLS.
        ingress["customDomains"] = deepcopy(current_ingress["customDomains"])
    patch = {"properties": {"configuration": {"ingress": ingress},
        "template": {"containers": [operator_new, vendor_new],
                     "scale": {"minReplicas": 0, "maxReplicas": 1, "rules": []}, "terminationGracePeriodSeconds": 60}}}
    # A repair-only body preserves the observed existing auth properties
    # exactly, including disabled provider defaults and noncredential settings.
    # Only the one missing canonical return origin is different. Other
    # installation/bootstrap paths retain their previous exact policy builder.
    desired = ({"properties": deepcopy(projected_current_auth["properties"])}
               if repairing_origin else policy(model, host))
    # Independently pass the same native window admission checks on the planned
    # model, not a second set of relaxed checks. The actual installer must pass
    # them again on real ARM readback before allowing the window to open.
    after = deepcopy(app)
    after["properties"]["configuration"]["ingress"] = {**ingress, "fqdn": default_host}
    after["properties"]["template"].update(patch["properties"]["template"])
    after["properties"]["configuration"]["secrets"] = [{"name": name} for name in sorted(present | {CLIENT_SECRET})]
    # This is explicitly the projected target, not active-revision evidence.
    # The native installer must independently verify the real revision result.
    projected = deepcopy(revisions)
    row, = [item for item in projected if item["name"] == previous and item["properties"]["active"]]
    row["properties"]["template"] = deepcopy(after["properties"]["template"])
    after["properties"]["latestRevisionName"] = previous
    report_phase("plan-target-projected-validation")
    validate(after, {"id": model.app_id + "/authConfigs/current", **desired}, projected, model, stopped=True,
             report_phase=lambda phase:report_phase("projected-" + phase))
    return Plan(patch, desired, host, previous, needs_secret, not current_exact, repairing_origin)
