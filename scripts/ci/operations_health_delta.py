"""Compare only authenticated, bounded aggregate Intelliman metadata receipts.

No Azure/provider credentials or calls; read-only GitHub Actions artifacts.
An unavailable predecessor never suppresses current actionable findings.
"""
from datetime import datetime, timezone
import hashlib
import io
import json
import lzma
import math
import os
import re
import subprocess
import sys
import time as clock
import zipfile
import zlib

from operations_health import COUNT_FIELDS, ROLES, QUEUES

REPOSITORY = "niobium-nz/intelliman"
WORKFLOW = ".github/workflows/operations-health.yml"
WORKFLOW_ID = 467695086
INSPECT_JOB = "Read exact environment queue and app metadata"
INSPECT_STEPS = ("Collect management metadata only", "Retain the bounded aggregate observation")
MAX_METADATA = 512 * 1024
MAX_ARCHIVE = 64 * 1024
MAX_REPORT = 32 * 1024
MAX_PREDECESSORS = 12
HISTORY_PAGE_SIZE = 30
HISTORY_PAGE_LIMIT = 4
MAX_HISTORY_RUNS = HISTORY_PAGE_SIZE * HISTORY_PAGE_LIMIT
HISTORY_LISTING_BUDGET_SECONDS = 60
HISTORY_READ_BUDGET_SECONDS = 120
APP_CODES = ("metadata-unconfirmed", "provisioning-failed", "stopped-with-replicas",
             "replicas-over-limit", "standby-unconfirmed", "revision-image-drift")
QUEUE_CODES = ("metadata-unconfirmed", "not-active", "dead-letter", "standby-not-empty")
FINDINGS = frozenset([f"app.{role}.{code}" for role in ROLES for code in APP_CODES]
                     + [f"queue.{queue}.{code}" for queue in QUEUES for code in QUEUE_CODES]
                     + ["app.inventory.standby-additional-apps-unverified", "app.inventory.metadata-unconfirmed",
                        "app.sender.missing", "queue.preprocesspostcommand.missing-for-installed-preprocessor"])


class Unconfirmed(ValueError):
    """The evidence cannot establish a comparable predecessor."""


def require(condition):
    if not condition:
        raise Unconfirmed("Operational receipt evidence was not established.")


def integer(value):
    return type(value) is int and 0 <= value <= 2**63 - 1


def identity(value):
    require(integer(value) and value > 0)
    return value


def optional_count(value):
    return value is None or integer(value)


def time(value):
    require(isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value))
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError as error:
        raise Unconfirmed("Invalid receipt time.") from error


def exact_keys(value, keys):
    require(isinstance(value, dict) and set(value) == set(keys))


