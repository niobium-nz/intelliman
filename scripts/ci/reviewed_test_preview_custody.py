"""Fictional replay and write-ahead custody contracts, never execution.

This module consumes only supplied normalized metadata and bounded in-memory
ZIP fixtures. It has no GitHub/Azure/network/credential client, nor does it
establish inventory completeness, authenticate evidence, prove actual
stopped state or authorize any child dispatch. A separately reviewed native
adapter must prove each original run, historical code and receipt; expiry or
incomplete inventory is a hold, not absence.
"""
import hashlib
import io
import json
import re
import zipfile

from reviewed_test_preview_metadata import REPO_ID, WORKFLOW, positive_id, hash_bytes, rehearse as metadata_rehearse
from intent_native_metadata_smoke import repository, exact_id
from stopped_test_preview_intent import SHA, DIGEST, IMAGE, OPERATION, matches, canonical, unique
from hosted_operator_promotion import child_spec, checked_run as child_run, checked_job, exact_dispatch
import copy

# Exact current protected source lists these paths as sharing the TEST
# native services serialization group. Historical code must independently
# establish applicability. Unknown future paths or deployments hold.
SHARED = frozenset(".github/workflows/" + name + ".yml" for name in (
    "azure-test-activation", "azure-test-direct", "azure-test-services",
    "inspect-edge-handoff-foundation", "inspect-hosted-operator-prerequisites",
    "inspect-retention-readiness", "install-hosted-operator", "isolated-fixture-proof",
    "native-health-transition", "onboarding-operator-window", "prepare-stopped-routing-revision",
    "prepared-edge-handoff", "prepared-sender-standby", "preview-edge-handoff-foundation",
    "reconcile-private-edge-handoff", "test-catalog-smoke", "verify-prepared-routing",
))
PATHS = SHARED | {WORKFLOW}
LEGACY_PREVIEW_PATHS = {WORKFLOW, ".github/workflows/install-hosted-operator.yml"}
INSTALL_WORKFLOW_ID = 467796122
PREVIEW_RESULT_STEP = "Retain redacted stopped TEST preview receipt"
MAX_RUNS = 10000
MAX_RECEIPT = 8192
MAX_ARCHIVE = 32 * 1024
NO_WRITE = frozenset(("verified-no-dispatch", "verified-readonly-no-write", "verified-disjoint-scope"))
TERMINAL = frozenset(("success", "failure", "cancelled", "timed_out", "skipped",
                      "neutral", "action_required", "startup_failure", "stale"))
RUN_FIELDS = frozenset({"id", "workflow", "event", "source", "attempt", "latestAttempt", "status", "conclusion"})
PROOF_FIELDS = frozenset({"run", "workflow", "event", "source", "attempt", "terminalConclusion",
                         "classification", "receiptOrigin", "receiptSha256", "historicalCodeSha256",
                         "previewRequestSha256", "recordSha256", "image", "noRequestDeltaSha256"})


class Hold(ValueError):
    """Fixed sanitized stop for unresolved fictional custody."""


def require(ok):
    if not ok:
        raise Hold("Stopped TEST preview custody fixture unconfirmed.")


def id(value):
    # Normalize shared metadata-validation refusals at this boundary.
    try:
        return positive_id(value)
    except ValueError:
        raise Hold("Stopped TEST preview custody fixture unconfirmed.") from None


def checked_run(row):
    require(isinstance(row, dict) and set(row) == RUN_FIELDS)
    id(row["id"])
    require(row["workflow"] in PATHS and row["event"] in ("workflow_dispatch", "workflow_run", "push", "schedule")
            and matches(SHA, row["source"]) and type(row["attempt"]) is int
            and type(row["latestAttempt"]) is int and 0 < row["attempt"] <= row["latestAttempt"] <= MAX_RUNS
            and (row["attempt"] == row["latestAttempt"] or row["status"] == "completed")
            and row["status"] in ("queued", "in_progress", "waiting", "requested", "pending", "completed"))
    if row["status"] == "completed":
        require(row["conclusion"] in TERMINAL)
    else:
        require(row["conclusion"] is None)
    return row


