"""Owner-local, no-overwrite native stopped staging intent/terminal custody.

This is a pure filesystem primitive. A separate authenticated native controller
must obtain the genuine request, admit exact live metadata/capacity, and supply
the independently observed stopped graph proof. Never retry unknown writes.
"""
from datetime import timedelta
import os
from pathlib import Path
import stat

from edge_control import object_bytes, stamp, utc_stamp
from edge_handoff import compact
from native_routing_stage_request import read_request
from prepared_routing import require


def root_scope(root):
    root = Path(root)
    require(root.is_absolute() and not root.is_symlink() and root.is_dir())
    info = root.stat()
    require(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700)
    return root


def paths(root, request, stage, now, *, expired_ok=False):
    root = root_scope(root)
    value = read_request(compact(request), stage, None if expired_ok else now)
    return root / (value["requestId"] + "-intent.json"), root / (value["requestId"] + "-verified.json")


def identity(request):
    return {k: request[k] for k in ("requestId", "environment", "nativeRun", "nativeSource",
                                   "preparationRun", "preparationSource", "revision", "image",
                                   "handoffDigest", "profileId", "profileDigest")}


def read_local(path):
    require(not path.is_symlink())
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o600)
        raw = stream.read(16385)
    return object_bytes(raw)


def create_once(path, value):
    raw = compact(value)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb") as stream:
        stream.write(raw);stream.flush();os.fsync(stream.fileno())
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    require(read_local(path) == value)


def checked_intent(value, request, now):
    require(isinstance(value, dict) and set(value) == {"schema", "state", "activation", "identity", "intentUtc"}
            and type(value["schema"]) is int and value["schema"] == 1 and value["state"] == "intent"
            and value["activation"] is False and value["identity"] == identity(request))
    at = stamp(value["intentUtc"])
    require(stamp(request["createdUtc"])-timedelta(seconds=30) <= at < stamp(request["expiresUtc"]) and at <= now)
    return value


def intent(root, request, stage, now):
    """True only on a new durable intent; existing intent is never re-sent."""
    intent_path, verified_path = paths(root, request, stage, now)
    value = {"schema": 1, "state": "intent", "activation": False,
             "identity": identity(request), "intentUtc": utc_stamp(now)}
    checked_intent(value, request, now)
    # Existing or uncertain custody can only be independently reconciled.
    require(not verified_path.exists() and not verified_path.is_symlink())
    if intent_path.exists() or intent_path.is_symlink():
        checked_intent(read_local(intent_path), request, now)
        return False
    create_once(intent_path, value)
    return True


def checked_stopped_proof(proof, request, expected_containers):
    # Actual controller supplies this only from its independent metadata
    # observer, not command output or success exit status.
    require(type(expected_containers) is int and expected_containers in (2, 3)
            and isinstance(proof, dict) and set(proof) == {"revision", "image", "handoffDigest", "profileId", "profileDigest",
                "ownedPodCount", "selectedContainerCount", "runningCount", "unknownCount", "additionalPodCount",
                "settingsVerified", "identityVerified", "localImageVerified", "allOwnedPodsStopped",
                "providerContact", "activated", "freeBytes"}
            and all(proof[k] == request[k] for k in ("revision", "image", "handoffDigest", "profileId", "profileDigest"))
            and type(proof["ownedPodCount"]) is int and proof["ownedPodCount"] == 1
            and type(proof["additionalPodCount"]) is int and proof["additionalPodCount"] == 0
            and type(proof["selectedContainerCount"]) is int and proof["selectedContainerCount"] == expected_containers
            and type(proof["runningCount"]) is int and proof["runningCount"] == 0
            and type(proof["unknownCount"]) is int and proof["unknownCount"] == 0
            and all(proof[k] is True for k in ("settingsVerified", "identityVerified", "localImageVerified", "allOwnedPodsStopped"))
            and all(proof[k] is False for k in ("providerContact", "activated"))
            and type(proof["freeBytes"]) is int and proof["freeBytes"] >= 12_500_000_000)
    return proof


def reconcile(root, request, stage, now, proof, expected_containers):
    """Record exact actual stopped proof without granting a new stage attempt."""
    intent_path, verified_path = paths(root, request, stage, now, expired_ok=True)
    begun = checked_intent(read_local(intent_path), request, now)
    # Allow late independent readback of an already-created intent, never
    # a new write after expiry. No arbitrary provider/host operation here.
    checked_stopped_proof(proof, request, expected_containers)
    expected = {"schema": 1, "state": "verified", "identity": identity(request), "proof": proof,
                "nativeStagingVerified": True, "activation": False, "observedUtc": utc_stamp(now)}
    if verified_path.exists() or verified_path.is_symlink():
        prior = read_local(verified_path)
        require(stamp(begun["intentUtc"]) <= stamp(prior["observedUtc"]) <= now
                and compact(prior) == compact({**expected, "observedUtc": prior["observedUtc"]}))
        return prior
    create_once(verified_path, expected)
    return expected