def validated_report(report):
    exact_keys(report, ("environment", "expectedStandby", "queues", "apps", "otherAppCount", "status",
                        "findings", "findingSignature"))
    require(report["environment"] in ("TEST", "PROD") and type(report["expectedStandby"]) is bool
            and optional_count(report["otherAppCount"]))
    codes = report["findings"]
    require(isinstance(codes, list) and all(isinstance(code, str) and code in FINDINGS for code in codes)
            and sorted(set(codes)) == codes
            and report["findingSignature"] == hashlib.sha256("\n".join(codes).encode()).hexdigest()
            and report["status"] == ("attention" if codes else "observed"))
    exact_keys(report["queues"], QUEUES)
    # Historical retained reports did not include a presence field. A
    # current report uses the same field consistently across both queues.
    has_presence = ["presence" in record for record in report["queues"].values() if isinstance(record, dict)]
    require(len(has_presence) == len(QUEUES) and len(set(has_presence)) == 1)
    for queue, record in report["queues"].items():
        exact_keys(record, ("status", "messageCount", "countDetails", "presence") if has_presence[0]
                   else ("status", "messageCount", "countDetails"))
        require(record["status"] in (None, "Active", "Disabled", "SendDisabled", "ReceiveDisabled")
                and optional_count(record["messageCount"]))
        exact_keys(record["countDetails"], COUNT_FIELDS)
        require(all(optional_count(value) for value in record["countDetails"].values()))
        if has_presence[0]:
            presence = record["presence"]
            require(presence in ("Present", "Unknown", "VerifiedAbsent")
                    and (presence != "VerifiedAbsent" or queue == "preprocesspostcommand"))
            if presence != "Present":
                require(record["status"] is None and record["messageCount"] is None
                        and all(v is None for v in record["countDetails"].values()))
            if presence == "Unknown":
                require(f"queue.{queue}.metadata-unconfirmed" in codes)
            if presence == "VerifiedAbsent":
                require(f"queue.{queue}.metadata-unconfirmed" not in codes)
    exact_keys(report["apps"], ROLES)
    revision_format = None
    for role, record in report["apps"].items():
        drift = f"app.{role}.revision-image-drift" in codes
        if isinstance(record, dict) and set(record) == {"state"}:
            require(not drift and record["state"] in ("unknown", "not-installed"))
            continue
        require(isinstance(record, dict))
        has_revision = "activeRevisionImageDigest" in record
        require(revision_format is None or revision_format == has_revision)
        revision_format = has_revision
        fields = ("power", "provisioning", "activeRevisions", "replicas", "maximumReplicas",
                  "observedPublicImageDigests")
        exact_keys(record, fields + ("activeRevisionImageDigest",) if has_revision else fields)
        digests = record["observedPublicImageDigests"]
        require(record["power"] in (None, "Running", "Stopped", "Progressing")
                and record["provisioning"] in (None, "Succeeded", "InProgress", "Updating", "Failed", "Canceled")
                and all(optional_count(record[name]) for name in ("activeRevisions", "replicas", "maximumReplicas"))
                and isinstance(digests, list) and all(isinstance(value, str)
                    and re.fullmatch(r"sha256:[a-f0-9]{64}", value) for value in digests)
                and sorted(set(digests)) == digests)
        # Earlier receipts contain configured digests only. They cannot establish or clear drift.
        require(not has_revision or has_presence[0])
        active = record.get("activeRevisionImageDigest")
        if active is not None:
            require(isinstance(active, str) and re.fullmatch(r"sha256:[a-f0-9]{64}", active)
                    and len(digests) == 1 and record["activeRevisions"] == 1
                    and integer(record["replicas"]) and record["provisioning"] == "Succeeded"
                    and record["power"] in ("Running", "Stopped"))
        require(drift == (active is not None and digests != [active]))
    missing_code = "queue.preprocesspostcommand.missing-for-installed-preprocessor"
    if has_presence[0] and report["queues"]["preprocesspostcommand"]["presence"] == "VerifiedAbsent":
        dispatch = report["queues"]["dispatchpostcommand"]
        preprocessor = report["apps"]["preprocessor"]
        # The reporting collector can establish this absence only after a
        # complete exact dispatch point and matching complete app inventory.
        # Reject impossible predecessor observations; they cannot suppress a
        # new alert. Keep the historical report format accepted unchanged.
        require(dispatch["presence"] == "Present" and dispatch["status"] is not None
                and integer(dispatch["messageCount"]) and all(integer(v) for v in dispatch["countDetails"].values())
                and "queue.dispatchpostcommand.metadata-unconfirmed" not in codes
                and integer(report["otherAppCount"]) and "app.inventory.metadata-unconfirmed" not in codes
                and all(app.get("state") != "unknown" for app in report["apps"].values())
                and not any(code in codes for code in
                            ("queue.preprocesspostcommand." + finding for finding in QUEUE_CODES))
                and (missing_code in codes) is (preprocessor.get("state") != "not-installed"))
    else:
        require(missing_code not in codes)
    return report


