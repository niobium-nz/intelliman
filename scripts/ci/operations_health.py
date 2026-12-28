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


def canonical_field(row, field):
    # Known provider field spellings are exact. Case-fold only to detect
    # noncanonical aliases, never to normalize them into observed values.
    return isinstance(row, dict) and not any(
        isinstance(key, str) and key != field and key.casefold() == field.casefold()
        for key in row)


def canonical_fields(row, fields):
    return isinstance(row, dict) and all(canonical_field(row, field) for field in fields)


def observed_field(row, field):
    return row.get(field) if canonical_field(row, field) else None


def has_field_alias(row, fields):
    # An omitted optional field is not a competing spelling. Only known
    # fields at the interpreted scope participate in this check.
    return isinstance(row, dict) and not canonical_fields(row, fields)


def exact_child(row, collection, name, resource_type, *, prechecked_point=False):
    # Only the legacy scope-checked point adapter may omit an ID from its
    # projection. Supplied identity fields must agree and error must be absent.
    if (not canonical_fields(row, ("id", "name", "type", "error", "properties")) or "error" in row
            or ((not prechecked_point or "id" in row)
                and (not isinstance(row.get("id"), str) or row["id"].lower() != (collection + "/" + name).lower()))
            or ("name" in row and (not isinstance(row["name"], str) or row["name"].lower() != name.lower()))
            or ("type" in row and (not isinstance(row["type"], str) or row["type"].lower() != resource_type.lower()))):
        raise ValueError("Unconfirmed fixed inventory child.")
    return row


def exact_collection(response, collection, pattern, resource_type):
    # Prove complete exact scoped collection, not 404/denial, partial page
    # or foreign child. Never follow an arbitrary continuation.
    if (not isinstance(response, dict) or set(response) - {"value", "nextLink"}
            or response.get("nextLink") is not None or not isinstance(response.get("value"), list)
            or len(response["value"]) > 128):
        raise ValueError("Unconfirmed exact inventory collection.")
    result = {}
    for row in response["value"]:
        name = row.get("name") if isinstance(row, dict) else None
        if not isinstance(name, str) or not re.fullmatch(pattern, name) or name.lower() in result:
            raise ValueError("Unconfirmed inventory child name.")
        result[name.lower()] = exact_child(row, collection, name, resource_type)
    return result


def consistent_listed_dispatch(row, observed):
    props = row.get("properties", {})
    if not canonical_fields(props, ("status", "messageCount", "countDetails")) \
            or observed["presence"] != "Present" or observed["status"] is None \
            or observed["messageCount"] is None or any(v is None for v in observed["countDetails"].values()):
        raise ValueError("Dispatch point metadata is incomplete.")
    if "status" in props and props["status"] != observed["status"]:
        raise ValueError("Dispatch point and collection disagree.")
    if "messageCount" in props and count(props["messageCount"]) != observed["messageCount"]:
        raise ValueError("Dispatch counts disagree.")
    if "countDetails" in props:
        details = props["countDetails"]
        if (not canonical_fields(details, COUNT_FIELDS)
                or any(count(details[k]) != observed["countDetails"][k] for k in COUNT_FIELDS if k in details)):
            raise ValueError("Dispatch detail counts disagree.")


def verify_optional_absence(scope, suffix, dispatch, apps, raw_collection):
    queues_path = scope + f"Microsoft.ServiceBus/namespaces/intelliman-sb-{suffix}/queues"
    app_path = scope + "Microsoft.App/containerApps"
    queues = exact_collection(raw_collection(queues_path, QUEUE_API), queues_path,
                              r"[A-Za-z0-9._-]{1,260}", "Microsoft.ServiceBus/namespaces/queues")
    if "dispatchpostcommand" not in queues or "preprocesspostcommand" in queues:
        raise ValueError("Optional queue absence was not established.")
    consistent_listed_dispatch(queues["dispatchpostcommand"], dispatch)
    listed_apps = exact_collection(raw_collection(app_path, APP_API), app_path,
                                   r"[a-z0-9-]{1,64}", "Microsoft.App/containerApps")
    if apps is None or set(listed_apps) != set(apps):
        raise ValueError("App inventories disagree.")
    return "intelliman-preprocessor-" + suffix in listed_apps


