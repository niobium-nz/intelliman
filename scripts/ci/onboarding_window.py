"""Bounded native operator-window custody using exact Azure resource tags.

The controller is pure orchestration over injected management operations. A
deployment workflow must supply the separately validated native ingress policy,
same-environment app identity, and GitHub concurrency (no direct provider calls).
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re

WINDOW = "intelliman-operator-window"
DEADLINE = "intelliman-operator-deadline"
REVISION = "intelliman-operator-revision"
SOURCE = "intelliman-operator-source"
KEYS = (WINDOW, DEADLINE, REVISION, SOURCE)


def require(condition):
    if not condition:
        raise ValueError("Operator window ownership, power or deadline is not verified.")


def utc(value):
    require(isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() == timedelta(0))
    return value.replace(microsecond=0)


def parse_deadline(value):
    require(isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value))
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError as error:
        raise ValueError("Operator window deadline is malformed.") from error


@dataclass(frozen=True)
class Lease:
    owner: str
    deadline: datetime
    revision: str
    source: str

    def __post_init__(self):
        require(isinstance(self.owner, str) and re.fullmatch(r"[1-9][0-9]{0,17}/[1-9][0-9]{0,5}", self.owner)
                and isinstance(self.revision, str) and re.fullmatch(r"intelliman-onboarding-(?:test|prod)--[a-z0-9-]{1,64}", self.revision)
                and isinstance(self.source, str) and re.fullmatch(r"[a-f0-9]{40}", self.source)
                and utc(self.deadline) == self.deadline)

    @property
    def tags(self):
        return {WINDOW: self.owner, DEADLINE: self.deadline.strftime("%Y-%m-%dT%H:%M:%SZ"),
                REVISION: self.revision, SOURCE: self.source}

    @classmethod
    def from_tags(cls, tags):
        require(isinstance(tags, dict))
        # ARM resource tags have case-insensitive names. Never claim over a
        # spelling variant or half-written prior lease.
        seen = {key.lower(): key for key in tags}
        require(len(seen) == len(tags))
        present = set(seen) & set(KEYS)
        if not present:
            return None
        require(present == set(KEYS) and all(seen[key] == key for key in KEYS))
        return cls(tags[WINDOW], parse_deadline(tags[DEADLINE]), tags[REVISION], tags[SOURCE])


@dataclass(frozen=True)
class Snapshot:
    power: str
    replicas: int
    active_revision: str
    tags: dict
    native_verified: bool

    def __post_init__(self):
        require(self.power in ("Stopped", "Running", "Progressing") and type(self.replicas) is int and 0 <= self.replicas <= 1
                and isinstance(self.active_revision, str) and type(self.native_verified) is bool
                and isinstance(self.tags, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in self.tags.items()))


class OperationInProgress(RuntimeError):
    """The Azure stop was explicitly rejected, not an ambiguous submission."""


class Window:
    def __init__(self, *, inspect, patch, start, stop, now, sleep, report, verify_available, authorize_recovery=lambda lease: False):
        self.inspect = inspect
        self.patch = patch
        self.start = start
        self.stop = stop
        self.now = now
        self.sleep = sleep
        self.report = report
        self.verify_available = verify_available
        self.authorize_recovery = authorize_recovery

    @staticmethod
    def own(snapshot, lease):
        return Lease.from_tags(snapshot.tags) == lease and snapshot.active_revision == lease.revision

    @staticmethod
    def stopped(snapshot):
        return snapshot.power == "Stopped" and snapshot.replicas == 0

    @staticmethod
    def unrelated(snapshot):
        return {key: value for key, value in snapshot.tags.items() if key.lower() not in KEYS}

    def wait_for(self, lease, *, state, until, native=False):
        # Inspection errors or revision/lease changes fail closed; callers never
        # retry an uncertain start/stop. Time progression is bounded even when
        # delayed management state remains unchanged.
        for _ in range(121):
            observed = self.inspect()
            require(self.own(observed, lease))
            if state(observed) and (not native or observed.native_verified):
                return observed
            if utc(self.now()) >= until:
                break
            self.sleep(2)
        raise ValueError("Operator window power transition was not verified.")

    def claim(self, *, owner, source, minutes, claim_guard=None):
        require(type(minutes) is int and minutes in (10, 20, 30))
        before = self.inspect()
        require(before.native_verified and self.stopped(before) and Lease.from_tags(before.tags) is None)
        require(len(before.tags) <= 50 - len(KEYS))
        require(claim_guard is None or claim_guard(before))
        lease = Lease(owner, utc(self.now()) + timedelta(minutes=minutes), before.active_revision, source)
        self.patch("Merge", lease.tags)
        after = self.inspect()
        require(self.own(after, lease) and after.native_verified and self.stopped(after)
                and self.unrelated(after) == before.tags)
        require(claim_guard is None or claim_guard(after))
        return lease

    def retire(self, lease, snapshot):
        require(self.own(snapshot, lease) and self.stopped(snapshot))
        before = self.unrelated(snapshot)
        # Delete only exact name/value pairs, not the entire tag resource or
        # other workloads. Verify the stopped state and preserved unrelated tags.
        self.patch("Delete", lease.tags)
        after = self.inspect()
        require(self.stopped(after) and after.active_revision == lease.revision
                and Lease.from_tags(after.tags) is None and after.tags == before)

    def close(self, lease, *, force_stop=False):
        current = self.inspect()
        require(self.own(current, lease))
        until = utc(self.now()) + timedelta(minutes=4)
        # Do not race a reported native power transition. This also prevents
        # an already-accepted asynchronous start from rejecting our stop.
        if current.power == "Progressing":
            current = self.wait_for(lease, state=lambda value: value.power != "Progressing", until=until)
        initially_stopped = self.stopped(current)
        if force_stop or not initially_stopped:
            # A stop is allowed only for this exact owned revision. Even if
            # authentication changed during the window, safe shutdown remains
            # possible via the validated resource/revision readback.
            failure = None
            for _ in range(48):
                try:
                    self.stop()
                    failure = None
                    break
                except OperationInProgress as error:
                    failure = error
                    if utc(self.now()) >= until:
                        break
                    self.sleep(5)
                    current = self.wait_for(lease, state=lambda value: value.power != "Progressing", until=until)
                    if not force_stop and self.stopped(current):
                        break
                    if utc(self.now()) >= until:
                        break
                except (ValueError, RuntimeError, OSError, TimeoutError) as error:
                    # An ambiguous submission is never repeated.
                    failure = error
                    break
            try:
                current = self.wait_for(lease, state=self.stopped, until=until)
                # If start itself was uncertain and the app has never been seen
                # running, a still-stopped read alone cannot prove that a late
                # start is canceled. Require the one explicit stop acceptance.
                if force_stop and initially_stopped and failure is not None:
                    raise ValueError("Cancellation of an uncertain start was not confirmed.")
            except (ValueError, RuntimeError, OSError, TimeoutError) as error:
                self.report({"status": "stop-unconfirmed", "leaseRetained": True})
                raise ValueError("Stop unconfirmed; the original lease remains for reconciliation.") from (failure or error)
        self.sleep(2)
        confirmed = self.inspect()
        require(self.own(confirmed, lease) and self.stopped(confirmed))
        self.retire(lease, confirmed)
        self.report({"status": "stopped", "replicas": 0, "leaseRetired": True})

    def open(self, *, owner, source, minutes, maintenance=None, claim_guard=None):
        lease = None
        start_attempted = False
        ready_confirmed = False
        try:
            lease = self.claim(owner=owner, source=source, minutes=minutes, claim_guard=claim_guard)
            # Submit exactly once. An ambiguous start response never licenses a
            # second start. The finally path can close this own revision safely.
            start_attempted = True
            self.start()
            ready = self.wait_for(lease, state=lambda value: value.power == "Running",
                                  until=min(lease.deadline, utc(self.now()) + timedelta(minutes=4)), native=True)
            require(utc(self.now()) < lease.deadline and self.verify_available())
            after_probe = self.inspect()
            require(utc(self.now()) < lease.deadline and self.own(after_probe, lease)
                    and after_probe.native_verified and after_probe.power == "Running")
            require(claim_guard is None or claim_guard(after_probe))
            ready_confirmed = True
            if maintenance is not None:
                self.report({"status": "maintenance-ready", "deadlineUtc": lease.tags[DEADLINE], "replicas": ready.replicas})
                maintenance(lease)
                return  # the same finally block immediately closes the owned window
            self.report({"status": "available", "deadlineUtc": lease.tags[DEADLINE], "replicas": ready.replicas})
            for _ in range(121):
                if utc(self.now()) >= lease.deadline:
                    break
                current = self.inspect()
                require(self.own(current, lease) and current.native_verified)
                if self.stopped(current):
                    break
                seconds = (lease.deadline - utc(self.now())).total_seconds()
                self.sleep(max(0, min(15, seconds)))
            else:
                raise ValueError("Operator window clock did not reach its bounded deadline.")
        finally:
            if lease is not None:
                self.close(lease, force_stop=start_attempted and not ready_confirmed)
            else:
                # A lost claim response may have committed the exact tag.
                # Read-only reconciliation here cannot acquire a foreign lease,
                # start an app, or repeat a write.
                try:
                    observed = self.inspect()
                    possible = Lease.from_tags(observed.tags)
                    if possible is not None and possible.owner == owner and possible.source == source:
                        self.close(possible)
                except (ValueError, RuntimeError, OSError, TimeoutError):
                    self.report({"status": "claim-unconfirmed-inspect-owned-lease"})

    def reconcile_expired(self):
        current = self.inspect()
        lease = Lease.from_tags(current.tags)
        if lease is None:
            self.report({"status": "no-owned-window", "replicas": current.replicas})
            return
        require(self.own(current, lease) and utc(self.now()) >= lease.deadline and self.authorize_recovery(lease))
        self.close(lease)
