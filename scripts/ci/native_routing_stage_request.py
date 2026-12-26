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
from prepared_routing import identity, require
from stopped_routing_preparation import context, verify_result

PROFILE = re.compile(r"p-[a-f0-9]{64}")
ALIAS = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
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
            and receipt["context"] == expected and receipt["activation"] is False)
    stages = receipt["stages"]
    require(isinstance(stages, list) and len(stages) == 3
            and [row["stage"] for row in stages] == ["sender-install", "edge-stage", "verify"]
            and all(set(row) == {"stage", "status", "receipt"} and row["status"] == "verified" for row in stages))
    sender, edge, verified = [verify_result(row["stage"], row["receipt"], ctx) for row in stages]
    require(sender["destinationCount"] == verified["destinationCount"]
            and sender["sourceProfiles"] == verified["edgeProfiles"] == edge["profileCount"] == 1
            and verified["queueRoutes"] == 0)
    return edge


def make_request(receipt, expected, body, native_run, native_source, now):
    require(isinstance(native_run, str) and NUMBER.fullmatch(native_run)
            and isinstance(native_source, str) and SHA.fullmatch(native_source))
    edge = checked_preparation(receipt, expected)
    stage, revision, image = expected["environment"], expected["revision"], expected["image"]
    profiles = verify_bundle(body, stage=stage, revision=revision, image=image, expected_digest=edge["handoffDigest"])
    require(len(profiles) == 1)
    selected = profiles[0]
    value = {"schema": 1, "environment": stage, "operation": "stage-stopped-routing",
             "nativeRun": native_run, "nativeSource": native_source,
             "preparationRun": expected["run"], "preparationSource": expected["source"],
             "revision": revision, "image": image, "handoffDigest": edge["handoffDigest"],
             "profileId": selected["id"], "profileDigest": selected["sha256"],
             "createdUtc": utc_stamp(now), "expiresUtc": utc_stamp(now + timedelta(seconds=TTL))}
    result = compact({**value, "requestId": request_id(value)})
    # Check exact selected bundle/canonical request before giving private publisher the bytes.
    profile_plan(read_request(result, stage, now), body, stage, now)
    return result


def read_request(body, stage, now=None):
    value = object_bytes(body)
    require(set(value) == {"schema", "environment", "operation", "nativeRun", "nativeSource",
                           "preparationRun", "preparationSource", "revision", "image", "handoffDigest",
                           "profileId", "profileDigest", "createdUtc", "expiresUtc", "requestId"}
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
    settings = envelope["settings"]["Intelliman"]
    refs = envelope["routingReferences"]
    source_kind = "FacebookPage" if kind == "pages" else "WhatsApp"
    watcher, routes = settings["Watchers"][source_kind], settings["Routes"][source_kind]
    sources = watcher["Sources"]
    require(watcher["Enabled"] is True and set(r["SourceId"] for r in routes.values()) == set(sources)
            and len(routes) == len(sources))
    for route in routes.values():
        require(set(route) == {"SourceId", "NextHop"} and isinstance(route["NextHop"], dict))
        hop = route["NextHop"]
        require(set(hop) == {"Kind", "Destinations"} and hop["Kind"] == "Destination"
                and isinstance(hop["Destinations"], list) and bool(hop["Destinations"]))
        aliases = set()
        for target in hop["Destinations"]:
            require(isinstance(target, dict) and set(target) == {"AccountAlias", "GroupAlias"}
                    and target["AccountAlias"] == refs["senderAccountAlias"]
                    and isinstance(target["GroupAlias"], str) and ALIAS.fullmatch(target["GroupAlias"])
                    and target["GroupAlias"] in refs["destinationAliases"] and target["GroupAlias"] not in aliases)
            aliases.add(target["GroupAlias"])
    if kind == "pages":
        require(set(watcher) == {"Backend", "Enabled", "Polling", "Sources"} and watcher["Polling"]["Enabled"] is True
                and watcher["Backend"] in PROVIDER_REFERENCES)
        provider = PROVIDER_REFERENCES[watcher["Backend"]]
    else:
        require(set(watcher) == {"Enabled", "Capture", "Runtime", "Sources"}
                and watcher["Capture"] == {"Enabled": True})
        provider = None
    # Private by construction. An actual host must separately verify exact
    # owner/identity, disk, image, runtime, existing provider secret/reader
    # slot, and all stopped custody before any Podman operation.
    return {"kind": kind, "settings": compact(envelope["settings"]),
            "references": compact(refs), "providerReference": provider, "readerBinding": envelope["readerBinding"],
            "sourceCount": len(sources), "routeCount": len(routes), "initialPower": "Stopped"}
