"""Fictional complete history, ambiguous attempts and write-ahead receipt tests."""
import copy
import io
import json
import unittest
import zipfile

import reviewed_test_preview_custody as s
from hosted_operator_promotion import child_spec

SOURCE, OLD = "a"*40, "b"*40
CURRENT, CHILD, ORDINARY = 200, 201, 100
REQUEST_SHA, RECORD_SHA, OLD_RECORD = "3"*64, "4"*64, "8"*64
IMAGE = "docker.io/niobiumnz/intelliman@sha256:"+"5"*64
INSTALL = ".github/workflows/install-hosted-operator.yml"
WINDOW = ".github/workflows/onboarding-operator-window.yml"
REPO = {"full_name": "niobium-nz/intelliman", "id": s.REPO_ID}


def row(rid, workflow, event, source=OLD, status="completed", conclusion="success", attempt=1, latest=1):
    return {"id": rid, "workflow": workflow, "event": event, "source": source,
            "attempt": attempt, "latestAttempt": latest, "status": status, "conclusion": conclusion}


def proof(r, cls="verified-resolved-stopped", origin="native-artifact-unexpired", request=None, record=OLD_RECORD):
    return {"run": r["id"], "workflow": r["workflow"], "event": r["event"],
            "source": r["source"], "attempt": r["attempt"], "terminalConclusion": r["conclusion"],
            "classification": cls, "receiptOrigin": origin, "receiptSha256": "1"*64,
            "historicalCodeSha256": "2"*64, "previewRequestSha256": request, "recordSha256": record}


def add(inventory, r):
    page = inventory[r["workflow"]]
    page["runs"].append(r)
    page["totalCount"] += 1


def fixture():
    inventory = {path: {"complete": True, "totalCount": 0, "runs": []} for path in s.PATHS}
    add(inventory, row(CURRENT, s.WORKFLOW, "workflow_run", SOURCE, "in_progress", None))
    a = row(ORDINARY, s.WORKFLOW, "workflow_dispatch")
    b = row(ORDINARY+1, INSTALL, "workflow_dispatch")
    c = row(ORDINARY+2, WINDOW, "schedule")
    for r in (a, b, c): add(inventory, r)
    return inventory, [proof(a), proof(b), proof(c, "verified-readonly-no-write")]


def current_history(inv, proofs):
    return s.check_history(inv, proofs, current_parent=CURRENT, current_source=SOURCE,
                           request_sha=REQUEST_SHA, record_sha=RECORD_SHA)


def admission():
    return {"schema": 1, "classification": "write-ahead-admission-fixture-only",
            "parentRun": CURRENT, "parentAttempt": 1, "parentEvent": "workflow_run",
            "source": SOURCE, "pr": 49, "review": 60, "originCI": 190,
            "requestSha256": REQUEST_SHA, "recordSha256": RECORD_SHA, "image": IMAGE,
            "metadataProofSha256": "6"*64, "historySha256": "7"*64,
            "operation": s.OPERATION, "targetEnvironment": "test",
            "historicalUnresolvedSha256": "8"*64,
            "initialState": "historical-terminal-inventory-fixture; fresh-read-only-preview-required",
            "dispatchAuthorized": False}


def archive(value, name="stopped-test-preview-admission.json", extra=False):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as f:
        f.writestr(name, s.admission_bytes(value))
        if extra: f.writestr("other", b"unexpected")
    raw = stream.getvalue()
    artifact = {"id": 300, "name": f"stopped-test-preview-admission-{CURRENT}-1",
        "expired": False, "size_in_bytes": len(raw), "digest": "sha256:"+s.hash_bytes(raw),
        "workflow_run": {"id": CURRENT, "repository_id": s.REPO_ID,
                         "head_repository_id": s.REPO_ID, "head_branch": "main", "head_sha": SOURCE}}
    return raw, artifact