def check_history(inventory, proofs, *, current_parent, current_source, request_sha, record_sha, image):
    """Complete fixture inventory and exact historical receipt classification.

    All prior relevant runs and every original/rerun attempt, direct children, direct/scheduled and shared
    concurrency scopes must be accounted for, regardless of request IDs or
    current release/source compatibility. The current exact parent alone
    is excluded. This read-only reconciliation lane permits explicitly
    unconfirmed *terminal legacy* evidence to remain open, never relabels it
    as resolved, and refuses ambiguous or compatible earlier preview
    requests. A real native adapter must authenticate inventory bounds,
    complete paging, workflow identities, origin and historical code, and
    separately verify actual each receipt classification; supplied proof
    claims alone do not establish any of those facts. The normalized totalCount
    counts all individual attempts, not the native raw workflow-run count;
    the future transport must first verify every native listing page and
    expand all attempts. A missing/deleted historical workflow cannot be
    inferred absent from the current workflow path list.
    """
    try:
        id(current_parent)
        require(matches(SHA, current_source) and matches(DIGEST, request_sha) and matches(DIGEST, record_sha)
                and matches(IMAGE, image))
        require(isinstance(inventory, dict) and set(inventory) == PATHS
                and isinstance(proofs, list) and len(proofs) <= MAX_RUNS)
        all_rows = {}
        for path, page in inventory.items():
            require(isinstance(page, dict) and set(page) == {"complete", "totalCount", "runs"}
                    and page["complete"] is True and type(page["totalCount"]) is int
                    and isinstance(page["runs"], list)
                    and 0 <= page["totalCount"] == len(page["runs"]) <= MAX_RUNS)
            for row in page["runs"]:
                row = checked_run(row)
                key = (row["id"], row["attempt"])
                require(row["workflow"] == path and key not in all_rows)
                all_rows[key] = row
                require(len(all_rows) <= MAX_RUNS)
        by_run = {}
        for row in all_rows.values():
            by_run.setdefault(row["id"], []).append(row)
        for attempts in by_run.values():
            # An API workflow listing exposes the latest attempt; reopen
            # all earlier attempts too. A later green rerun is never a
            # replacement for a potentially ambiguous original.
            first = attempts[0]
            require(len(attempts) == first["latestAttempt"]
                    and {x["attempt"] for x in attempts} == set(range(1, first["latestAttempt"]+1))
                    and all(x["latestAttempt"] == first["latestAttempt"]
                            and x["workflow"] == first["workflow"]
                            and x["event"] == first["event"]
                            and x["source"] == first["source"] for x in attempts))
        # Missing, modified or rerun current parent cannot prove this is
        # the intended original serialized operation.
        parent = all_rows.pop((current_parent, 1))
        require(parent == {"id": current_parent, "workflow": WORKFLOW, "event": "workflow_run",
                           "source": current_source, "attempt": 1, "latestAttempt": 1,
                           "status": "in_progress", "conclusion": None})
        ledger = {}
        unresolved = []
        # A single immutable source has a single catalog record and, where
        # applicable, one exact preview-request delta. Bind the known current
        # source up front and reject contradictions in *either* order. These
        # are consistency predicates over supplied normalized evidence, not
        # a substitute for authenticating historical Git objects/receipts.
        catalog_by_source = {current_source: (record_sha, image)}
        request_by_source = {current_source: request_sha}
        nonrequest_by_source = {}
        for proof in proofs:
            require(isinstance(proof, dict) and set(proof) == PROOF_FIELDS)
            rid = id(proof["run"])
            require(type(proof["attempt"]) is int and proof["attempt"] > 0)
            key = (rid, proof["attempt"])
            require(key not in ledger and key in all_rows)
            row = all_rows[key]
            # A currently queued/running prior parent or direct operation
            # competes for the same resource or pending native concurrency.
            require(row["status"] == "completed" and proof["workflow"] == row["workflow"]
                    and proof["event"] == row["event"] and proof["source"] == row["source"]
                    and type(proof["attempt"]) is int and proof["attempt"] == row["attempt"]
                    and proof["terminalConclusion"] == row["conclusion"]
                    and matches(DIGEST, proof["receiptSha256"])
                    and matches(DIGEST, proof["historicalCodeSha256"]))
            # This rehearsal deliberately refuses any missing/expired raw
            # native receipt. A future separately reviewed durable
            # reconciliation record may cover old native expiry; the
            # actual historical authenticity and current stop still need
            # independent proof.
            cls = proof["classification"]
            prior_request, prior_record, prior_image = proof["previewRequestSha256"], proof["recordSha256"], proof["image"]
            require((prior_request is None or matches(DIGEST, prior_request))
                    and ((prior_record is None and prior_image is None)
                         or (matches(DIGEST, prior_record) and matches(IMAGE, prior_image))))
            # Old terminal ambiguities may be explicitly observed as
            # reconciliation targets for a *read-only* preview. They
            # cannot be relabeled no-write/resolved, and an unresolved
            # earlier preview-intent parent/child cannot be duplicated.
            intent_parent = row["workflow"] == WORKFLOW and row["event"] == "workflow_run"
            source = row["source"]
            if cls == "verified-nonrequest-no-dispatch":
                # Ordinary trusted main CI completions will legitimately
                # no-op before any request, token, or mutation. A later
                # real adapter must independently authenticate the exact
                # historical source delta with no preview-request path,
                # terminal original (not rerun) no-dispatch run and
                # source code. Never fabricate a record or request hash.
                require(intent_parent and row["attempt"] == row["latestAttempt"] == 1
                        and row["conclusion"] == "success"
                        and prior_request is None and prior_record is None and prior_image is None
                        and matches(DIGEST, proof["noRequestDeltaSha256"])
                        and proof["receiptOrigin"] in ("native-nonrequest-delta-proof",
                                                       "separately-reviewed-durable-reconciliation")
                        # The current exact source includes this request;
                        # an earlier workflow_run at that identical source
                        # cannot have a different no-request path delta.
                        and source not in request_by_source)
                require(nonrequest_by_source.setdefault(source, proof["noRequestDeltaSha256"])
                        == proof["noRequestDeltaSha256"])
                ledger[key] = proof
                continue
            require(proof["noRequestDeltaSha256"] is None)
            # Only catalog parent/install and request-bearing claims describe
            # the checked catalog record. Other shared callers can report
            # different profiles (or no catalog record) at the same source.
            if (row["workflow"] in LEGACY_PREVIEW_PATHS or prior_request is not None) and prior_record is not None:
                pair = (prior_record, prior_image)
                require(catalog_by_source.setdefault(source, pair) == pair)
            if prior_request is not None:
                require(source not in nonrequest_by_source
                        and request_by_source.setdefault(source, prior_request) == prior_request)
            if intent_parent or prior_request is not None:
                require(matches(DIGEST, prior_request) and matches(DIGEST, prior_record) and matches(IMAGE, prior_image)
                        and row["attempt"] == 1
                        and cls in ("verified-no-dispatch", "verified-readonly-no-write"))
                # A fresh source or request ID must not bypass custody of
                # the same prior optional release. Reopen the exact earlier
                # receipt instead of issuing a compatible duplicate.
                require(prior_request != request_sha and prior_record != record_sha and prior_image != image)
            if cls == "historical-terminal-unresolved":
                require(not intent_parent and prior_request is None
                        and proof["receiptOrigin"] == "native-terminal-metadata-only")
                # The older legacy parent/install path could itself have
                # performed a preview. An unresolved terminal attempt need
                # not prevent read-only reconciliation of a different
                # exact release; uncertainty about the same record holds.
                if row["workflow"] in LEGACY_PREVIEW_PATHS:
                    require(matches(DIGEST, prior_record) and matches(IMAGE, prior_image)
                            and prior_record != record_sha and prior_image != image)
                unresolved.append({"run": row["id"], "attempt": row["attempt"],
                                   "source": row["source"], "workflow": row["workflow"]})
            else:
                require(proof["receiptOrigin"] in ("native-artifact-unexpired",
                                                    "separately-reviewed-durable-reconciliation")
                        and cls in NO_WRITE | {"verified-resolved-stopped"})
            ledger[key] = proof
        require(set(ledger) == set(all_rows))
        # No run list is made up from the reviewed PR request identity.
        # A newly minted intent, compatible release or fresh source cannot
        # turn an ambiguous old attempt into verified no-write. Actual
        # current stopped/leaseless state must come from the existing
        # no-write preview child (historical records alone are not enough).
        unresolved.sort(key=lambda x: (x["run"], x["attempt"]))
        fingerprint = hash_bytes(canonical({"inventory": inventory,
                    "requestSha256": request_sha, "recordSha256": record_sha, "image": image,
                    "proofs": sorted(proofs, key=lambda x: (x["run"], x["attempt"]))}))
        return {"schema": 1, "classification": "prior-operation-preview-custody-fixture-only",
                "historyShapeVerified": True, "historySha256": fingerprint,
                "historicalUnresolvedCount": len(unresolved), "historicalUnresolvedSha256": hash_bytes(canonical(unresolved)),
                "nativeHistoryVerified": False, "priorAttemptCustodyVerified": False,
                "installedStateVerified": False, "dispatchAuthorized": False}
    except (ValueError, TypeError, KeyError, AttributeError, RuntimeError, OSError, RecursionError, zipfile.BadZipFile):
        raise Hold("Stopped TEST preview custody fixture unconfirmed.") from None


