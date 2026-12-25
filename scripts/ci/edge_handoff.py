"""Private Edge handoff from an already verified prepared revision (#176).

No native deployment, process start, provider call, session transfer or storage
write. The owning protected deployment publisher can persist these envelopes in
a private same-stage store; native Edge accepts them only with independently
selected revision/release/profile digest and the existing saved account custody.
Never upload an envelope to a public Actions artifact.
"""
from copy import deepcopy
import hashlib
import json
import re

from prepared_route_plan import plan
from prepared_routing import identity, require, unique

MAX_PROFILE_BYTES = 64 * 1024
IMAGE = re.compile(r"docker\.io/niobiumnz/intelliman@sha256:[a-f0-9]{64}")
HASH = re.compile(r"[a-f0-9]{64}")


def compact(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def digest(value):
    return hashlib.sha256(value).hexdigest()


def opaque_id(stage, revision, kind, account):
    return "p-" + digest(compact(["intelliman/edge-profile/v1", stage, revision, kind, account]))


def profile_digest(value):
    return digest(b"intelliman/edge-handoff/v1\n" + compact(value))


def project(verified, image):
    require(isinstance(image, str) and IMAGE.fullmatch(image))
    stopped_plan = plan(verified)
    stage, revision = stopped_plan["environment"], stopped_plan["revision"]
    result = []
    for item in stopped_plan["edge"]:
        role = item["profile"]
        reader = item["reader"]
        account = reader["accountAlias"] if reader else None
        identifier = opaque_id(stage, revision, role, account)
        payload = {"schema": 1, "environment": stage, "routingRevision": revision, "serverImage": image,
                   "profileId": identifier, "kind": role, "readerBinding": deepcopy(reader),
                   "settings": deepcopy(item["settings"]), "routingReferences": deepcopy(stopped_plan["routingReferences"]),
                   "initialPower": "Stopped"}
        # The native host reopens the exact file with a separately verified
        # protected deployment index, never trusts a digest carried only by
        # the file itself. Verify the same envelope here before handoff.
        checksum = profile_digest(payload)
        encoded = compact(payload)
        reopen(encoded, stage=stage, revision=revision, image=image, profile_id=identifier, expected_digest=checksum)
        result.append({"id": identifier, "sha256": checksum, "payload": encoded})
    require(result and len({p["id"] for p in result}) == len(result))
    return result


def reopen(encoded, *, stage, revision, image, profile_id, expected_digest):
    require(stage in ("TEST", "PROD") and identity(revision) == revision and isinstance(image, str) and IMAGE.fullmatch(image))
    require(isinstance(profile_id, str) and re.fullmatch(r"p-[a-f0-9]{64}", profile_id)
            and isinstance(expected_digest, str) and HASH.fullmatch(expected_digest))
    require(isinstance(encoded, bytes) and 0 < len(encoded) <= MAX_PROFILE_BYTES)
    value = json.loads(encoded, object_pairs_hook=unique)
    require(isinstance(value, dict) and compact(value) == encoded and profile_digest(value) == expected_digest)
    require(set(value) == {"schema", "environment", "routingRevision", "serverImage", "profileId", "kind", "readerBinding",
                           "settings", "routingReferences", "initialPower"} and type(value["schema"]) is int and value["schema"] == 1
            and (value["environment"], value["routingRevision"], value["serverImage"], value["profileId"], value["initialPower"])
            == (stage, revision, image, profile_id, "Stopped"))
    refs = value["routingReferences"]
    require(isinstance(refs, dict) and set(refs) == {"routingRevision", "destinationAliases", "senderAccountAlias"}
            and refs["routingRevision"] == revision and isinstance(refs["senderAccountAlias"], str)
            and re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", refs["senderAccountAlias"])
            and isinstance(refs["destinationAliases"], list) and bool(refs["destinationAliases"])
            and all(isinstance(item, str) and re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", item) for item in refs["destinationAliases"])
            and refs["destinationAliases"] == sorted(set(refs["destinationAliases"])))
    kind = value["kind"]
    reader = value["readerBinding"]
    require(kind in ("pages", "reader"))
    if kind == "pages":
        require(reader is None)
        account = None
    else:
        require(isinstance(reader, dict) and set(reader) == {"accountAlias", "slot", "accountFingerprint"}
                and isinstance(reader["accountAlias"], str) and re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", reader["accountAlias"])
                and isinstance(reader["slot"], str) and re.fullmatch(r"im-[a-f0-9]{32}", reader["slot"])
                and isinstance(reader["accountFingerprint"], str) and HASH.fullmatch(reader["accountFingerprint"]))
        account = reader["accountAlias"]
    require(profile_id == opaque_id(stage, revision, kind, account))
    settings = value["settings"]
    require(isinstance(settings, dict) and set(settings) == {"Intelliman"})
    root = settings["Intelliman"]
    short = stage.lower()
    require(isinstance(root, dict) and set(root) == {"Environment", "Role", "PipelineMode", "Relay", "RoutingRevision",
                                                    "Dapr", "Storage", "Watchers", "Routes"}
            and (root["Environment"], root["Role"], root["PipelineMode"], root["RoutingRevision"]) == (stage, "Edge", "Direct", revision)
            and root["Relay"] == {"Enabled": True} and root["Dapr"] == {"PubSubName": "intelliman-edge-queues"}
            and root["Storage"] == {"ApplicationState": f"https://intellimanstd{short}.table.core.windows.net",
                                   "Media": f"https://intellimanstd{short}.blob.core.windows.net"})
    source = "FacebookPage" if kind == "pages" else "WhatsApp"
    watchers, routes = root["Watchers"], root["Routes"]
    require(isinstance(watchers, dict) and set(watchers) == {source}
            and isinstance(routes, dict) and set(routes) == {source})
    watcher = watchers[source]
    require(isinstance(watcher, dict) and isinstance(watcher.get("Sources"), dict) and bool(watcher["Sources"])
            and isinstance(routes[source], dict) and bool(routes[source]))
    if account is not None:
        require(watcher.get("Runtime") == {"AccountAlias": account}
                and all(row.get("AccountAlias") == account for row in watcher["Sources"].values()))
    else:
        require("Runtime" not in watcher)
    # These are intended runtime settings, NOT an activation command. The
    # separate host staging controller must independently verify all apps/pods
    # off, local reader slot/fingerprint and no account operation.
    return value


def aggregate_receipt(verified, image, profiles):
    # Public receipt contains no profile IDs, operator, account, source address,
    # recipient, provider key, local path or raw runtime configuration.
    stage, revision = verified["environment"], identity(verified["revision"])
    require(stage in ("TEST", "PROD") and profiles and isinstance(image, str) and IMAGE.fullmatch(image))
    return {"environment": stage, "routingRevision": revision, "serverImage": image,
            "edgeProfileCount": len(profiles), "manifestPrepared": True, "nativeStagingVerified": False, "activated": False}
