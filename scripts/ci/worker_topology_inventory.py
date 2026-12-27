"""Read-only representative TEST worker topology qualification (#26/#185).

The fixed public result distinguishes original F06 probes from the product
sender/Preprocessor. It never reads queue messages, data-plane records or secret values,
starts a workload, or authorizes deployment. ARM management responses are
projected in process and only redacted fixed labels/digests/booleans leave it.
"""

from contextlib import redirect_stdout
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import sys
import time

import azure_test as azure
from azure_onboarding_window import require_scope
from edge_handoff_foundation_inventory import ArmReader
from hosted_operator_policy import VENDOR_IMAGE, guid, typed_resource_coordinate, westus2
from standby_candidate import publication

APP_API = "2025-07-01"
BUS_API = "2024-01-01"
IDENTITY_API = "2024-11-30"
ROLE_API = "2022-04-01"
REPOSITORY = "niobium-nz/intelliman"
IMAGE = re.compile(r"docker\.io/niobiumnz/intelliman@sha256:[0-9a-f]{64}\Z")
LEGACY_IMAGE = azure.IMAGE
LEGACY_PROBE = azure.PROBE
NAMESPACE = "intelliman-sb-test"
ENVIRONMENT = "intelliman-aca-test"
DISPATCH = "dispatchpostcommand"
PREPROCESS = "preprocesspostcommand"
RECEIVE = "4f6d3b9b-027b-4f4c-9142-0e5a2a2247e0"
SEND = "69a216fc-b8fb-44d8-bc22-1f3c2cd27a39"
MAX_READ_SECONDS = 90
UNKNOWN = "unconfirmed"


@dataclass(frozen=True)
class Role:
    label: str
    app: str
    role: str
    identity: str
    container: str
    queue: str

    @property
    def component(self):
        return self.app + "-bus"


SENDER = Role(
    "productDispatcher",
    "intelliman-sender-test",
    "Dispatcher",
    "intelliman-dispatcher-test-identity",
    "dispatcher",
    DISPATCH,
)
PRE = Role(
    "preprocessor",
    "intelliman-preprocessor-test",
    "Preprocessor",
    "intelliman-preprocessor-test-identity",
    "server",
    PREPROCESS,
)
PROBE = Role(
    "legacyDispatcherProbe", "intelliman-dispatcher-test", "Dispatcher", SENDER.identity, "server", DISPATCH
)
ROLES = (SENDER, PRE, PROBE)
# Only fixed non-secret management configuration values are projected. Never
# inspect other env entries' values, account/group aliases, route/profile,
# provider key, secret definitions, payload or storage contents.
SENDER_FLAGS = (
    "Intelliman__Relay__Enabled",
    "Intelliman__Relay__PublicationRecovery__Enabled",
    "Intelliman__Relay__DurableDispatch__Enabled",
    "Intelliman__WhatsApp__Runtime__Enabled",
    "Intelliman__WhatsApp__Catalog__Enabled",
)
# Program selects these other hosts before Direct, or rejects them when
# composing a mixed-route worker. None belongs on either selected role.
COMPETING_FLAGS = (
    "Intelliman__Invitation__Enabled",
    "Intelliman__GroupAdministration__Enabled",
    "Intelliman__WhatsAppOnboarding__Enabled",
    "Intelliman__DeadLetterOperator__Enabled",
    "Intelliman__SenderSignIn__Enabled",
    "Intelliman__OperatorProbe__Enabled",
    "Intelliman__WhatsApp__LegacyCatalog__Enabled",
    "Intelliman__Relay__PreprocessSource__Enabled",
    "Intelliman__Relay__PublicationOutbox__Enabled",
    "Intelliman__Relay__HistoryRecovery__Enabled",
    "Intelliman__Relay__HistoryRecovery__WhatsAppEnabled",
    "Intelliman__Watchers__WhatsApp__Enabled",
    "Intelliman__Watchers__FacebookPage__Enabled",
)
# Only a consuming, durable Dispatcher can host these optional overlays.
DISPATCH_OPTIONS = (
    "Intelliman__Relay__RecoveryControl__Enabled",
    "Intelliman__Relay__SessionNotices__Enabled",
    "Intelliman__Relay__HistoryRecovery__TargetEnabled",
    "Intelliman__Relay__DurableDispatch__RepairExecution__Enabled",
)
ENV_FIELDS = SENDER_FLAGS + COMPETING_FLAGS + DISPATCH_OPTIONS + (
    "Intelliman__Dapr__PublisherAppId",
    "Intelliman__Dapr__PublisherComponent",
    "Intelliman__Dapr__RecoveryPublisherAppId",
    "Intelliman__Direct__Enabled",
    "Intelliman__Environment",
    "Intelliman__PipelineMode",
    "CONTAINER_APP_NAME",
    "Intelliman__Role",
    "Intelliman__TransportProbeRunId",
    "AZURE_CLIENT_ID",
    "Intelliman__Dapr__PubSubName",
    "Intelliman__Dapr__AppId",
    "Intelliman__Preprocessing__Enabled",
    "Intelliman__Dispatch__Enabled",
    "Intelliman__Relay__PreprocessorDispatch__Enabled",
    "Intelliman__Dapr__PreprocessorPublisherAppId",
    "Intelliman__Dapr__PreprocessorPublisherComponent",
)