def resolution_observed(code, report):
    """A prior finding disappearing is not proof the corresponding condition cleared."""
    group, name, condition = code.split(".")
    if group == "queue":
        queue = report["queues"][name]
        counts = queue["countDetails"]
        if condition == "missing-for-installed-preprocessor":
            return (queue.get("presence") == "Present" or
                    (queue.get("presence") == "VerifiedAbsent" and
                     report["apps"]["preprocessor"].get("state") == "not-installed"))
        if queue.get("presence") == "VerifiedAbsent":
            # Exact absence resolves missing metadata, not the fate of previously observed messages.
            return condition == "metadata-unconfirmed"
        if queue.get("presence") == "Unknown":
            return False
        if condition == "dead-letter":
            return counts["deadLetterMessageCount"] == 0 and counts["transferDeadLetterMessageCount"] == 0
        if condition == "not-active":
            return queue["status"] == "Active"
        if condition == "standby-not-empty":
            return queue["messageCount"] == 0 and all(value == 0 for value in counts.values())
        if condition == "metadata-unconfirmed":
            return (queue["status"] is not None and integer(queue["messageCount"])
                    and all(integer(value) for value in counts.values()))
    elif name == "inventory":
        if condition == "standby-additional-apps-unverified":
            return report["otherAppCount"] == 0
        if condition == "metadata-unconfirmed":
            return integer(report["otherAppCount"]) and all(
                row.get("state") != "unknown" for row in report["apps"].values())
    elif group == "app":
        app = report["apps"][name]
        if "state" in app:
            return False  # A missing app or unreadable inventory does not prove a repaired app.
        if condition == "revision-image-drift":
            active = app.get("activeRevisionImageDigest")
            return active is not None and app["observedPublicImageDigests"] == [active]
        if condition == "missing":
            return True   # The exact owning role is now present; health remains a separate question.
        if condition == "provisioning-failed":
            return app["provisioning"] == "Succeeded"
        if condition in ("stopped-with-replicas", "standby-unconfirmed"):
            return app["power"] == "Stopped" and app["replicas"] == 0
        if condition == "replicas-over-limit":
            return (integer(app["replicas"]) and integer(app["maximumReplicas"])
                    and app["replicas"] <= app["maximumReplicas"])
        if condition == "metadata-unconfirmed":
            return (app["power"] is not None and app["provisioning"] is not None and all(
                integer(app[field]) for field in ("activeRevisions", "replicas", "maximumReplicas")))
    return False


def compare(current, predecessor=None, previous_run=None):
    current = validated_report(current)
    before = validated_report(predecessor) if predecessor is not None else None
    if before is not None:
        require(before["environment"] == current["environment"] and
                before["expectedStandby"] == current["expectedStandby"])
        identity(previous_run)
    current_codes = set(current["findings"])
    previous_codes = set(before["findings"]) if before is not None else set()
    increases, changed_images = [], []
    if before is not None:
        for queue in QUEUES:
            for field in ("deadLetterMessageCount", "transferDeadLetterMessageCount"):
                old = before["queues"][queue]["countDetails"][field]
                new = current["queues"][queue]["countDetails"][field]
                if integer(new) and new > 0 and (old is None or integer(old) and new > old):
                    increases.append({"queue": queue, "count": field, "before": old, "after": new})
        for role in ROLES:
            old = before["apps"][role].get("observedPublicImageDigests")
            new = current["apps"][role].get("observedPublicImageDigests")
            if old and new and set(old) != set(new):
                changed_images.append(role)
    disappeared = previous_codes - current_codes
    resolved = {code for code in disappeared if resolution_observed(code, current)}
    return {
        "schema": 2,
        "environment": current["environment"],
        "expectedStandby": current["expectedStandby"],
        "comparison": "verified" if before is not None else "no-verified-comparable-predecessor",
        "previousRun": previous_run if before is not None else None,
        "newFindings": sorted(current_codes - previous_codes),
        "persistentFindings": sorted(current_codes & previous_codes),
        "resolvedFindings": sorted(resolved),
        "unconfirmedPriorFindings": sorted(disappeared - resolved),
        "increasingDeadLetters": increases,
        "observedImageChanges": changed_images,
        "newAttention": bool(current_codes - previous_codes or increases),
    }


