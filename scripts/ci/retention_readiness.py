"""Read-only retention readiness, before any private reference traversal.

This collector reads bounded Table row presence and Blob version metadata,
never message/payload bodies or session/credential stores. It reports where
the existing full retention-review contract can or cannot be established.
"""
from collections import Counter
import hashlib
import hmac
import re
import secrets
import xml.etree.ElementTree as ET

from check_retention_inventory import FAMILIES, summarize
from operations_health import COUNT_FIELDS, QUEUES

# Exact current durable record families from the runtime contracts. Missing
# historical/evidence scope is unknown, never an inferred disabled feature.
TABLES = {
    "source": ("SourceObservations", "FacebookPollProgress"),
    "publication": ("PublicationIntents",),
    "preprocess": ("PreprocessInputs", "RewriteResults"),
    "target": ("TargetDeliveries",),
    "repair": ("DeadLetterRepairIntents",),
    "replay": ("OperatorReplayExecutions",),
    "history": ("SourceHistoryCoverage", "SourceHistoryWatermarks"),
    "notice": ("SessionRecoveryNotices", "RecoveryControl"),
}
MAX_PAGES = 4
MAX_OBJECTS = 1024


def require(ok):
    if not ok:
        raise ValueError("Retention metadata observation unavailable or incomplete.")


def cloud_stopped(report):
    if (type(report.get("otherAppCount")) is not int or report["otherAppCount"] != 0
            or not isinstance(report.get("apps"), dict)):
        return False
    apps = list(report["apps"].values())
    return bool(apps) and all(app.get("state") == "not-installed" or (
        app.get("power") == "Stopped" and type(app.get("replicas")) is int
        and app["replicas"] == 0 and app.get("provisioning") == "Succeeded")
        for app in apps) and report["apps"].get("sender", {}).get("power") == "Stopped"


def broker_empty(report, namespace_names):
    # An existing legacy or unexpected queue cannot be excluded from retained
    # work based only on the two ordinary Basic queues.
    require(isinstance(namespace_names, list) and all(isinstance(item, str) for item in namespace_names))
    known = report.get("queues", {})
    if set(namespace_names) != set(QUEUES) or len(namespace_names) != len(QUEUES):
        return False
    if set(known) != set(QUEUES):
        return False
    return all(queue.get("status") == "Active" and type(queue.get("messageCount")) is int
               and queue["messageCount"] == 0 and set(queue.get("countDetails", {})) == set(COUNT_FIELDS)
               and all(type(value) is int and value == 0 for value in queue["countDetails"].values())
               for queue in known.values())


def table_presence(status, payload, continuation):
    if status != 200 or type(continuation) is not bool:
        return "unavailable"
    if (not isinstance(payload, dict) or set(payload) != {"value"}
            or not isinstance(payload["value"], list) or len(payload["value"]) > 1):
        return "unavailable"
    if payload["value"]:
        # Raw key values are intentionally not retained in the result. A row
        # exists but its immutable outgoing references have not been traversed.
        row = payload["value"][0]
        return "nonempty" if isinstance(row, dict) and isinstance(row.get("PartitionKey"), str) and isinstance(row.get("RowKey"), str) else "unavailable"
    return "unavailable" if continuation else "empty"


def scalar(node, key, *, optional=False):
    items = node.findall(key)
    if optional and not items:
        return None
    require(len(items) == 1 and len(items[0]) == 0)
    return items[0].text or ""