def current_queue(item, key, expected_standby, findings, *, present):
    props = properties(item)
    details = observed_field(props, "countDetails")
    details = details if isinstance(details, dict) else {}
    counts = {name: count(observed_field(details, name)) for name in COUNT_FIELDS}
    total = count(observed_field(props, "messageCount"))
    status = observed_field(props, "status")
    status = status if status in ("Active", "Disabled", "SendDisabled", "ReceiveDisabled") else None
    if status is None or total is None or any(value is None for value in counts.values()):
        findings.add(f"queue.{key}.metadata-unconfirmed")
    if status is not None and status != "Active":
        findings.add(f"queue.{key}.not-active")
    if any((counts[name] or 0) > 0 for name in ("deadLetterMessageCount", "transferDeadLetterMessageCount")):
        findings.add(f"queue.{key}.dead-letter")
    if expected_standby and ((total or 0) > 0 or any((value or 0) > 0 for value in counts.values())):
        findings.add(f"queue.{key}.standby-not-empty")
    return {"presence": "Present" if present else "Unknown",
            "status": status, "messageCount": total, "countDetails": counts}


def image_fields_ambiguous(props, *, named=False):
    # Only the template/container fields this projection interprets. The
    # configured digest set cannot be complete if an image alias is present;
    # selecting a named container additionally requires its canonical name.
    template = observed_field(props, "template")
    containers = observed_field(template, "containers")
    return (has_field_alias(props, ("template",))
            or has_field_alias(template, ("containers",))
            or (isinstance(containers, list) and any(
                has_field_alias(entry, ("name", "image") if named else ("image",))
                for entry in containers)))


def current_app(item, revisions, role, expected_standby, findings):
    props = properties(item)
    state = observed_field(props, "runningStatus")
    state = state if state in ("Running", "Stopped", "Progressing") else None
    provisioning = observed_field(props, "provisioningState")
    provisioning = provisioning if provisioning in ("Succeeded", "InProgress", "Updating", "Failed", "Canceled") else None
    template = observed_field(props, "template")
    scale = observed_field(template, "scale")
    maximum = count(observed_field(scale, "maxReplicas"))
    configuration = observed_field(props, "configuration")
    mode = observed_field(configuration, "activeRevisionsMode")
    mode_ambiguous = (has_field_alias(props, ("configuration",))
                      or has_field_alias(configuration, ("activeRevisionsMode",)))
    images_ambiguous = image_fields_ambiguous(props)
    active = None
    replicas = None
    if isinstance(revisions, list):
        known = [(observed_field(properties(row), "active"), observed_field(properties(row), "replicas"))
                 for row in revisions]
        if all(type(flag) is bool and count(value) is not None for flag, value in known):
            active = sum(flag for flag, _ in known)
            replicas = sum(value for _, value in known)
    if None in (state, provisioning, replicas, active, maximum) or mode_ambiguous or images_ambiguous:
        findings.add(f"app.{role}.metadata-unconfirmed")
    if provisioning in ("Failed", "Canceled"):
        findings.add(f"app.{role}.provisioning-failed")
    if provisioning == "Succeeded" and state == "Stopped" and replicas is not None and replicas > 0:
        findings.add(f"app.{role}.stopped-with-replicas")
    if (provisioning == "Succeeded" and mode == "Single"
            and maximum is not None and replicas is not None and replicas > maximum):
        findings.add(f"app.{role}.replicas-over-limit")
    if expected_standby and state is not None and (state != "Stopped" or (replicas or 0) > 0):
        findings.add(f"app.{role}.standby-unconfirmed")

    containers = observed_field(template, "containers")
    images = sorted({entry["image"].split("@", 1)[1] for entry in containers
                     if isinstance(entry, dict) and isinstance(entry.get("image"), str)
                     and PUBLIC_IMAGE.fullmatch(entry["image"])}) \
        if isinstance(containers, list) and not images_ambiguous else []
    return {"power": state, "provisioning": provisioning, "activeRevisions": active, "replicas": replicas,
            "maximumReplicas": maximum, "observedPublicImageDigests": images}