def run_identity(run, *, stage, expected_run=None, expected_attempt=None, expected_sha=None):
    require(isinstance(run, dict))
    result = identity(run.get("id"))
    if expected_run is not None:
        require(result == expected_run)
    attempt = identity(run.get("run_attempt"))
    if expected_attempt is not None:
        require(attempt == expected_attempt)
    sha = run.get("head_sha")
    require(isinstance(sha, str) and re.fullmatch(r"[a-f0-9]{40}", sha)
            and (expected_sha is None or sha == expected_sha))
    repos = [run.get(field) for field in ("repository", "head_repository")]
    require(all(isinstance(repo, dict) and repo.get("full_name") == REPOSITORY
                and integer(repo.get("id")) and repo["id"] > 0 for repo in repos))
    require(repos[0]["id"] == repos[1]["id"] and run.get("head_branch") == "main"
            and run.get("path") == WORKFLOW and type(run.get("workflow_id")) is int
            and run["workflow_id"] == WORKFLOW_ID and run.get("event") in ("schedule", "workflow_dispatch")
            and run.get("display_title") == f"Operational inventory ({stage.lower()})")
    require(run.get("event") != "schedule" or stage == "TEST")
    created = time(run.get("created_at"))
    started = time(run["run_started_at"]) if run.get("run_started_at") is not None else None
    require(started is None or started >= created)
    return result, attempt, sha, repos[0]["id"], created, started


def terminal_end(run, started):
    require(run.get("status") == "completed" and started is not None)
    end = time(run.get("updated_at"))
    require(end >= started)
    return end


def validate_run(run, *, stage, current=False, expected_run=None, expected_attempt=None, expected_sha=None):
    result = run_identity(run, stage=stage, expected_run=expected_run,
                          expected_attempt=expected_attempt, expected_sha=expected_sha)
    started = result[-1]
    require(started is not None)
    if current and run.get("status") == "in_progress":
        require("conclusion" in run and run["conclusion"] is None)
    else:
        require(run.get("status") == "completed" and run.get("conclusion") == "success")
        terminal_end(run, started)
    return result


def complete_page(page, key):
    require(isinstance(page, dict) and isinstance(page.get(key), list)
            and integer(page.get("total_count")) and page["total_count"] == len(page[key]) <= 100
            and all(isinstance(item, dict) for item in page[key]))
    return page[key]


def select_artifact(run, jobs, artifacts, *, stage, current=False, expected_run=None, expected_attempt=None,
                    expected_sha=None):
    run_id, attempt, sha, repo_id, _, _ = validate_run(run, stage=stage, current=current, expected_run=expected_run,
                                                 expected_attempt=expected_attempt, expected_sha=expected_sha)
    matching = [item for item in complete_page(jobs, "jobs") if item.get("name") == INSPECT_JOB]
    require(len(matching) == 1)
    job = matching[0]
    identity(job.get("id"))
    require(type(job.get("run_id")) is int and job["run_id"] == run_id
            and type(job.get("run_attempt")) is int and job["run_attempt"] == attempt and job.get("head_sha") == sha
            and job.get("status") == "completed" and job.get("conclusion") == "success")
    steps = job.get("steps")
    require(isinstance(steps, list) and all(isinstance(step, dict) for step in steps))
    for name in INSPECT_STEPS:
        found = [step for step in steps if step.get("name") == name]
        require(len(found) == 1 and found[0].get("conclusion") == "success")
    matching = [item for item in complete_page(artifacts, "artifacts")
                if item.get("name") == f"operational-metadata-{run_id}-{attempt}"]
    require(len(matching) == 1)
    item = matching[0]
    custody = item.get("workflow_run")
    require(item.get("expired") is False and integer(item.get("size_in_bytes")) and 0 < item["size_in_bytes"] <= MAX_ARCHIVE
            and isinstance(item.get("digest"), str) and re.fullmatch(r"sha256:[a-f0-9]{64}", item["digest"])
            and isinstance(custody, dict) and type(custody.get("id")) is int and custody["id"] == run_id
            and custody.get("head_sha") == sha and custody.get("head_branch") == "main"
            and type(custody.get("repository_id")) is int and custody["repository_id"] == repo_id
            and type(custody.get("head_repository_id")) is int and custody["head_repository_id"] == repo_id)
    return identity(item.get("id")), item["digest"], item["size_in_bytes"]


