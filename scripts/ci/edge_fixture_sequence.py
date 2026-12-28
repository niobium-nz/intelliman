"""Offline, bounded #178 receipt-chain verification; never obtains authority.

The caller independently acquires current native run/job/artifact metadata,
the exact archive bytes and the single projected native log receipt. This
module verifies consistency with the trusted reviewed source and expected
sequence. It neither authenticates acquisition nor observes current storage.
"""
import base64
import binascii
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import io
import json
import re
import struct
import sys
import zipfile
import zlib

from azure_edge_fixture import Observation, REPO, WORKFLOW
from edge_handoff import compact
from native_edge_fixture_cancel import (CANCEL, CANCEL_STEPS, CANCEL_WRITER_STEP, CANCEL_READY_STEP,
                                        CANCEL_ARTIFACT_STEP, CANCEL_WINDOW_STEP, HOLD_SECONDS)
from prepared_routing import require, unique

WORKFLOW_ID = 467883529
MAX_BUNDLE = 256 * 1024
MAX_ARCHIVE = 4096
MAX_RECEIPT = 2048
ZIP_END = struct.Struct("<4s4H2LH")
SHA = re.compile(r"[a-f0-9]{40}")
DIGEST = re.compile(r"sha256:[a-f0-9]{64}")
UTC = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?Z")
SEQUENCES = {
    "normal": ("run", "inspect"),
    "planned-interruption": ("interrupt-after-readback", "inspect"),
    "own-process-loss": ("abrupt-after-readback", "inspect", "reconcile", "inspect"),
}
NATIVE_CANCELLATION_SEQUENCE = "native-cancellation"
WAIT_ALL_STEP = "Wait for all background steps"
SOURCE_STEP = "Confirm trusted exact source"
LOGIN_STEP = "Run azure/login@a641126d1b8aa4d1fa005f4f92df94a3a4c4c906"
OBSERVE_STEP = "Prove or reconcile the isolated synthetic fixture"
PRESERVE_STEP = "Preserve the redacted TEST observation"
# The demonstrated managed-background native job envelope. A different
# native runner/workflow step shape is separate evidence, not a match.
CHECKOUT_STEP = "Run actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803"
NATIVE_CANCEL_JOB_STEPS = (
    (1, "Set up job"), (2, CHECKOUT_STEP), (3, SOURCE_STEP), (4, LOGIN_STEP),
    (5, OBSERVE_STEP), (6, PRESERVE_STEP), (7, CANCEL_WRITER_STEP),
    (8, CANCEL_READY_STEP), (9, CANCEL_ARTIFACT_STEP), (10, CANCEL_WINDOW_STEP),
    (11, WAIT_ALL_STEP), (21, "Post " + LOGIN_STEP), (22, "Post " + CHECKOUT_STEP),
    (23, "Complete job"),
)


def exact(obj, name, expected):
    require(type(obj) is dict and name in obj and type(obj[name]) is type(expected) and obj[name] == expected)


def fields(obj, names, *, closed=False):
    """Reject competing spellings of interpreted fields, ignore unrelated native metadata."""
    require(type(obj) is dict)
    known = {x.casefold(): x for x in names}
    require(all(type(k) is str and (k.casefold() not in known or k == known[k.casefold()]) for k in obj))
    require(all(k in obj for k in names))
    if closed:
        require(set(obj) == set(names))


def identity(value):
    require(type(value) is int and 0 < value < 10**18)
    return value


def source_hash(value):
    require(type(value) is str and SHA.fullmatch(value))
    return value


def instant(value):
    require(type(value) is str and UTC.fullmatch(value))
    return datetime.fromisoformat(value[:-1] + "+00:00")


def sole(payload, member):
    fields(payload, ("total_count", member))
    exact(payload, "total_count", 1)
    values = payload[member]
    require(type(values) is list and len(values) == 1 and type(values[0]) is dict)
    return values[0]


