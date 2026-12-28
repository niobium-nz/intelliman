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
from edge_handoff import MAX_PROFILE_BYTES, compact
from edge_handoff_store import Store
import native_routing_stage_journal as journal
from native_routing_stage_request import profile_plan, read_request
from prepared_routing import decoded, require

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


def _fetch_selected(request, stage, store, approved_id, release):
    require(type(approved_id) is str and request["requestId"] == approved_id
            and type(release) is str and request["image"] == release)
    require(type(store) is Store and store.stage == stage
            and store.host == "intellimanstd" + stage.lower() + ".blob.core.windows.net")
    return store.get(request["revision"], release)


def materialize_from_store(root, request_bytes, stage, observation, clock, *, store, approved_id, release):
    """Read one immutable bundle into the same locked, inactive slot.

    The controller provides an independently authenticated request ID, a
    checked release and its own storage reader. No host, token, path or
    alternate release is accepted from mailbox or Blob contents.
    """
    def fetch(request):
        return _fetch_selected(request, stage, store, approved_id, release)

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


def _versions(fd, child, request, *, completed=False):
    """Keep the exact original slot across the blocking read, even for equal bytes."""
    intent, verified = journal.names(request)
    entries = [os.fstat(fd), journal.file_info(fd, intent),
               os.fstat(child), journal.file_info(child, SETTINGS)]
    if completed:
        entries.append(journal.file_info(fd, verified))
    return tuple((s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns) for s in entries)


def inspect_retained(root, request_bytes, bundle, stage, now, *, approved_id, release, terminal_bytes):
    """Compare a completed, retained slot with independently selected historical evidence.

    This never obtains a fresh stopped observation, completes an interrupted
    candidate, or changes the selected settings. No network or engine access.
    """
    with _exclusive(root) as (path, fd):
        utc_stamp(now)
        request = read_request(request_bytes, stage)
        require(type(approved_id) is str and approved_id == request["requestId"]
                and type(release) is str and release == request["image"]
                and type(terminal_bytes) is bytes and 0 < len(terminal_bytes) <= journal.MAX)
        intent, verified = journal.names(request)
        _inventory(fd, intent, verified, approved_id)
        with _candidate(path, fd, request) as (_, child):
            original = _versions(fd, child, request, completed=True)
            _inventory(child, SETTINGS)
            begun = journal.checked_intent(journal.read_local(fd, intent), request, now)
            require(stamp(request["createdUtc"]) <= stamp(begun["intentUtc"]))
            # A valid local terminal alone cannot select the version to retain.
            prior = journal.checked_terminal(journal.read_local(fd, verified), request, begun, now)
            require(compact(prior) == terminal_bytes)
            plan = profile_plan(request, bundle, stage, now=None)
            require(journal.read_private(child, SETTINGS, limit=MAX_PROFILE_BYTES) == plan["settings"])
            _inventory(child, SETTINGS)
            _inventory(fd, intent, verified, approved_id)
            require(_versions(fd, child, request, completed=True) == original)
        return {"retainedSettingsMatch": True, "historicalProofMatch": True,
                "nativeStagingVerified": False, "activation": False}


def inspect_from_store(root, request_bytes, stage, clock, *, store, approved_id, release, read_until):
    """Compare one interrupted candidate without retaining the private bundle.

    The controller separately authorizes this read for the original request
    and release, supplying its own exclusive UTC deadline. The old staging
    request identifies historical bytes only and may have expired.
    """
    with _exclusive(root) as (path, fd):
        now = clock()
        utc_stamp(now)
        utc_stamp(read_until)
        request = read_request(request_bytes, stage)
        begun = _intent(fd, request, now, candidate=True)
        require(stamp(request["createdUtc"]) <= stamp(begun["intentUtc"]) <= now < read_until)
        with _candidate(path, fd, request) as (directory, child):
            _inventory(child, SETTINGS)
            original = _versions(fd, child, request)
            settings = journal.read_private(child, SETTINGS, limit=MAX_PROFILE_BYTES)
            # Refuse a partial file or the wrong local scope before going to
            # storage. Only the authenticated profile can establish equality.
            candidate = decoded(settings.decode("ascii"), MAX_PROFILE_BYTES)
            require(compact(candidate) == settings and set(candidate) == {"Intelliman"})
            app = candidate["Intelliman"]
            require(isinstance(app, dict) and app["Environment"] == stage
                    and app["Role"] == "Edge" and app["RoutingRevision"] == request["revision"])
            before = clock()
            utc_stamp(before)
            require(now <= before < read_until)
            journal.root_current(path, fd)
            journal.root_current(directory, child)
            require(_versions(fd, child, request) == original)
            bundle = _fetch_selected(request, stage, store, approved_id, release)
            plan = profile_plan(request, bundle, stage, now=None)
            require(plan["settings"] == settings)
            result = _readback(path, fd, request, begun, settings, now)
            after = clock()
            utc_stamp(after)
            require(before <= after < read_until)
            require(_versions(fd, child, request) == original)
        return result
