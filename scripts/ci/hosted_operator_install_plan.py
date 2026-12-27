"""Plan a one-time hosted operator upgrade without replacing its saved mount.

The planner has no cloud side effects. A native installer must install the
single client-secret reference and verify the separate auth policy before
submitting the planned external-ingress patch; the normal window controller
then remains responsible for bounded runtime access.
"""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import ipaddress
import json
import re

from azure_onboarding_window import power
from hosted_operator_policy import VENDOR_IMAGE, allowed_hosts, exact_env, native_policy, onboarding_namespace, require, secret, selected_host, typed_environment_domain, typed_resource_coordinate, validate, value, westus2
from onboarding_release_schema import COMMON, LEGACY
from hosted_operator_writable_model import merge_template_patch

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


# Exact 2025-07-01 Microsoft.App/containerApps Ingress contract. FQDN is
# provider-issued (not a request property); exposedPort is TCP-only. An
# established HTTP ingress is not a license to reconstruct a default policy.
INGRESS_FIELDS = frozenset((
    "additionalPortMappings", "allowInsecure", "clientCertificateMode", "corsPolicy",
    "customDomains", "exposedPort", "external", "fqdn", "ipSecurityRestrictions",
    "stickySessions", "targetPort", "traffic", "transport"))
BASE_INGRESS = {"external": True, "allowInsecure": False, "targetPort": 8080,
                "transport": "auto", "additionalPortMappings": []}


def bounded_text(v):
    return isinstance(v, str) and 0 < len(v) <= 4096 and not any(ord(c) < 32 or ord(c) == 127 for c in v)


def bounded_array(v):
    return isinstance(v, list) and len(v) <= 256


def shape(v, allowed, required=()):
    require(isinstance(v, dict) and set(required) <= set(v) <= set(allowed))


@contextmanager
def ingress_diagnostic(report_phase, phase):
    """Report one fixed failure category, never an observed field or value."""
    try:
        yield
    except (ValueError, KeyError, TypeError, AttributeError):
        report_phase(phase)
        raise