ADMISSION_FIELDS = frozenset({"schema", "classification", "parentRun", "parentAttempt", "parentEvent",
                              "source", "pr", "review", "originCI", "ciArtifactId", "requestSha256", "recordSha256",
                              "image", "metadataProofSha256", "historySha256", "operation",
                              "targetEnvironment", "initialState", "historicalUnresolvedSha256", "dispatchAuthorized"})


def admission_bytes(value):
    """Bounded canonical *fixture* write-ahead record, never a grant."""
    require(isinstance(value, dict) and set(value) == ADMISSION_FIELDS
            and type(value["schema"]) is int and value["schema"] == 1
            and value["classification"] == "write-ahead-admission-fixture-only"
            and type(value["parentAttempt"]) is int and value["parentAttempt"] == 1
            and value["parentEvent"] == "workflow_run"
            and matches(SHA, value["source"]) and matches(IMAGE, value["image"])
            and all(matches(DIGEST, value[k]) for k in ("requestSha256", "recordSha256",
                     "metadataProofSha256", "historySha256", "historicalUnresolvedSha256"))
            and value["operation"] == OPERATION and value["targetEnvironment"] == "test"
            and value["initialState"] == "historical-terminal-inventory-fixture; fresh-read-only-preview-required"
            and value["dispatchAuthorized"] is False)
    for key in ("parentRun", "pr", "review", "originCI", "ciArtifactId"):
        id(value[key])
    require(value["parentRun"] != value["originCI"])
    raw = canonical(value)
    require(0 < len(raw) <= MAX_RECEIPT)
    return raw