def unique_object(pairs):
    value = {}
    for key, item in pairs:
        require(key not in value)
        value[key] = item
    return value


def invalid_json_constant(_value):
    raise Unconfirmed("Invalid JSON number.")


def finite_json_float(value):
    result = float(value)
    require(math.isfinite(result))
    return result


def decode_json(content):
    require(isinstance(content, bytes))
    try:
        return json.loads(content.decode("utf-8"), object_pairs_hook=unique_object,
                          parse_constant=invalid_json_constant, parse_float=finite_json_float)
    except (ValueError, RecursionError, OverflowError) as error:
        raise Unconfirmed("Invalid aggregate JSON.") from error


def read_archive(content, expected_digest, expected_size=None):
    require(isinstance(content, bytes) and 0 < len(content) <= MAX_ARCHIVE
            and (expected_size is None or type(expected_size) is int and len(content) == expected_size)
            and expected_digest == "sha256:" + hashlib.sha256(content).hexdigest())
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            files = archive.infolist()
            require(len(files) == 1 and files[0].filename == "operations-health.json"
                    and not files[0].is_dir() and 0 < files[0].file_size <= MAX_REPORT)
            with archive.open(files[0]) as payload:
                value = payload.read(MAX_REPORT + 1)
            require(len(value) == files[0].file_size <= MAX_REPORT)
        return validated_report(decode_json(value))
    except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, lzma.LZMAError, ValueError, RuntimeError,
            OSError, EOFError, OverflowError) as error:
        raise Unconfirmed("Invalid aggregate receipt archive.") from error


def github(path, limit=MAX_METADATA):
    # Fixed relative endpoints; no arbitrary URLs, shell or logged response body.
    require(path.startswith(f"/repos/{REPOSITORY}/actions/"))
    result = subprocess.run(["gh", "api", "--method", "GET", path], capture_output=True, timeout=25, check=False)
    require(result.returncode == 0 and 0 < len(result.stdout) <= limit)
    return result.stdout


def read_json(path):
    try:
        return decode_json(github(path))
    except (ValueError, RecursionError, OverflowError, subprocess.SubprocessError, OSError) as error:
        raise Unconfirmed("GitHub metadata read was not established.") from error


def receipt(run, *, stage, current=False, expected_run=None, expected_attempt=None, expected_sha=None):
    run_id, attempt, _, _, _, _ = validate_run(run, stage=stage, current=current, expected_run=expected_run,
                                          expected_attempt=expected_attempt, expected_sha=expected_sha)
    base = f"/repos/{REPOSITORY}/actions/runs/{run_id}"
    jobs = read_json(f"{base}/attempts/{attempt}/jobs?per_page=100")
    artifacts = read_json(f"{base}/artifacts?per_page=100")
    artifact_id, digest, size = select_artifact(run, jobs, artifacts, stage=stage, current=current,
                                              expected_run=expected_run, expected_attempt=expected_attempt, expected_sha=expected_sha)
    report = read_archive(github(f"/repos/{REPOSITORY}/actions/artifacts/{artifact_id}/zip", MAX_ARCHIVE), digest, size)
    require(report["environment"] == stage and
            (run["event"] != "schedule" or report["expectedStandby"] is False))
    return report


def listed_identity(item):
    require(isinstance(item, dict))
    title = item.get("display_title")
    stage = {"Operational inventory (test)": "TEST",
             "Operational inventory (prod)": "PROD"}.get(title) if isinstance(title, str) else None
    require(stage is not None)
    return stage, run_identity(item, stage=stage)