def checked_ingress(ingress, *, report_phase=lambda _: None, current_revision=None):
    """Validate known ingress values for private semantic custody only.

    This accepts only the single latest-revision HTTP listener. The established
    template-only PATCH never writes any of these sampled ingress values.
    Refuse any unknown field or incompatible routing before native writes.
    Diagnostics only distinguish fixed predicates which already refuse.
    """
    with ingress_diagnostic(report_phase, "plan-ingress-object"):
        require(isinstance(ingress, dict))
    with ingress_diagnostic(report_phase, "plan-ingress-required-fields"):
        require({"fqdn", "external", "allowInsecure", "targetPort", "transport"} <= set(ingress))
    with ingress_diagnostic(report_phase, "plan-ingress-unknown-fields"):
        require(set(ingress) <= INGRESS_FIELDS)
    with ingress_diagnostic(report_phase, "plan-ingress-fqdn-value"):
        require(bounded_text(ingress["fqdn"]))
    with ingress_diagnostic(report_phase, "plan-ingress-external"):
        require(ingress["external"] is True)
    with ingress_diagnostic(report_phase, "plan-ingress-allow-insecure"):
        require(ingress["allowInsecure"] is False)
    with ingress_diagnostic(report_phase, "plan-ingress-target-port"):
        require(type(ingress["targetPort"]) is int and ingress["targetPort"] == 8080)
    with ingress_diagnostic(report_phase, "plan-ingress-transport"):
        transport = ingress["transport"]
        # Azure's ContainerAppIngressTransportMethod uses case-insensitive
        # equality for its documented tokens. Accept only the three explicit
        # ASCII HTTP modes, not TCP, missing/null, whitespace or other values.
        require(isinstance(transport, str) and transport.isascii()
                and transport.lower() in ("auto", "http", "http2"))
    with ingress_diagnostic(report_phase, "plan-ingress-additional-ports"):
        require(ingress.get("additionalPortMappings") in (None, []))
    exposed = ingress.get("exposedPort")
    with ingress_diagnostic(report_phase, "plan-ingress-exposed-port"):
        require(exposed is None or (type(exposed) is int and exposed == 0))
    with ingress_diagnostic(report_phase, "plan-ingress-client-certificate-mode"):
        require(ingress.get("clientCertificateMode") in (None, "ignore", "accept", "require"))

    domains = ingress.get("customDomains")
    if domains is not None:
        with ingress_diagnostic(report_phase, "plan-ingress-custom-domains"):
            require(bounded_array(domains))
        for row in domains:
            with ingress_diagnostic(report_phase, "plan-ingress-custom-domain-entry-shape"):
                shape(row, ("name", "bindingType", "certificateId"), ("name", "bindingType"))
            with ingress_diagnostic(report_phase, "plan-ingress-custom-domain-entry-value"):
                require(bounded_text(row["name"]) and row["bindingType"] in ("Disabled", "SniEnabled")
                        and (row.get("certificateId") is None or bounded_text(row["certificateId"])))
        with ingress_diagnostic(report_phase, "plan-ingress-custom-domain-duplicates"):
            require(len({row["name"].casefold() for row in domains}) == len(domains))

    rules = ingress.get("ipSecurityRestrictions")
    if rules is not None:
        with ingress_diagnostic(report_phase, "plan-ingress-ip-restrictions"):
            require(bounded_array(rules))
        for row in rules:
            with ingress_diagnostic(report_phase, "plan-ingress-ip-rule-shape"):
                shape(row, ("action", "description", "ipAddressRange", "name"),
                      ("action", "ipAddressRange", "name"))
            with ingress_diagnostic(report_phase, "plan-ingress-ip-rule-value"):
                require(row["action"] in ("Allow", "Deny") and bounded_text(row["name"])
                        and bounded_text(row["ipAddressRange"])
                        and "/" in row["ipAddressRange"]
                        and (row.get("description") is None or row.get("description") == ""
                             or bounded_text(row["description"])))
            # Azure specifies CIDR. Validate without changing the received text.
            with ingress_diagnostic(report_phase, "plan-ingress-ip-rule-cidr"):
                ipaddress.ip_network(row["ipAddressRange"], strict=False)
        with ingress_diagnostic(report_phase, "plan-ingress-ip-rule-cohort"):
            require(len({row["name"].casefold() for row in rules}) == len(rules)
                    and len({row["action"] for row in rules}) <= 1)

    cors = ingress.get("corsPolicy")
    if cors is not None:
        arrays = ("allowedHeaders", "allowedMethods", "allowedOrigins", "exposeHeaders")
        with ingress_diagnostic(report_phase, "plan-ingress-cors-shape"):
            shape(cors, (*arrays, "allowCredentials", "maxAge"))
        with ingress_diagnostic(report_phase, "plan-ingress-cors-arrays"):
            for key in arrays:
                values = cors.get(key)
                require(values is None or bounded_array(values) and all(bounded_text(v) for v in values))
        credentials, age = cors.get("allowCredentials"), cors.get("maxAge")
        with ingress_diagnostic(report_phase, "plan-ingress-cors-credentials"):
            require(credentials is None or type(credentials) is bool)
        with ingress_diagnostic(report_phase, "plan-ingress-cors-max-age"):
            require(age is None or type(age) is int and 0 <= age <= 2147483647)

    sticky = ingress.get("stickySessions")
    if sticky is not None:
        with ingress_diagnostic(report_phase, "plan-ingress-sticky-shape"):
            shape(sticky, ("affinity",), ("affinity",))
        with ingress_diagnostic(report_phase, "plan-ingress-sticky-affinity"):
            require(sticky["affinity"] in ("none", "sticky"))

    traffic = ingress.get("traffic")
    if traffic not in (None, []):
        with ingress_diagnostic(report_phase, "plan-ingress-traffic-count"):
            require(isinstance(traffic, list) and len(traffic) == 1)
        row = traffic[0]
        with ingress_diagnostic(report_phase, "plan-ingress-traffic-shape"):
            shape(row, ("latestRevision", "weight", "label", "revisionName"), ("latestRevision", "weight"))
        # An explicit revision or named traffic label is not a stopped
        # single-revision image upgrade. Do not retarget or remove either.
        with ingress_diagnostic(report_phase, "plan-ingress-traffic-latest"):
            require(row["latestRevision"] is True)
        with ingress_diagnostic(report_phase, "plan-ingress-traffic-weight"):
            require(type(row["weight"]) is int and row["weight"] == 100)
        label = row.get("label")
        if label is not None:
            report_phase("plan-ingress-traffic-label-empty" if label == "" else "plan-ingress-traffic-label-present")
        require(label is None)
        revision = row.get("revisionName")
        if revision is not None:
            # Only a fixed comparison category; never emit the revision name.
            report_phase("plan-ingress-traffic-revision-empty" if revision == "" else
                         "plan-ingress-traffic-revision-current" if isinstance(revision, str)
                         and current_revision is not None and revision == current_revision else
                         "plan-ingress-traffic-revision-present")
        require(revision is None)

    # Exclude provider-issued FQDN from this subordinate property view and
    # inactive TCP-only exposedPort. FQDN is bound separately in the identity.
    # Nullable unset optionals are not configured values. This view is only
    # compared, not sent back to Azure for an established ingress.
    body = deepcopy({k: v for k, v in ingress.items() if k not in ("fqdn", "exposedPort") and v is not None})
    # Canonicalize only this documented enum's casing for private comparison;
    # keep distinct HTTP modes and never write back sampled established ingress.
    body["transport"] = transport.lower()
    return body