def reopen_admission(raw, artifact, expected, *, uploaded_id, uploaded_archive_digest):
    """Check fictional native artifact origin, bytes and exact canonical intent."""
    try:
        want = admission_bytes(expected)
        require(isinstance(artifact, dict)
                and artifact.get("expired") is False and id(artifact["id"]) == id(uploaded_id)
                and uploaded_id != expected["ciArtifactId"]
                and artifact.get("name") == f"stopped-test-preview-admission-{expected['parentRun']}-1"
                and type(artifact.get("size_in_bytes")) is int and isinstance(raw, bytes)
                and 0 < len(raw) == artifact["size_in_bytes"] <= MAX_ARCHIVE
                and artifact["digest"] == uploaded_archive_digest == "sha256:" + hash_bytes(raw))
        origin = artifact["workflow_run"]
        require(id(origin["id"]) == expected["parentRun"]
                and type(origin["repository_id"]) is int and origin["repository_id"] == REPO_ID
                and type(origin["head_repository_id"]) is int and origin["head_repository_id"] == REPO_ID
                and origin["head_branch"] == "main" and origin["head_sha"] == expected["source"])
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entries = archive.infolist()
            require(len(entries) == 1 and entries[0].filename == "stopped-test-preview-admission.json"
                    and not entries[0].is_dir() and 0 < entries[0].file_size <= MAX_RECEIPT)
            with archive.open(entries[0]) as member:
                found = member.read(MAX_RECEIPT + 1)
            require(len(found) == entries[0].file_size and found == want)
            value = json.loads(found, object_pairs_hook=unique)
            require(admission_bytes(value) == want)
        return {"schema": 1, "classification": "write-ahead-custody-fixture-only",
                "artifactId": artifact["id"], "receiptSha256": hash_bytes(want),
                "archiveDigest": uploaded_archive_digest, "shapeVerified": True, "nativeCustodyVerified": False, "dispatchAuthorized": False}
    except (ValueError, TypeError, KeyError, AttributeError, RuntimeError, OSError,
            RecursionError, zipfile.BadZipFile):
        raise Hold("Stopped TEST preview custody fixture unconfirmed.") from None


