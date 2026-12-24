"""Validate a content-free TEST sample receipt and report measured deltas only."""
import json
import re
import sys

MAX_INPUT = 16384
PHASES = ("source", "broker", "replica_ready", "waha_working", "accepted", "recipient")
QUEUE = ("active", "scheduled", "dead_letter")
STORAGE = ("blob_objects", "blob_bytes", "observation_rows", "progress_rows", "sender_share_bytes")


def exact(value, names):
    if type(value) is not dict or set(value) != set(names):
        raise ValueError("unexpected receipt fields")
    return value


def count(value, *, optional=False):
    if value is None and optional:
        return None
    if type(value) is not int or not 0 <= value < 2**63:
        raise ValueError("expected bounded nonnegative integer")
    return value


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate receipt fields")
    return result


def check(receipt):
    exact(receipt, ("environment", "source_commit", "image_digest", "routing_revision",
                    "before", "after", "phases_ms"))
    if receipt["environment"] != "TEST":
        raise ValueError("TEST only")
    for field, pattern in (("source_commit", r"[a-f0-9]{40}"), ("image_digest", r"sha256:[a-f0-9]{64}"),
                           ("routing_revision", r"[a-zA-Z0-9._-]{1,128}")):
        if type(receipt[field]) is not str or re.fullmatch(pattern, receipt[field]) is None:
            raise ValueError("invalid release identity")
    states = []
    for field in ("before", "after"):
        state = exact(receipt[field], ("pending", "replicas", "ingress", "trigger", "power", "storage"))
        pending = exact(state["pending"], ("dispatch", "legacy"))
        if any(count(n) != 0 for q in pending.values() for n in exact(q, QUEUE).values()):
            raise ValueError("nonempty queue")
        if (count(state["replicas"]) != 0 or state["ingress"] is not False
                or state["trigger"] is not False or state["power"] != "Stopped"):
            raise ValueError("not stopped standby")
        states.append({key: count(val, optional=True) for key, val in exact(state["storage"], STORAGE).items()})
    phases = exact(receipt["phases_ms"], PHASES)
    timing = {key: count(phases[key], optional=True) for key in PHASES}
    # Broker, ACA readiness and WAHA readiness may occur in different orders.
    order = (("source", "broker"), ("broker", "accepted"),
             ("source", "accepted"), ("waha_working", "accepted"),
             ("accepted", "recipient"), ("source", "recipient"), ("broker", "recipient"),
             ("waha_working", "recipient"))
    for left, right in order:
        a, b = timing[left], timing[right]
        if a is not None and b is not None and b < a:
            raise ValueError("inconsistent phase order")

    def difference(a, b):
        return None if a is None or b is None else b - a

    measured_pairs = (("source", "accepted"), ("source", "broker"), ("broker", "accepted"),
                      ("accepted", "recipient"))
    return {
        "standby_shape": "matched-reported-values",
        "elapsed_ms": {f"{a}_to_{b}": difference(timing[a], timing[b]) for a, b in measured_pairs},
        "waha_relative_to_replica_ready_ms": difference(timing["replica_ready"], timing["waha_working"]),
        "retained_delta": {k: difference(states[0][k], states[1][k]) for k in STORAGE},
    }


def main():
    try:
        data = sys.stdin.buffer.read(MAX_INPUT + 1)
        if len(data) > MAX_INPUT:
            raise ValueError("oversized receipt")
        result = check(json.loads(data, object_pairs_hook=unique))
    except (ValueError, RecursionError, OverflowError):
        print("Lifecycle receipt refused.", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
