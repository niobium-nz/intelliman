"""Offline, bounded #178 receipt-chain verification; never obtains authority.

The caller independently acquires current native run/job/artifact metadata,
the exact archive bytes and the single projected native log receipt. This
module verifies consistency with the trusted reviewed source and expected
sequence. It neither authenticates acquisition nor observes current storage.
"""
import base64
import binascii
from datetime import datetime, timezone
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
from native_edge_fixture_cancel import CANCEL_STEPS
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
SOURCE_STEP = "Confirm trusted exact source"
LOGIN_STEP = "Run azure/login@a641126d1b8aa4d1fa005f4f92df94a3a4c4c906"
OBSERVE_STEP = "Prove or reconcile the isolated synthetic fixture"
PRESERVE_STEP = "Preserve the redacted TEST observation"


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


def verify_native(row, *, operation, source, repo_id, actor_id, checked_at):
    fields(row, ("run", "jobs", "artifacts", "archiveBase64", "nativeLogReceipt", "exit86Count"), closed=True)
    run = row["run"]
    fields(run, ("id", "head_branch", "head_sha", "path", "display_title", "event", "status", "conclusion",
                 "workflow_id", "run_attempt", "actor", "triggering_actor", "repository", "head_repository",
                 "created_at", "run_started_at", "updated_at"))
    run_id = identity(run["id"])
    conclusion = "failure" if operation == "abrupt-after-readback" else "success"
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


def verify_sequence(document, *, checked_at):
    """Validate the supplied evidence; independent source/native acquisition is required."""
    fields(document, ("schema", "source", "tree", "sourceCommit", "repositoryId", "expectedActorId", "sequence", "observations"),
           closed=True)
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
    mode = document["sequence"]
    require(type(mode) is str and mode in SEQUENCES)
    ops = SEQUENCES[mode]
    rows = document["observations"]
    require(type(rows) is list and len(rows) == len(ops))
    ids, jobs, artifacts = set(), set(), set()
    retained = False
    previous_terminal = None
    origin = None
    evidence = []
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
        if index == 0 and mode == "own-process-loss":
            exact(value, "conditionalCreate", "Accepted")
            exact(value, "exactFixtureReadback", True)
            exact(value, "terminalResult", False)
            exact(value, "cleanupRequested", False)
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
        evidence.append(receipt)
    return {
        "schema": 1, "observation": "isolated-edge-handoff-storage-receipt-sequence",
        "sequence": mode, "source": source, "tree": tree, "originRun": origin, "observations": evidence,
        "suppliedNativeReceiptChainVerified": True, "nativeAcquisitionIndependentlyVerified": False,
        "receiptShowsControlledOwnProcessLoss": mode == "own-process-loss",
        "receiptShowsPlannedInterruption": mode == "planned-interruption",
        "separateRetainedBodyObservation": retained,
        "receiptShowsConditionalCurrentVersionDeleteAccepted": True,
        "receiptShowsSeparateFinalAbsence": True, "currentStorageStateVerified": False,
        "originalVersionContinuityVerified": False, "trueRunnerCancellationVerified": False,
        "deployedQABaselineVerified": False, "unrelatedResourceBaselineVerified": False,
        "providerOrApplicationRuntimeAcceptance": False, "overallIssueAccepted": False,
    }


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