def blob_page(body, salt, requested_marker=""):
    require(isinstance(body, bytes) and 0 < len(body) <= 512 * 1024)
    root = ET.fromstring(body)
    require(root.tag == "EnumerationResults")
    # Only an explicit, unique empty marker ends a flat Azure listing.
    tags = [node.tag for node in root]
    require(len(tags) == len(set(tags)) and "Blobs" in tags
            and set(tags) <= {"Prefix", "Marker", "MaxResults", "Delimiter", "Blobs", "NextMarker"})
    require(not (root.text or "").strip() and all(not (node.tail or "").strip() for node in root))
    require(not scalar(root, "Prefix", optional=True) and not scalar(root, "Delimiter", optional=True))
    require(scalar(root, "Marker", optional=True) in (None, requested_marker))
    marker = scalar(root, "NextMarker")
    require(len(marker) <= 8192)
    listing = root.find("Blobs")
    require(not (listing.text or "").strip())
    entries = []
    for item in listing:
        require(item.tag == "Blob" and not (item.tail or "").strip() and len(item.findall("Properties")) == 1)
        name = scalar(item, "Name")
        version = scalar(item, "VersionId", optional=True)
        snapshot = scalar(item, "Snapshot", optional=True)
        require(version != "" and snapshot != "")
        etag = scalar(item, "Properties/Etag")
        length = scalar(item, "Properties/Content-Length")
        require(isinstance(name, str) and name and isinstance(etag, str) and etag and
                isinstance(length, str) and re.fullmatch(r"[0-9]{1,19}", length))
        require(isinstance(salt, bytes) and len(salt) == 32)
        # Same exact immutable version gets the same per-run opaque token.
        # No raw blob name, version, ETag or URL goes into the report.
        identity = (version or "") + "\0" + (snapshot or "") if version or snapshot else etag
        ref = hmac.new(salt, (name + "\0" + identity).encode(), hashlib.sha256).hexdigest()
        simple = name.lstrip("/")
        if re.fullmatch(r"direct/v1/[a-f0-9]{64}", simple):
            kind, refs = "media", []  # true immutable media leaf
        elif simple.startswith("publication/v1/"):
            kind, refs = "payload", None
        else:
            kind, refs = "evidence", None
        entries.append({"ref": ref, "kind": kind, "bytes": int(length), "refs": refs})
        require(len(entries) <= 256)
    return entries, marker


def collect(report, names, read_table, list_blobs):
    coverage = {family: "unavailable" for family in FAMILIES}
    roots = []
    stopped = cloud_stopped(report)
    try:
        empty = broker_empty(report, names)
    except (ValueError, TypeError, KeyError):
        empty = False
    if stopped and empty:
        # The broker metadata alone does not establish that all external Edge
        # producers are quiescent. Broker completeness also needs that proof.
        broker = "observed-empty-cloud-only"
    else:
        broker = "not-empty-or-unverified"
    tables = {}
    if stopped:
        for family, group in TABLES.items():
            states = []
            for name in group:
                try:
                    status, data, continued = read_table(name)
                    states.append(table_presence(status, data, continued))
                except (ValueError, TypeError, KeyError, RuntimeError, OSError):
                    states.append("unavailable")
            if all(state == "empty" for state in states):
                coverage[family] = "complete"
            else:
                roots.append({"family": family, "state": "unresolved", "refs": None})
            tables[family] = dict(Counter(states))
    objects, listed = [], False
    if stopped:
        salt = secrets.token_bytes(32)
        marker = ""
        seen = set()
        markers = set()
        try:
            for _ in range(MAX_PAGES):
                status, raw = list_blobs(marker)
                require(status == 200)
                entries, marker = blob_page(raw, salt, marker)
                for item in entries:
                    require(item["ref"] not in seen and len(objects) < MAX_OBJECTS)
                    seen.add(item["ref"])
                    objects.append(item)
                if not marker:
                    listed = True
                    break
                require(marker not in markers)
                markers.add(marker)
        except (ValueError, TypeError, KeyError, RuntimeError, OSError, ET.ParseError):
            listed = False
    # Even a completely enumerated object list is not a complete reference
    # graph when stored payload/evidence outgoing edges were not read.
    if listed and all(item["refs"] is not None for item in objects):
        coverage["objects"] = "complete"
    # Independent native Edge/retained evidence proof belongs to the owning
    # controller; cloud standby alone is deliberately not a retention proof.
    inspection = summarize({"stopped": None, "coverage": coverage, "roots": roots, "objects": objects})
    return {"environment": report["environment"], "cloudStopped": stopped,
            "nativeEdgeCustody": "unverified", "brokerObservation": broker,
            "tablePresence": tables, "completeBlobMetadata": listed,
            "retentionReview": inspection, "payloadBodiesRead": 0, "deletionsAuthorized": 0}
