"""Owner-local, no-overwrite native stopped staging intent/terminal custody.

One attempt per authenticated fixed request. A future native controller MUST
serialize the owner-wide mailbox lifecycle, hold unfamiliar or unresolved
prior pointers/intents (even after expiry), and prove exact bundle/profile,
native role/infra graph and capacity independently. This primitive does not
perform those checks or any native operation; it records their observed proof.
"""
from contextlib import contextmanager
from datetime import timedelta
import os
from pathlib import Path
import stat

from edge_control import MAX, object_bytes, stamp, utc_stamp
from edge_handoff import MAX_PROFILE_BYTES, compact
from native_routing_stage_request import expected_roles, read_request
from prepared_routing import require

FRESH_PROOF = timedelta(minutes=2)
MIN_FREE_BYTES = 12_500_000_000


def owner_directory(info):
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700)


def same_file(left, right):
    return (left.st_dev, left.st_ino) == (right.st_dev, right.st_ino)


def root_current(root, fd):
    require(root.resolve(strict=True) == root)
    opened = os.fstat(fd)
    current = os.stat(root, follow_symlinks=False)
    owner_directory(opened)
    owner_directory(current)
    require(same_file(opened, current))


@contextmanager
def root_scope(root):
    root = Path(root)
    require(root.is_absolute() and root.resolve(strict=True) == root)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        root_current(root, fd)
        yield root, fd
        root_current(root, fd)
    finally:
        os.close(fd)


def names(request):
    return request["requestId"] + "-intent.json", request["requestId"] + "-verified.json"


def identity(request):
    return {k: request[k] for k in ("requestId", "environment", "nativeRun", "nativeSource",
                                   "preparationRun", "preparationSource", "revision", "image",
                                   "handoffDigest", "profileId", "profileDigest", "profileKind",
                                   "sourceCount", "routeCount", "destinationCount", "createdUtc", "expiresUtc")}


def file_info(fd, name):
    try:
        return os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return None


def private_regular(info, limit=MAX):
    require(info is not None and stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1
            and 0 < info.st_size <= limit)


def read_private(fd, name, *, limit):
    """Read exact bounded bytes of an owner-only regular file via its directory."""
    require(type(limit) is int and limit in (MAX, MAX_PROFILE_BYTES)
            and isinstance(name, str) and name not in ("", ".", "..") and "/" not in name)
    before = file_info(fd, name)
    if before is None:
        raise FileNotFoundError("Required local custody is absent.")
    private_regular(before, limit)
    # O_NONBLOCK ensures a substituted FIFO cannot block before fstat.
    with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as stream:
        opened = os.fstat(stream.fileno())
        private_regular(opened, limit)
        require(same_file(before, opened) and before.st_size == opened.st_size)
        raw = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
        current = file_info(fd, name)
        private_regular(after, limit)
        private_regular(current, limit)
        require(same_file(opened, after) and same_file(opened, current)
                and len(raw) == opened.st_size == after.st_size == current.st_size
                and opened.st_mtime_ns == after.st_mtime_ns == current.st_mtime_ns
                and opened.st_ctime_ns == after.st_ctime_ns == current.st_ctime_ns)
    return raw


def read_local(fd, name):
    return object_bytes(read_private(fd, name, limit=MAX))


def create_private_once(root, fd, name, raw, *, limit):
    """One exclusive write. Short or interrupted output stays for inspection."""
    require(type(limit) is int and limit in (MAX, MAX_PROFILE_BYTES)
            and isinstance(name, str) and name not in ("", ".", "..") and "/" not in name
            and isinstance(raw, bytes) and 0 < len(raw) <= limit)
    root_current(root, fd)
    output = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_NONBLOCK,
                     0o600, dir_fd=fd)
    try:
        info = os.fstat(output)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1)
        require(os.write(output, raw) == len(raw))
        os.fsync(output)
        current = file_info(fd, name)
        private_regular(current, limit)
        require(same_file(info, current) and current.st_size == len(raw))
    finally:
        os.close(output)
    os.fsync(fd)
    root_current(root, fd)
    require(read_private(fd, name, limit=limit) == raw)
    current = file_info(fd, name)
    private_regular(current, limit)
    require(same_file(info, current))


def create_once(root, fd, name, value):
    raw = compact(value)
    require(object_bytes(raw) == value)
    create_private_once(root, fd, name, raw, limit=MAX)


