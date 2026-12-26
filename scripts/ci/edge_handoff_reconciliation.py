"""Reconcile a halted *private Edge handoff only* from its immutable journal.

No stage_bundle, create_once, deployment or native mutation is permitted. The
protected workflow authenticates the exact original GitHub run and retrieves
the two fixed aggregate artifacts. The same existing environment then uses its
storage-audience identity for the current prepared catalog and one bounded
Blob GET only. Return finite aggregate status; never disclose private bytes,
credential values, native error body or raw scope identifiers.
"""
from contextlib import redirect_stdout
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import stat
import sys

import azure_test as azure
from azure_prepared_routing import load
from edge_handoff_store import MAX_BUNDLE, Store, checksum, create, key
from prepared_routing import require, unique
from prepared_route_plan import plan as current_plan, summary as plan_summary
from standby_candidate import publication
from stopped_routing_preparation import MAX, context, canonical, read_plan, verify_result

REPOSITORY = "niobium-nz/intelliman"
WORKFLOW_PATH = ".github/workflows/prepare-stopped-routing-revision.yml"
WORKFLOW_ID = 468299652
NUMBER = re.compile(r"[1-9][0-9]{0,17}")
SHA = re.compile(r"[a-f0-9]{40}")
OBSERVATIONS = ("ExactPresent", "VerifiedAbsent", "Different", "StorageAccessDenied",
                "StorageContainerMissing", "StorageReadUnconfirmed", "CatalogAccessDenied",
                "CatalogBindingUnconfirmed", "CurrentProjectionChanged", "StorageIdentityUnconfirmed")


def bounded_json(raw):
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX)
    value = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(value, dict))
    return value


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def prior(metadata, plan_raw, journal_raw, stage, image, prior_run):
    """Validate the authenticated exact original run, plan and halted journal."""
    require(isinstance(prior_run, str) and NUMBER.fullmatch(prior_run))
    require(isinstance(metadata, dict) and set(metadata) == {
        "id", "run_attempt", "event", "head_branch", "head_sha", "status",
        "conclusion", "path", "workflow_id", "repository", "head_repository"}
        and type(metadata["id"]) is int and metadata["id"] == int(prior_run)
        and type(metadata["run_attempt"]) is int and metadata["run_attempt"] == 1
        and metadata["event"] == "workflow_dispatch" and metadata["head_branch"] == "main"
        and metadata["status"] == "completed" and metadata["conclusion"] == "failure"
        and metadata["path"] == WORKFLOW_PATH and type(metadata["workflow_id"]) is int
        and metadata["workflow_id"] == WORKFLOW_ID
        and metadata["repository"] == REPOSITORY and metadata["head_repository"] == REPOSITORY
        and isinstance(metadata["head_sha"], str) and SHA.fullmatch(metadata["head_sha"]))
    plan = bounded_json(plan_raw)
    require(isinstance(plan.get("context"), dict))
    ctx = context(stage, plan["context"]["revision"], metadata["head_sha"], image, int(prior_run))
    reviewed = read_plan(plan_raw, digest(plan_raw), ctx)["results"]

    journal = bounded_json(journal_raw)
    require(canonical(journal) == journal_raw
            and set(journal) == {"schema", "context", "stages", "activation"}
            and type(journal["schema"]) is int and journal["schema"] == 3
            and journal["context"] == ctx and journal["activation"] is False
            and isinstance(journal["stages"], list) and len(journal["stages"]) == 2)
    sender_row, edge_intent = journal["stages"]
    require(isinstance(sender_row, dict) and set(sender_row) == {"stage", "status", "receipt"}
            and sender_row["stage"] == "sender-install" and sender_row["status"] == "verified"
            and edge_intent == {"stage": "edge-stage", "status": "intent"})
    sender = verify_result("sender-install", sender_row["receipt"], ctx)
    for name in ("destinationCount", "sourceProfiles", "optionalPreprocessQueue", "change",
                 "currentModel", "currentFingerprint"):
        require(sender[name] == reviewed["sender-preview"][name])
    edge = reviewed["edge-preview"]
    return {"context": ctx, "handoffDigest": edge["handoffDigest"], "profileCount": edge["profileCount"],
            "verifiedPlan": reviewed["verify"], "planSha256": digest(plan_raw), "journalSha256": digest(journal_raw)}


def observe(store, stage, revision, image, expected):
    """Fixed-path, authenticated, bounded GET. No data-plane mutation."""
    require(store.stage == stage and store.host == "intellimanstd" + stage.lower() + ".blob.core.windows.net")
    path = key(stage, revision, image)
    checksum(expected)
    connection = None
    try:
        connection = store.connect(store.host, timeout=30)
        connection.request("GET", path, headers=store.headers())
        with connection.getresponse() as response:
            code = response.getheader("x-ms-error-code")
            if type(response.status) is not int:
                return "StorageReadUnconfirmed"
            if response.status in (401, 403):
                return "StorageAccessDenied"
            if response.status == 404 and code == "BlobNotFound":
                return "VerifiedAbsent"
            if response.status == 404 and code == "ContainerNotFound":
                return "StorageContainerMissing"
            if response.status != 200 or code is not None or response.getheader("Content-Range") is not None:
                return "StorageReadUnconfirmed"
            raw = response.read(MAX_BUNDLE + 1)
            length = response.getheader("Content-Length")
            if (not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_BUNDLE
                    or length is not None and (not isinstance(length, str)
                       or not re.fullmatch(r"[0-9]{1,7}", length) or int(length) != len(raw))):
                return "StorageReadUnconfirmed"
            # Byte-for-byte comparison of immutable (already validated) body;
            # differing/unfamiliar content is held, never overwritten or emitted.
            return "ExactPresent" if raw == expected else "Different"
    except (OSError, http.client.HTTPException):
        return "StorageReadUnconfirmed"
    finally:
        if connection is not None:
            try:
                connection.close()
            except (OSError, http.client.HTTPException):
                pass