def require(value):
    if not value:
        raise ValueError("Worker topology metadata is unconfirmed.")


def same(value, expected):
    return isinstance(value, str) and value.isascii() and value.lower() == expected.lower()


def integer(value):
    return type(value) is int and value >= 0


def props(item):
    require(isinstance(item, dict) and isinstance(item.get("properties"), dict))
    return item["properties"]


def exact_resource(body, path, kind):
    require(
        isinstance(body, dict)
        and same(body.get("id"), path)
        and same(body.get("name"), path.rsplit("/", 1)[1])
        and same(body.get("type"), kind)
    )
    props(body)
    return body


def read_resource(reader, path, api, kind):
    try:
        state, value = reader.get(path, api)
        return exact_resource(value, path, kind) if state == "Read" else None
    except (ValueError, KeyError, TypeError, AttributeError, OSError, RuntimeError):
        return None


def identity_scope(scope, role):
    return scope + "Microsoft.ManagedIdentity/userAssignedIdentities/" + role.identity


def identity(reader, scope, tenant, role):
    obj = read_resource(
        reader, identity_scope(scope, role), IDENTITY_API, "Microsoft.ManagedIdentity/userAssignedIdentities"
    )
    try:
        require(obj is not None and westus2(obj.get("location")))
        p = props(obj)
        require(guid(p.get("tenantId")) == tenant)
        client, principal = guid(p.get("clientId")), guid(p.get("principalId"))
        require(client != principal)
        return client, principal
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def assigned(app, identity_id, observed_identity):
    try:
        i = app["identity"]
        entries = i["userAssignedIdentities"]
        require(
            i["type"] == "UserAssigned"
            and isinstance(entries, dict)
            and len(entries) == 1
            and observed_identity is not None
        )
        path, value = next(iter(entries.items()))
        require(
            isinstance(value, dict)
            and typed_resource_coordinate(path, "microsoft.managedidentity", "userassignedidentities")
        )
        ids = guid(value.get("clientId")), guid(value.get("principalId"))
        require(ids[0] != ids[1])
        return same(path, identity_id) and ids == observed_identity
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def no_reference(value):
    # ARM may omit null string fields or serialize them as empty strings.
    return value is None or value == ""


def env_projection(container, fields=ENV_FIELDS):
    entries = container.get("env")
    require(isinstance(entries, list) and len(entries) <= 512)
    selected = {}
    names = {name.lower(): name for name in fields}
    for entry in entries:
        require(isinstance(entry, dict) and isinstance(entry.get("name"), str))
        name = entry["name"]
        # .NET configuration treats both colon and double underscore as
        # separators. A second spelling of a selected key is ambiguous.
        normalized = name.replace(":", "__").casefold()
        if fields is ENV_FIELDS:
            # Existence alone selects a probe. Never examine its key or ID.
            require(normalized not in ("intelliman__startupproberunid", "intelliman__directprobe")
                    and not normalized.startswith("intelliman__directprobe__"))
            # RelaySettings also rejects children of its scalar booleans.
            require(not normalized.startswith(("intelliman__relay__enabled__", "intelliman__direct__enabled__")))
            require(not normalized.startswith(("dotnet_intelliman__", "aspnetcore_intelliman__")))
        key = names.get(normalized)
        if key is None:
            continue
        require(
            name.isascii()
            and name == key
            and key not in selected
            and no_reference(entry.get("secretRef"))
            and isinstance(entry.get("value"), str)
            and len(entry["value"]) <= 256
        )
        value = entry["value"]
        if key.endswith("Enabled"):
            # ARM string(bool) and literal Bicep strings differ in case.
            # Normalize only known switches, never names or other values.
            require(value in ("True", "False", "true", "false"))
            value = value.lower()
        selected[key] = value
    return selected