def listing_signature(rows):
    """Exact ordering-relevant projection, excluding unrelated native payload.

    Current in-progress metadata can update without changing chronology.
    Terminal last-update bounds, original attempt/source, event, status and
    stage must remain identical between the two complete listing passes.
    """
    signature = []
    seen = set()
    for item in rows:
        stage, fields = listed_identity(item)
        run_id, _, _, _, _, started = fields
        status, conclusion = item.get("status"), item.get("conclusion")
        require(isinstance(status, str) and "conclusion" in item and
                (conclusion is None or isinstance(conclusion, str)) and run_id not in seen)
        seen.add(run_id)
        end = terminal_end(item, started) if status == "completed" else None
        signature.append((stage, fields, item["event"], status, conclusion, end))
    return tuple(signature)


def read_history_listing(read, *, now=clock.monotonic):
    """Read a bounded complete inventory twice, or provide no history proof.

    GitHub's page order can be creation-based, not actual execution order.
    A truncated inventory might omit an earlier-requested, later-started
    observation. No partial page or changed inventory may suppress current
    findings. This is a stable bounded observation, not an atomic snapshot.
    """
    deadline = now() + HISTORY_LISTING_BUDGET_SECONDS

    def consume(expected_total=None):
        rows = []
        total = expected_total
        for index in range(HISTORY_PAGE_LIMIT):
            require(now() < deadline)
            page = read(index + 1)
            require(now() < deadline and isinstance(page, dict) and integer(page.get("total_count"))
                    and isinstance(page.get("workflow_runs"), list))
            if total is None:
                total = page["total_count"]
            require(page["total_count"] == total)
            expected = min(HISTORY_PAGE_SIZE, max(0, total - index * HISTORY_PAGE_SIZE))
            require(len(page["workflow_runs"]) == expected)
            rows.extend(page["workflow_runs"])
            if total > MAX_HISTORY_RUNS:
                # Preserve the native count and first observed page only;
                # caller returns an explicit bound without using any row.
                return {"total_count": total, "workflow_runs": rows}
            if len(rows) == total:
                return {"total_count": total, "workflow_runs": rows}
        raise Unconfirmed("Operational history inventory incomplete.")

    first = consume()
    if first["total_count"] > MAX_HISTORY_RUNS:
        return first
    before = listing_signature(first["workflow_runs"])
    second = consume(first["total_count"])
    require(listing_signature(second["workflow_runs"]) == before and now() < deadline)
    return second