def reconcile(record, run, loader, get_store):
    require(isinstance(run, str) and NUMBER.fullmatch(run) and int(run) != record["context"]["run"])
    ctx = record["context"]
    stage, revision, image = (ctx[key] for key in ("environment", "revision", "image"))
    checked = False
    try:
        verified = loader(stage, revision)
        expected = create(verified, image)
        actual_plan = plan_summary(current_plan(verified))
    except PermissionError:
        state = "CatalogAccessDenied"
    except (ValueError, KeyError, TypeError, AttributeError, RuntimeError, OSError, http.client.HTTPException):
        state = "CatalogBindingUnconfirmed"
    else:
        # Current private projection must exactly match the already approved
        # plan; an owner edit cannot create a new target under stale intent.
        if (checksum(expected) != record["handoffDigest"] or actual_plan != record["verifiedPlan"]
                or actual_plan["edgeProfiles"] != record["profileCount"]):
            state = "CurrentProjectionChanged"
        else:
            checked = True
            try:
                store = get_store(stage)
            except (ValueError, KeyError, TypeError, RuntimeError, OSError, http.client.HTTPException):
                state = "StorageIdentityUnconfirmed"
            else:
                state = observe(store, stage, revision, image, expected)
    require(state in OBSERVATIONS)
    return {"schema": 1, "environment": stage, "routingRevision": revision, "serverImage": image,
            "priorSource": ctx["source"], "priorRun": ctx["run"], "reconciliationRun": int(run),
            "planSha256": record["planSha256"], "journalSha256": record["journalSha256"],
            "handoffDigest": record["handoffDigest"], "profileCount": record["profileCount"],
            "currentProjectionVerified": checked, "observation": state,
            "privateHandoffVerified": state == "ExactPresent",
            "nativeStagingVerified": False, "readOnly": True, "activated": False}


def one_file(root, name):
    root = Path(root)
    require(root.is_absolute() and root.resolve(strict=True) == root and root.is_dir()
            and sorted(item.name for item in root.iterdir()) == [name])
    path = root / name
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= MAX)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
        current = os.fstat(source.fileno())
        require(stat.S_ISREG(current.st_mode) and current.st_nlink == 1
                and (current.st_dev, current.st_ino, current.st_size) == (info.st_dev, info.st_ino, info.st_size))
        raw = source.read(MAX + 1)
    require(len(raw) == info.st_size)
    return raw


def quiet_load(stage, revision):
    # Existing scope guard emits a fixed human confirmation to stdout in
    # TEST. Suppress that diagnostic at its source boundary; never redirect
    # raw native output into a public log or the structured receipt.
    with open(os.devnull, "w", encoding="utf-8") as sink, redirect_stdout(sink):
        return load(stage, revision)


def storage(stage):
    # load() has already verified the same environment/tenant/subscription
    # boundary before requesting a data-plane token. Never export it.
    token = azure.az("account", "get-access-token", "--resource", "https://storage.azure.com/",
                     "--subscription", os.environ["EXPECTED_SUBSCRIPTION"], "--query", "accessToken")
    return Store(stage, token)


def main():
    env = os.environ
    require(env["GITHUB_REPOSITORY"] == REPOSITORY and env["GITHUB_REF"] == "refs/heads/main"
            and env["GITHUB_REF_PROTECTED"] == "true" and env["GITHUB_EVENT_NAME"] == "workflow_dispatch"
            and env["GITHUB_RUN_ATTEMPT"] == "1")
    run, prior_run = env["GITHUB_RUN_ID"], env["PRIOR_RUN"]
    stage = env["STAGE"]
    require(isinstance(run, str) and NUMBER.fullmatch(run) and isinstance(prior_run, str)
            and NUMBER.fullmatch(prior_run) and run != prior_run and stage in ("TEST", "PROD"))
    temp = Path(env["RUNNER_TEMP"]).resolve(strict=True)
    files = temp / "edge-reconciliation"
    meta = bounded_json(one_file(files / "metadata", "run.json"))
    plan = one_file(files / "plan", "stopped-routing-plan.json")
    journal = one_file(files / "journal", "stopped-routing-preparation.json")
    pin = publication(Path(__file__).with_name("catalog-release.json").read_bytes())
    record = prior(meta, plan, journal, stage, pin["image"], prior_run)
    result = reconcile(record, run, quiet_load, storage)
    result["reconciliationSource"] = env["GITHUB_SHA"]
    require(SHA.fullmatch(result["reconciliationSource"]))
    # Produce exactly one bounded canonical receipt, only after complete
    # prior evidence validation and a finite observation. Do not precreate
    # an empty artifact on an earlier failure or use mixed process stdout.
    raw = canonical(result)
    path = temp / "edge-reconciliation-result.json"
    require(not path.exists() and not path.is_symlink())
    with path.open("xb") as output:
        output.write(raw)
        output.flush()
        os.fsync(output.fileno())
    require(path.read_bytes() == raw)
    with open(env["GITHUB_OUTPUT"], "a", encoding="ascii") as output:
        output.write("receiptWritten=true\n")
    with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
        stream.write("\n~~~json\n" + raw.decode("utf-8") + "~~~\n")
    # Preserve honest diagnostic results even when absent/unavailable; only
    # a positively exact private handoff can qualify the operation.
    if result["observation"] != "ExactPresent":
        sys.exit("STOP - private Edge handoff not positively verified: " + result["observation"])


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, AttributeError, RuntimeError, OSError, http.client.HTTPException):
        sys.exit("STOP - exact original preparation custody or read-only reconciliation context unconfirmed; no write.")

