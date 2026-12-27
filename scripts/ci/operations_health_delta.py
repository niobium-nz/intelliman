"""Compare only authenticated, bounded aggregate Intelliman metadata receipts.

No Azure/provider credentials or calls; read-only GitHub Actions artifacts.
An unavailable predecessor never suppresses current actionable findings.
"""
from datetime import datetime, timezone
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import zipfile

from operations_health import COUNT_FIELDS, ROLES, QUEUES

REPOSITORY = "niobium-nz/intelliman"
WORKFLOW = ".github/workflows/operations-health.yml"
INSPECT_JOB = "Read exact environment queue and app metadata"
INSPECT_STEPS = ("Collect management metadata only", "Retain the bounded aggregate observation")
MAX_METADATA = 512 * 1024
MAX_ARCHIVE = 64 * 1024
MAX_REPORT = 32 * 1024
MAX_PREDECESSORS = 12
APP_CODES = ("metadata-unconfirmed", "provisioning-failed", "stopped-with-replicas",
             "replicas-over-limit", "standby-unconfirmed")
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
    for record in report["apps"].values():
        if isinstance(record, dict) and set(record) == {"state"}:
            require(record["state"] in ("unknown", "not-installed"))
            continue
        exact_keys(record, ("power", "provisioning", "activeRevisions", "replicas", "maximumReplicas",
                            "observedPublicImageDigests"))
        digests = record["observedPublicImageDigests"]
        require(record["power"] in (None, "Running", "Stopped", "Progressing")
                and record["provisioning"] in (None, "Succeeded", "InProgress", "Updating", "Failed", "Canceled")
                and all(optional_count(record[name]) for name in ("activeRevisions", "replicas", "maximumReplicas"))
                and isinstance(digests, list) and all(isinstance(value, str)
                    and re.fullmatch(r"sha256:[a-f0-9]{64}", value) for value in digests)
                and sorted(set(digests)) == digests)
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


def validate_run(run, *, stage, current=False, expected_run=None, expected_attempt=None, expected_sha=None):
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
            and run.get("path") == WORKFLOW and run.get("event") in ("schedule", "workflow_dispatch")
            and run.get("display_title") == f"Operational inventory ({stage.lower()})")
    require(run.get("event") != "schedule" or stage == "TEST")
    require(run.get("status") in ("in_progress", "completed") if current else
            run.get("status") == "completed" and run.get("conclusion") == "success")
    return result, attempt, sha, repos[0]["id"], time(run.get("created_at"))


def complete_page(page, key):
    require(isinstance(page, dict) and isinstance(page.get(key), list)
            and integer(page.get("total_count")) and page["total_count"] == len(page[key]) <= 100
            and all(isinstance(item, dict) for item in page[key]))
    return page[key]


def select_artifact(run, jobs, artifacts, *, stage, current=False, expected_run=None, expected_attempt=None,
                    expected_sha=None):
    run_id, attempt, sha, repo_id, _ = validate_run(run, stage=stage, current=current, expected_run=expected_run,
                                                 expected_attempt=expected_attempt, expected_sha=expected_sha)
    matching = [item for item in complete_page(jobs, "jobs") if item.get("name") == INSPECT_JOB]
    require(len(matching) == 1)
    job = matching[0]
    require(job.get("run_id") == run_id and job.get("run_attempt") == attempt and job.get("head_sha") == sha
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
            and isinstance(custody, dict) and custody.get("id") == run_id and custody.get("head_sha") == sha
            and custody.get("head_branch") == "main" and custody.get("repository_id") == repo_id
            and custody.get("head_repository_id") == repo_id)
    return identity(item.get("id")), item["digest"]


def unique_object(pairs):
    value = {}
    for key, item in pairs:
        require(key not in value)
        value[key] = item
    return value


