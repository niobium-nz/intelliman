"""IM-111 (#215). Single-use custody of a private inactive Edge candidate.

The root, authenticated request, independent host observation and UTC clock
belong to a trusted local controller. Never select the root from the request.
This module cannot enroll a host, create a secret, install or start a pod,
verify native staging, or authorize another attempt.
"""
from contextlib import contextmanager
import fcntl
import http.client
import os

from edge_control import checked_health, object_bytes, stamp, utc_stamp
from edge_handoff import MAX_PROFILE_BYTES
from edge_handoff_store import Store
import native_routing_stage_journal as journal
from native_routing_stage_request import profile_plan, read_request
from prepared_routing import require

SETTINGS = "appsettings.Production.json"


@contextmanager
def _exclusive(root):
    try:
        require(os.getuid() == os.geteuid() > 0)
        with journal.root_scope(root) as (path, fd):
            # Serialize even distinct requests competing for this one inactive
            # slot. Closing the descriptor releases the lock on any failure.
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            journal.root_current(path, fd)
            yield path, fd
    except (ValueError, TypeError, AttributeError, KeyError, OSError, RuntimeError, OverflowError, http.client.HTTPException):
        # Native paths, request IDs and parser inputs are private.
        raise ValueError("Private Edge candidate unconfirmed. Hold for inspection.") from None


def _inventory(fd, *names):
    remaining = set(names)
    with os.scandir(fd) as entries:
        for entry in entries:
            require(entry.name in remaining)
            remaining.remove(entry.name)
    require(not remaining)


def _health(request, observation, now):
    """Match independent metadata, never key material or files from a session."""
    utc_stamp(now)
    observed = object_bytes(observation)
    require(set(observed) == {"requestId", "observedUtc", "health", "secretNames", "readerVolume", "readerBinding"}
            and observed["requestId"] == request["requestId"])
    at = stamp(observed["observedUtc"])
    require(stamp(request["createdUtc"]) <= at <= now < stamp(request["expiresUtc"])
            and now - at <= journal.FRESH_PROOF)
    health = checked_health(observed["health"], request["environment"])
    # Aggregate metadata cannot establish any existing pod's exact identity.
    # This first-install path admits only an empty, confirmed rootless graph.
    require(health["allOwnedPodsStopped"] and health["additionalPodCount"] == 0
            and health["observedOwnPods"] == 0
            and journal.MIN_FREE_BYTES <= health["graphFreeBytes"] < 2**53
            and health["memoryFreeBytes"] < 2**53)
    return observed


def _admission(request, plan, observation, now):
    observed = _health(request, observation, now)
    prefix = "intelliman-edge-" + request["environment"].lower() + "-"
    if plan["kind"] == "pages":
        expected = {prefix + plan["providerReference"]}
        volume = None
    else:
        expected = {prefix + suffix for suffix in ("reader-key", "reader-key-hash", "reader-hook", "reader-operator")}
        volume = prefix + "reader-auth"
    # Native enumeration order is immaterial. The length check forbids duplicates.
    names = observed["secretNames"]
    require(isinstance(names, list) and len(names) == len(expected)
            and all(isinstance(name, str) for name in names) and set(names) == expected
            and observed["readerVolume"] == volume
            and observed["readerBinding"] == plan["readerBinding"])


def _intent(fd, request, now, *, candidate):
    name, _ = journal.names(request)
    _inventory(fd, name, *([request["requestId"]] if candidate else []))
    return journal.checked_intent(journal.read_local(fd, name), request, now)


@contextmanager
def _candidate(root, fd, request):
    name = request["requestId"]
    path = root / name
    journal.root_current(root, fd)
    child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
    try:
        journal.root_current(path, child)
        require(os.fstat(fd).st_dev == os.fstat(child).st_dev)
        yield path, child
        journal.root_current(path, child)
        journal.root_current(root, fd)
    finally:
        os.close(child)


def _readback(root, fd, request, begun, settings, now):
    require(_intent(fd, request, now, candidate=True) == begun)
    with _candidate(root, fd, request) as (_, child):
        _inventory(child, SETTINGS)
        require(journal.read_private(child, SETTINGS, limit=MAX_PROFILE_BYTES) == settings)
        _inventory(child, SETTINGS)
    require(_intent(fd, request, now, candidate=True) == begun)
    # A byte match does not confirm a lost fsync, a mounted secret or any pod.
    return {"settingsMatch": True, "nativeStagingVerified": False, "activation": False}


def materialize(root, request_bytes, bundle, stage, observation, clock):
    """Consume one fresh admitted intent and create only the selected settings."""
    return _materialize(root, request_bytes, stage, observation, clock, lambda _: bundle)


def materialize_from_store(root, request_bytes, stage, observation, clock, *, store, approved_id, release):
    """Read one immutable bundle into the same locked, inactive slot.

    The controller provides an independently authenticated request ID, a
    checked release and its own storage reader. No host, token, path or
    alternate release is accepted from mailbox or Blob contents.
    """
    def fetch(request):
        require(request["requestId"] == approved_id and request["image"] == release)
        require(type(store) is Store and store.stage == stage
                and store.host == "intellimanstd" + stage.lower() + ".blob.core.windows.net")
        return store.get(request["revision"], release)

    return _materialize(root, request_bytes, stage, observation, clock, fetch)


def _materialize(root, request_bytes, stage, observation, clock, fetch):
    with _exclusive(root) as (path, fd):
        now = clock()
        request = read_request(request_bytes, stage, now)
        _inventory(fd)
        _health(request, observation, now)
        bundle = fetch(request)
        plan = profile_plan(request, bundle, stage, now)
        # The caller must separately exclude prior submissions. An empty slot
        # alone cannot clear a prior uncertain attempt after storage loss.
        _inventory(fd)
        now = clock()
        _admission(request, plan, observation, now)
        require(journal.intent_at(path, fd, request, stage, now))
        begun = _intent(fd, request, now, candidate=False)
        journal.root_current(path, fd)
        os.mkdir(request["requestId"], mode=0o700, dir_fd=fd)
        os.fsync(fd)
        with _candidate(path, fd, request) as (candidate, child):
            _inventory(child)
            now = clock()
            _admission(request, plan, observation, now)
            require(_intent(fd, request, now, candidate=True) == begun)
            journal.create_private_once(candidate, child, SETTINGS, plan["settings"], limit=MAX_PROFILE_BYTES)
        now = clock()
        _admission(request, plan, observation, now)
        return _readback(path, fd, request, begun, plan["settings"], now)


def inspect(root, request_bytes, bundle, stage, now):
    """Read-only byte comparison, including after expiry. No retry or completion."""
    with _exclusive(root) as (path, fd):
        utc_stamp(now)
        request = read_request(request_bytes, stage)
        begun = _intent(fd, request, now, candidate=True)
        # Expired requests can only compare historical settings against the
        # independently authenticated original request and exact bundle.
        plan = profile_plan(request, bundle, stage, now=None)
        return _readback(path, fd, request, begun, plan["settings"], now)