def checked_intent(value, request, now):
    require(isinstance(value, dict) and set(value) == {"schema", "state", "activation", "identity", "intentUtc"}
            and type(value["schema"]) is int and value["schema"] == 1 and value["state"] == "intent"
            and value["activation"] is False and compact(value["identity"]) == compact(identity(request)))
    at = stamp(value["intentUtc"])
    require(stamp(request["createdUtc"])-timedelta(seconds=30) <= at < stamp(request["expiresUtc"]) and at <= now)
    return value


def intent(root, request, stage, now):
    """True only for a new exact durable intent; existing intent never re-sends."""
    with root_scope(root) as (path, fd):
        return intent_at(path, fd, request, stage, now)


def intent_at(path, fd, request, stage, now):
    """Use the same checked directory descriptor as the caller's local lock."""
    root_current(path, fd)
    request = read_request(compact(request), stage, now)
    intent_name, verified_name = names(request)
    value = {"schema": 1, "state": "intent", "activation": False,
             "identity": identity(request), "intentUtc": utc_stamp(now)}
    checked_intent(value, request, now)
    # Any existing terminal, including an unfamiliar/nonregular entry,
    # must be independently reconciled and never permits another intent.
    require(file_info(fd, verified_name) is None)
    if file_info(fd, intent_name) is not None:
        checked_intent(read_local(fd, intent_name), request, now)
        return False
    create_once(path, fd, intent_name, value)
    return True


def checked_stopped_proof(proof, request, begun, now, *, fresh):
    # The exact controller must obtain this from independent readback, NOT
    # command success; the observation UTC is supplied by that observer.
    require(isinstance(proof, dict) and set(proof) == {"requestId", "revision", "image", "handoffDigest",
                "profileId", "profileDigest", "observedUtc", "ownedPodCount", "containerRoles", "runningCount",
                "unknownCount", "additionalPodCount", "settingsVerified", "identityVerified", "localImageVerified",
                "allOwnedPodsStopped", "providerContact", "activated", "freeBytes"}
            and all(proof[k] == request[k] for k in ("requestId", "revision", "image", "handoffDigest", "profileId", "profileDigest"))
            and type(proof["ownedPodCount"]) is int and proof["ownedPodCount"] == 1
            and type(proof["additionalPodCount"]) is int and proof["additionalPodCount"] == 0
            and proof["containerRoles"] == expected_roles(request)
            and type(proof["runningCount"]) is int and proof["runningCount"] == 0
            and type(proof["unknownCount"]) is int and proof["unknownCount"] == 0
            and all(proof[k] is True for k in ("settingsVerified", "identityVerified", "localImageVerified", "allOwnedPodsStopped"))
            and all(proof[k] is False for k in ("providerContact", "activated"))
            and type(proof["freeBytes"]) is int and proof["freeBytes"] >= MIN_FREE_BYTES)
    observed = stamp(proof["observedUtc"])
    require(stamp(begun["intentUtc"]) <= observed <= now)
    # Late reconciliation after the request expires is permitted, but
    # first terminal custody must be based on a fresh post-intent read.
    if fresh:
        require(now - observed <= FRESH_PROOF)
    return proof


def terminal(request, begun, proof):
    return {"schema": 1, "state": "verified", "identity": identity(request), "intentUtc": begun["intentUtc"],
            "proof": proof, "nativeStagingVerified": True, "activation": False}


def checked_terminal(prior, request, begun, now):
    """Check an existing historical record without admitting a new observation."""
    require(isinstance(prior, dict) and isinstance(prior.get("proof"), dict))
    checked_stopped_proof(prior["proof"], request, begun, now, fresh=False)
    require(compact(prior) == compact(terminal(request, begun, prior["proof"])))
    return prior


def reconcile(root, request, stage, now, proof=None):
    """Reconcile one exact intent; existing immutable proof is historical.

    Late observation never grants another staging attempt. New terminal
    custody requires an actual recent read; reopening a prior terminal returns
    the stored verified evidence, not a claim about current graph state.
    """
    utc_stamp(now)
    request = read_request(compact(request), stage)
    intent_name, verified_name = names(request)
    with root_scope(root) as (path, fd):
        begun = checked_intent(read_local(fd, intent_name), request, now)
        if file_info(fd, verified_name) is not None:
            return checked_terminal(read_local(fd, verified_name), request, begun, now)
        checked_stopped_proof(proof, request, begun, now, fresh=True)
        expected = terminal(request, begun, proof)
        create_once(path, fd, verified_name, expected)
        return expected

