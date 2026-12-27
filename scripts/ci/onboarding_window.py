"""Bounded native operator-window custody using exact Azure resource tags.

The controller is pure orchestration over injected management operations. A
deployment workflow must supply the separately validated native ingress policy,
same-environment app identity, and GitHub concurrency (no direct provider calls).
"""
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
import hashlib
import json
import re

WINDOW = "intelliman-operator-window"
DEADLINE = "intelliman-operator-deadline"
REVISION = "intelliman-operator-revision"
SOURCE = "intelliman-operator-source"
KEYS = (WINDOW, DEADLINE, REVISION, SOURCE)
PHASE = "intelliman-operator-phase"
ALL_KEYS = (*KEYS, PHASE)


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
    phase: str | None = None

    def __post_init__(self):
        require(isinstance(self.owner, str) and re.fullmatch(r"[1-9][0-9]{0,17}/[1-9][0-9]{0,5}", self.owner)
                and isinstance(self.revision, str) and re.fullmatch(r"intelliman-onboarding-(?:test|prod)--[a-z0-9-]{1,64}", self.revision)
                and isinstance(self.source, str) and re.fullmatch(r"[a-f0-9]{40}", self.source)
                and utc(self.deadline) == self.deadline and self.phase in (None, "available", "closing"))

    @property
    def tags(self):
        tags = {WINDOW: self.owner, DEADLINE: self.deadline.strftime("%Y-%m-%dT%H:%M:%SZ"),
                REVISION: self.revision, SOURCE: self.source}
        if self.phase:
            # Bind the exact originally observed lease, including its chosen
            # deadline. This detects inconsistent reads, not a signature or
            # a substitute for the protected environment and native checks.
            canonical = json.dumps(tags, sort_keys=True, separators=(",", ":")).encode()
            tags[PHASE] = self.phase + "/" + self.owner + "/" + hashlib.sha256(canonical).hexdigest()
        return tags

    @classmethod
    def from_tags(cls, tags):
        require(isinstance(tags, dict))
        # ARM resource tags have case-insensitive names. Never claim over a
        # spelling variant or half-written prior lease.
        seen = {key.lower(): key for key in tags}
        require(len(seen) == len(tags))
        present = set(seen) & set(ALL_KEYS)
        if not present:
            return None
        require(set(KEYS) <= present and all(seen[key] == key for key in present))
        phase = tags[PHASE].partition("/")[0] if PHASE in present else None
        lease = cls(tags[WINDOW], parse_deadline(tags[DEADLINE]), tags[REVISION], tags[SOURCE], phase)
        require(all(tags[key] == value for key, value in lease.tags.items()))
        return lease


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
        return {key: value for key, value in snapshot.tags.items() if key.lower() not in ALL_KEYS}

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

    def claim(self, *, owner, source, minutes, claim_guard=None, interactive=False):
        require(type(minutes) is int and minutes in (10, 20, 30))
        before = self.inspect()
        require(before.native_verified and self.stopped(before) and Lease.from_tags(before.tags) is None)
        require(len(before.tags) <= 50 - len(KEYS) - int(interactive))
        require(claim_guard is None or claim_guard(before))
        lease = Lease(owner, utc(self.now()) + timedelta(minutes=minutes), before.active_revision, source)
        self.patch("Merge", lease.tags)
        after = self.inspect()
        require(self.own(after, lease) and after.native_verified and self.stopped(after)
                and self.unrelated(after) == before.tags)
        require(claim_guard is None or claim_guard(after))
        return lease

    def mark(self, lease, snapshot, phase):
        # Change only the optional interactive marker. Never overwrite the
        # four ownership tags, even when recovering a lost PATCH response.
        require(self.own(snapshot, lease) and (lease.phase, phase) in ((None, "available"), ("available", "closing")))
        marked = replace(lease, phase=phase)
        try:
            self.patch("Merge", {PHASE: marked.tags[PHASE]})
        except InterruptedError:
            raise
        except (ValueError, RuntimeError, OSError):
            # One readback may establish the exact result, never issue another write.
            pass
        after = self.inspect()
        require(self.own(after, marked) and self.unrelated(after) == self.unrelated(snapshot))
        return marked, after

    def retire(self, lease, snapshot):
        require(self.own(snapshot, lease) and self.stopped(snapshot))
        before = self.unrelated(snapshot)
        # Delete only exact name/value pairs, not the entire tag resource or
        # other workloads. Verify the stopped state and preserved unrelated tags.
        try:
            self.patch("Delete", lease.tags)
        except (ValueError, RuntimeError, OSError):
            if lease.phase != "closing":
                raise
            # A lost response can only be resolved by the exact read below.
        after = self.inspect()
        require(self.stopped(after) and after.active_revision == lease.revision
                and Lease.from_tags(after.tags) is None and after.tags == before)

    def close(self, lease, *, force_stop=False, authorize_write=None):
        current = self.inspect()
        require(self.own(current, lease))
        until = utc(self.now()) + timedelta(minutes=4)
        # Do not race a reported native power transition. This also prevents
        # an already-accepted asynchronous start from rejecting our stop.
        if current.power == "Progressing":
            current = self.wait_for(lease, state=lambda value: value.power != "Progressing", until=until)
        if lease.phase == "available":
            # The original finally and an explicit early close share the same
            # marker. A cut-off stop cannot authorize a second early stop.
            if authorize_write:
                authorize_write(current)
            lease, current = self.mark(lease, current, "closing")
            if current.power == "Progressing":
                current = self.wait_for(lease, state=lambda value: value.power != "Progressing", until=until)
        initially_stopped = self.stopped(current)
        if force_stop or not initially_stopped:
            # A stop is allowed only for this exact owned revision. Even if
            # authentication changed during the window, safe shutdown remains
            # possible via the validated resource/revision readback.
            failure = None
            for _ in range(48):
                if authorize_write:
                    authorize_write(current)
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
        if authorize_write:
            authorize_write(confirmed)
        self.retire(lease, confirmed)
        self.report({"status": "stopped", "replicas": 0, "leaseRetired": True})

    def open(self, *, owner, source, minutes, maintenance=None, claim_guard=None):
        lease = None
        start_attempted = False
        ready_confirmed = False
        publishing_available = False
        try:
            lease = self.claim(owner=owner, source=source, minutes=minutes, claim_guard=claim_guard,
                               interactive=maintenance is None)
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
            # A delayed successful PATCH can overtake a stale four-tag read.
            # Never stop under that stale lease after beginning publication.
            publishing_available = True
            lease, available = self.mark(lease, after_probe, "available")
            publishing_available = False
            require(available.native_verified and available.power == "Running" and utc(self.now()) < lease.deadline)
            self.report({"status": "available", "deadlineUtc": lease.tags[DEADLINE], "replicas": available.replicas})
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
            if publishing_available:
                self.report({"status": "availability-unconfirmed", "leaseRetained": True})
            elif lease is not None:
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