def public_container(props):
    """Select one named Intelliman container. Do not compare or publish private sidecars."""
    template = observed_field(props, "template")
    containers = observed_field(template, "containers")
    if not isinstance(containers, list) or image_fields_ambiguous(props, named=True):
        return None
    names = set()
    selected = None
    for container in containers:
        if not isinstance(container, dict):
            return None
        name, image = observed_field(container, "name"), observed_field(container, "image")
        if (not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,62}", name)
                or name in names or not isinstance(image, str) or not image.strip()):
            return None
        names.add(name)
        if PUBLIC_IMAGE.fullmatch(image):
            if selected is not None:
                return None
            selected = name, image.split("@", 1)[1]
    return selected


def active_image(item, revisions, summary, role, findings):
    """Use only the scoped revision list already checked by collect. None means unconfirmed."""
    props = properties(item)
    configuration = observed_field(props, "configuration")
    if (has_field_alias(props, ("latestRevisionName", "latestReadyRevisionName"))
            or image_fields_ambiguous(props, named=True)):
        findings.add(f"app.{role}.metadata-unconfirmed")
        return None
    if (summary["provisioning"] != "Succeeded" or summary["power"] not in ("Stopped", "Running")
            or summary["activeRevisions"] != 1 or "error" in item
            or str(item.get("type", "Microsoft.App/containerApps")).lower() != "microsoft.app/containerapps"
            or observed_field(configuration, "activeRevisionsMode") != "Single"):
        return None
    # current_app counts active revisions only after checking every flag and replica count.
    revision_type = "microsoft.app/containerapps/revisions"
    if any("error" in row or str(row.get("type", revision_type)).lower() != revision_type
           or (not properties(row)["active"] and properties(row)["replicas"])
           for row in revisions):
        return None
    revision, = [row for row in revisions if properties(row)["active"]]
    revision_props = properties(revision)
    if image_fields_ambiguous(revision_props, named=True):
        findings.add(f"app.{role}.metadata-unconfirmed")
        return None
    if (observed_field(props, "latestRevisionName") != revision["name"]
            or observed_field(props, "latestReadyRevisionName") != revision["name"]):
        return None
    desired = public_container(props)
    active = public_container(revision_props)
    if desired is None or active is None or desired[0] != active[0]:
        return None
    return active[1]