PREVIEW_RESULT_FIELDS = frozenset({"schema", "classification", "repository", "childRun", "childAttempt",
    "childEvent", "source", "recordSha256", "image", "environment", "verifiedStopped", "replicas",
    "leasePresent", "requiresClientSecretSetup", "requiresNativeAuthSetup", "operatorPatchPrepared",
    "runtimeStarted", "activation"})


def preview_result_bytes(value):
    """Future redacted child result shape, intentionally a fixture only.

    A reviewed native preview child must independently establish the
    current stopped/zero/lease-absent plan before emitting an equivalent
    authenticated receipt. The present child emits a summary, not this
    artifact; mere source or stdout presence is not the native proof.
    """
    require(isinstance(value, dict) and set(value) == PREVIEW_RESULT_FIELDS
            and type(value["schema"]) is int and value["schema"] == 1
            and value["classification"] == "stopped-test-preview-result-fixture-only"
            and value["repository"] == "niobium-nz/intelliman" and id(value["childRun"])
            and type(value["childAttempt"]) is int and value["childAttempt"] == 1
            and value["childEvent"] == "workflow_dispatch" and matches(SHA, value["source"])
            and matches(DIGEST, value["recordSha256"]) and matches(IMAGE, value["image"])
            and value["environment"] == "TEST" and value["verifiedStopped"] is True
            and type(value["replicas"]) is int and value["replicas"] == 0
            and value["leasePresent"] is False
            and value["requiresClientSecretSetup"] is False and value["requiresNativeAuthSetup"] is False
            and type(value["operatorPatchPrepared"]) is bool and value["runtimeStarted"] is False
            and value["activation"] is False)
    raw = canonical(value)
    require(0 < len(raw) <= MAX_RECEIPT)
    return raw


def reopen_preview_result(raw, artifact, expected):
    want = preview_result_bytes(expected)
    child = id(expected["childRun"])
    require(isinstance(artifact, dict) and artifact.get("expired") is False and id(artifact["id"])
            and artifact.get("name") == f"stopped-test-preview-result-{child}-1"
            and type(artifact.get("size_in_bytes")) is int and isinstance(raw, bytes)
            and 0 < len(raw) == artifact["size_in_bytes"] <= MAX_ARCHIVE
            and artifact["digest"] == "sha256:" + hash_bytes(raw))
    origin = artifact["workflow_run"]
    require(id(origin["id"]) == child
            and type(origin["repository_id"]) is int and origin["repository_id"] == REPO_ID
            and type(origin["head_repository_id"]) is int and origin["head_repository_id"] == REPO_ID
            and origin["head_branch"] == "main" and origin["head_sha"] == expected["source"])
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        require(len(entries) == 1 and entries[0].filename == "stopped-test-preview-result.json"
                and not entries[0].is_dir() and 0 < entries[0].file_size <= MAX_RECEIPT)
        with archive.open(entries[0]) as member:
            found = member.read(MAX_RECEIPT+1)
        require(len(found) == entries[0].file_size and found == want)
        require(preview_result_bytes(json.loads(found, object_pairs_hook=unique)) == want)
    return hash_bytes(want)