def read_archive(content, expected_digest):
    require(isinstance(content, bytes) and 0 < len(content) <= MAX_ARCHIVE
            and expected_digest == "sha256:" + hashlib.sha256(content).hexdigest())
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            files = archive.infolist()
            require(len(files) == 1 and files[0].filename == "operations-health.json"
                    and not files[0].is_dir() and 0 < files[0].file_size <= MAX_REPORT)
            with archive.open(files[0]) as payload:
                value = payload.read(MAX_REPORT + 1)
            require(len(value) == files[0].file_size <= MAX_REPORT)
        return validated_report(json.loads(value, object_pairs_hook=unique_object))
    except (zipfile.BadZipFile, UnicodeError, json.JSONDecodeError, RuntimeError, OSError) as error:
        raise Unconfirmed("Invalid aggregate receipt archive.") from error


def github(path, limit=MAX_METADATA):
    # Fixed relative endpoints; no arbitrary URLs, shell or logged response body.
    require(path.startswith(f"/repos/{REPOSITORY}/actions/"))
    result = subprocess.run(["gh", "api", "--method", "GET", path], capture_output=True, timeout=25, check=False)
    require(result.returncode == 0 and 0 < len(result.stdout) <= limit)
    return result.stdout


def read_json(path):
    try:
        return json.loads(github(path))
    except (json.JSONDecodeError, UnicodeError, subprocess.SubprocessError, OSError) as error:
        raise Unconfirmed("GitHub metadata read was not established.") from error


def receipt(run, *, stage, current=False, expected_run=None, expected_attempt=None, expected_sha=None):
    run_id, attempt, _, _, _ = validate_run(run, stage=stage, current=current, expected_run=expected_run,
                                          expected_attempt=expected_attempt, expected_sha=expected_sha)
    base = f"/repos/{REPOSITORY}/actions/runs/{run_id}"
    jobs = read_json(f"{base}/attempts/{attempt}/jobs?per_page=100")
    artifacts = read_json(f"{base}/artifacts?per_page=100")
    artifact_id, digest = select_artifact(run, jobs, artifacts, stage=stage, current=current,
                                        expected_run=expected_run, expected_attempt=expected_attempt, expected_sha=expected_sha)
    report = read_archive(github(f"/repos/{REPOSITORY}/actions/artifacts/{artifact_id}/zip", MAX_ARCHIVE), digest)
    require(report["environment"] == stage)
    return report


def previous_report(current_run, current_report, *, listing, reopen):
    stage = current_report["environment"]
    current_id, _, _, _, started = validate_run(current_run, stage=stage, current=True)
    # The listing is bounded to the newest 30 same-workflow/main runs. A skipped,
    # failed, different mode or still-running attempt is not comparison evidence.
    require(isinstance(listing, dict) and isinstance(listing.get("workflow_runs"), list)
            and len(listing["workflow_runs"]) <= 30)
    candidates = []
    for item in listing["workflow_runs"]:
        if not isinstance(item, dict) or item.get("id") == current_id or item.get("conclusion") != "success":
            continue
        if item.get("display_title") != f"Operational inventory ({stage.lower()})":
            continue
        _, _, _, _, created = validate_run(item, stage=stage)
        if created < started:
            candidates.append((created, item["id"], item))
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    require(len({item[1] for item in candidates}) == len(candidates))
    for _, run_id, candidate in candidates[:MAX_PREDECESSORS]:
        # A missing/expired/damaged most-recent potentially comparable receipt
        # cannot justify falling back to an older healthy receipt.
        report = reopen(candidate)
        if report["expectedStandby"] == current_report["expectedStandby"]:
            return report, run_id
    return None, None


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
    try:
        listing = read_json(f"{base}/workflows/operations-health.yml/runs?branch=main&per_page=30")
        predecessor, previous_id = previous_report(observed, report, listing=listing,
            reopen=lambda candidate: receipt(candidate, stage=stage))
    except (Unconfirmed, subprocess.SubprocessError, OSError):
        predecessor, previous_id = None, None
    print(json.dumps(compare(report, predecessor, previous_id), indent=2, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, TypeError, ValueError, subprocess.SubprocessError, OSError):
        sys.exit("STOP - current operational receipt or its authenticated custody was not verified.")