def collect(scope, stage, expected_standby, *, read, listing, raw_collection=None):
    if stage not in ("TEST", "PROD") or type(expected_standby) is not bool:
        raise ValueError("Unknown inventory environment or observation mode.")
    suffix = stage.lower()
    if not re.fullmatch(rf"/subscriptions/[A-Za-z0-9-]+/resourceGroups/rg-intelliman-{suffix}/providers/", scope):
        raise ValueError("Unexpected inventory scope.")
    findings = set()
    queue_summary = {}
    # Only the reporting entrypoint supplies the exact raw collection
    # reader. Existing stricter fixture/retention/guardian callers keep their
    # historical exact schema and mandatory two-queue admission; absence must
    # not relax those independently scoped operational gates.
    report_presence = raw_collection is not None
    collection = scope + f"Microsoft.ServiceBus/namespaces/intelliman-sb-{suffix}/queues"
    optional_unavailable = False
    for queue in QUEUES:
        path = collection + "/" + queue
        resource = None
        try:
            # Raw fixed point transport only here: a malformed successful
            # response must not fall into the unconfirmed transport path.
            raw = read(path, QUEUE_API)
        except RuntimeError:
            if report_presence and queue == "preprocesspostcommand":
                optional_unavailable = True
        except (KeyError, TypeError, ValueError):
            pass
        else:
            if report_presence:
                try:
                    candidate = exact_child(raw, collection, queue, "Microsoft.ServiceBus/namespaces/queues")
                    if isinstance(candidate.get("properties"), dict):
                        resource = candidate
                except ValueError:
                    pass
            else:
                # The existing callers provide their already scope-checked
                # read_resource adapter and expect the legacy receipt. Keep
                # its omission contract, never contradictory supplied metadata.
                try:
                    resource = exact_child(raw, collection, queue, "Microsoft.ServiceBus/namespaces/queues",
                                           prechecked_point=True)
                except ValueError:
                    pass
        queue_summary[queue] = current_queue(resource, queue, expected_standby, findings, present=resource is not None)

    app_summary = {}
    other_apps = None
    try:
        app_collection = scope + "Microsoft.App/containerApps"
        apps = listing(app_collection, APP_API)
        if not isinstance(apps, list):
            raise ValueError("Unknown app inventory shape.")
        normalized = {}
        for record in apps:
            if not isinstance(record, dict) or not isinstance(record.get("name"), str):
                raise ValueError("Unknown app inventory item.")
            name = record["name"]
            if name in normalized:
                raise ValueError("Duplicate app.")
            normalized[name] = exact_child(record, app_collection, name, "Microsoft.App/containerApps")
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
            collection = scope + "Microsoft.App/containerApps/" + name + "/revisions"
            versions = listing(collection, APP_API)
            # A listed app needs at least one revision observation. Summing an
            # empty response would manufacture a stopped, zero-replica fleet.
            if not isinstance(versions, list) or not versions:
                raise ValueError("Unknown revision inventory.")
            revision_names = set()
            for row in versions:
                if not isinstance(row, dict) or not isinstance(row.get("name"), str):
                    raise ValueError("Unknown revision.")
                revision = row["name"]
                if not re.fullmatch(re.escape(name) + r"--[a-z0-9-]+", revision) or revision in revision_names:
                    raise ValueError("Unexpected revision identity.")
                exact_child(row, collection, revision, "Microsoft.App/containerApps/revisions")
                revision_names.add(revision)
        except (RuntimeError, KeyError, TypeError, ValueError):
            versions = None
        summary = current_app(item, versions, role, expected_standby, findings)
        if report_presence:
            # Only the operational inventory opts in. Other callers use the original gate contract.
            active = active_image(item, versions, summary, role, findings)
            summary["activeRevisionImageDigest"] = active
            if active is not None and summary["observedPublicImageDigests"] != [active]:
                findings.add(f"app.{role}.revision-image-drift")
        app_summary[role] = summary

    # Only after the independent normal app inventory and exact dispatch
    # point are observed can the optional queue absence fallback qualify.
    # Even a verified absence says nothing about active private route
    # requirements. It is a fact about the installed optional resources,
    # never a healthy-zero count or permission to start anything.
    if optional_unavailable and raw_collection is not None:
        try:
            installed_preprocessor = verify_optional_absence(scope, suffix, queue_summary["dispatchpostcommand"],
                                                             normalized, raw_collection)
        except (RuntimeError, KeyError, TypeError, ValueError):
            pass
        else:
            queue_summary["preprocesspostcommand"]["presence"] = "VerifiedAbsent"
            findings.discard("queue.preprocesspostcommand.metadata-unconfirmed")
            if installed_preprocessor:
                findings.add("queue.preprocesspostcommand.missing-for-installed-preprocessor")
    if not report_presence:
        for row in queue_summary.values():
            row.pop("presence")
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
    def fixed_get(path, version):
        return host.az("rest", "--method", "get",
                       "--url", "https://management.azure.com" + path + "?api-version=" + version)
    report = collect(scope, stage, setting == "true", read=fixed_get, listing=host.get_list, raw_collection=fixed_get)
    print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, RuntimeError, TypeError, ValueError):
        sys.exit("STOP - operational metadata inventory scope or readback was not verified.")
