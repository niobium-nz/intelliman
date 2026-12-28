"""Bounded local preparation for native cancellation of one owned TEST fixture.

The marker is nonterminal evidence. This module never requests cancellation,
contacts the provider, or acts on another run. The existing writer owns its
conditional cleanup when native cancellation or the fixed timeout interrupts it.
"""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
import sys
import time

from prepared_routing import require

CANCEL = "cancel-after-readback"
HOLD_SECONDS = 180
READY_WAIT_SECONDS = 90
MIN_UPLOAD_WINDOW = 30
MARKER_NAME = "edge-fixture-result.json"
READY_NAME = "edge-fixture-cancel-ready"
UTC = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
CANCEL_WRITER_STEP = "Run the bounded cancellable synthetic writer"
CANCEL_READY_STEP = "Verify the durable pre-cancellation boundary"
CANCEL_ARTIFACT_STEP = "Preserve the redacted pre-cancellation boundary"
CANCEL_WINDOW_STEP = "Await native cancellation at the verified boundary"
CANCEL_STEPS = (CANCEL_WRITER_STEP, CANCEL_READY_STEP, CANCEL_ARTIFACT_STEP, CANCEL_WINDOW_STEP)


def utc_now():
    return datetime.now(timezone.utc)


def instant(value):
    require(type(value) is str and UTC.fullmatch(value))
    return datetime.fromisoformat(value[:-1] + "+00:00")


def timestamp(value):
    require(type(value) is datetime and value.utcoffset() == timedelta(0))
    return value.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def cancel_marker(partial, ready_utc):
    ready = instant(ready_utc)
    return {**partial, "nativeCancellationPending": True, "boundaryReadyUtc": ready_utc,
            "boundaryExpiresUtc": timestamp(ready + timedelta(seconds=HOLD_SECONDS))}


def bounded_regular(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= limit)
        raw = stream.read(limit + 1)
        require(len(raw) == info.st_size)
    return raw


def ready_path(directory):
    return directory / READY_NAME


def publish_ready(directory, marker):
    # Writer's marker was already fsynced/reopened and validated. The fixed
    # local digest latch appears atomically; it contains no storage version.
    final = ready_path(directory)
    pending = directory / (READY_NAME + ".pending")
    expected = sha256(marker).hexdigest().encode("ascii") + b"\n"
    require(not final.exists() and not final.is_symlink())
    with pending.open("xb") as stream:
        stream.write(expected)
        stream.flush()
        os.fsync(stream.fileno())
    require(bounded_regular(pending, 65) == expected)
    # Publish as the last filesystem operation: no post-latch cleanup or read
    # may fail before the writer enters the owned hold. The private pending
    # hardlink stays in this ephemeral runner directory, never in the artifact.
    os.link(pending, final, follow_symlinks=False)


def await_deadline(deadline, *, monotonic=time.monotonic, sleep=time.sleep):
    while True:
        left = deadline - monotonic()
        if left <= 0:
            raise TimeoutError("Native cancellation was not observed within the fixed window.")
        sleep(min(left, 1))


def hold_writer(directory, partial, publish, *, now=utc_now, monotonic=time.monotonic, sleep=time.sleep):
    """Publish the exact marker, then remain in the existing writer's finally scope."""
    deadline = monotonic() + HOLD_SECONDS
    marker = cancel_marker(partial, timestamp(now()))
    publish(marker)
    publish_ready(directory, bounded_regular(directory / MARKER_NAME, 2048))
    # Native signals propagate to the existing run_fixture finally block.
    # A missed/uncertain cancellation does not count as success; same cleanup.
    await_deadline(deadline, monotonic=monotonic, sleep=sleep)


def verify_ready(directory, observation, *, now=utc_now, minimum_remaining=MIN_UPLOAD_WINDOW):
    digest = bounded_regular(ready_path(directory), 65)
    raw = bounded_regular(directory / MARKER_NAME, 2048)
    require(digest == sha256(raw).hexdigest().encode("ascii") + b"\n")
    record = observation.verify(raw)
    require(record["nativeCancellationPending"] is True)
    ready, expires = instant(record["boundaryReadyUtc"]), instant(record["boundaryExpiresUtc"])
    current = now()
    require(ready <= current < expires and (expires - current).total_seconds() >= minimum_remaining)
    return raw, expires


def wait_ready(directory, observation, *, now=utc_now, monotonic=time.monotonic, sleep=time.sleep):
    deadline = monotonic() + READY_WAIT_SECONDS
    while True:
        require(monotonic() < deadline)
        try:
            ready_path(directory).lstat()
        except FileNotFoundError:
            sleep(min(0.25, max(0, deadline - monotonic())))
            continue
        return verify_ready(directory, observation, now=now)


def foreground():
    # Import the trusted existing context and receipt validator only in this
    # entry point, not in the writer helper. No cloud token or store access.
    from azure_edge_fixture import Observation, checked_context
    checked_context()
    require(os.environ["OPERATION"] == CANCEL and os.environ["FIXTURE_RUN"] == "")
    run, source = os.environ["GITHUB_RUN_ID"], os.environ["GITHUB_SHA"]
    obs = Observation(CANCEL, run, source, run, source)
    directory = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    require(directory.is_dir() and len(sys.argv) == 2)
    if sys.argv[1] == "ready":
        wait_ready(directory, obs)
        print("Verified immutable redacted pre-cancellation boundary.", flush=True)
    elif sys.argv[1] == "hold":
        _, expires = verify_ready(directory, obs, minimum_remaining=1)
        left = (expires - utc_now()).total_seconds()
        require(0 < left <= HOLD_SECONDS)
        await_deadline(time.monotonic() + left)
    else:
        raise ValueError("Unrecognized fixed cancellation-boundary step.")


if __name__ == "__main__":
    try:
        foreground()
    except (KeyError, ValueError, OSError, RuntimeError, TypeError):
        sys.exit("STOP - bounded native cancellation boundary unconfirmed or not cancelled.")
