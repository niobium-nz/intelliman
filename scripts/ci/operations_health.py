"""Bounded operational metadata inventory. This module never starts or contacts a workload."""
from contextlib import redirect_stdout
import hashlib
import json
import os
import re
import sys

REGION = "westus2"
APP_API = "2025-07-01"
QUEUE_API = "2024-01-01"
ROLES = ("sender", "onboarding", "catalog-smoke", "dispatcher", "preprocessor")
QUEUES = ("dispatchpostcommand", "preprocesspostcommand")
COUNT_FIELDS = ("activeMessageCount", "scheduledMessageCount", "deadLetterMessageCount",
                "transferMessageCount", "transferDeadLetterMessageCount")
PUBLIC_IMAGE = re.compile(r"\Adocker\.io/niobiumnz/intelliman@sha256:[0-9a-f]{64}\Z")


def count(value):
    return value if type(value) is int and value >= 0 else None


def properties(item):
    value = item.get("properties") if isinstance(item, dict) else None
    return value if isinstance(value, dict) else {}


def current_queue(item, key, expected_standby, findings):
    props = properties(item)
    details = props.get("countDetails")
    details = details if isinstance(details, dict) else {}
    counts = {name: count(details.get(name)) for name in COUNT_FIELDS}
    total = count(props.get("messageCount"))
    status = props.get("status")
    status = status if status in ("Active", "Disabled", "SendDisabled", "ReceiveDisabled") else None
    if status is None or total is None or any(value is None for value in counts.values()):
        findings.add(f"queue.{key}.metadata-unconfirmed")
    if status is not None and status != "Active":
        findings.add(f"queue.{key}.not-active")
    if any((counts[name] or 0) > 0 for name in ("deadLetterMessageCount", "transferDeadLetterMessageCount")):
        findings.add(f"queue.{key}.dead-letter")
    if expected_standby and ((total or 0) > 0 or any((value or 0) > 0 for value in counts.values())):
        findings.add(f"queue.{key}.standby-not-empty")
    return {"status": status, "messageCount": total, "countDetails": counts}


def current_app(item, revisions, role, expected_standby, findings):
    props = properties(item)
    state = props.get("runningStatus")
    state = state if state in ("Running", "Stopped", "Progressing") else None
    provisioning = props.get("provisioningState")
    provisioning = provisioning if provisioning in ("Succeeded", "InProgress", "Updating", "Failed", "Canceled") else None
    maximum = count(properties(item).get("template", {}).get("scale", {}).get("maxReplicas")) \
        if isinstance(props.get("template"), dict) and isinstance(props["template"].get("scale"), dict) else None
    active = None
    replicas = None
    if isinstance(revisions, list):
        known = [properties(row) for row in revisions]
        if all(type(row.get("active")) is bool and count(row.get("replicas")) is not None for row in known):
            active = sum(row["active"] for row in known)
            replicas = sum(row["replicas"] for row in known)
    if None in (state, provisioning, replicas, active, maximum):
        findings.add(f"app.{role}.metadata-unconfirmed")
    if provisioning in ("Failed", "Canceled"):
        findings.add(f"app.{role}.provisioning-failed")
    if provisioning == "Succeeded" and state == "Stopped" and replicas is not None and replicas > 0:
        findings.add(f"app.{role}.stopped-with-replicas")
    configuration = props.get("configuration")
    if (provisioning == "Succeeded" and isinstance(configuration, dict)
            and configuration.get("activeRevisionsMode") == "Single"
            and maximum is not None and replicas is not None and replicas > maximum):
        findings.add(f"app.{role}.replicas-over-limit")
    if expected_standby and state is not None and (state != "Stopped" or (replicas or 0) > 0):
        findings.add(f"app.{role}.standby-unconfirmed")

    template = props.get("template")
    containers = template.get("containers") if isinstance(template, dict) else None
    images = sorted({entry["image"].split("@", 1)[1] for entry in containers
                     if isinstance(entry, dict) and isinstance(entry.get("image"), str)
                     and PUBLIC_IMAGE.fullmatch(entry["image"])}) if isinstance(containers, list) else []
    return {"power": state, "provisioning": provisioning, "activeRevisions": active, "replicas": replicas,
            "maximumReplicas": maximum, "observedPublicImageDigests": images}


