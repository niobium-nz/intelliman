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
from edge_handoff_store import Store, checksum, create, key, read_blob
from prepared_routing import require, unique
from prepared_route_plan import plan as current_plan, summary as plan_summary
from standby_candidate import publication
from stopped_routing_preparation import MAX, context, canonical, read_plan, verify_result

REPOSITORY = "niobium-nz/intelliman"
WORKFLOW_PATH = ".github/workflows/prepare-stopped-routing-revision.yml"
WORKFLOW_ID = 468299652
RECONCILE_REF = REPOSITORY + "/.github/workflows/reconcile-private-edge-handoff.yml@refs/heads/main"

# #220: only this original halted first attempt has a reviewed exception
# for readback after the catalog pin moved. These are public receipt hashes.
HALTED_RUN = "51952360826"
HALTED_SOURCE = "576d3373a7d42fe43a1f737abdc878306c37c1b5"
HALTED_PLAN = "4bf5ce6642dec711b41dbcfeeb0c75ebd769fbdacf5e0502b8bd2fa60baa4e66"
HALTED_JOURNAL = "883628357c1a35dfee48ef3be154cd5b381f8b708877fbe289029ea737a55fca"
HALTED_IMAGE = "docker.io/niobiumnz/intelliman@sha256:23768722901173c6f09b86daa223c6d11db2c88a3ec0c589e27c6c22da007a21"
HALTED_PUBLICATION = 51934250843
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


def validate_origin(metadata, prior_run):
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


def prior(metadata, plan_raw, journal_raw, stage, image, prior_run):
    """Validate the authenticated exact original run, plan and halted journal."""
    validate_origin(metadata, prior_run)
    plan = bounded_json(plan_raw)
    require(isinstance(plan.get("context"), dict))
    ctx = context(stage, plan["context"]["revision"], metadata["head_sha"], image, int(prior_run))
    require(canonical(plan["context"]) == canonical(ctx))
    reviewed = read_plan(plan_raw, digest(plan_raw), ctx)["results"]

    journal = bounded_json(journal_raw)
    require(canonical(journal) == journal_raw
            and set(journal) == {"schema", "context", "stages", "activation"}
            and type(journal["schema"]) is int and journal["schema"] == 3
            and canonical(journal["context"]) == canonical(ctx) and journal["activation"] is False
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


def checked_record(meta, plan, journal, stage, prior_run):
    if prior_run == HALTED_RUN:
        require(meta["head_sha"] == HALTED_SOURCE and digest(plan) == HALTED_PLAN
                and digest(journal) == HALTED_JOURNAL)
        image = HALTED_IMAGE
    else:
        image = publication(Path(__file__).with_name("catalog-release.json").read_bytes())["image"]
    return prior(meta, plan, journal, stage, image, prior_run)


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
            if response.status == 404 and code == "ContainerNotFound":
                return "StorageContainerMissing"
            try:
                raw = read_blob(response)
            except ValueError:
                return "StorageReadUnconfirmed"
            if raw is None:
                return "VerifiedAbsent"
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
    result = {"schema": 1, "environment": stage, "routingRevision": revision, "serverImage": image,
            "priorSource": ctx["source"], "priorRun": ctx["run"], "reconciliationRun": int(run),
            "planSha256": record["planSha256"], "journalSha256": record["journalSha256"],
            "handoffDigest": record["handoffDigest"], "profileCount": record["profileCount"],
            "currentProjectionVerified": checked, "observation": state,
            "privateHandoffVerified": state == "ExactPresent",
            "nativeStagingVerified": False, "readOnly": True, "activated": False}
    if ctx["run"] == int(HALTED_RUN):
        # An exact historical object cannot qualify the active release.
        result.update(schema=2, historicalPublicationRun=HALTED_PUBLICATION,
                      historicalHandoffVerified=state == "ExactPresent", privateHandoffVerified=False)
    return result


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


def workflow_context(env):
    require(env["GITHUB_REPOSITORY"] == REPOSITORY and env["GITHUB_REF"] == "refs/heads/main"
            and env["GITHUB_REF_PROTECTED"] == "true" and env["GITHUB_EVENT_NAME"] == "workflow_dispatch"
            and env["GITHUB_RUN_ATTEMPT"] == "1" and SHA.fullmatch(env["GITHUB_SHA"])
            and env["GITHUB_WORKFLOW_REF"] == RECONCILE_REF and env["GITHUB_WORKFLOW_SHA"] == env["GITHUB_SHA"])
    run, prior_run = env["GITHUB_RUN_ID"], env["PRIOR_RUN"]
    stage = env["STAGE"]
    require(isinstance(run, str) and NUMBER.fullmatch(run) and isinstance(prior_run, str)
            and NUMBER.fullmatch(prior_run) and run != prior_run and stage in ("TEST", "PROD"))
    return run, prior_run, stage


def main():
    env = os.environ
    run, prior_run, stage = workflow_context(env)
    temp = Path(env["RUNNER_TEMP"]).resolve(strict=True)
    files = temp / "edge-reconciliation"
    meta = bounded_json(one_file(files / "metadata", "run.json"))
    plan = one_file(files / "plan", "stopped-routing-plan.json")
    journal = one_file(files / "journal", "stopped-routing-preparation.json")
    record = checked_record(meta, plan, journal, stage, prior_run)
    require(env["PRIOR_EVIDENCE_SHA256"] == digest(canonical(record)))
    result = reconcile(record, run, quiet_load, storage)
    result["reconciliationSource"] = env["GITHUB_SHA"]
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