def scale_kind(template, scope, role):
    scale = template.get("scale")
    require(
        isinstance(scale, dict)
        and type(scale.get("minReplicas")) is int
        and type(scale.get("maxReplicas")) is int
    )
    if (scale["minReplicas"], scale["maxReplicas"]) != (0, 1):
        return "different"
    # The reviewed existing ACA standby model allows absent/null/empty rules
    # as equivalent no configured scaler in a complete returned template.
    rules = scale.get("rules")
    require(rules is None or isinstance(rules, list))
    if not rules:
        return "standby-no-rules"
    queue_name = "preprocess-queue" if role == PRE else "queue"
    cron_name = "preprocess-recovery" if role == PRE else "publication-recovery"
    queue = {
        "type": "azure-servicebus",
        "identity": identity_scope(scope, role),
        "metadata": {"namespace": NAMESPACE, "queueName": role.queue, "messageCount": "1"},
    }
    cron = {
        "type": "cron",
        "metadata": {
            "timezone": "Etc/UTC",
            "start": "0 * * * *",
            "end": "15 * * * *",
            "desiredReplicas": "1",
        },
    }
    normalized = {}
    for rule in rules:
        require(
            isinstance(rule, dict)
            and isinstance(rule.get("name"), str)
            and rule["name"] not in normalized
            and isinstance(rule.get("custom"), dict)
        )
        # Provider representation may include null inactive rule alternatives
        # and empty authentication on managed-identity/no-auth scalers.
        require(
            all(
                key in ("name", "custom") or (key in ("azureQueue", "http", "tcp") and value is None)
                for key, value in rule.items()
            )
        )
        custom = dict(rule["custom"])
        if custom.get("auth") in (None, []):
            custom.pop("auth", None)
        if custom.get("identity") is None:
            custom.pop("identity", None)
        elif same(custom["identity"], queue["identity"]):
            custom["identity"] = queue["identity"]
        normalized[rule["name"]] = custom
    if normalized == {"queue": queue}:
        return "legacy-or-direct-queue"
    if normalized == {queue_name: queue, cron_name: cron}:
        return "queue-and-hourly-recovery"
    return "different"