def archive_receipt(artifact, encoded):
    require(type(encoded) is str and len(encoded) <= 4 * ((MAX_ARCHIVE + 2) // 3))
    try:
        outer = base64.b64decode(encoded, validate=True)
        require(base64.b64encode(outer).decode("ascii") == encoded)
        require(0 < len(outer) <= MAX_ARCHIVE)
        exact(artifact, "size_in_bytes", len(outer))
        digest = "sha256:" + sha256(outer).hexdigest()
        require(type(artifact["digest"]) is str and DIGEST.fullmatch(artifact["digest"]))
        exact(artifact, "digest", digest)
        # The eight retained GitHub fixture archives use a single ordinary
        # central-directory record and an uncommented EOCD at exact EOF.
        # Reject trailing/prefixed or unsupported directory formats rather
        # than silently treating them as this demonstrated archive shape.
        require(len(outer) >= ZIP_END.size)
        directory_end = len(outer) - ZIP_END.size
        magic, disk, directory_disk, disk_count, count, length, offset, comment = ZIP_END.unpack(
            outer[directory_end:])
        require(magic == b"PK\x05\x06" and disk == directory_disk == 0
                and disk_count == count == 1 and comment == 0
                and offset > 0 and length > 0 and offset + length == directory_end)
        with zipfile.ZipFile(io.BytesIO(outer)) as archive:
            entries = archive.infolist()
            require(len(entries) == 1)
            member = entries[0]
            require(member.filename == member.orig_filename == "edge-fixture-result.json"
                    and member.header_offset == 0 and not archive.comment
                    and not member.is_dir() and not member.flag_bits & 1
                    and member.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                    and (member.external_attr >> 16) & 0o170000 in (0, 0o100000)
                    and 0 < member.file_size <= MAX_RECEIPT
                    and 0 < member.compress_size <= MAX_ARCHIVE)
            with archive.open(member, "r") as stream:
                raw = stream.read(MAX_RECEIPT + 1)
            require(len(raw) == member.file_size and 0 < len(raw) <= MAX_RECEIPT)
    except (binascii.Error, zipfile.BadZipFile, NotImplementedError, zlib.error, EOFError, OSError, RuntimeError):
        raise ValueError("Fixture archive unconfirmed.") from None
    return raw, digest


def verify_cancel_job_envelope(steps):
    require(type(steps) is list and len(steps) == len(NATIVE_CANCEL_JOB_STEPS))
    for step, (number, name) in zip(steps, NATIVE_CANCEL_JOB_STEPS):
        fields(step, ("number", "name"))
        exact(step, "number", number)
        exact(step, "name", name)


def verify_native(row, *, operation, source, repo_id, actor_id, checked_at):
    fields(row, ("run", "jobs", "artifacts", "archiveBase64", "nativeLogReceipt", "exit86Count"), closed=True)
    run = row["run"]
    fields(run, ("id", "head_branch", "head_sha", "path", "display_title", "event", "status", "conclusion",
                 "workflow_id", "run_attempt", "actor", "triggering_actor", "repository", "head_repository",
                 "created_at", "run_started_at", "updated_at"))
    run_id = identity(run["id"])
    conclusion = ("cancelled" if operation == CANCEL else
                  "failure" if operation == "abrupt-after-readback" else "success")
    for key, expected in (("head_branch", "main"), ("head_sha", source), ("path", WORKFLOW),
                          ("display_title", f"TEST fixture (edge-handoff-storage / {operation})"),
                          ("event", "workflow_dispatch"), ("status", "completed"), ("conclusion", conclusion),
                          ("workflow_id", WORKFLOW_ID), ("run_attempt", 1)):
        exact(run, key, expected)
    for key in ("actor", "triggering_actor"):
        fields(run[key], ("id",))
        exact(run[key], "id", actor_id)
    for key in ("repository", "head_repository"):
        fields(run[key], ("id", "full_name"))
        exact(run[key], "id", repo_id)
        exact(run[key], "full_name", REPO)
    native_began, native_terminal = instant(run["run_started_at"]), instant(run["updated_at"])
    require(instant(run["created_at"]) <= native_began <= native_terminal <= checked_at)

    job = sole(row["jobs"], "jobs")
    fields(job, ("id", "run_id", "run_attempt", "head_branch", "head_sha", "status", "conclusion",
                 "name", "started_at", "completed_at", "steps"))
    job_id = identity(job["id"])
    for key, expected in (("run_id", run_id), ("run_attempt", 1), ("head_branch", "main"),
                          ("head_sha", source), ("status", "completed"), ("conclusion", conclusion),
                          ("name", "fixture")):
        exact(job, key, expected)
    began, ended = instant(job["started_at"]), instant(job["completed_at"])
    require(native_began <= began <= ended <= native_terminal)
    steps = job["steps"]
    require(type(steps) is list and 4 <= len(steps) <= 30)
    names = {}
    for step in steps:
        fields(step, ("name", "status", "conclusion"))
        name = step["name"]
        require(type(name) is str and 0 < len(name) <= 256 and name not in names)
        exact(step, "status", "completed")
        if operation == CANCEL:
            # Native cancellation differs from the old own-process exit:
            # the two active steps and explicit runner wait-all are cancelled.
            expected = ("cancelled" if name in (CANCEL_WRITER_STEP, CANCEL_WINDOW_STEP, WAIT_ALL_STEP)
                        else "skipped" if name in (OBSERVE_STEP, PRESERVE_STEP) else "success")
            fields(step, ("started_at", "completed_at"))
            require(began <= instant(step["started_at"]) <= instant(step["completed_at"]) <= ended)
        else:
            # Existing three sequences may predate the cancel-only steps.
            # If present, every named cancel-only step must be skipped.
            expected = "skipped" if name in CANCEL_STEPS else (conclusion if name == OBSERVE_STEP else "success")
        exact(step, "conclusion", expected)
        names[name] = len(names)
    require(all(key in names for key in (SOURCE_STEP, LOGIN_STEP, OBSERVE_STEP, PRESERVE_STEP)))
    present_cancel_steps = [name for name in CANCEL_STEPS if name in names]
    require(not present_cancel_steps or present_cancel_steps == list(CANCEL_STEPS))
    require(not present_cancel_steps or [names[name] for name in CANCEL_STEPS] == sorted(names[name] for name in CANCEL_STEPS))
    require(not present_cancel_steps or names[PRESERVE_STEP] < names[CANCEL_STEPS[0]])
    if operation == CANCEL:
        require(present_cancel_steps == list(CANCEL_STEPS) and WAIT_ALL_STEP in names
                and names[CANCEL_WINDOW_STEP] < names[WAIT_ALL_STEP])
        verify_cancel_job_envelope(steps)
    require(names[SOURCE_STEP] < names[LOGIN_STEP] < names[OBSERVE_STEP] < names[PRESERVE_STEP])
    exact(row, "exit86Count", 1 if operation == "abrupt-after-readback" else 0)

    artifact = sole(row["artifacts"], "artifacts")
    fields(artifact, ("id", "name", "size_in_bytes", "digest", "expired", "workflow_run",
                      "created_at", "updated_at", "expires_at"))
    artifact_id = identity(artifact["id"])
    exact(artifact, "name", f"edge-fixture-{run_id}-1")
    exact(artifact, "expired", False)
    born, changed, expires = (instant(artifact[key]) for key in ("created_at", "updated_at", "expires_at"))
    require(began <= born <= ended and born <= changed <= checked_at < expires)
    if operation == CANCEL:
        require(changed <= ended)
    assoc = artifact["workflow_run"]
    fields(assoc, ("id", "repository_id", "head_repository_id", "head_branch", "head_sha"))
    for key, expected in (("id", run_id), ("repository_id", repo_id), ("head_repository_id", repo_id),
                          ("head_branch", "main"), ("head_sha", source)):
        exact(assoc, key, expected)
    raw, digest = archive_receipt(artifact, row["archiveBase64"])
    log = row["nativeLogReceipt"]
    require(type(log) is str and 0 < len(log) <= MAX_RECEIPT and log.isascii()
            and "\r" not in log and "\n" not in log and raw == log.encode("ascii"))
    return run_id, job_id, artifact_id, native_began, native_terminal, raw, {
        "operation": operation, "run": run_id, "job": job_id, "artifact": artifact_id,
        "conclusion": conclusion, "archiveDigest": digest, "receiptSha256": sha256(raw).hexdigest(),
    }



def same_fields(observed, expected, names):
    fields(observed, names)
    fields(expected, names)
    for name in names:
        exact(observed, name, expected[name])


def verify_cancellation(details, origin, marker):
    """Verify supplied live-to-terminal custody and one normal cancellation receipt.

    Native metadata is independently acquired by the caller. A recorded
    whole-second remaining-time floor bounds, but is not an exact timestamp.
    This function neither authenticates the request nor grants action authority.
    """
    fields(details, ("live", "request"), closed=True)
    live, request = details["live"], details["request"]
    fields(live, ("run", "jobs", "artifacts", "remainingSecondsFloor"), closed=True)
    fields(request, ("run", "job", "artifact", "source", "repositoryId", "actorId", "workflowId",
                     "runAttempt", "httpStatus", "accepted", "force", "requestCount",
                     "startedUtc", "completedUtc", "remainingSecondsFloor"), closed=True)
    terminal_run = origin["run"]
    terminal_job = sole(origin["jobs"], "jobs")
    terminal_artifact = sole(origin["artifacts"], "artifacts")
    ready, expiry = instant(marker["boundaryReadyUtc"]), instant(marker["boundaryExpiresUtc"])
    exact(marker, "nativeCancellationPending", True)
    require(expiry - ready == timedelta(seconds=HOLD_SECONDS))
    remaining = live["remainingSecondsFloor"]
    require(type(remaining) is int and 60 <= remaining <= HOLD_SECONDS)
    latest_checked = expiry - timedelta(seconds=remaining)

    run = live["run"]
    same_fields(run, terminal_run, ("id", "head_branch", "head_sha", "path", "display_title", "event",
                                     "workflow_id", "run_attempt", "created_at", "run_started_at"))
    fields(run, ("status", "conclusion", "updated_at", "actor", "triggering_actor", "repository", "head_repository"))
    exact(run, "status", "in_progress")
    exact(run, "conclusion", None)
    require(instant(run["run_started_at"]) <= instant(run["updated_at"]) <= latest_checked)
    for key in ("actor", "triggering_actor"):
        same_fields(run[key], terminal_run[key], ("id",))
    for key in ("repository", "head_repository"):
        same_fields(run[key], terminal_run[key], ("id", "full_name"))

    job = sole(live["jobs"], "jobs")
    same_fields(job, terminal_job, ("id", "run_id", "run_attempt", "head_branch", "head_sha", "name", "started_at"))
    fields(job, ("status", "conclusion", "completed_at", "steps"))
    exact(job, "status", "in_progress")
    exact(job, "conclusion", None)
    exact(job, "completed_at", None)
    began, ended = instant(terminal_job["started_at"]), instant(terminal_job["completed_at"])
    require(began <= ready <= latest_checked)
    terminal_steps = {step["name"]: step for step in terminal_job["steps"]}
    live_steps = job["steps"]
    require(type(live_steps) is list and 1 <= len(live_steps) <= 30)
    actual_names = []
    for step in live_steps:
        fields(step, ("name", "number", "status", "conclusion", "started_at", "completed_at"))
        name = step["name"]
        require(type(name) is str and name in terminal_steps and name not in actual_names)
        exact(step, "number", terminal_steps[name]["number"])
        actual_names.append(name)
    # The native completion-only synthetic step can first appear at terminal.
    terminal_names = list(terminal_steps)
    require(actual_names == terminal_names or
            (terminal_names[-1] == "Complete job" and actual_names == terminal_names[:-1]))
    require(all(name in actual_names for name in (*CANCEL_STEPS, WAIT_ALL_STEP)))
    live_by_name = {step["name"]: step for step in live_steps}
    for name in actual_names:
        step, final = live_by_name[name], terminal_steps[name]
        if name in (CANCEL_WRITER_STEP, CANCEL_WINDOW_STEP):
            exact(step, "status", "in_progress")
            exact(step, "conclusion", None)
            exact(step, "completed_at", None)
            exact(step, "started_at", final["started_at"])
            require(began <= instant(step["started_at"]) <= latest_checked)
        elif terminal_names.index(name) > terminal_names.index(CANCEL_WINDOW_STEP):
            exact(step, "status", "pending")
            exact(step, "conclusion", None)
            exact(step, "started_at", None)
            exact(step, "completed_at", None)
        else:
            same_fields(step, final, ("status", "conclusion", "started_at", "completed_at"))
            require(instant(step["completed_at"]) <= latest_checked)

    artifact = sole(live["artifacts"], "artifacts")
    same_fields(artifact, terminal_artifact, ("id", "name", "size_in_bytes", "digest", "expired",
                                              "created_at", "updated_at", "expires_at"))
    fields(artifact, ("workflow_run",))
    same_fields(artifact["workflow_run"], terminal_artifact["workflow_run"],
                ("id", "repository_id", "head_repository_id", "head_branch", "head_sha"))
    writer, readiness = terminal_steps[CANCEL_WRITER_STEP], terminal_steps[CANCEL_READY_STEP]
    upload, hold, wait_all = (terminal_steps[name] for name in (CANCEL_ARTIFACT_STEP, CANCEL_WINDOW_STEP, WAIT_ALL_STEP))
    prior = began
    for _, name in NATIVE_CANCEL_JOB_STEPS[:6]:
        step = terminal_steps[name]
        require(prior <= instant(step["started_at"]))
        prior = instant(step["completed_at"])
    require(prior <= instant(writer["started_at"]) <= instant(readiness["started_at"])
            <= instant(readiness["completed_at"]))
    require(began <= instant(writer["started_at"]) <= ready
            <= instant(readiness["completed_at"]) <= instant(upload["started_at"])
            <= instant(artifact["created_at"]) <= instant(artifact["updated_at"])
            <= instant(upload["completed_at"]) <= instant(hold["started_at"]) <= latest_checked)

    for name, expected in (("run", terminal_run["id"]), ("job", terminal_job["id"]),
                           ("artifact", terminal_artifact["id"]), ("source", terminal_run["head_sha"]),
                           ("repositoryId", terminal_run["repository"]["id"]), ("actorId", terminal_run["actor"]["id"]),
                           ("workflowId", terminal_run["workflow_id"]), ("runAttempt", terminal_run["run_attempt"]),
                           ("httpStatus", 202), ("accepted", True), ("force", False), ("requestCount", 1)):
        exact(request, name, expected)
    started, completed = instant(request["startedUtc"]), instant(request["completedUtc"])
    request_floor = int((expiry - started).total_seconds())
    claimed = request["remainingSecondsFloor"]
    # The preceding guard's reported integer floor may differ by at most
    # one from the invocation-time floor; it is not a precise elapsed time.
    # Do not infer precise native subsecond ordering.
    require(type(claimed) is int and 60 <= request_floor <= claimed <= request_floor + 1
            and claimed <= remaining <= HOLD_SECONDS)
    require(latest_checked <= started <= completed <= ended < expiry
            and instant(terminal_run["updated_at"]) < expiry)
    native_second = started.replace(microsecond=0)
    require(native_second <= instant(hold["completed_at"]) <= instant(wait_all["started_at"])
            <= instant(wait_all["completed_at"]) <= ended
            and native_second <= instant(writer["completed_at"]) <= instant(wait_all["completed_at"]))
    prior = instant(wait_all["completed_at"])
    for _, name in NATIVE_CANCEL_JOB_STEPS[-3:]:
        step = terminal_steps[name]
        require(prior <= instant(step["started_at"]))
        prior = instant(step["completed_at"])
    require(prior <= ended)
    return {"boundaryReadyUtc": marker["boundaryReadyUtc"], "boundaryExpiresUtc": marker["boundaryExpiresUtc"],
            "suppliedLiveRemainingSecondsFloor": remaining, "suppliedRequestRemainingSecondsFloor": claimed,
            "requestStartedUtc": request["startedUtc"], "requestCompletedUtc": request["completedUtc"],
            "suppliedNormalCancellationRequestAccepted": True}


def verify_cancel_inspection(row):
    # The demonstrated same-source ordinary observer never launches the
    # cancellation-only writer. Native metadata gives that skipped
    # background row a completion time, but no start time.
    job = sole(row["jobs"], "jobs")
    steps = job["steps"]
    verify_cancel_job_envelope(steps)
    previous, ended = instant(job["started_at"]), instant(job["completed_at"])
    for step in steps:
        fields(step, ("started_at", "completed_at"))
        completed = instant(step["completed_at"])
        if step["name"] == CANCEL_WRITER_STEP:
            exact(step, "started_at", None)
            require(previous <= completed <= ended)
        else:
            require(previous <= instant(step["started_at"]) <= completed <= ended)
        previous = completed
    observed, preserved = steps[4], steps[5]
    artifact = sole(row["artifacts"], "artifacts")
    require(instant(observed["completed_at"]) <= instant(preserved["started_at"])
            <= instant(artifact["created_at"]) <= instant(artifact["updated_at"])
            <= instant(preserved["completed_at"]))


def verify_sequence(document, *, checked_at):
    """Validate the supplied evidence; independent source/native acquisition is required."""
    fields(document, ("sequence",))
    mode = document["sequence"]
    require(type(mode) is str and (mode in SEQUENCES or mode == NATIVE_CANCELLATION_SEQUENCE))
    cancellation = mode == NATIVE_CANCELLATION_SEQUENCE
    fields(document, ("schema", "source", "tree", "sourceCommit", "repositoryId", "expectedActorId", "sequence", "observations")
           + (("nativeCancellation",) if cancellation else ()), closed=True)
    exact(document, "schema", 1)
    require(type(checked_at) is datetime and checked_at.tzinfo is not None
            and checked_at.utcoffset() == timezone.utc.utcoffset(None))
    source, tree = source_hash(document["source"]), source_hash(document["tree"])
    commit = document["sourceCommit"]
    fields(commit, ("sha", "tree"))
    exact(commit, "sha", source)
    fields(commit["tree"], ("sha",))
    exact(commit["tree"], "sha", tree)
    repo_id, actor_id = identity(document["repositoryId"]), identity(document["expectedActorId"])
    ops = (CANCEL, "inspect") if cancellation else SEQUENCES[mode]
    rows = document["observations"]
    require(type(rows) is list and len(rows) == len(ops))
    ids, jobs, artifacts = set(), set(), set()
    retained = False
    previous_terminal = None
    origin = None
    evidence = []
    cancellation_evidence = None
    for index, (op, row) in enumerate(zip(ops, rows)):
        run, job, artifact, began, terminal, raw, receipt = verify_native(
            row, operation=op, source=source, repo_id=repo_id, actor_id=actor_id, checked_at=checked_at)
        require(run not in ids and job not in jobs and artifact not in artifacts)
        require(previous_terminal is None or previous_terminal <= began)
        ids.add(run)
        jobs.add(job)
        artifacts.add(artifact)
        previous_terminal = terminal
        if origin is None:
            origin = run
        value = Observation(op, str(origin), source, str(run), source).verify(raw)
        if index == 0 and (mode == "own-process-loss" or cancellation):
            exact(value, "conditionalCreate", "Accepted")
            exact(value, "exactFixtureReadback", True)
            exact(value, "terminalResult", False)
            exact(value, "cleanupRequested", False)
            if cancellation:
                cancellation_evidence = verify_cancellation(document["nativeCancellation"], row, value)
        elif index == 0:
            for key, expected in (("conditionalCreate", "Accepted"), ("exactFixtureReadback", True),
                                  ("conditionalDelete", "Accepted"), ("finalAbsent", True)):
                exact(value, key, expected)
            if mode == "planned-interruption":
                exact(value, "plannedInterruptionAfterReadback", True)
        elif mode == "own-process-loss" and index == 1:
            for key, expected in (("retainedFixtureVerified", True), ("conditionalDelete", "NotRequested"),
                                  ("reconciled", False), ("finalAbsent", False)):
                exact(value, key, expected)
            retained = True
        elif mode == "own-process-loss" and index == 2:
            for key, expected in (("retainedFixtureVerified", True), ("conditionalDelete", "Accepted"),
                                  ("reconciled", True), ("finalAbsent", True)):
                exact(value, key, expected)
        else:
            for key, expected in (("retainedFixtureVerified", False), ("conditionalDelete", "NotRequested"),
                                  ("reconciled", False), ("finalAbsent", True)):
                exact(value, key, expected)
            if cancellation:
                verify_cancel_inspection(row)
        evidence.append(receipt)
    result = {
        "schema": 1, "observation": "isolated-edge-handoff-storage-receipt-sequence",
        "sequence": mode, "source": source, "tree": tree, "originRun": origin, "observations": evidence,
        "suppliedNativeReceiptChainVerified": True, "nativeAcquisitionIndependentlyVerified": False,
        "receiptShowsControlledOwnProcessLoss": mode == "own-process-loss",
        "receiptShowsPlannedInterruption": mode == "planned-interruption",
        "separateRetainedBodyObservation": retained,
        "receiptShowsConditionalCurrentVersionDeleteAccepted": not cancellation,
        "receiptShowsSeparateFinalAbsence": True, "currentStorageStateVerified": False,
        "originalVersionContinuityVerified": False, "trueRunnerCancellationVerified": False,
        "deployedQABaselineVerified": False, "unrelatedResourceBaselineVerified": False,
        "providerOrApplicationRuntimeAcceptance": False, "overallIssueAccepted": False,
    }
    if cancellation:
        require(cancellation_evidence is not None)
        result["receiptShowsNativeRunnerCancellation"] = True
        result["nativeCancellationEvidence"] = cancellation_evidence
    return result


def reject_constant(_):
    raise ValueError("Non-finite JSON.")


def verify_bytes(raw, *, checked_at):
    try:
        require(type(raw) is bytes and 0 < len(raw) <= MAX_BUNDLE)
        document = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=reject_constant)
        return verify_sequence(document, checked_at=checked_at)
    except (UnicodeError, RecursionError, OverflowError, TypeError, KeyError, ValueError):
        raise ValueError("Fixture sequence evidence unconfirmed.") from None


def main():
    require(len(sys.argv) == 2)
    with open(sys.argv[1], "rb") as stream:
        raw = stream.read(MAX_BUNDLE + 1)
    print(compact(verify_bytes(raw, checked_at=datetime.now(timezone.utc))).decode("ascii"))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError):
        sys.exit("STOP - exact isolated fixture receipt sequence unconfirmed. No operation performed.")
