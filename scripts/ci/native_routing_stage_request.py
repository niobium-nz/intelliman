"""Pure native stopped-routing handoff contract (#215).

The protected publisher independently verifies the successful stopped
preparation receipt and its same-stage immutable private bundle. The local
host trusts only an authenticated, restricted owner mailbox; this module
does not fetch, publish, materialize, start or otherwise mutate anything.
Never log or retain its private returned profile settings in public evidence.
"""
from datetime import timedelta
import hashlib
import re

from edge_control import NUMBER, SHA, TTL, object_bytes, stamp, utc_stamp
from edge_handoff import HASH, IMAGE, compact, reopen
from edge_handoff_store import verify as verify_bundle
from prepared_routing import alias, identity, match, require
from stopped_routing_preparation import context, verify_result

PROFILE = re.compile(r"p-[a-f0-9]{64}")
ALIAS = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
ROLE_NAMES = {"pages": ("dapr", "server"), "reader": ("dapr", "reader", "server")}
PROVIDER_REFERENCES = {"ScrapeCreatorsPublic": "pages-key", "LurkApiPublic": "lurk-pages-key"}


def request_id(value):
    return "rstage-" + hashlib.sha256(b"intelliman/native-routing-stage/v1\n" + compact(value)).hexdigest()


def checked_preparation(receipt, expected):
    """Reopen only the independently selected successful preparation context."""
    ctx = context(expected["environment"], expected["revision"], expected["source"],
                  expected["image"], expected["run"])
    require(ctx == expected and isinstance(receipt, dict)
            and set(receipt) == {"schema", "context", "stages", "activation"}
            and type(receipt["schema"]) is int and receipt["schema"] == 3
            and compact(receipt["context"]) == compact(expected) and receipt["activation"] is False)
    stages = receipt["stages"]
    require(isinstance(stages, list) and len(stages) == 3
            and [row["stage"] for row in stages] == ["sender-install", "edge-stage", "verify"]
            and all(set(row) == {"stage", "status", "receipt"} and row["status"] == "verified" for row in stages))
    sender, edge, verified = [verify_result(row["stage"], row["receipt"], ctx) for row in stages]
    require(sender["destinationCount"] == verified["destinationCount"]
            and sender["sourceProfiles"] == verified["edgeProfiles"] == edge["profileCount"] == 1
            and verified["queueRoutes"] == 0)
    require((verified["pageProfiles"], verified["readerCount"]) in ((1, 0), (0, 1)))
    return edge, verified


def counts(value):
    require(value["profileKind"] in ROLE_NAMES
            and all(type(value[k]) is int and 1 <= value[k] <= 10000
                    for k in ("sourceCount", "routeCount", "destinationCount"))
            and value["sourceCount"] == value["routeCount"])


def expected_roles(request):
    return list(ROLE_NAMES[request["profileKind"]])


def positive_int(value, maximum=2**31-1):
    require(type(value) is int and 1 <= value <= maximum)