def collect(scope, stage, expected_standby, *, read, listing):
    if stage not in ("TEST", "PROD") or type(expected_standby) is not bool:
        raise ValueError("Unknown inventory environment or observation mode.")
    suffix = stage.lower()
    if not re.fullmatch(rf"/subscriptions/[A-Za-z0-9-]+/resourceGroups/rg-intelliman-{suffix}/providers/", scope):
        raise ValueError("Unexpected inventory scope.")
    findings = set()
    queue_summary = {}
    for queue in QUEUES:
        path = scope + f"Microsoft.ServiceBus/namespaces/intelliman-sb-{suffix}/queues/" + queue
        try:
            resource = read(path, QUEUE_API)
        except (RuntimeError, KeyError, TypeError, ValueError):
            resource = {}
        queue_summary[queue] = current_queue(resource, queue, expected_standby, findings)

    app_summary = {}
    other_apps = None
    try:
        apps = listing(scope + "Microsoft.App/containerApps", APP_API)
        if not isinstance(apps, list):
            raise ValueError("Unknown app inventory shape.")
        normalized = {}
        for record in apps:
            if not isinstance(record, dict) or not isinstance(record.get("name"), str):
                raise ValueError("Unknown app inventory item.")
            name = record["name"]
            identifier = record.get("id")
            if not isinstance(identifier, str) or identifier.lower() != (
                    scope + "Microsoft.App/containerApps/" + name).lower() or name in normalized:
                raise ValueError("Unexpected app ID or duplicate.")
            normalized[name] = record
        known_names = {f"intelliman-{role}-{suffix}" for role in ROLES}
        other_apps = len(set(normalized) - known_names)
        if expected_standby and other_apps > 0:
            findings.add("app.inventory.standby-additional-apps-unverified")
    except (RuntimeError, KeyError, TypeError, ValueError):
        normalized = None
        findings.add("app.inventory.metadata-unconfirmed")

    for role in ROLES:
        name = f"intelliman-{role}-{suffix}"
        if normalized is None:
            app_summary[role] = {"state": "unknown"}
            continue
        item = normalized.get(name)
        if item is None:
            app_summary[role] = {"state": "not-installed"}
            if role == "sender":
                findings.add("app.sender.missing")
            continue
        # Never follow resource references from provider output. Fetch only the
        # original fixed app's revision collection; unsupported paging is unknown.
        try:
            versions = listing(scope + "Microsoft.App/containerApps/" + name + "/revisions", APP_API)
            if not isinstance(versions, list):
                raise ValueError("Unknown revision inventory.")
            revision_names = set()
            for row in versions:
                if not isinstance(row, dict) or not isinstance(row.get("name"), str):
                    raise ValueError("Unknown revision.")
                revision = row["name"]
                if not re.fullmatch(re.escape(name) + r"--[a-z0-9-]+", revision) or revision in revision_names \
                        or not isinstance(row.get("id"), str) or row["id"].lower() != (
                            scope + "Microsoft.App/containerApps/" + name + "/revisions/" + revision).lower():
                    raise ValueError("Unexpected revision identity.")
                revision_names.add(revision)
        except (RuntimeError, KeyError, TypeError, ValueError):
            versions = None
        app_summary[role] = current_app(item, versions, role, expected_standby, findings)

    codes = sorted(findings)
    return {"environment": stage, "expectedStandby": expected_standby,
            "queues": queue_summary, "apps": app_summary, "otherAppCount": other_apps,
            "status": "attention" if codes else "observed", "findings": codes,
            "findingSignature": hashlib.sha256("\n".join(codes).encode()).hexdigest()}


def main():
    # Import the same scoped Azure CLI wrappers used by the existing read-only
    # guards. Only account/group metadata and ARM GET calls are exercised here.
    import azure_test as host
    stage = os.environ["STAGE"]
    setting = os.environ["EXPECT_STANDBY"]
    if setting not in ("true", "false"):
        raise ValueError("Unexpected standby expectation.")
    # Existing scope verification prints its fixed human confirmation. Keep it
    # out of JSON stdout; all subsequent reads are management metadata only.
    with redirect_stdout(sys.stderr):
        if stage == "TEST":
            scope = host.checked_scope()
        elif stage == "PROD":
            from prod_preview import checked_group
            scope = checked_group(os.environ)
        else:
            raise ValueError("Unexpected inventory environment.")
    report = collect(scope, stage, setting == "true", read=host.read_resource, listing=host.get_list)
    print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, RuntimeError, TypeError, ValueError):
        sys.exit("STOP - operational metadata inventory scope or readback was not verified.")