def _check_preview_observation(evidence, *, source, child, current_parent, request_sha, record_sha, image,
                  before_inventory, before_proofs, after_inventory, after_proofs):
    """The claimed existing exact no-write preview is the first child.

    The present trusted child plan checks stopped/zero replicas and no
    operator lease tags. Its positive native job and exact summary model
    that proof here; this read-only lane ends at that child and has no
    next operation or mutating continuation. A later separate reviewed
    reconciliation and new operation lane would need independent current
    authority, exact stopped custody and preview-first gate. No parent
    Azure access or mutation is authorized by this fixture.
    """
    try:
        require(isinstance(evidence, dict) and set(evidence) == {"run", "jobs", "summary", "branch",
                    "result", "resultArtifacts", "resultArchive"} and matches(SHA, source) and matches(IMAGE,image))
        id(child)
        require(child != current_parent)
        branch = evidence["branch"]
        require(branch.get("name") == "main" and branch.get("protected") is True
                and branch["commit"]["sha"] == source)
        spec = child_spec("test-preview", source)
        # Future independently reviewed additive redacted producer step.
        # Its exact successful native job and artifact inventory must
        # exist before completion; current operational workflow does not
        # implement this step yet.
        spec["steps"] = (*spec["steps"], PREVIEW_RESULT_STEP)
        native_run = evidence["run"]
        require(repository(native_run.get("repository")) and repository(native_run.get("head_repository"))
                and exact_id(native_run.get("workflow_id"), INSTALL_WORKFLOW_ID))
        observed = child_run(native_run, child, source, spec)
        require(observed["status"] == "completed" and observed["conclusion"] == "success")
        job = checked_job(evidence["jobs"], child, source, spec)
        # The shared operational helper checks equality; this fixture also
        # rejects Python float/bool aliases of the selected original run ID
        # and attempt rather than accepting incoherent native metadata.
        job_rows = [r for r in evidence["jobs"]["jobs"] if r.get("name") == spec["job"]]
        require(evidence["jobs"]["total_count"] == 1 and len(job_rows) == 1
                and type(job_rows[0].get("run_id")) is int and type(job_rows[0].get("run_attempt")) is int)
        summary = evidence["summary"]
        require(isinstance(summary, dict) and set(summary) == {"environment", "requiresClientSecretSetup",
            "requiresNativeAuthSetup", "operatorPatchPrepared", "runtimeStarted", "activation"}
            and summary["environment"] == "TEST" and summary["requiresClientSecretSetup"] is False
            and summary["requiresNativeAuthSetup"] is False and type(summary["operatorPatchPrepared"]) is bool
            and summary["runtimeStarted"] is False and summary["activation"] is False)
        expected_result = {"schema": 1, "classification": "stopped-test-preview-result-fixture-only",
            "repository": "niobium-nz/intelliman", "childRun": child, "childAttempt": 1,
            "childEvent": "workflow_dispatch", "source": source, "recordSha256": record_sha,
            "image": image, "environment": "TEST", "verifiedStopped": True, "replicas": 0,
            "leasePresent": False, "requiresClientSecretSetup": False, "requiresNativeAuthSetup": False,
            "operatorPatchPrepared": summary["operatorPatchPrepared"], "runtimeStarted": False, "activation": False}
        require(preview_result_bytes(evidence["result"]) == preview_result_bytes(expected_result))
        result_artifact = select_unique_artifact(evidence["resultArtifacts"], f"stopped-test-preview-result-{child}-1")
        result_sha = reopen_preview_result(evidence["resultArchive"], result_artifact, expected_result)
        before = check_history(before_inventory, before_proofs, current_parent=current_parent,
                               current_source=source, request_sha=request_sha, record_sha=record_sha, image=image)
        # One exact returned and independently proved preview is the only
        # permissible inventory change. Another direct/parent/scheduled
        # run, changed existing context, reattempt or proof replacement is
        # a conflict. Never omit arbitrary caller-supplied child IDs.
        before_rows = {(r["id"], r["attempt"]): r for page in before_inventory.values() for r in page["runs"]}
        after_rows = {(r["id"], r["attempt"]): r for page in after_inventory.values() for r in page["runs"]}
        require((child, 1) not in before_rows)
        added = after_rows.pop((child, 1))
        require(added == {"id": child, "workflow": spec["path"], "event": "workflow_dispatch",
                           "source": source, "attempt": 1, "latestAttempt": 1,
                           "status": "completed", "conclusion": "success"} and before_rows == after_rows)
        before_ledger = {(r["run"], r["attempt"]): r for r in before_proofs}
        after_ledger = {(r["run"], r["attempt"]): r for r in after_proofs}
        require(len(after_ledger) == len(after_proofs))
        proof = after_ledger.pop((child, 1))
        require(set(proof) == PROOF_FIELDS and proof["classification"] == "verified-readonly-no-write" and before_ledger == after_ledger
                and proof["previewRequestSha256"] == request_sha and proof["recordSha256"] == record_sha
                and proof["image"] == image and proof["noRequestDeltaSha256"] is None
                and proof["run"] == child and proof["workflow"] == spec["path"]
                and proof["event"] == "workflow_dispatch" and proof["source"] == source
                and type(proof["attempt"]) is int and proof["attempt"] == 1
                and proof["terminalConclusion"] == "success" and proof["receiptOrigin"] == "native-artifact-unexpired"
                and proof["receiptSha256"] == result_sha and matches(DIGEST, proof["historicalCodeSha256"]))
        # Only after the actual exact child/receipt and full delta claim
        # have been verified do we exclude this current read-only child
        # for the reread of prior history. Never accept arbitrary skip IDs.
        reconciled = copy.deepcopy(after_inventory)
        page = reconciled[spec["path"]]
        require(page["totalCount"] == len(page["runs"]) and page["complete"] is True)
        page["runs"] = [row for row in page["runs"] if (row["id"], row["attempt"]) != (child, 1)]
        page["totalCount"] -= 1
        repeated = check_history(reconciled, list(after_ledger.values()), current_parent=current_parent,
                                 current_source=source, request_sha=request_sha, record_sha=record_sha, image=image)
        require(before == repeated)
        return {"schema": 1, "classification": "no-write-preview-observation-shape-only", "child": child,
                "job": job, "previewResultSha256": result_sha, "resultArtifactId": result_artifact["id"],
                "resultArchiveDigest": result_artifact["digest"], "historyBeforeSha256": before["historySha256"],
                "historyAfterSha256": hash_bytes(canonical({"prior": repeated["historySha256"], "child": added, "proof": proof})),
                "historicalUnresolvedCount": before["historicalUnresolvedCount"],
                "historicalUnresolvedSha256": before["historicalUnresolvedSha256"], "observationShapeVerified": True,
                "nativePreviewVerified": False, "installedStateVerified": False,
                "dispatchAuthorized": False}
    except (ValueError, TypeError, KeyError, AttributeError, RuntimeError, OSError, RecursionError, zipfile.BadZipFile):
        raise Hold("Stopped TEST preview custody fixture unconfirmed.") from None