def native_history_rows(current_run, current_report, *, listing, reopen, now=clock.monotonic):
    """Select a contiguous authenticated same-stage, original-attempt suffix.

    All listed run identities are validated before any prior report can suppress
    a finding. Definite other-environment runs do not participate; an uncertain
    list, relevant failure/active/rerun/mode/time barrier or unavailable receipt
    cannot be crossed. Order original starts, not requested creation times,
    and require nonoverlapping terminal intervals. Reopen at most twelve
    reports, and stop beginning receipt reopening after the fixed budget. No historical read is a write or retry.
    """
    stage = current_report["environment"]
    current_fields = validate_run(current_run, stage=stage, current=True)
    current_id, attempt, _, repo_id, _, started = current_fields
    # Reruns retain an earlier request identity; do not order a later attempt
    # as if it were the original observation. Current evidence is still useful.
    if attempt != 1:
        return [], "current-rerun"
    require(isinstance(listing, dict) and isinstance(listing.get("workflow_runs"), list)
            and integer(listing.get("total_count")))
    if listing["total_count"] > MAX_HISTORY_RUNS:
        return [], "listing-bound-reached"
    require(len(listing["workflow_runs"]) == listing["total_count"])
    candidates = []
    current_end = (terminal_end(current_run, started) if current_run["status"] == "completed" else None)
    uncertain_intervals = set()
    seen = set()
    current_listed = False
    for item in listing["workflow_runs"]:
        row_stage, fields = listed_identity(item)
        run_id, row_attempt, _, row_repo, created, row_started = fields
        require(row_repo == repo_id and run_id not in seen)
        seen.add(run_id)
        if run_id == current_id:
            require(row_stage == stage and fields == current_fields
                    and item.get("event") == current_run.get("event")
                    and item.get("status") == current_run.get("status")
                    and "conclusion" in item and item["conclusion"] == current_run.get("conclusion")
                    and (current_end is None or terminal_end(item, started) == current_end))
            current_listed = True
            continue
        # Definite other environments never participate. A later pending
        # request cannot be an earlier completed observation. A later *executed*
        # same-environment run while the current run is executing contradicts
        # the serialized intervals; do not silently skip that evidence.
        if row_stage != stage:
            continue
        status = item.get("status")
        if created > started:
            if (current_end is not None and created > current_end) or status in (
                    "queued", "pending", "waiting", "requested"):
                continue
            uncertain_intervals.add("ambiguous-time")
        elif row_started is None or row_started > started:
            uncertain_intervals.add("ambiguous-time")
        elif status in ("queued", "in_progress", "pending", "waiting", "requested"):
            uncertain_intervals.add("active")
        elif status != "completed":
            uncertain_intervals.add("ambiguous")
        else:
            try:
                row_end = terminal_end(item, row_started)
            except Unconfirmed:
                uncertain_intervals.add("unavailable")
            else:
                candidates.append((row_started, run_id, item, row_end))
    require(current_listed)
    for boundary in ("ambiguous-time", "active", "ambiguous", "unavailable"):
        if boundary in uncertain_intervals:
            return [], boundary
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    times = {}
    for row_started, _, _, _ in candidates:
        times[row_started] = times.get(row_started, 0) + 1
    deadline = now() + HISTORY_READ_BUDGET_SECONDS
    rows = []
    later_start = started
    for index, (row_started, run_id, candidate, row_end) in enumerate(candidates[:MAX_PREDECESSORS]):
        row = {"run": run_id, "attempt": candidate["run_attempt"],
               "startedAt": candidate["run_started_at"], "state": None, "report": None}
        # Do not keep an apparent newer observation if any earlier-started
        # visible run may have finished during it (including past the retrieval
        # bound). Stop before the whole ambiguous group, not after using one.
        if (row_started == started or times[row_started] != 1 or row_end >= later_start
                or any(older[3] >= row_started for older in candidates[index+1:])):
            row["state"] = "ambiguous-time"
        elif row["attempt"] != 1:
            row["state"] = "ambiguous"
        elif candidate.get("conclusion") in ("cancelled", "skipped"):
            row["state"] = candidate["conclusion"]
        elif candidate.get("conclusion") in ("failure", "timed_out", "action_required", "startup_failure", "neutral", "stale"):
            row["state"] = "terminal-failed"
        elif candidate.get("conclusion") != "success":
            row["state"] = "ambiguous"
        elif now() >= deadline:
            row["state"] = "budget-exhausted"
        else:
            try:
                prior = validated_report(reopen(candidate))
                require(prior["environment"] == stage and
                        (candidate["event"] != "schedule" or prior["expectedStandby"] is False))
                if now() >= deadline:
                    row["state"] = "budget-exhausted"
                elif prior["expectedStandby"] != current_report["expectedStandby"]:
                    row["state"] = "incomparable"
                else:
                    row["state"], row["report"] = "verified", prior
                    later_start = row_started
            except (Unconfirmed, subprocess.SubprocessError, OSError, KeyError, TypeError, AttributeError):
                row["state"] = "unavailable"
        rows.append(row)
        if row["state"] != "verified":
            break
    # Complete observed native inventory still cannot prove deleted/expired
    # history never existed. No retained history beyond the receipt bound is
    # asserted, and the result explicitly describes the bounded suffix.
    return rows, None


def reopen_prior(candidate, *, stage):
    fields = validate_run(candidate, stage=stage)
    run_id, attempt, sha, _, _, started = fields
    path = f"/repos/{REPOSITORY}/actions/runs/{run_id}"

    def point():
        current = read_json(path)
        require(validate_run(current, stage=stage) == fields
                and current.get("event") == candidate.get("event")
                and terminal_end(current, started) == terminal_end(candidate, started))
        return current

    current = point()
    report = receipt(current, stage=stage, expected_run=run_id, expected_attempt=attempt, expected_sha=sha)
    point()
    return report


