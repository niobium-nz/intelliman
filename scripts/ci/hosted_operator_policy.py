"""Exact metadata-only admission for the authenticated onboarding operator.

This module neither starts nor mutates an Azure resource. The native browser
controller uses the same validator before opening or after changing the host.
"""
from dataclasses import dataclass
import hashlib
import re
from uuid import UUID
from onboarding_release_schema import COMMON, LEGACY, PREFIX, configuration_prefix

APP_API = "2025-07-01"
AUTH_API = "2025-07-01"
VENDOR_IMAGE = "docker.io/devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf"
PERMANENT_HOSTS = {"TEST": "test.intelliman.niobium.co.nz", "PROD": "intelliman.niobium.co.nz"}


def require(condition):
    if not condition:
        raise ValueError("Hosted operator metadata or native authentication is not verified.")


def typed_region_coordinate(location):
    # Bound the independently returned literal ASCII region identifier or
    # its display-name tokens. For this exact expected region recognize only
    # its documented identifier/display form, not arbitrary whitespace or
    # Unicode casefold lookalikes.
    if (not isinstance(location, str) or not 1 <= len(location) <= 64
            or not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*(?: [A-Za-z0-9]+)*", location)):
        return None
    literal = location.lower()
    normalized = literal.replace(" ", "")
    if normalized == "westus2" and literal not in ("westus2", "west us 2"):
        return None
    return normalized


def westus2(location):
    return typed_region_coordinate(location) == "westus2"


def typed_app_name(name):
    # ARM Container Apps names are 2–32 ASCII letters/digits/hyphens,
    # starting with a letter and ending alphanumeric. Returned casing is
    # representation only; Unicode casefold aliases are not resource names.
    return (isinstance(name, str) and name.isascii()
            and re.fullmatch(r"[a-z][a-z0-9-]{0,30}[a-z0-9]", name.lower()) is not None)


def same_name(observed, expected):
    return typed_app_name(observed) and typed_app_name(expected) and observed.lower() == expected.lower()


def guid(value):
    try:
        require(isinstance(value, str) and re.fullmatch(r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}", value))
        result = UUID(value)
        require(result.int > 0)
        return str(result)
    except (ValueError, TypeError, AttributeError) as error:
        raise ValueError("Hosted operator identifier not verified.") from error


def typed_resource_coordinate(value, provider, resource_type):
    # A positive different identity must itself be a well-formed bounded
    # ARM coordinate, not a malformed string which merely contains slashes.
    # Resource-group and managed-identity name syntax follows Microsoft ARM
    # naming rules; for managed environments accept only canonical simple
    # path segments (unrecognized/malformed evidence remains incomplete).
    if not isinstance(value, str) or len(value) > 1024:
        return False
    parts = value.split("/")
    if len(parts) != 9 or parts[0] != "" or not all(parts[i].isascii() for i in (1,3,5,6,7)) \
            or parts[1].casefold() != "subscriptions" \
            or parts[3].casefold() != "resourcegroups" or parts[5].casefold() != "providers" \
            or parts[6].casefold() != provider or parts[7].casefold() != resource_type:
        return False
    try:
        guid(parts[2])
    except ValueError:
        return False
    group, name = parts[4], parts[8]
    if (not 1 <= len(group) <= 90 or group.endswith(".")
            or not all(ch.isalpha() or ch.isdecimal() or ch in "_.-()" for ch in group)):
        return False
    if resource_type == "userassignedidentities":
        return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{2,127}", name))
    if resource_type == "managedenvironments":
        return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.()-]{0,127}", name))
    return False


def operator_ids(value):
    """A single protected comma-separated set drives both platform and app."""
    require(isinstance(value, str) and bool(value))
    return exact_operator_ids(value.split(","))


def exact_operator_ids(values):
    require(isinstance(values, (list, tuple)) and bool(values))
    ids = tuple(sorted(guid(item) for item in values))
    require(len(set(ids)) == len(ids))
    return ids


def props(value):
    require(isinstance(value, dict) and isinstance(value.get("properties"), dict))
    return value["properties"]


def allowed_hosts(host):
    # Kestrel's separate Host Filtering middleware uses AllowedHosts; the
    # native authentication and application-specific host checks are not a
    # substitute. Keep loopback probes and the exact selected ingress only.
    return "localhost;127.0.0.1;[::1];" + host


def exact_env(container):
    entries = container.get("env")
    require(isinstance(entries, list) and all(isinstance(entry, dict) and isinstance(entry.get("name"), str) for entry in entries))
    values = {entry["name"]: entry for entry in entries}
    require(len(values) == len(entries) == len({key.casefold() for key in values}))
    return values


ONBOARDING_FIELDS = {"TableEndpoint", "ClientId", "OperatorKey", "RuntimeKey", "TenantId", "TokenFile",
                     "LegacyLinksJson", "LegacyLinks", "RoutingDrafts", "HostedAccess"}


def canonical_host(host):
    return isinstance(host, str) and 3 <= len(host) <= 253 and bool(re.fullmatch(
        r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?", host))


def typed_environment_domain(domain):
    # An ACA managed environment's default domain is a canonical DNS name
    # in the provider namespace, with one environment label and one region
    # label. A malformed URL/control/confusable is not positive evidence.
    return (isinstance(domain, str) and canonical_host(domain)
            and re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?[.][a-z0-9]+[.]azurecontainerapps[.]io",
                             domain) is not None)


def onboarding_namespace(env, expected):
    prefix = expected.prefix
    for name in env:
        if not name.casefold().startswith(PREFIX.casefold()):
            continue
        if name == PREFIX + "Enabled":
            continue
        require(name.startswith(prefix) and name[len(prefix):].split("__", 1)[0] in ONBOARDING_FIELDS)
    require(prefix+"LegacyLinks" not in env)
    return prefix


def value(env, key):
    entry = env.get(key, {})
    require(isinstance(entry, dict) and entry.get("name") == key and isinstance(entry.get("value"), str)
            and entry.get("secretRef") in (None, ""))
    return entry["value"]


def secret(env, key, name):
    entry = env.get(key)
    require(isinstance(entry, dict) and entry.get("name") == key and entry.get("secretRef") == name
            and entry.get("value") in (None, "", "*******"))


@dataclass(frozen=True)
class Expected:
    scope: str
    stage: str
    server_image: str
    tenant: str
    application_client: str
    operator_principals: tuple[str, ...]
    managed_client: str
    vendor_bootstrap_sha256: str
    schema: str = LEGACY
    configured_stable_host: str | None = None

    def __post_init__(self):
        require(self.stage in ("TEST", "PROD") and
                re.fullmatch(r"/subscriptions/[a-fA-F0-9-]{36}/resourceGroups/rg-intelliman-"
                             + self.stage.lower() + r"/providers/", self.scope))
        guid(self.scope.split("/")[2])
        require(isinstance(self.server_image, str) and
                re.fullmatch(r"docker\.io/niobiumnz/intelliman@sha256:[a-f0-9]{64}", self.server_image))
        require(all(guid(item) == item for item in (self.tenant, self.application_client, self.managed_client)))
        require(self.operator_principals == exact_operator_ids(self.operator_principals))
        require(isinstance(self.vendor_bootstrap_sha256, str) and re.fullmatch(r"[a-f0-9]{64}", self.vendor_bootstrap_sha256))

        # Legacy immutable images had an embedded alias mapping. It is valid
        # only for that verified legacy schema. New runtime image admission
        # requires an explicit control-plane configured canonical alias.
        require(self.schema in (LEGACY, COMMON))
        if self.schema == COMMON:
            require(canonical_host(self.configured_stable_host) and not self.valid_host.fullmatch(self.configured_stable_host))
        elif self.configured_stable_host is not None:
            require(self.configured_stable_host == PERMANENT_HOSTS[self.stage])

    @property
    def prefix(self):
        return configuration_prefix(self.schema, self.stage)

    @property
    def stable_host(self):
        return self.configured_stable_host if self.schema == COMMON else PERMANENT_HOSTS[self.stage]

    @property
    def name(self):
        return f"intelliman-onboarding-{self.stage.lower()}"

    @property
    def app_id(self):
        return self.scope + "Microsoft.App/containerApps/" + self.name

    @property
    def environment_id(self):
        return self.scope + "Microsoft.App/managedEnvironments/intelliman-aca-" + self.stage.lower()

    @property
    def identity_id(self):
        return self.scope + "Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-dispatcher-" + self.stage.lower() + "-identity"

    @property
    def valid_host(self):
        return re.compile(re.escape(self.name) + r"\.[a-z0-9-]+\.westus2\.azurecontainerapps\.io")


def exact_managed_certificate(certificate, expected):
    # The managed certificate GET/PUT resource path ends in one actual
    # managedCertificateName under this exact environment. Preserve the
    # reviewed simple ASCII friendly-name characters with a conservative
    # local bound; URI dot segments do not identify a certificate resource.
    if not isinstance(certificate, str) or not certificate.isascii():
        return False
    parent = expected.environment_id + "/managedCertificates/"
    if not certificate.lower().startswith(parent.lower()):
        return False
    name = certificate[len(parent):]
    return (re.fullmatch(r"[A-Za-z0-9_.-]{1,255}", name) is not None
            and bool(name.strip(".")))


def selected_host(ingress, expected):
    """Use the stage's stable alias only after exact same-environment TLS binding.

    During one-time DNS/certificate setup, the generated app hostname remains
    the canonical UI host. Never substitute the other environment or infer a
    certificate merely from DNS. Preserve additional ingress metadata in the
    installer; only the selected exact hostname reaches the application.
    """
    host = ingress.get("fqdn")
    require(canonical_host(host) and expected.valid_host.fullmatch(host))
    domains = ingress.get("customDomains") or []
    require(isinstance(domains, list) and all(isinstance(row, dict) and isinstance(row.get("name"), str) for row in domains))
    alias = expected.stable_host
    matches = [row for row in domains if row["name"].isascii() and canonical_host(row["name"].lower())
               and row["name"].lower() == alias]
    require(len(matches) <= 1)
    if not matches:
        return host
    row = matches[0]
    kind, certificate = row.get("bindingType"), row.get("certificateId")
    if kind == "Disabled" and not certificate:
        return host
    require(kind == "SniEnabled" and exact_managed_certificate(certificate, expected))
    return alias


def native_policy(auth, expected, host=None, *, report_phase=lambda _: None):
    report_phase("auth-scoped-resource")
    require(isinstance(auth, dict) and isinstance(auth.get("id"), str)
            and auth["id"].lower() == (expected.app_id + "/authConfigs/current").lower())
    p = props(auth)
    report_phase("auth-global-validation")
    require(p.get("platform", {}).get("enabled") is True
            and p.get("globalValidation", {}).get("unauthenticatedClientAction") == "RedirectToLoginPage"
            and p["globalValidation"].get("redirectToProvider") == "azureactivedirectory"
            and p["globalValidation"].get("excludedPaths") in (None, [])
            and p.get("httpSettings", {}).get("requireHttps") is True)
    report_phase("auth-identity-providers")
    providers = p.get("identityProviders")
    require(isinstance(providers, dict) and isinstance(providers.get("azureActiveDirectory"), dict))
    # Azure may serialize other disabled provider defaults; no other enabled provider is permitted.
    for name, provider in providers.items():
        if name == "azureActiveDirectory":
            continue
        if name == "customOpenIdConnectProviders":
            require(isinstance(provider, dict) and all(isinstance(item, dict) and item.get("enabled") is False
                                                       for item in provider.values()))
        else:
            require(isinstance(provider, dict) and provider.get("enabled") in (False, None))
    report_phase("auth-entra-registration")
    aad = providers["azureActiveDirectory"]
    registration = aad.get("registration", {})
    validation = aad.get("validation", {})
    require(aad.get("enabled") is True and guid(registration.get("clientId")) == expected.application_client
            and registration.get("clientSecretSettingName") == "onboarding-entra-client"
            and registration.get("openIdIssuer") == f"https://login.microsoftonline.com/{expected.tenant}/v2.0"
            and validation.get("allowedAudiences") == [expected.application_client])
    report_phase("auth-operator-authorization")
    policy = validation.get("defaultAuthorizationPolicy", {})
    allowed = policy.get("allowedPrincipals", {})
    require(isinstance(allowed.get("identities"), list)
            and exact_operator_ids(allowed["identities"]) == expected.operator_principals and allowed.get("groups") in (None, [])
            and policy.get("allowedApplications") in (None, [], [expected.application_client])
            and p.get("login", {}).get("tokenStore", {}).get("enabled", False) is False)
    if host is not None:
        report_phase("auth-canonical-redirect")
        require(isinstance(host, str) and (host == expected.stable_host or expected.valid_host.fullmatch(host))
                and p.get("login", {}).get("allowedExternalRedirectUrls") == ["https://" + host])


def validate(app, auth, revisions, expected, *, stopped, require_ready=True, report_phase=lambda _: None):
    try:
        return checked_metadata(app, auth, revisions, expected, stopped=stopped, require_ready=require_ready, report_phase=report_phase)
    except (AttributeError, KeyError, TypeError) as error:
        raise ValueError("Hosted operator metadata or native authentication is not verified.") from error


def resource_quantity(value):
    # The checked Consumption operator uses Kubernetes binary memory units.
    # Keep quantity strings exact (no broad normalization of writable input).
    if not isinstance(value,str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,3})(?:\.[0-9]{1,3})?(?:Mi|Gi)",value):
        return False
    return float(value[:-2])>0


def checked_resources(raw):
    # Microsoft.App stable 2025-07-01 CommonDefinitions/ContainerResources
    # declares cpu and memory writable and ephemeralStorage readOnly. Never
    # mistake a missing returned provider-computed quantity for a writable
    # template change. Refuse unknown fields and malformed resource evidence.
    require(isinstance(raw,dict) and set(raw)<={"cpu","memory","ephemeralStorage"}
            and type(raw.get("cpu")) in (int,float) and 0<raw["cpu"]<=4
            and resource_quantity(raw.get("memory")))
    ephemeral=raw.get("ephemeralStorage")
    require(ephemeral in (None,"") or resource_quantity(ephemeral))
    return (raw["cpu"],raw["memory"],ephemeral or None)


def checked_template(template, expected, host, *, report_phase=lambda _: None):
    report_phase("template-scale")
    require(isinstance(template, dict))
    scale = template.get("scale", {})
    require(type(scale.get("minReplicas")) is int and scale["minReplicas"] in (0, 1)
            and type(scale.get("maxReplicas")) is int and scale["maxReplicas"] == 1 and scale.get("rules") in (None, []))
    report_phase("template-containers")
    containers = template.get("containers")
    require(isinstance(containers, list) and len(containers) == 2 and all(isinstance(item, dict) for item in containers))
    by_name = {item.get("name"): item for item in containers}
    require(set(by_name) == {"operator", "onboarding-waha"} and by_name["operator"].get("image") == expected.server_image
            and by_name["onboarding-waha"].get("image") == VENDOR_IMAGE)
    operator, vendor = by_name["operator"], by_name["onboarding-waha"]
    require(template.get("initContainers") in (None, []) and operator.get("command") in (None, []) and operator.get("args") in (None, []))
    report_phase("template-onboarding-config")
    env = exact_env(operator)
    prefix = onboarding_namespace(env, expected)
    require(value(env, "ASPNETCORE_URLS") == "http://0.0.0.0:8080"
            and value(env, "AllowedHosts") == allowed_hosts(host)
            and value(env, "Intelliman__Environment") == expected.stage and value(env, "Intelliman__Role") == "Dispatcher"
            and value(env, "Intelliman__WhatsAppOnboarding__Enabled") == "true"
            and guid(value(env, prefix + "ClientId")) == expected.managed_client
            and value(env, prefix + "TableEndpoint").rstrip("/") == f"https://intellimanstd{expected.stage.lower()}.table.core.windows.net"
            and value(env, prefix + "HostedAccess__Enabled") == "true"
            and value(env, prefix + "HostedAccess__Host") == host
            and operator_ids(value(env, prefix + "HostedAccess__OperatorPrincipals")) == expected.operator_principals
            and prefix + "HostedAccess__OperatorPrincipal" not in env)
    # The dedicated operator template is generated by the installer. Match
    # its admitted configuration, not arbitrary overrides that happen to be
    # identical on desired/active revisions. Other roles, watchers, probes
    # or runtime configuration require their own explicit reviewed model.
    report_phase("template-allowed-config")
    config_keys = {"ASPNETCORE_URLS", "ASPNETCORE_ENVIRONMENT", "DOTNET_CLI_TELEMETRY_OPTOUT",
                   "AllowedHosts", "Intelliman__Environment", "Intelliman__Role", PREFIX + "Enabled"}
    config_keys |= {prefix + suffix for suffix in ("TableEndpoint", "ClientId", "OperatorKey", "RuntimeKey",
                    "HostedAccess__Enabled", "HostedAccess__Host", "HostedAccess__OperatorPrincipals",
                    "RoutingDrafts__Enabled", "RoutingDrafts__ReaderCatalogEnabled",
                    "RoutingDrafts__PreprocessingEnabled", "LegacyLinksJson")}
    disabled_flags = {"Intelliman__" + suffix for suffix in (
        "Dispatch__Enabled", "Relay__Enabled", "WhatsApp__Runtime__Enabled", "SenderSignIn__Enabled",
        "OperatorProbe__Enabled", "Watchers__WhatsApp__Enabled", "Watchers__FacebookPage__Enabled",
        "GroupAdministration__Enabled", "Preprocessing__Enabled", "DeadLetterOperator__Enabled",
        "Relay__RecoveryControl__Enabled")}
    structured_links = [name for name in env if re.fullmatch(re.escape(prefix)
                       + r"LegacyLinks__[A-Za-z0-9_.-]{1,128}__(?:VerifiedAtUtc|GroupAliases__[0-9]{1,4})", name)]
    require(len(structured_links) <= 1024 and not (structured_links and prefix + "LegacyLinksJson" in env)
            and set(env) <= config_keys | disabled_flags | set(structured_links))
    for flag in disabled_flags | {prefix + "RoutingDrafts__PreprocessingEnabled"}:
        require(flag not in env or value(env, flag) == "false")
    for name, expected_value in (("ASPNETCORE_ENVIRONMENT", "Production"), ("DOTNET_CLI_TELEMETRY_OPTOUT", "1")):
        require(name not in env or value(env, name) == expected_value)
    for name in ("RoutingDrafts__Enabled", "RoutingDrafts__ReaderCatalogEnabled"):
        require(prefix + name not in env or value(env, prefix + name) in ("true", "false"))
    require(prefix + "RoutingDrafts__ReaderCatalogEnabled" not in env
            or value(env, prefix + "RoutingDrafts__ReaderCatalogEnabled") == "false"
            or (prefix + "RoutingDrafts__Enabled" in env and value(env, prefix + "RoutingDrafts__Enabled") == "true"))
    for name in structured_links + ([prefix + "LegacyLinksJson"] if prefix + "LegacyLinksJson" in env else []):
        value(env, name)
    report_phase("template-operator-secret-references")
    secret(env, prefix + "OperatorKey", "onboarding-operator")
    secret(env, prefix + "RuntimeKey", "onboarding-runtime")
    report_phase("template-vendor-bundle")
    args = vendor.get("args")
    require(vendor.get("command") == ["/usr/local/bin/node"] and isinstance(args, list) and len(args) == 2
            and args[0] == "--eval" and isinstance(args[1], str)
            and hashlib.sha256(args[1].encode()).hexdigest() == expected.vendor_bootstrap_sha256)
    report_phase("template-vendor-config")
    waha = exact_env(vendor)
    require(set(waha) <= {"WHATSAPP_API_PORT", "WHATSAPP_DEFAULT_ENGINE", "WAHA_DASHBOARD_ENABLED",
                          "WHATSAPP_SWAGGER_ENABLED", "WAHA_PRINT_QR", "WAHA_API_KEY"}
            and ("WHATSAPP_DEFAULT_ENGINE" not in waha or value(waha, "WHATSAPP_DEFAULT_ENGINE") == "NOWEB"))
    require(value(waha, "WHATSAPP_API_PORT") == "3108" and value(waha, "WAHA_DASHBOARD_ENABLED") == "False"
            and value(waha, "WHATSAPP_SWAGGER_ENABLED") == "False" and value(waha, "WAHA_PRINT_QR") == "False")
    secret(waha, "WAHA_API_KEY", "onboarding-runtime")
    report_phase("template-mount")
    volumes = template.get("volumes")
    mounts = vendor.get("volumeMounts")
    require(isinstance(volumes, list) and len(volumes) == 1 and isinstance(volumes[0], dict)
            and volumes[0].get("name") == "onboarding-auth" and volumes[0].get("storageType") == "AzureFile"
            and volumes[0].get("storageName") == f"onboarding-sender-{expected.stage.lower()}"
            and not volumes[0].get("secrets") and not operator.get("volumeMounts")
            and isinstance(mounts, list) and len(mounts) == 1 and isinstance(mounts[0], dict)
            and mounts[0].get("volumeName") == "onboarding-auth" and mounts[0].get("mountPath") == "/mnt/onboarding"
            and not mounts[0].get("subPath"))
    # Compare the actual active revision to the desired app template without
    # exposing values or comparing cosmetic provider defaults. Normalize only
    # masked secret references; plain configuration remains exactly equal.
    report_phase("template-binding-projection")
    def env_binding(container):
        fields = exact_env(container)
        result = {}
        for name, entry in fields.items():
            ref = entry.get("secretRef")
            if ref in (None, ""):
                result[name] = ("value", value(fields, name))
            else:
                require(isinstance(ref, str) and bool(ref))
                secret(fields, name, ref)
                result[name] = ("secretRef", ref)
        return result
    report_phase("template-resource-binding")
    resources={name:checked_resources(part.get("resources")) for name,part in by_name.items()}
    return (scale["minReplicas"], scale["maxReplicas"],
            {name: (part["image"], env_binding(part), resources[name],
                    tuple(part.get("command") or []), tuple(part.get("args") or [])) for name,part in by_name.items()})


def checked_metadata(app, auth, revisions, expected, *, stopped, require_ready=True, report_phase=lambda _: None):
    report_phase("metadata-app-scope")
    require(type(stopped) is bool and type(require_ready) is bool)
    require(isinstance(app, dict) and isinstance(app.get("id"), str) and app["id"].lower() == expected.app_id.lower()
            and same_name(app.get("name"), expected.name) and westus2(app.get("location")))
    p = props(app)
    require(isinstance(p.get("environmentId"), str) and p["environmentId"].lower() == expected.environment_id.lower()
            and p.get("provisioningState") == "Succeeded" and p.get("workloadProfileName") == "Consumption")
    report_phase("metadata-managed-identity")
    identity = app.get("identity", {})
    owners = identity.get("userAssignedIdentities")
    require(identity.get("type") == "UserAssigned" and isinstance(owners, dict) and len(owners) == 1
            and all(key.lower() == expected.identity_id.lower() for key in owners)
            and guid(next(iter(owners.values())).get("clientId")) == expected.managed_client)
    report_phase("metadata-app-configuration")
    cfg, template = p.get("configuration"), p.get("template")
    require(isinstance(cfg, dict) and isinstance(template, dict) and cfg.get("activeRevisionsMode") == "Single"
            and (cfg.get("dapr") is None or cfg["dapr"].get("enabled") is False))
    ingress = cfg.get("ingress")
    require(isinstance(ingress, dict) and ingress.get("external") is True and ingress.get("allowInsecure") is False
            and ingress.get("targetPort") == 8080 and isinstance(ingress.get("transport"), str)
            and ingress["transport"].lower() in ("auto", "http", "http2")
            and ingress.get("additionalPortMappings") in (None, []) and isinstance(ingress.get("fqdn"), str)
            and expected.valid_host.fullmatch(ingress["fqdn"]))
    report_phase("metadata-canonical-host")
    host = selected_host(ingress, expected)
    report_phase("metadata-resource-secret-references")
    names = cfg.get("secrets")
    require(isinstance(names, list) and all(isinstance(item, dict) and isinstance(item.get("name"), str) for item in names)
            and len({item["name"] for item in names}) == len(names)
            and {"onboarding-operator", "onboarding-runtime", "onboarding-entra-client"} <= {item["name"] for item in names})
    configured = checked_template(template, expected, host,
                                  report_phase=lambda phase: report_phase("desired-" + phase))
    native_policy(auth, expected, host, report_phase=report_phase)
    report_phase("metadata-revision-inventory")
    require(isinstance(revisions, list) and revisions)
    known = []
    for item in revisions:
        require(isinstance(item, dict) and isinstance(item.get("name"), str)
                and re.fullmatch(re.escape(expected.name) + r"--[a-z0-9-]+", item["name"])
                and isinstance(item.get("id"), str) and item["id"].lower() == (expected.app_id + "/revisions/" + item["name"]).lower())
        details = props(item)
        require(type(details.get("active")) is bool and type(details.get("replicas")) is int and details["replicas"] >= 0)
        known.append((item["name"], details["active"], details["replicas"]))
    require(len({item[0] for item in known}) == len(known) and sum(item[1] for item in known) == 1)
    active, = [item[0] for item in known if item[1]]
    # The desired app template can be updated before the actual active
    # revision. An installed receipt/window requires the latter's independently
    # reported versioned template and matching latest revision identity.
    require(p.get("latestRevisionName") == active)
    active_row, = [item for item in revisions if item["name"] == active]
    active_template=checked_template(props(active_row).get("template"), expected, host,
                                     report_phase=lambda phase: report_phase("active-" + phase))
    report_phase("metadata-active-desired-equality")
    matches=active_template[:2]==configured[:2]
    if not matches:
        report_phase("metadata-active-desired-scale")
    for name in ("operator","onboarding-waha"):
        for left,right,field in zip(active_template[2][name],configured[2][name],
                ("image","environment","resources","command","arguments"),strict=True):
            if field=="resources":
                # Compare both writable values exactly. A documented
                # provider-readOnly ephemeralStorage quantity may be absent
                # in one response. Two differing reported quantities are
                # unconfirmed, not a license to silently normalize drift.
                for index,label in ((0,"cpu"),(1,"memory")):
                    if left[index]!=right[index]:
                        matches=False
                        report_phase("metadata-active-desired-"+name+"-resources-"+label)
                if left[2]!=right[2]:
                    if left[2] is None or right[2] is None:
                        if left[:2]==right[:2]:
                            report_phase("metadata-active-desired-"+name+"-provider-readonly-ephemeral-omission")
                    else:
                        matches=False
                        report_phase("metadata-active-desired-"+name+"-resources-ephemeral-mismatch")
            elif left!=right:
                matches=False
                report_phase("metadata-active-desired-"+name+"-"+field)
    require(matches)
    report_phase("metadata-power-and-replicas")
    replicas = sum(item[2] for item in known)
    require(replicas <= 1 and not any(count for _, selected, count in known if not selected))
    if stopped:
        require(p.get("runningStatus") == "Stopped" and replicas == 0 and configured[0] == 0)
    else:
        require(p.get("runningStatus") in ("Running", "Progressing"))
        if require_ready and p.get("runningStatus") == "Running" and replicas == 1:
            require(p.get("latestReadyRevisionName") == active)
    # Only logical custody/known public image, no principal, host, credential or
    # provider identity is published by a public Actions receipt.
    return {"environment": expected.stage, "runningStatus": p["runningStatus"], "replicas": replicas,
            "activeRevisionCount": 1, "nativeAuthenticationVerified": True, "hostedAccessVerified": True,
            "serverImage": expected.server_image, "privateRevision": active, "privateHost": host}


def public_receipt(value):
    return {key: item for key, item in value.items() if key not in ("privateRevision", "privateHost")}