def exact_page_source(source):
    require(isinstance(source, dict) and {"PageId", "WatchStartUtc"} <= set(source)
            and set(source) <= {"PageId", "WatchStartUtc", "Url", "IntervalSeconds"}
            and match(r"[0-9]{1,32}", source["PageId"])
            and match(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", source["WatchStartUtc"]))
    stamp(source["WatchStartUtc"])
    require(source["WatchStartUtc"] != "0001-01-01T00:00:00Z")
    if "Url" in source:
        require(match(r"https://www\.facebook\.com/[a-zA-Z0-9._-]{1,128}/?", source["Url"]))
    if "IntervalSeconds" in source:
        positive_int(source["IntervalSeconds"], 86400)


def exact_reader_source(source, account):
    require(isinstance(source, dict) and set(source) == {"AccountAlias", "GroupId"}
            and source["AccountAlias"] == account
            and match(r"[0-9]{1,32}(-[0-9]{1,32})?@g\.us", source["GroupId"]))


def make_request(receipt, expected, body, native_run, native_source, now):
    require(isinstance(native_run, str) and NUMBER.fullmatch(native_run)
            and isinstance(native_source, str) and SHA.fullmatch(native_source))
    edge, verified = checked_preparation(receipt, expected)
    stage, revision, image = expected["environment"], expected["revision"], expected["image"]
    profiles = verify_bundle(body, stage=stage, revision=revision, image=image, expected_digest=edge["handoffDigest"])
    require(len(profiles) == 1)
    selected = profiles[0]
    value = {"schema": 1, "environment": stage, "operation": "stage-stopped-routing",
             "nativeRun": native_run, "nativeSource": native_source,
             "preparationRun": expected["run"], "preparationSource": expected["source"],
             "revision": revision, "image": image, "handoffDigest": edge["handoffDigest"],
             "profileId": selected["id"], "profileDigest": selected["sha256"],
             "profileKind": "pages" if verified["pageProfiles"] == 1 else "reader",
             **{k: verified[k] for k in ("sourceCount", "routeCount", "destinationCount")},
             "createdUtc": utc_stamp(now), "expiresUtc": utc_stamp(now + timedelta(seconds=TTL))}
    result = compact({**value, "requestId": request_id(value)})
    # Check exact selected bundle/canonical request before giving private publisher the bytes.
    profile_plan(read_request(result, stage, now), body, stage, now)
    return result


def read_request(body, stage, now=None):
    value = object_bytes(body)
    require(set(value) == {"schema", "environment", "operation", "nativeRun", "nativeSource",
                           "preparationRun", "preparationSource", "revision", "image", "handoffDigest",
                           "profileId", "profileDigest", "profileKind", "sourceCount", "routeCount",
                           "destinationCount", "createdUtc", "expiresUtc", "requestId"}
            and type(value["schema"]) is int and value["schema"] == 1
            and stage in ("TEST", "PROD") and value["environment"] == stage
            and value["operation"] == "stage-stopped-routing"
            and isinstance(value["nativeRun"], str) and NUMBER.fullmatch(value["nativeRun"])
            and isinstance(value["nativeSource"], str) and SHA.fullmatch(value["nativeSource"])
            and isinstance(value["preparationSource"], str) and SHA.fullmatch(value["preparationSource"])
            and type(value["preparationRun"]) is int and 0 < value["preparationRun"] < 10**18
            and identity(value["revision"]) == value["revision"] and isinstance(value["image"], str) and IMAGE.fullmatch(value["image"])
            and isinstance(value["handoffDigest"], str) and HASH.fullmatch(value["handoffDigest"])
            and isinstance(value["profileId"], str) and PROFILE.fullmatch(value["profileId"])
            and isinstance(value["profileDigest"], str) and HASH.fullmatch(value["profileDigest"]))
    require(isinstance(value["profileKind"], str))
    counts(value)
    created, expires = stamp(value["createdUtc"]), stamp(value["expiresUtc"])
    require((expires-created).total_seconds() == TTL
            and value["requestId"] == request_id({k: v for k, v in value.items() if k != "requestId"}))
    if now is not None:
        utc_stamp(now)
        require(created <= now + timedelta(seconds=30) and now < expires)
    return value


def profile_plan(request, body, owning_stage, now):
    """One exact profile and only its private settings/reference metadata."""
    request = read_request(compact(request), owning_stage, now)
    stage, revision, image = (request[k] for k in ("environment", "revision", "image"))
    profiles = verify_bundle(body, stage=stage, revision=revision, image=image, expected_digest=request["handoffDigest"])
    require(len(profiles) == 1)
    entry = profiles[0]
    require(entry["id"] == request["profileId"] and entry["sha256"] == request["profileDigest"])
    envelope = reopen(entry["payload"].encode("ascii"), stage=stage, revision=revision, image=image,
                      profile_id=request["profileId"], expected_digest=request["profileDigest"])
    kind = envelope["kind"]
    require(kind == request["profileKind"])
    settings = envelope["settings"]["Intelliman"]
    # Python numeric 1 compares equal to True; the actual runtime expects
    # the prepared canonical JSON Boolean, not a numeric relay flag.
    require(settings["Relay"]["Enabled"] is True)
    refs = envelope["routingReferences"]
    source_kind = "FacebookPage" if kind == "pages" else "WhatsApp"
    watcher, routes = settings["Watchers"][source_kind], settings["Routes"][source_kind]
    sources = watcher["Sources"]
    require(watcher.get("Enabled") is True and len(sources) == request["sourceCount"]
            and len(routes) == request["routeCount"] and len(refs["destinationAliases"]) == request["destinationCount"])
    for name in sources:
        alias(name, source=True)
    selected_sources, used = set(), set()
    for name, route in routes.items():
        alias(name, source=True)
        require(isinstance(route, dict) and set(route) == {"SourceId", "NextHop"}
                and isinstance(route["NextHop"], dict))
        source = alias(route["SourceId"], source=True)
        require(source in sources and source not in selected_sources)
        selected_sources.add(source)
        hop = route["NextHop"]
        require(set(hop) == {"Kind", "Destinations"} and hop["Kind"] == "Destination"
                and isinstance(hop["Destinations"], list) and bool(hop["Destinations"]))
        aliases = set()
        for target in hop["Destinations"]:
            require(isinstance(target, dict) and set(target) == {"AccountAlias", "GroupAlias"}
                    and target["AccountAlias"] == refs["senderAccountAlias"]
                    and isinstance(target["GroupAlias"], str) and ALIAS.fullmatch(target["GroupAlias"])
                    and "__" not in target["GroupAlias"] and not target["GroupAlias"].endswith("_")
                    and target["GroupAlias"] in refs["destinationAliases"] and target["GroupAlias"] not in aliases)
            aliases.add(target["GroupAlias"])
        used.update(aliases)
    require(selected_sources == set(sources) and used == set(refs["destinationAliases"]))
    if kind == "pages":
        require(set(watcher) == {"Backend", "Enabled", "Polling", "Sources"}
                and isinstance(watcher["Backend"], str) and watcher["Backend"] in PROVIDER_REFERENCES)
        polling = watcher["Polling"]
        require(isinstance(polling, dict) and set(polling) == {"Enabled", "IntervalSeconds", "TimeoutSeconds", "BatchLimit"}
                and polling["Enabled"] is True)
        # Match the actual PagePolling.ReadConfiguration/ReadInterval
        # contract. BatchLimit is a positive Int32 in ordinary profiles;
        # global/personal intervals and timeout must each be <= one day.
        for key in ("IntervalSeconds", "TimeoutSeconds"):
            positive_int(polling[key], 86400)
        positive_int(polling["BatchLimit"])
        for source in sources.values():
            exact_page_source(source)
        require(len({source["PageId"] for source in sources.values()}) == len(sources))
        provider = PROVIDER_REFERENCES[watcher["Backend"]]
    else:
        require(set(watcher) == {"Enabled", "Capture", "Runtime", "Sources"}
                and isinstance(watcher["Capture"], dict) and set(watcher["Capture"]) == {"Enabled"}
                and watcher["Capture"]["Enabled"] is True
                and watcher["Runtime"] == {"AccountAlias": envelope["readerBinding"]["accountAlias"]})
        for source in sources.values():
            exact_reader_source(source, envelope["readerBinding"]["accountAlias"])
        require(len({source["GroupId"] for source in sources.values()}) == len(sources))
        provider = None
    # Private by construction. An actual host must separately verify exact
    # owner/identity, disk, image, runtime, existing provider secret/reader
    # slot, and all stopped custody before any Podman operation.
    return {"kind": kind, "settings": compact(envelope["settings"]),
            "references": compact(refs), "providerReference": provider, "readerBinding": envelope["readerBinding"],
            "sourceCount": len(sources), "routeCount": len(routes), "destinationCount": len(used),
            "containerRoles": expected_roles(request), "initialPower": "Stopped"}