def native_comparison(current_run, current_report, *, listing, reopen, now=clock.monotonic):
    from operations_health_history import compare_history
    # Only a positive current receipt can reach this function. Prior unknown
    # evidence must not suppress the current report, rather than fail it.
    stage = current_report["environment"]
    run_id, attempt, _, _, _, _ = validate_run(current_run, stage=stage, current=True)
    try:
        rows, boundary = native_history_rows(current_run, current_report, listing=listing, reopen=reopen, now=now)
    except (Unconfirmed, subprocess.SubprocessError, OSError, KeyError, TypeError, AttributeError):
        rows, boundary = [], "listing-unconfirmed"
    result = compare_history(current_report, current_run=run_id,
                             current_started_at=current_run["run_started_at"], previous=rows)
    result["historyScope"] = "bounded-authenticated-native-observation-suffix"
    result["historyListingBound"] = MAX_HISTORY_RUNS
    if boundary is not None:
        result["historyBoundary"] = boundary
    return result


def queue_age_summary(report):
    """Describe only the authenticated current sample. Counts cannot date a message."""
    lines = [f"## Oldest queued message ({report['environment']})", "",
             "| Queue | Age at observation |", "| --- | --- |"]
    for name in QUEUES:
        queue = report["queues"][name]
        counts = [queue["messageCount"], *(queue["countDetails"][key] for key in COUNT_FIELDS)]
        if queue.get("presence") == "VerifiedAbsent":
            age = "Not applicable (optional queue absent)"
        elif queue.get("presence") != "Present":
            age = "Unavailable (queue presence unconfirmed)"
        elif (queue["status"] is None or not all(integer(value) for value in counts)
              or f"queue.{name}.metadata-unconfirmed" in report["findings"]):
            age = "Unavailable (incomplete metadata)"
        elif any(counts):
            age = "Unavailable (nonzero count, no enqueue times)"
        elif any(f"queue.{name}.{code}" in report["findings"] for code in ("dead-letter", "standby-not-empty")):
            age = "Unavailable (counts conflict with findings)"
        else:
            age = "No messages observed"
        lines.append(f"| `{name}` | {age} |")
    return "\n".join(lines) + "\n\n"


def main():
    require(os.environ.get("GITHUB_REPOSITORY") == REPOSITORY and os.environ.get("GITHUB_REF") == "refs/heads/main")
    run_id = identity(int(os.environ["GITHUB_RUN_ID"]))
    attempt = identity(int(os.environ["GITHUB_RUN_ATTEMPT"]))
    sha = os.environ["GITHUB_SHA"]
    stage = os.environ["STAGE"]
    require(stage in ("TEST", "PROD"))
    base = f"/repos/{REPOSITORY}/actions"
    observed = read_json(f"{base}/runs/{run_id}")
    report = receipt(observed, stage=stage, current=True, expected_run=run_id, expected_attempt=attempt, expected_sha=sha)
    setting = os.environ["EXPECT_STANDBY"]
    require(setting in ("true", "false") and report["expectedStandby"] is (setting == "true"))
    listing = None
    if attempt == 1:
        try:
            listing = read_history_listing(lambda page: read_json(
                f"{base}/workflows/operations-health.yml/runs?branch=main&per_page={HISTORY_PAGE_SIZE}&page={page}"))
        except (Unconfirmed, subprocess.SubprocessError, OSError):
            # Invalid history is never a failure of the already verified
            # current receipt, and cannot suppress any current finding.
            pass
    result = native_comparison(observed, report, listing=listing,
        reopen=lambda candidate: reopen_prior(candidate, stage=stage))
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as stream:
            stream.write(queue_age_summary(report))
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, TypeError, ValueError, subprocess.SubprocessError, OSError):
        sys.exit("STOP - current operational receipt or its authenticated custody was not verified.")