def preview():
    before, prior = fixture()
    after, next_proofs = copy.deepcopy(before), copy.deepcopy(prior)
    r = row(CHILD, INSTALL, "workflow_dispatch", SOURCE)
    add(after, r)
    child_proof = proof(r, "verified-readonly-no-write", request=REQUEST_SHA, record=RECORD_SHA)
    next_proofs.append(child_proof)
    spec = child_spec("test-preview", SOURCE)
    evidence = {"run": {"repository": REPO, "head_repository": REPO, "id": CHILD,
        "head_branch": "main", "head_sha": SOURCE, "path": spec["path"], "workflow_id": s.INSTALL_WORKFLOW_ID, "event": "workflow_dispatch",
        "run_attempt": 1, "display_title": spec["title"], "status": "completed", "conclusion": "success"},
        "jobs": {"total_count": 1, "jobs": [{"id": 202, "name": spec["job"], "head_sha": SOURCE,
          "run_id": CHILD, "run_attempt": 1, "status": "completed", "conclusion": "success",
          "steps": [{"name": n, "conclusion": "success"} for n in spec["steps"]]}]},
        "summary": {"environment": "TEST", "requiresClientSecretSetup": False,
                    "requiresNativeAuthSetup": False, "operatorPatchPrepared": True,
                    "runtimeStarted": False, "activation": False},
        "branch": {"name": "main", "protected": True, "commit": {"sha": SOURCE}}}
    result = {"schema": 1, "classification": "stopped-test-preview-result-fixture-only",
              "repository": "niobium-nz/intelliman", "childRun": CHILD, "childAttempt": 1,
              "childEvent": "workflow_dispatch", "source": SOURCE, "recordSha256": RECORD_SHA,
              "image": IMAGE, "environment": "TEST", "verifiedStopped": True, "replicas": 0,
              "leasePresent": False, "requiresClientSecretSetup": False, "requiresNativeAuthSetup": False,
              "operatorPatchPrepared": True, "runtimeStarted": False, "activation": False}
    result_raw = s.preview_result_bytes(result)
    out = io.BytesIO()
    with zipfile.ZipFile(out,"w") as f:
        f.writestr("stopped-test-preview-result.json",result_raw)
    result_zip = out.getvalue()
    artifact = {"id": 302, "name": f"stopped-test-preview-result-{CHILD}-1", "expired": False,
                "size_in_bytes": len(result_zip), "digest": "sha256:"+s.hash_bytes(result_zip),
                "workflow_run": {"id": CHILD, "repository_id": s.REPO_ID,
                    "head_repository_id": s.REPO_ID, "head_sha": SOURCE, "head_branch": "main"}}
    child_proof["receiptSha256"] = s.hash_bytes(result_raw)
    evidence.update(result=result, resultArtifact=artifact, resultArchive=result_zip)
    return evidence, before, prior, after, next_proofs


def preview_check(args):
    return s.check_preview(args[0], source=SOURCE, child=CHILD, current_parent=CURRENT,
                           request_sha=REQUEST_SHA, record_sha=RECORD_SHA, image=IMAGE,
                           before_inventory=args[1], before_proofs=args[2],
                           after_inventory=args[3], after_proofs=args[4])


