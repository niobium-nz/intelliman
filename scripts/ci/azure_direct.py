"""IM-103 #9. Stage the paired TEST queue component. No operator calls, grant changes or publication."""
import os
from pathlib import Path
import sys

import azure_activation as activation
import azure_sender as sender
import azure_test as host
from azure_test import require

BUS_TEMPLATE = ("senderbus", "a70fbd76c4473282c5eb1174ab00cd8b9ee1681f022227578b46e6cb821c6db1")
COMPONENTS = host.ENVIRONMENT + "/daprComponents"
COMPONENT = COMPONENTS + "/" + sender.APP + "-bus"


def isolation(scope):
    """Verify the known consumers even when Azure still reports a draining revision."""
    expected = {scope + host.hosting_ids(role)[1] for role in host.ROLES} | {scope + sender.RESOURCE}
    apps = {item for item in host.inventory() if item.startswith((scope+"Microsoft.App/containerApps/").lower())}
    require(apps == {item.lower() for item in expected}, "Unexpected TEST Container Apps inventory.")
    for role in host.ROLES:
        require(activation.running(scope, role) == "Stopped", "Both F06 apps must be stopped before the paired trial.")
        path = scope + host.hosting_ids(role)[1] + "/revisions"
        versions = host.get_list(path)
        require(versions and all(type(row["properties"].get("replicas")) is int and row["properties"]["replicas"] == 0
                                 for row in versions), "Cannot rule out draining F06 replicas.")
    for name in host.QUEUES:
        state = host.read_resource(activation.queue(scope, name), "2024-01-01")["properties"]
        check_empty_queue(state)
    print("PASS — both F06 apps stopped, no draining replicas and empty Basic queues.")


def check_empty_queue(state):
    details = state.get("countDetails") or {}
    require(state.get("status") == "Active" and type(state.get("messageCount")) is int and state["messageCount"] == 0
            and {"activeMessageCount", "deadLetterMessageCount", "scheduledMessageCount"} <= details.keys()
            and all(type(count) is int and count == 0 for count in details.values()),
            "Cannot confirm empty queue including delayed and dead-letter work.")


def check_broker(settings):
    require(settings.get("lockDuration") in ("PT1M", "PT60S") and type(settings.get("maxDeliveryCount")) is int
            and settings["maxDeliveryCount"] == 10, "Reviewed broker lock or delivery limit changed.")


def access(scope):
    path = activation.queue(scope, activation.DISPATCH)
    owner = host.read_resource(scope + sender.IDENTITY, "2024-11-30")["properties"]
    receivers = {principal for principal, role in activation.direct_roles(path) if role == activation.RECEIVER}
    require(receivers == {owner["principalId"].lower()}, "Unexpected direct TEST queue receiver assignments.")
    check_broker(host.read_resource(path, "2024-01-01")["properties"])
    print("PASS — paired Dispatcher queue receiver assignment. Lock 60 seconds, maximum 10 deliveries.")
    publish = activation.explicit_send_action(path)
    print("Workflow send permission on dispatchpostcommand — " + ("found." if publish else "unconfirmed."))
    return publish


def check_component(props, identity, *, production=False):
    """The paired sender and Direct release use the same single-consumer configuration."""
    suffix = "prod" if production else "test"
    metadata = {"azureClientId": identity, "namespaceName": f"intelliman-sb-{suffix}.servicebus.windows.net",
                "disableEntityManagement": "true", "maxActiveMessages": "1", "maxConcurrentHandlers": "1",
                "lockRenewalInSec": str(host.RENEWAL_SECONDS), "handlerTimeoutInSec": str(host.HANDLER_SECONDS)}
    require(props["componentType"] == "pubsub.azure.servicebus.queues" and props["version"] == "v1"
            and props["scopes"] == [f"intelliman-sender-{suffix}"] and not props.get("ignoreErrors") and not props.get("secrets")
            and not props.get("secretStoreComponent") and len(props["metadata"]) == len(metadata)
            and not any(entry.get("secretRef") for entry in props["metadata"])
            and {entry["name"]: entry.get("value") for entry in props["metadata"]} == metadata,
            "Unexpected paired Dapr component. Do not overwrite it.")


def component(scope, identity):
    """Accept only the two original scoped components and the optional exact paired component."""
    rows = host.get_list(scope + COMPONENTS)
    expected = {(scope + COMPONENTS + "/" + host.hosting_ids(role)[0] + "-bus").lower() for role in host.ROLES}
    name = (scope + COMPONENT).lower()
    found = {row["id"].lower() for row in rows}
    require(len(rows) == len(found) and found - {name} == expected, "Unexpected TEST Dapr component inventory.")
    if name not in found:
        return False
    props = host.read_resource(scope + COMPONENT, host.APP_VERSION)["properties"]
    check_component(props, identity)
    print("PASS — paired Dapr scope and identity. One handler, 60-second handler timeout, 20-second lock renewal setting.")
    return True


def ready(scope, domain, identity):
    host.verify(scope + host.BUS, host.BUS)
    host.check_hosting(scope)
    sender.check_storage(scope)
    access(scope)
    isolation(scope)
    _, count = sender.replica_state(scope, domain, identity, allowed_scripts=(sender.SCRIPT,))
    require(count == 0, "The read-only observer must be at zero before staging the component.")
    return component(scope, identity)


def run(operation, directory):
    require(operation in ("stage-paired-bus", "inspect-paired-bus", "prepare-queue-sender") and os.environ["ATTEMPT"] == "1"
            and not os.getenv("QUEUE_RUN"), "Expected a fresh paired bus operation without a run ID.")
    host.template(directory, BUS_TEMPLATE)
    scope = host.checked_scope()
    domain, identity = sender.context(scope)
    exists = ready(scope, domain, identity)
    if operation == "prepare-queue-sender":
        require(exists, "Stage the paired component before preparing a queue approval.")
        return
    if operation == "inspect-paired-bus" or exists:
        print("Paired component present." if exists else "Paired component absent.")
        print("Inspection only. No write or publication.")
        return
    options = host.validate(directory, BUS_TEMPLATE)
    require(not ready(scope, domain, identity), "Component appeared during validation. No deployment requested.")
    host.template(directory, BUS_TEMPLATE)
    result = host.az("deployment", "group", "create", *options)
    require(result["properties"]["provisioningState"] == "Succeeded" and ready(scope, domain, identity),
            "Component deployment unconfirmed. Inspect without replay.")
    print("PASS — staged only the paired component. No app activation or queue publication.")


if __name__ == "__main__":
    try:
        run(os.environ["OPERATION"], Path(sys.argv[1]))
    except RuntimeError as problem:
        sys.exit(str(problem))
    except Exception as problem:
        sys.exit(f"Paired component check incomplete ({type(problem).__name__}). Inspect before further writes.")
