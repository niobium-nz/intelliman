"""Bounded, pure comparison of a contiguous supplied observation-history suffix.

Pure reducer used by the existing credential-free native comparison job, not
an incident ledger or alert transport. The caller authenticates the actual run
inventory, each original attempt and aggregate artifact with the exact native
custody gates and retains intervening unavailable/failed/active/mode/ordering
barriers. The bounded history is disclosed. This function performs no network, storage, provider,
notification or repair action and cannot authorize a native operation.
"""
from collections import Counter

from operations_health_delta import (
    MAX_PREDECESSORS, compare, exact_keys, identity, require, resolution_observed,
    time, validated_report,
)

STATES = ("verified", "unavailable", "terminal-failed", "cancelled", "active",
          "skipped", "incomparable", "ambiguous", "ambiguous-time", "budget-exhausted")


def history_row(row):
    exact_keys(row, ("run", "attempt", "startedAt", "state", "report"))
    run = identity(row["run"])
    attempt = identity(row["attempt"])
    started = time(row["startedAt"])
    require(row["state"] in STATES)
    if row["state"] == "verified":
        require(attempt == 1)
        report = validated_report(row["report"])
    else:
        require(row["report"] is None)
        report = None
    return (run, attempt, started, row["state"], report)


def contiguous_suffix(current, current_run, current_created, rows):
    require(type(rows) is list and len(rows) <= MAX_PREDECESSORS)
    ordered = [history_row(row) for row in rows]
    identifiers = [row[0] for row in ordered]
    require(current_run not in identifiers and len(set(identifiers)) == len(identifiers))
    require(all(row[2] <= current_created for row in ordered))
    require(all(older[2] <= newer[2] for newer, older in zip(ordered, ordered[1:])))
    times = Counter(row[2] for row in ordered)
    verified = []
    boundary = "bound-reached" if len(ordered) == MAX_PREDECESSORS else "supplied-history-exhausted"
    for run, attempt, created, state, report in ordered:
        # Same-time records cannot establish a unique predecessor order.
        # Stop before the ambiguous group, not after using one of its rows.
        if created == current_created or times[created] != 1:
            boundary = "ambiguous-time"
            break
        if state != "verified":
            boundary = state
            break
        if (report["environment"] != current["environment"]
                or report["expectedStandby"] != current["expectedStandby"]):
            boundary = "incomparable"
            break
        verified.append((run, attempt, report))
    return verified, boundary


def update_open(previous, report):
    current = set(report["findings"])
    disappeared = previous - current
    resolved = {code for code in disappeared if resolution_observed(code, report)}
    # Missing/unknown/unreadable observations may not erase a condition.
    return current | (disappeared - resolved)


def compare_history(current, *, current_run, current_started_at, previous):
    current = validated_report(current)
    current_run = identity(current_run)
    created = time(current_started_at)
    history, boundary = contiguous_suffix(current, current_run, created, previous)
    newest_run, _attempt, newest = history[0] if history else (None, None, None)
    result = compare(current, newest, newest_run)
    # Deliberately compare count increases and image observations only
    # against the immediately preceding verified report, not an older
    # value through a visibility gap. Carry unresolved finding identity
    # separately from those raw current numeric observations.
    open_codes = set()
    for _, _attempt, sample in reversed(history):
        open_codes = update_open(open_codes, sample)
    now = set(current["findings"])
    disappeared = open_codes - now
    resolved = {code for code in disappeared if resolution_observed(code, current)}
    new = now - open_codes
    result.update({
        "schema": 3,
        "historyScope": "bounded-supplied-observation-suffix",
        "historyDepth": len(history),
        "historyOrigins": [{"run": run, "attempt": attempt} for run, attempt, _sample in history],
        "historyBoundary": boundary,
        "historyBound": MAX_PREDECESSORS,
        "newFindings": sorted(new),
        "persistentFindings": sorted(now & open_codes),
        "resolvedFindings": sorted(resolved),
        "unconfirmedPriorFindings": sorted(disappeared - resolved),
        "newAttention": bool(new or result["increasingDeadLetters"]),
    })
    return result