class Custody(unittest.TestCase):
    def refused(self, func, *a, **kw):
        with self.assertRaisesRegex(s.Hold, r"^Stopped TEST preview custody fixture unconfirmed\.$"):
            func(*a, **kw)

    def test_history_is_fictional_only(self):
        inv, proofs = fixture()
        result = current_history(inv, proofs)
        self.assertTrue(result["historyShapeVerified"])
        self.assertEqual(result["historicalUnresolvedCount"], 0)
        for key in ("nativeHistoryVerified", "priorAttemptCustodyVerified", "installedStateVerified", "dispatchAuthorized"):
            self.assertIs(result[key], False)

    def test_complete_path_inventory_and_pagination_claim_required(self):
        for change in (lambda i: i.pop(WINDOW), lambda i: i[WINDOW].update(complete=False),
                       lambda i: i[WINDOW].update(totalCount=99), lambda i: i[WINDOW].update(totalCount=True),
                       lambda i: i.update({"unknown-workflow": {"complete": True, "totalCount": 0, "runs": []}})):
            inv, proofs = fixture()
            change(inv)
            self.refused(current_history, inv, proofs)

    def test_unknown_or_active_old_attempt_across_any_profile_holds(self):
        for typ in ("active", "unknown", "expired", "missing", "mismatched-source", "changed-attempt", "same-parent"):
            inv, proofs = fixture()
            if typ == "active":
                add(inv, row(999, WINDOW, "schedule", OLD, "queued", None))
            elif typ == "unknown": proofs[0]["classification"] = "unknown"
            elif typ == "expired": proofs[0]["receiptOrigin"] = "expired"
            elif typ == "missing": proofs.pop()
            elif typ == "mismatched-source": proofs[0]["source"] = SOURCE
            elif typ == "changed-attempt": proofs[0]["attempt"] = 2
            elif typ == "same-parent": proofs.append(proof(inv[s.WORKFLOW]["runs"][0]))
            self.refused(current_history, inv, proofs)

    def test_explicit_terminal_legacy_uncertainty_is_never_resolved_by_preview_shape(self):
        inv, proofs = fixture()
        proofs[0].update(classification="historical-terminal-unresolved", receiptOrigin="native-terminal-metadata-only")
        result = current_history(inv, proofs)
        self.assertEqual(result["historicalUnresolvedCount"], 1)
        self.assertFalse(result["priorAttemptCustodyVerified"])
        self.assertFalse(result["dispatchAuthorized"])
        proofs[0]["recordSha256"] = RECORD_SHA
        self.refused(current_history, inv, proofs)
        proofs[0]["recordSha256"] = None
        self.refused(current_history, inv, proofs)

    def test_prior_preview_intent_unknown_or_compatible_is_a_hold(self):
        for cls, origin, req, record in (
            ("historical-terminal-unresolved", "native-terminal-metadata-only", "9"*64, OLD_RECORD),
            ("verified-readonly-no-write", "native-artifact-unexpired", REQUEST_SHA, OLD_RECORD),
            ("verified-readonly-no-write", "native-artifact-unexpired", "9"*64, RECORD_SHA),
            ("verified-no-dispatch", "native-artifact-unexpired", None, OLD_RECORD),
        ):
            inv, proofs = fixture()
            r = row(900, s.WORKFLOW, "workflow_run")
            add(inv,r)
            proofs.append(proof(r, cls, origin, req, record))
            self.refused(current_history, inv, proofs)
        inv, proofs = fixture()
        r = row(900, s.WORKFLOW, "workflow_run")
        add(inv,r)
        proofs.append(proof(r, "verified-readonly-no-write", request="9"*64, record=OLD_RECORD))
        got = current_history(inv, proofs)
        self.assertTrue(got["historyShapeVerified"])
        self.assertFalse(got["dispatchAuthorized"])

    def test_rerun_cannot_substitute_original_ambiguous_attempt(self):
        inv, proofs = fixture()
        first = inv[s.WORKFLOW]["runs"][1]
        first["latestAttempt"] = 2
        second = row(first["id"], s.WORKFLOW, "workflow_dispatch", OLD, "completed", "success", 2, 2)
        add(inv, second)
        proofs.append(proof(second))
        self.assertTrue(current_history(inv, proofs)["historyShapeVerified"])
        # The latest green rerun never supplies the missing original
        # attempt or its exact separately established custody.
        inv[s.WORKFLOW]["runs"].remove(first)
        inv[s.WORKFLOW]["totalCount"] -= 1
        proofs.remove(proofs[0])
        self.refused(current_history, inv, proofs)

    def test_write_ahead_origin_and_digest_no_authority(self):
        value = admission()
        raw, artifact = archive(value)
        got = s.reopen_admission(raw, artifact, value, uploaded_id=artifact["id"],
                                 uploaded_archive_digest=artifact["digest"])
        self.assertTrue(got["shapeVerified"])
        self.assertIs(got["nativeCustodyVerified"], False)
        self.assertIs(got["dispatchAuthorized"], False)

    def test_changed_admission_artifact_expiry_duplicate_or_origin_refuse(self):
        for change in (
            lambda a: a.update(expired=True), lambda a: a.update(id=301),
            lambda a: a.update(digest="sha256:"+"8"*64),
            lambda a: a["workflow_run"].update(id=999),
            lambda a: a["workflow_run"].update(head_sha=OLD),
            lambda a: a["workflow_run"].update(repository_id=True),
            lambda a: a.update(size_in_bytes=1),
        ):
            value = admission(); raw, a = archive(value)
            expected_id, expected_digest = a["id"], a["digest"]
            change(a)
            self.refused(s.reopen_admission, raw, a, value, uploaded_id=expected_id,
                         uploaded_archive_digest=expected_digest)
        for name, extra in (("../other", False), ("stopped-test-preview-admission.json", True)):
            value = admission(); raw, a = archive(value, name, extra)
            self.refused(s.reopen_admission, raw, a, value, uploaded_id=a["id"], uploaded_archive_digest=a["digest"])
        value = admission(); raw, a = archive(value)
        value["requestSha256"] = "8"*64
        self.refused(s.reopen_admission, raw, a, value, uploaded_id=a["id"], uploaded_archive_digest=a["digest"])

    def test_exact_read_only_preview_and_only_one_inventory_delta(self):
        result = preview_check(preview())
        self.assertTrue(result["fixtureShapeVerified"])
        self.assertIs(result["dispatchAuthorized"], False)
        self.assertIs(result["installedStateVerified"], False)
        self.assertIs(result["nativePreviewVerified"], False)
        self.assertNotEqual(result["historyBeforeSha256"], result["historyAfterSha256"])

    def test_preview_result_receipt_exact_zero_no_lease_and_origin(self):
        for change in (
            lambda e: e["result"].update(verifiedStopped=False),
            lambda e: e["result"].update(replicas=True),
            lambda e: e["result"].update(replicas=1),
            lambda e: e["result"].update(leasePresent=True),
            lambda e: e["result"].update(image="docker.io/other:latest"),
            lambda e: e["result"].update(recordSha256="9"*64),
            lambda e: e["resultArtifact"].update(expired=True),
            lambda e: e["resultArtifact"]["workflow_run"].update(id=CURRENT),
            lambda e: e["resultArtifact"].update(digest="sha256:"+"9"*64),
            lambda e: e.update(resultArchive=b"not a zip"),
        ):
            args = preview()
            change(args[0])
            self.refused(preview_check,args)
        args = preview()
        args[-1][-1]["receiptSha256"] = "9"*64
        self.refused(preview_check,args)

    def test_preview_failure_source_scope_or_intervening_run_holds(self):
        for case in ("failure", "wrong-source", "wrong-title", "wrong-workflow-id", "wrong-repo-id", "prod", "client-secret", "auth-setup",
                     "started", "job-failure", "extra-active", "extra-resolved", "old-proof-edit", "old-run-edit", "duplicate-preview-proof"):
            args = preview()
            e, before, prior, after, proofs = args
            if case == "failure": e["run"]["conclusion"] = "failure"
            elif case == "wrong-source": e["branch"]["commit"]["sha"] = OLD
            elif case == "wrong-title": e["run"]["display_title"] = "Hosted operator installation (test / install)"
            elif case == "wrong-workflow-id": e["run"]["workflow_id"] = 1
            elif case == "wrong-repo-id":
                e["run"]["repository"] = dict(e["run"]["repository"], id=1)
                e["run"]["head_repository"] = dict(e["run"]["head_repository"], id=1)
            elif case == "prod": e["summary"]["environment"] = "PROD"
            elif case == "client-secret": e["summary"]["requiresClientSecretSetup"] = True
            elif case == "auth-setup": e["summary"]["requiresNativeAuthSetup"] = True
            elif case == "started": e["summary"]["runtimeStarted"] = True
            elif case == "job-failure": e["jobs"]["jobs"][0]["steps"][0]["conclusion"] = "failure"
            elif case == "extra-active": add(after, row(999, WINDOW, "schedule", SOURCE, "queued", None))
            elif case == "extra-resolved":
                r = row(999, WINDOW, "schedule", SOURCE)
                add(after, r); proofs.append(proof(r))
            elif case == "old-proof-edit": proofs[0]["receiptSha256"] = "8"*64
            elif case == "old-run-edit":
                after[s.WORKFLOW]["runs"][1]["source"] = SOURCE
                proofs[0]["source"] = SOURCE
            elif case == "duplicate-preview-proof": proofs.append(copy.deepcopy(proofs[-1]))
            self.refused(preview_check, args)


if __name__ == "__main__":
    unittest.main()