def select_unique_artifact(page, name):
    # The native caller must establish actual complete paging and native
    # origin. A caller-picked artifact object alone is not an inventory.
    require(isinstance(page, dict) and type(page.get("total_count")) is int
            and isinstance(page.get("artifacts"), list)
            and 0 < page["total_count"] == len(page["artifacts"]) <= 100
            and all(isinstance(a, dict) for a in page["artifacts"]))
    rows = page["artifacts"]
    require(len({id(x["id"]) for x in rows}) == len(rows))
    exact = [x for x in rows if x.get("name") == name]
    require(len(exact) == 1)
    return exact[0]


def expected_admission(shape, raw_request, raw_pin, grant, metadata, before_inventory, before_proofs):
    """Derive, never accept caller-chosen, all canonical admission fields.

    The recomputed metadata and history predicates retain false authority
    flags. A future real adapter must independently authenticate their
    provenance and rerun them within the protected serialization boundary.
    """
    facts = metadata_rehearse(shape, raw_request, raw_pin, grant, metadata)
    before = check_history(before_inventory, before_proofs,
                           current_parent=facts["parentRun"], current_source=facts["source"],
                           request_sha=facts["requestSha256"], record_sha=facts["recordSha256"],
                           image=facts["image"])
    # GitHub run IDs identify one run, not one ID per workflow path. The
    # qualifying Verify run cannot also be a conflicting historical run.
    require(all(row["id"] != facts["originCI"] for page in before_inventory.values() for row in page["runs"]))
    value = {"schema": 1, "classification": "write-ahead-admission-fixture-only",
             "parentRun": facts["parentRun"], "parentAttempt": 1, "parentEvent": "workflow_run",
             "source": facts["source"], "pr": facts["pr"], "review": facts["review"], "originCI": facts["originCI"],
             "ciArtifactId": facts["ciArtifactId"], "requestSha256": facts["requestSha256"], "recordSha256": facts["recordSha256"], "image": facts["image"],
             "metadataProofSha256": facts["proofSha256"], "historySha256": before["historySha256"],
             "historicalUnresolvedSha256": before["historicalUnresolvedSha256"],
             "operation": OPERATION, "targetEnvironment": "test",
             "initialState": "historical-terminal-inventory-fixture; fresh-read-only-preview-required",
             "dispatchAuthorized": False}
    admission_bytes(value)
    return value