def template_projection(template, scope, role, pin):
    containers = template.get("containers")
    require(
        isinstance(containers, list) and len(containers) <= 8 and all(isinstance(c, dict) for c in containers)
    )
    names = [c.get("name") for c in containers]
    require(
        all(isinstance(name, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,62}", name) for name in names)
        and len(set(names)) == len(names)
    )
    servers = [c for c in containers if isinstance(c.get("image"), str) and IMAGE.fullmatch(c["image"])]
    require(len(servers) == 1 and servers[0].get("name") == role.container)
    server = servers[0]
    image = server["image"]
    env = env_projection(server)
    require(env.get("Intelliman__Environment") == "TEST" and env.get("Intelliman__Role") == role.role)
    probe = env.get("Intelliman__TransportProbeRunId")
    if image == LEGACY_IMAGE:
        kind = "legacy-f06-probe" if probe == LEGACY_PROBE and role != SENDER else "legacy-f06-image"
    elif probe is not None or role == PROBE:
        kind = "unconfirmed-role"
    elif image == pin:
        kind = "current-pin-product-role"
    else:
        kind = "other-public-product-role-image"
    supervisor = None
    history = None
    script = None
    if kind == "current-pin-product-role":
        # The catalog sender owns one WAHA supervisor. The separate
        # preprocessing role has no WAHA runtime or additional containers.
        require(
            template.get("initContainers") in (None, [])
            and server.get("command") in (None, [])
            and server.get("args") in (None, [])
        )
        if role == SENDER:
            require(set(names) == {role.container, "supervisor"})
            sidecar = containers[names.index("supervisor")]
            args = sidecar.get("args")
            require(
                sidecar.get("image") == VENDOR_IMAGE
                and sidecar.get("command") == ["/usr/local/bin/node"]
                and isinstance(args, list)
                and len(args) == 2
                and args[0] == "--eval"
                and isinstance(args[1], str)
                and args[1].strip()
            )
            # Compare the launch script privately across desired and active
            # projections. Never execute it or include it in the report.
            script = args[1]
            switches = env_projection(sidecar, ("INTELLIMAN_SENDER_MODE", "INTELLIMAN_TARGET_HISTORY_ENABLED"))
            supervisor = switches.get("INTELLIMAN_SENDER_MODE")
            require(supervisor in ("standby", "worker"))
            # The Node guard enables its history endpoint only for literal
            # lowercase true. Preserve the exact spelling for revision comparison.
            history = switches.get("INTELLIMAN_TARGET_HISTORY_ENABLED")
        else:
            require(names == [role.container])
    return {
        "kind": kind,
        "image": image,
        "scale": scale_kind(template, scope, role),
        "env": env,
        "supervisor": supervisor,
        "supervisorHistory": history,
        "script": script,
    }


def revision_projection(reader, app_path, app_props, scope, role, pin):
    try:
        status, body = reader.get(app_path + "/revisions", APP_API)
        require(
            status == "Read"
            and isinstance(body, dict)
            and body.get("nextLink") in (None, "")
            and isinstance(body.get("value"), list)
            and 0 < len(body["value"]) <= 128
        )
        active = []
        replicas = 0
        seen = set()
        for item in body["value"]:
            name = item.get("name") if isinstance(item, dict) else None
            require(
                isinstance(name, str)
                and re.fullmatch(re.escape(role.app) + r"--[a-z0-9-]{1,64}", name)
                and name not in seen
            )
            seen.add(name)
            p = props(
                exact_resource(item, app_path + "/revisions/" + name, "Microsoft.App/containerApps/revisions")
            )
            require(type(p.get("active")) is bool and integer(p.get("replicas")))
            replicas += p["replicas"]
            if p["active"]:
                active.append((name, p))
        require(len(active) == 1)
        name, revision = active[0]
        require(
            app_props.get("latestRevisionName") == name and app_props.get("latestReadyRevisionName") == name
        )
        desired = template_projection(app_props["template"], scope, role, pin)
        # The existing exact scoped ACA revision-list endpoint returns the
        # active revision template. No new point/continuation endpoint needed.
        actual = template_projection(revision["template"], scope, role, pin)
        return replicas, desired == actual
    except (ValueError, KeyError, TypeError, AttributeError, OSError, RuntimeError):
        return None, None


def component(reader, environment_path, role, observed_identity):
    obj = read_resource(
        reader,
        environment_path + "/daprComponents/" + role.component,
        APP_API,
        "Microsoft.App/managedEnvironments/daprComponents",
    )
    try:
        require(obj is not None and observed_identity is not None)
        p = props(obj)
        require(
            p.get("componentType") == "pubsub.azure.servicebus.queues"
            and p.get("version") == "v1"
            and p.get("ignoreErrors") is False
            and p.get("scopes") == [role.app]
            and p.get("secrets") in (None, [])
            and no_reference(p.get("secretStoreComponent"))
        )
        entries = p.get("metadata")
        require(isinstance(entries, list) and len(entries) <= 16)
        actual = {}
        for row in entries:
            require(
                isinstance(row, dict)
                and isinstance(row.get("name"), str)
                and row["name"] not in actual
                and isinstance(row.get("value"), str)
                and no_reference(row.get("secretRef"))
            )
            actual[row["name"]] = row["value"]
        actual["azureClientId"] = guid(actual.get("azureClientId"))
        generic = {
            "namespaceName": NAMESPACE + ".servicebus.windows.net",
            "azureClientId": observed_identity[0],
            "disableEntityManagement": "true",
            "maxActiveMessages": "1",
            "maxConcurrentHandlers": "1",
            "lockRenewalInSec": "20",
            "handlerTimeoutInSec": "60",
        }
        scoped = {
            **generic,
            "allowedTopics": PREPROCESS + "," + DISPATCH,
            "publishingScopes": role.app + "=" + DISPATCH,
            "subscriptionScopes": role.app + "=" + PREPROCESS,
            "lockRenewalInSec": "30",
            "handlerTimeoutInSec": "115",
        }
        if actual == generic:
            return "paired-generic"
        if role == PRE and actual == scoped:
            return "preprocessor-scoped"
        return "different"
    except (ValueError, KeyError, TypeError, AttributeError):
        return UNKNOWN


def queue_properties(reader, bus, name):
    obj = read_resource(reader, bus + "/queues/" + name, BUS_API, "Microsoft.ServiceBus/namespaces/queues")
    try:
        require(obj is not None)
        p = props(obj)
        require(
            type(p.get("requiresSession")) is bool
            and type(p.get("requiresDuplicateDetection")) is bool
            and type(p.get("maxDeliveryCount")) is int
            and isinstance(p.get("status"), str)
            and isinstance(p.get("lockDuration"), str)
            and all(
                p.get(field) is None or isinstance(p[field], str)
                for field in ("forwardTo", "forwardDeadLetteredMessagesTo")
            )
        )
        config = (
            p.get("status") == "Active"
            and p.get("lockDuration") in ("PT1M", "PT60S")
            and p["maxDeliveryCount"] == 10
            and p["requiresSession"] is False
            and p["requiresDuplicateDetection"] is False
            and no_reference(p.get("forwardTo"))
            and no_reference(p.get("forwardDeadLetteredMessagesTo"))
        )
        return config
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def queue_grants(reader, queue, subscription, observed_identity, *role_ids):
    """Check all expected direct roles from one filtered page for this principal."""
    if observed_identity is None:
        return dict.fromkeys(role_ids)
    try:
        status, body = reader.get(
            queue + "/providers/Microsoft.Authorization/roleAssignments",
            ROLE_API,
            principal=observed_identity[1],
        )
        require(
            status == "Read"
            and isinstance(body, dict)
            and body.get("nextLink") in (None, "")
            and isinstance(body.get("value"), list)
            and len(body["value"]) <= 150
        )
        found = dict.fromkeys(role_ids, False)
        seen = set()
        ancestors = (subscription, queue.split("/providers/", 1)[0], queue.rsplit("/queues/", 1)[0])
        for row in body["value"]:
            p = props(row)
            assignment = guid(row.get("name"))
            scope = p.get("scope")
            require(
                same(row.get("type"), "Microsoft.Authorization/roleAssignments")
                and isinstance(scope, str)
                and scope.isascii()
                and assignment not in seen
                and same(
                    row.get("id"), scope + "/providers/Microsoft.Authorization/roleAssignments/" + assignment
                )
                and guid(p.get("principalId")) == observed_identity[1]
                and p.get("principalType") == "ServicePrincipal"
            )
            # A filtered inherited assignment is not the expected direct grant.
            require(same(scope, queue) or any(same(scope, path) for path in ancestors))
            seen.add(assignment)
            definition = p.get("roleDefinitionId")
            prefix = "/providers/Microsoft.Authorization/roleDefinitions/"
            require(isinstance(definition, str) and definition.isascii())
            if definition.lower().startswith((subscription + prefix).lower()):
                definition = definition[len(subscription) :]
            require(definition.lower().startswith(prefix.lower()))
            actual_role = guid(definition[len(prefix) :])
            if same(scope, queue) and actual_role in found:
                require(
                    not found[actual_role]
                    and no_reference(p.get("condition"))
                    and no_reference(p.get("conditionVersion"))
                    and no_reference(p.get("delegatedManagedIdentityResourceId"))
                )
                found[actual_role] = True
        return found
    except (ValueError, KeyError, TypeError, AttributeError, OSError, RuntimeError):
        return dict.fromkeys(role_ids)


def matches_role(template, role):
    """Match the mixed-route worker switches, including the dispatcher's recovery prerequisites."""
    env = template["env"]
    # ReadProfile defaults to Direct for both cloud roles. Queue routing
    # does not select an alternative host pipeline. The native name normally
    # comes from ACA, never an override selecting another publisher.
    if env.get("Intelliman__PipelineMode", "Direct") != "Direct" or env.get("CONTAINER_APP_NAME", role.app) != role.app:
        return False
    if any(env.get(flag, "false") != "false" for flag in COMPETING_FLAGS):
        return False
    if role != SENDER or env.get("Intelliman__Dispatch__Enabled") != "true":
        if any(env.get(flag, "false") != "false" for flag in DISPATCH_OPTIONS):
            return False
    # The gated TEST worker owns notice, history and explicit repair
    # overlays. Each requires its recovery control switch. Private actor
    # metadata and account bindings are outside this management projection.
    if any(env.get(flag) == "true" for flag in DISPATCH_OPTIONS):
        if env.get("Intelliman__Relay__RecoveryControl__Enabled") != "true":
            return False
    history = env.get("Intelliman__Relay__HistoryRecovery__TargetEnabled")
    if role == SENDER:
        # A legacy ARM False is off. Capitalized True cannot enable Node.
        guard_history = template["supervisorHistory"]
        if history != ("false" if guard_history == "False" else guard_history):
            return False
    edge = (
        env.get("Intelliman__Dapr__PublisherAppId") == "intelliman-edge-test"
        and env.get("Intelliman__Dapr__PublisherComponent") == "intelliman-edge-queues"
    )
    if role == PRE:
        return (
            env.get("Intelliman__Dapr__AppId") == role.app
            and all(
                env.get(flag, "false") == "false"
                for flag in (
                    *SENDER_FLAGS,
                    "Intelliman__Dispatch__Enabled",
                    "Intelliman__Relay__PreprocessorDispatch__Enabled",
                    "Intelliman__Direct__Enabled",
                )
            )
            and (env.get("Intelliman__Preprocessing__Enabled") == "false" or edge)
        )
    enabled = env.get("Intelliman__Dispatch__Enabled")
    active = enabled == "true"
    return (
        edge
        and env.get("Intelliman__Dapr__RecoveryPublisherAppId") == role.app
        and env.get("Intelliman__Preprocessing__Enabled", "false") == "false"
        and env.get("Intelliman__Direct__Enabled", enabled) == enabled
        and all(env.get(flag) == enabled for flag in SENDER_FLAGS)
        and template["supervisor"] == ("worker" if active else "standby")
        and env.get("Intelliman__Relay__PreprocessorDispatch__Enabled", "false") == enabled
        and env.get("Intelliman__Dapr__PreprocessorPublisherAppId") == (PRE.app if active else None)
        and env.get("Intelliman__Dapr__PreprocessorPublisherComponent") == (PRE.component if active else None)
    )


def default_runtime_policy(config):
    # Match the Direct activation guard. A bound identity can still be
    # unavailable to the worker, and retained Dapr settings can suspend
    # subscriptions or enable unexpected API logging.
    if config.get("identitySettings") not in (None, []):
        return False
    dapr = config.get("dapr")
    if dapr is None:
        return True
    if not isinstance(dapr, dict):
        return False
    health = dapr.get("appHealth")
    logging = dapr.get("enableApiLogging")
    return (health is None or isinstance(health, dict) and health.get("enabled") is False) and (
        logging is None or logging is False
    )


def observe_role(reader, scope, environment, role, observed_identity, pin):
    result = {
        "presence": UNKNOWN,
        "release": UNKNOWN,
        "publicImageDigest": None,
        "identityBound": None,
        "managedEnvironmentBound": None,
        "revisionProjectionMatches": None,
        "stoppedZero": None,
        "daprEnabled": None,
        "daprConfigured": None,
        "component": UNKNOWN,
        "scale": UNKNOWN,
        "productBinding": None,
    }
    path = scope + "Microsoft.App/containerApps/" + role.app
    obj = read_resource(reader, path, APP_API, "Microsoft.App/containerApps")
    result["component"] = component(reader, environment, role, observed_identity)
    if obj is None:
        return result
    result["presence"] = "verified-present"
    result["identityBound"] = assigned(obj, identity_scope(scope, role), observed_identity)
    try:
        p = props(obj)
        c = p["configuration"]
        require(isinstance(c, dict))
        result["managedEnvironmentBound"] = same(p.get("environmentId"), environment) and westus2(
            obj.get("location")
        )
        d = c.get("dapr")
        if d is None:
            result["daprEnabled"] = False
            result["daprConfigured"] = False
        elif isinstance(d, dict) and type(d.get("enabled")) is bool:
            result["daprEnabled"] = d["enabled"]
            result["daprConfigured"] = (
                d.get("appId") == role.app
                and type(d.get("appPort")) is int
                and d["appPort"] == 8080
                and d.get("appProtocol") == "http"
            )
        t = template_projection(p["template"], scope, role, pin)
        result["release"] = t["kind"]
        result["publicImageDigest"] = t["image"].split("@", 1)[1]
        result["scale"] = t["scale"]
        env = t["env"]
        replicas, matched = revision_projection(reader, path, p, scope, role, pin)
        result["revisionProjectionMatches"] = matched
        if replicas is not None and p.get("runningStatus") in ("Stopped", "Running", "Progressing"):
            result["stoppedZero"] = p["runningStatus"] == "Stopped" and replicas == 0
        if (
            t["kind"] not in ("current-pin-product-role", "other-public-product-role-image")
            or observed_identity is None
        ):
            return result
        client_matches = guid(env.get("AZURE_CLIENT_ID")) == observed_identity[0]
        base = (
            client_matches
            and env.get("Intelliman__Dapr__PubSubName") == role.component
            and p.get("workloadProfileName") == "Consumption"
            and c.get("activeRevisionsMode") == "Single"
            and c.get("ingress") is None
            and default_runtime_policy(c)
            and p.get("provisioningState") == "Succeeded"
        )
        base = base and matches_role(t, role)
        enabled = env.get(
            "Intelliman__Preprocessing__Enabled" if role == PRE else "Intelliman__Dispatch__Enabled"
        )
        if enabled == "false" and result["daprEnabled"] is False and t["scale"] == "standby-no-rules":
            result["productBinding"] = "standby" if base else "different"
        elif enabled == "true" and result["daprEnabled"] is True and result["daprConfigured"] is True:
            active_scale = t["scale"] == "queue-and-hourly-recovery"
            result["productBinding"] = "configured-consumer" if base and active_scale else "different"
        else:
            result["productBinding"] = "different"
    except (ValueError, KeyError, TypeError, AttributeError):
        pass
    return result


def collect(scope, tenant, pin, reader):
    require(
        isinstance(scope, str)
        and re.fullmatch(
            r"/subscriptions/[a-fA-F0-9-]{36}/resourceGroups/rg-intelliman-test/providers/", scope
        )
        and IMAGE.fullmatch(pin)
    )
    subscription = scope.split("/resourceGroups/", 1)[0]
    guid(subscription.rsplit("/", 1)[1])
    tenant = guid(tenant)
    environment = scope + "Microsoft.App/managedEnvironments/" + ENVIRONMENT
    environment_resource = read_resource(reader, environment, APP_API, "Microsoft.App/managedEnvironments")
    env_verified = bool(environment_resource is not None and westus2(environment_resource.get("location")))
    bus = scope + "Microsoft.ServiceBus/namespaces/" + NAMESPACE
    namespace = read_resource(reader, bus, BUS_API, "Microsoft.ServiceBus/namespaces")
    basic = bool(
        namespace is not None
        and westus2(namespace.get("location"))
        and isinstance(namespace.get("sku"), dict)
        and namespace["sku"].get("name") == "Basic"
        and props(namespace).get("disableLocalAuth") is True
    )
    queues = {name: queue_properties(reader, bus, name) for name in (DISPATCH, PREPROCESS)}
    ids = {role.identity: identity(reader, scope, tenant, role) for role in (SENDER, PRE)}
    roles = {
        role.label: observe_role(reader, scope, environment, role, ids[role.identity], pin) for role in ROLES
    }
    left, right = ids[SENDER.identity], ids[PRE.identity]
    distinct = None if left is None or right is None else len(set(left + right)) == 4
    # Avoid a second query for the same principal and dispatch queue on
    # conflicting identity metadata. Neither role can qualify in that case.
    if left is not None and right is not None and left[1] == right[1]:
        left = right = None
    # The consuming Dispatcher also publishes due outbox entries. Read
    # receive and recovery-send authority from the same principal page.
    dispatch_queue = bus + "/queues/" + DISPATCH
    dispatcher = queue_grants(reader, dispatch_queue, subscription, left, RECEIVE, SEND)
    grants = {
        "dispatcherReceive": dispatcher[RECEIVE],
        "dispatcherRecoverySend": dispatcher[SEND],
        "preprocessorReceive": queue_grants(
            reader, bus + "/queues/" + PREPROCESS, subscription, right, RECEIVE
        )[RECEIVE],
        "preprocessorSend": queue_grants(reader, dispatch_queue, subscription, right, SEND)[SEND],
    }
    product = [roles[SENDER.label], roles[PRE.label]]
    bound = (
        env_verified
        and basic
        and all(v is True for v in queues.values())
        and distinct is True
        and all(v is True for v in grants.values())
        and all(
            v["release"] == "current-pin-product-role"
            and v["identityBound"] is True
            and v["managedEnvironmentBound"] is True
            and v["revisionProjectionMatches"] is True
            for v in product
        )
        and product[0]["component"] == "paired-generic"
        and product[1]["component"] == "preprocessor-scoped"
    )
    configured = bool(bound and all(v["productBinding"] == "configured-consumer" for v in product))
    standby = bool(
        bound and all(v["productBinding"] == "standby" and v["stoppedZero"] is True for v in product)
    )
    legacy = any(v["release"] in ("legacy-f06-probe", "legacy-f06-image") for v in roles.values())
    return {
        "schema": 1,
        "environment": "TEST",
        "observation": "management-only",
        "catalogPinDigest": pin.split("@", 1)[1],
        "managedEnvironmentVerified": env_verified,
        "basicBrokerVerified": basic,
        "queueConfigurationMatches": queues,
        "productIdentitiesDistinct": distinct,
        "directExpectedQueueAssignments": grants,
        "roles": roles,
        "legacyFixtureObserved": legacy,
        "bothDispatchersBoundToExpectedIdentity": (
            None
            if roles[PROBE.label]["identityBound"] is None or roles[SENDER.label]["identityBound"] is None
            else roles[PROBE.label]["identityBound"] and roles[SENDER.label]["identityBound"]
        ),
        "configuredProductShapeObserved": configured,
        "stoppedProductPreparationObserved": standby,
        "representativeRuntimeAcceptance": False,
        "effectiveDataPlaneAuthorityProven": False,
        "providerCall": False,
        "runtimeStarted": False,
        "resourceMutation": False,
    }


class BoundedReader:
    def __init__(self, reader, now=time.monotonic):
        self.reader, self.now = reader, now
        self.deadline = now() + MAX_READ_SECONDS

    def get(self, *args, **kwargs):
        if self.now() >= self.deadline:
            return UNKNOWN, None
        result = self.reader.get(*args, **kwargs)
        return result if self.now() < self.deadline else (UNKNOWN, None)


def main():
    env = os.environ
    require(
        env["GITHUB_REPOSITORY"] == REPOSITORY
        and env["GITHUB_REF"] == "refs/heads/main"
        and env["GITHUB_REF_PROTECTED"] == "true"
        and env["GITHUB_EVENT_NAME"] == "workflow_dispatch"
        and env["GITHUB_RUN_ATTEMPT"] == "1"
        and env["STAGE"] == "TEST"
        and env["VERIFY_ROLE_TOPOLOGY"] == "true"
        and re.fullmatch(r"[a-f0-9]{40}", env["GITHUB_SHA"])
    )
    require(re.fullmatch(r"[1-9][0-9]{0,17}", env["GITHUB_RUN_ID"]))
    with open(os.devnull, "w", encoding="utf-8") as sink, redirect_stdout(sink):
        scope = require_scope("TEST")
    record = publication(Path(__file__).with_name("catalog-release.json").read_bytes())
    require(record["attempt"] == 1)
    token = azure.az(
        "account",
        "get-access-token",
        "--resource",
        "https://management.azure.com/",
        "--subscription",
        env["EXPECTED_SUBSCRIPTION"],
        "--query",
        "accessToken",
    )
    value = collect(scope, env["EXPECTED_TENANT"], record["image"], BoundedReader(ArmReader(token)))
    value.update(source=env["GITHUB_SHA"], run=int(env["GITHUB_RUN_ID"]), attempt=1)
    print(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, AttributeError, OSError, RuntimeError):
        sys.exit("STOP - exact TEST role topology observation unavailable. No change requested.")