def ingress_identity(ingress, *, report_phase=lambda _: None, current_revision=None):
    if ingress is None:
        return None
    body = checked_ingress(ingress, report_phase=report_phase, current_revision=current_revision)
    # Documented no-extra-port/no-rule/no-domain, default no sticky affinity
    # and single latest revision may have equivalent empty/explicit shapes.
    # Other fields, including mTLS and CORS, retain exact observed values.
    for key in ("additionalPortMappings", "customDomains", "ipSecurityRestrictions"):
        body.setdefault(key, [])
    body.setdefault("stickySessions", {"affinity": "none"})
    if body.get("traffic") in (None, []):
        body["traffic"] = [{"latestRevision": True, "weight": 100}]
    else:
        body["traffic"] = [{k: v for k, v in body["traffic"][0].items() if v is not None}]
    return hashlib.sha256(json.dumps({"fqdn": ingress["fqdn"], **body}, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


@dataclass(frozen=True)
class Plan:
    patch: dict
    policy: dict
    host: str
    previous_revision: str
    needs_secret: bool
    needs_native_policy: bool
    current_ingress_identity: str | None
    target_ingress_identity: str

    def summary(self):
        # No raw account, group, hostname, principal, credential, secret bearer,
        # environmental token or previous private revision is a public receipt.
        return {"requiresClientSecretSetup": self.needs_secret, "requiresNativeAuthSetup": self.needs_native_policy,
                "operatorPatchPrepared": bool(self.patch), "runtimeStarted": False}


def plan(app, auth, revisions, managed_environment, tags, model, bootstrap, *, reader_catalog, current_model=None,
         legacy_bootstrap=False, report_phase=lambda _: None):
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
    require(isinstance(managed_environment, dict))
    environment_id = managed_environment.get("id")
    require(typed_resource_coordinate(environment_id, "microsoft.app", "managedenvironments")
            and environment_id.lower() == model.environment_id.lower()
            and westus2(managed_environment.get("location")))
    report_phase("plan-managed-domain")
    properties = managed_environment.get("properties")
    require(isinstance(properties, dict))
    domain = properties.get("defaultDomain")
    require(typed_environment_domain(domain))
    default_host = model.name + "." + domain
    require(model.valid_host.fullmatch(default_host))
    host = default_host

    report_phase("plan-current-native-ingress")
    current_ingress = cfg.get("ingress")
    ingress = deepcopy(BASE_INGRESS)
    current_ingress_identity = None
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
        with ingress_diagnostic(report_phase, "plan-ingress-fqdn-binding"):
            require(isinstance(current_ingress, dict) and current_ingress.get("fqdn") == default_host)
        current_ingress_identity = ingress_identity(current_ingress, report_phase=report_phase,
                                                    current_revision=previous)
        report_phase("plan-current-canonical-host")
        host = selected_host(current_ingress, old_model)
        require(selected_host(current_ingress, model) == host)
    target_ingress_identity = (current_ingress_identity if current_ingress is not None
                               else ingress_identity({**ingress, "fqdn": default_host}))
    # A same-stage canonical origin is required by native cookie-backed writes.
    # An established exposed model must already have its exact verified origin;
    # never silently override absent or unrelated redirects during an upgrade.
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
            require(current_ingress is not None and current_exact and not needs_secret)
            report_phase("plan-current-active-template")
            validate(app, auth, revisions, old_model, stopped=True,
                     report_phase=lambda phase: report_phase("current-" + phase))
    if schema_change:
        report_phase("plan-legacy-to-common-exact-migration")
        require(current_model is not None and not legacy_bootstrap and current_exact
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
                return Plan({}, policy(model, host), host, previous, False, False,
                            current_ingress_identity, target_ingress_identity)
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
    patch = {"properties": {"template": {"containers": [operator_new, vendor_new],
        "scale": {"minReplicas": 0, "maxReplicas": 1, "rules": []}, "terminationGracePeriodSeconds": 60}}}
    # The pinned 2025-07-01 update contract is JSON Merge Patch. Do not
    # resubmit non-versioned configuration for an established app: a stale
    # explicit ingress snapshot could otherwise overwrite a concurrently
    # tightened access policy. Only initial absent ingress needs creation.
    if current_ingress is None:
        patch["properties"]["configuration"] = {"ingress": ingress}
    desired = policy(model, host)
    # Independently pass the same native window admission checks on the planned
    # model, not a second set of relaxed checks. The actual installer must pass
    # them again on real ARM readback before allowing the window to open.
    after = deepcopy(app)
    if current_ingress is None:
        after["properties"]["configuration"]["ingress"] = {**ingress, "fqdn": default_host}
    after["properties"]["template"] = merge_template_patch(after["properties"]["template"], patch["properties"]["template"])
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
    return Plan(patch, desired, host, previous, needs_secret, not current_exact,
                current_ingress_identity, target_ingress_identity)