def exact_returned_preview(correlation, admission, receipt):
    # This is a fictional correlation claim, not a real POST or proof that
    # it occurred after the native artifact was durably retained. A future
    # reviewed runtime must independently establish that sequencing with
    # the actual native write-ahead custody and exact returned response.
    require(isinstance(correlation, dict) and set(correlation) == {
        "schema", "classification", "parentRun", "parentAttempt", "source", "requestSha256",
        "recordSha256", "image", "admissionArtifactId", "admissionReceiptSha256", "admissionArchiveDigest",
        "response", "dispatchAuthorized"})
    expected = {"schema": 1, "classification": "returned-preview-response-fixture-only",
                "parentRun": admission["parentRun"], "parentAttempt": 1, "source": admission["source"],
                "requestSha256": admission["requestSha256"], "recordSha256": admission["recordSha256"],
                "image": admission["image"], "admissionArtifactId": receipt["artifactId"],
                "admissionReceiptSha256": receipt["receiptSha256"], "admissionArchiveDigest": receipt["archiveDigest"],
                "response": correlation["response"], "dispatchAuthorized": False}
    require(canonical(correlation) == canonical(expected))
    child = id(exact_dispatch(correlation["response"]))
    require(child != admission["parentRun"] and child != admission["originCI"])
    return child


def check_preview(evidence, *, shape, raw_request, raw_pin, grant, metadata,
                  before_inventory, before_proofs, admission_archive, admission_artifacts,
                  uploaded_id, uploaded_archive_digest, returned_child, after_inventory, after_proofs):
    """Integrated fictional admission→write-ahead→singular preview proof.

    No positive final fixture completion without recomputing the exact
    local metadata history, retaining/reopening the unique bounded native
    artifact, tying its bytes/ID/digest and exact typed response to the
    sole preview child, and checking the unique preview result producer.
    Missing or uncertain response is a hold, never select a convenient
    observed child. No actual transport, authority or POST occurs here.
    """
    try:
        value = expected_admission(shape, raw_request, raw_pin, grant, metadata, before_inventory, before_proofs)
        selected = select_unique_artifact(admission_artifacts, f"stopped-test-preview-admission-{value['parentRun']}-1")
        receipt = reopen_admission(admission_archive, selected, value,
                                   uploaded_id=uploaded_id, uploaded_archive_digest=uploaded_archive_digest)
        child = exact_returned_preview(returned_child, value, receipt)
        observation = _check_preview_observation(evidence, source=value["source"], child=child,
                      current_parent=value["parentRun"], request_sha=value["requestSha256"],
                      record_sha=value["recordSha256"], image=value["image"],
                      before_inventory=before_inventory, before_proofs=before_proofs,
                      after_inventory=after_inventory, after_proofs=after_proofs)
        require(observation["historyBeforeSha256"] == value["historySha256"]
                and observation["historicalUnresolvedSha256"] == value["historicalUnresolvedSha256"]
                # Separate origin CI, parent admission and result child
                # must not share a single globally assigned artifact ID.
                and len({value["ciArtifactId"], receipt["artifactId"], observation["resultArtifactId"]}) == 3)
        fingerprint = hash_bytes(canonical({"admission": value, "admissionReceipt": receipt,
                                            "returnedChild": returned_child, "observation": observation}))
        return {"schema": 1, "classification": "no-write-preview-fixture-only",
                "fixtureShapeVerified": True, "proofSha256": fingerprint,
                "ciArtifactId": value["ciArtifactId"], "admissionArtifactId": receipt["artifactId"],
                "admissionReceiptSha256": receipt["receiptSha256"],
                "admissionArchiveDigest": receipt["archiveDigest"], "child": child, "job": observation["job"],
                "previewResultSha256": observation["previewResultSha256"], "resultArtifactId": observation["resultArtifactId"],
                "resultArchiveDigest": observation["resultArchiveDigest"], "historyBeforeSha256": observation["historyBeforeSha256"],
                "historyAfterSha256": observation["historyAfterSha256"],
                "historicalUnresolvedCount": observation["historicalUnresolvedCount"],
                "historicalUnresolvedSha256": observation["historicalUnresolvedSha256"],
                "nativeTransportVerified": False, "operationAuthorityVerified": False,
                "nativeCustodyVerified": False, "nativePreviewVerified": False,
                "installedStateVerified": False, "dispatchAuthorized": False}
    except (ValueError, TypeError, KeyError, AttributeError, RuntimeError, OSError, RecursionError, zipfile.BadZipFile):
        raise Hold("Stopped TEST preview custody fixture unconfirmed.") from None
