"""Fictional stopped TEST intent metadata proof; no native API or operation."""
import copy
from dataclasses import replace
import hashlib
import io
import json
import unittest
import zipfile

from ci_checked_image_receipt import JOBS, create
import reviewed_test_preview_metadata as s
from stopped_test_preview_intent import canonical, request_id

BASE = "a" * 40
HEAD = "b" * 40
MERGED = "c" * 40
TREE = "d" * 40
IMAGE = "docker.io/niobiumnz/intelliman@sha256:" + "e" * 64
PR, CI, PARENT, REVIEW, ARTIFACT = 123, 456, 457, 789, 412
GRANT = s.GrantFixture("f" * 40, "9" * 64, 1)
REPO = {"full_name": s.REPO, "id": s.REPO_ID}
AUTHOR = {"login": s.AUTHOR, "id": s.AUTHOR_ID, "type": "User"}
REVIEWER = {"login": s.REVIEWER, "id": s.REVIEWER_ID, "type": "User"}
FALSE_FLAGS = ("nativeTransportVerified", "operationAuthorityVerified",
               "priorAttemptCustodyVerified", "installedStateVerified", "dispatchAuthorized")


def review_marker(**changes):
    return {"head_sha": HEAD, "base_sha": BASE, "merge_base_sha": BASE,
            "model": "fictional", "reasoning_effort": "low", "code_review": "pass",
            "security_review": "pass", "unresolved_findings": 0, "review_depth": "exhaustive",
            "known_findings_reconciled": True, "reconciled_review_ids": [], **changes}


def body(shape, grant=GRANT, *, review_changes=None, authority_changes=None):
    review = review_marker(**(review_changes or {}))
    attestation = s.expected_attestation(grant, shape, PR)
    attestation.update(authority_changes or {})
    return ("Fictional fixture, no approval. <!-- intelliman-independent-review:v1 "
            + json.dumps(review) + " -->\n<!-- intelliman-stopped-test-preview-authority:v1 "
            + json.dumps(attestation) + " -->")


def fixture(status="added"):
    pin = canonical({"image": IMAGE, "image_id": "sha256:" + "1"*64,
                     "attempt": 1, "run": 50, "source": "2"*40})
    value = {"schema": 1, "sourceBeforeIntent": BASE, "targetEnvironment": "test",
             "operation": s.OPERATION, "catalogRecordSha256": s.hash_bytes(pin), "image": IMAGE}
    value["requestId"] = request_id(value)
    raw = canonical(value)
    shape = {"schema": 1, "classification": "local-preview-source-shape-only",
             "merged": MERGED, "base": BASE, "reviewedHeadClaim": HEAD, "tree": TREE,
             "requestId": value["requestId"], "requestSha256": s.hash_bytes(raw),
             "catalogRecordSha256": value["catalogRecordSha256"], "image": IMAGE,
             "operation": s.OPERATION, "targetEnvironment": "test",
             "dispatchAuthorized": False, "nativeEvidenceVerified": False,
             "installedStateVerified": False}
    pr = {"number": PR, "id": 987, "node_id": "PR_fictional", "state": "closed",
          "merged": True, "merged_at": "2026-01-01T00:04:00Z", "merge_commit_sha": MERGED,
          "user": AUTHOR, "head": {"sha": HEAD, "repo": REPO},
          "base": {"ref": "main", "sha": MERGED, "repo": REPO}}
    file = {"filename": s.REQUEST, "sha": s.request_blob(raw), "status": status}
    ci = {"repository": REPO, "head_repository": REPO, "id": CI, "head_sha": MERGED,
          "head_branch": "main", "event": "push", "path": s.VERIFY, "workflow_id": s.VERIFY_ID, "run_attempt": 1,
          "status": "completed", "conclusion": "success", "created_at": "2026-01-01T00:05:00Z",
          "updated_at": "2026-01-01T00:08:00Z"}
    value = create(repository=s.REPO, ref="refs/heads/main", source=MERGED, event="push",
                   run=str(CI), attempt="1", ordinary="sha256:" + "3"*64, ordinary_archive="4"*64,
                   optional="sha256:" + "5"*64, optional_archive="6"*64)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("checked-image-ci-receipt.json", canonical(value))
    receipt = stream.getvalue()
    facts = {"associated": [copy.deepcopy(pr)], "pr": copy.deepcopy(pr),
             "merge": {"sha": MERGED, "commit": {"tree": {"sha": TREE}}, "parents": [{"sha": BASE}],
                       "files": [dict(file)]},
             "compare": {"base_commit": {"sha": BASE}, "merge_base_commit": {"sha": BASE},
                         "status": "ahead", "ahead_by": 1, "behind_by": 0, "total_commits": 1,
                         "commits": [{"sha": HEAD, "commit": {"tree": {"sha": TREE}}}], "files": [dict(file)]},
             "reviews": [{"id": REVIEW, "state": "APPROVED", "commit_id": HEAD, "user": dict(REVIEWER),
                          "author_association": "COLLABORATOR", "submitted_at": "2026-01-01T00:03:00Z",
                          "body": body(shape)}],
             "inline": [], "issue": [], "permission": {"permission": "write", "user": dict(REVIEWER)},
             "threads": {"data": {"repository": {"nameWithOwner": s.REPO, "databaseId": s.REPO_ID,
                         "pullRequest": {"id": "PR_fictional", "number": PR, "merged": True,
                         "mergeCommit": {"oid": MERGED}, "reviewThreads": {"totalCount": 0,
                         "pageInfo": {"hasNextPage": False}, "nodes": []}}}}},
             "ci": copy.deepcopy(ci), "jobs": {"total_count": len(JOBS), "jobs": [
                 {"name": n, "head_sha": MERGED, "run_id": CI, "run_attempt": 1,
                  "status": "completed", "conclusion": "success",
                  "steps": [{"name": step, "conclusion": "success"} for step in steps]}
                 for n, steps in JOBS.items()]},
             "artifacts": {"total_count": 1, "artifacts": [{
                 "name": f"checked-image-ci-receipt-{MERGED}-1", "id": ARTIFACT,
                 "size_in_bytes": len(receipt), "digest": "sha256:" + hashlib.sha256(receipt).hexdigest(),
                 "expired": False, "workflow_run": {"id": CI, "repository_id": s.REPO_ID,
                 "head_repository_id": s.REPO_ID, "head_sha": MERGED, "head_branch": "main"}}]},
             "receipt": receipt,
             "event": {"action": "completed", "repository": dict(REPO), "workflow": {"id": s.VERIFY_ID, "path": s.VERIFY}, "workflow_run": copy.deepcopy(ci)},
             "parent": {"id": PARENT, "run_attempt": 1, "event": "workflow_run", "head_branch": "main",
                        "head_sha": MERGED, "path": s.WORKFLOW, "workflow_id": s.WORKFLOW_ID, "status": "in_progress", "conclusion": None,
                        "repository": dict(REPO), "head_repository": dict(REPO), "created_at": "2026-01-01T00:09:00Z"},
             "branch": {"name": "main", "protected": True, "commit": {"sha": MERGED}}}
    return shape, raw, pin, GRANT, facts


class Rehearsal(unittest.TestCase):
    def refusal(self, *args):
        with self.assertRaisesRegex(s.Unconfirmed, r"^Stopped TEST preview metadata fixture unconfirmed\.$"):
            s.rehearse(*args)

    def test_two_fixture_shapes_no_authority(self):
        for status in ("added", "modified"):
            args = fixture(status)
            first = s.rehearse(*args)
            self.assertEqual(first, s.confirm_same(first, s.rehearse(*args)))
            self.assertEqual(first["classification"], "stopped-test-preview-native-metadata-fixture-only")
            for k in FALSE_FLAGS:
                self.assertIs(first[k], False)

    def test_raw_record_request_typed_refusals(self):
        for k, v in (("schema", True), ("dispatchAuthorized", True), ("nativeEvidenceVerified", True),
                     ("installedStateVerified", True), ("operation", "promote-stopped-prod"),
                     ("requestSha256", "7"*64), ("requestId", "7"*64), ("image", "docker.io/other:latest"),
                     ("catalogRecordSha256", "7"*64), ("targetEnvironment", "prod")):
            args = fixture()
            args[0][k] = v
            self.refusal(*args)
        shape, raw, pin, grant, evidence = fixture()
        self.refusal(shape, raw + b"\n", pin, grant, evidence)
        self.refusal(shape, raw, pin + b"\n", grant, evidence)
        self.refusal(shape, raw, pin, replace(grant, version=True), evidence)

    def test_live_pr_base_not_historical_parent(self):
        args = fixture()
        e = args[-1]
        e["pr"]["base"]["sha"] = "9" * 40
        e["associated"][0]["base"]["sha"] = "9" * 40
        self.assertTrue(s.rehearse(*args)["fixtureShapeVerified"])
        e["merge"]["parents"][0]["sha"] = "9" * 40
        self.refusal(*args)

    def test_association_merge_and_exact_file_provenance(self):
        cases = (
            lambda e: e["associated"].append(copy.deepcopy(e["associated"][0])),
            lambda e: e["associated"].clear(),
            lambda e: e["associated"][0].update(id=999),
            lambda e: e["pr"].update(merged=False),
            lambda e: e["pr"].update(merge_commit_sha="9"*40),
            lambda e: e["pr"]["head"]["repo"].update(id=1),
            lambda e: e["pr"]["user"].update(id=1),
            lambda e: e["merge"]["parents"].append({"sha": HEAD}),
            lambda e: e["merge"]["commit"]["tree"].update(sha="9"*40),
            lambda e: e["merge"]["files"].append({"filename": "extra"}),
            lambda e: e["merge"]["files"][0].update(sha="9"*40),
            lambda e: e["compare"].update(ahead_by=True),
            lambda e: e["compare"].update(total_commits=2),
            lambda e: e["compare"]["merge_base_commit"].update(sha="9"*40),
            lambda e: e["compare"]["files"][0].update(status="renamed", previous_filename="other"),
            lambda e: e["compare"]["commits"][-1]["commit"]["tree"].update(sha="9"*40),
        )
        for change in cases:
            args = fixture()
            change(args[-1])
            self.refusal(*args)

    def test_multiple_reviewed_commits_same_exact_final_tree(self):
        args = fixture()
        e = args[-1]
        e["compare"].update(ahead_by=2, total_commits=2)
        e["compare"]["commits"].insert(0, {"sha": "8"*40, "commit": {"tree": {"sha": "9"*40}}})
        self.assertTrue(s.rehearse(*args)["fixtureShapeVerified"])
        e["compare"]["commits"][0]["sha"] = HEAD
        self.refusal(*args)

    def test_authority_fields_and_formal_receipt_both_required(self):
        for key, value in (("schema", True), ("policyVersion", True), ("policyVersion", 2),
                           ("policyCommit", "7"*40), ("policySha256", "7"*64), ("attestorId", 1),
                           ("state", "revoked"), ("requestSha256", "0"*64), ("tree", "7"*40),
                           ("reviewedHead", "7"*40), ("base", "7"*40), ("image", "different"),
                           ("operation", "promote-stopped-prod"), ("targetEnvironment", "prod"),
                           ("unexpected", True)):
            args = fixture()
            args[-1]["reviews"][0]["body"] = body(args[0], authority_changes={key: value})
            self.refusal(*args)
        args = fixture()
        args[-1]["reviews"][0]["body"] = body(args[0], review_changes={"unresolved_findings": 1})
        self.refusal(*args)
        args = fixture()
        args[-1]["reviews"][0]["body"] = args[-1]["reviews"][0]["body"].split("\n")[0]
        self.refusal(*args)

    def test_reconciled_prior_formal_objection_and_late_dismissal(self):
        args = fixture()
        e = args[-1]
        old = dict(e["reviews"][0], id=REVIEW - 1, state="CHANGES_REQUESTED",
                   submitted_at="2026-01-01T00:01:00Z", body="Fictional objection.")
        e["reviews"].insert(0, old)
        self.refusal(*args)
        e["reviews"][-1]["body"] = body(args[0], review_changes={"reconciled_review_ids": [REVIEW-1]})
        self.assertTrue(s.rehearse(*args)["fixtureShapeVerified"])
        e["reviews"].append(dict(old, id=REVIEW+1, state="DISMISSED",
                                 submitted_at="2026-01-01T00:05:00Z"))
        self.refusal(*args)

    def test_review_current_eligibility_and_threads_strict(self):
        for change in (
            lambda e: e["reviews"][0].update(state="DISMISSED"),
            lambda e: e["reviews"][0].update(commit_id="7"*40),
            lambda e: e["reviews"][0]["user"].update(id=1),
            lambda e: e["reviews"][0].update(author_association="NONE"),
            lambda e: e["reviews"][0].update(submitted_at="2026-01-01T00:06:00Z"),
            lambda e: e["permission"].update(permission="read"),
            lambda e: e["permission"]["user"].update(id=1),
            lambda e: e["inline"].append({"id": 1}),
            lambda e: e["issue"].append({"body": "Fictional late objection"}),
            lambda e: e["threads"].update(errors=None),
            lambda e: e["threads"].update(errors=False),
            lambda e: e["threads"]["data"]["repository"]["pullRequest"]["reviewThreads"].update(totalCount=True),
            lambda e: e["threads"]["data"]["repository"]["pullRequest"]["reviewThreads"]["pageInfo"].update(hasNextPage=True),
        ):
            args = fixture()
            change(args[-1])
            self.refusal(*args)

    def test_origin_native_event_and_current_main_fail_closed(self):
        for change in (
            lambda e: e["branch"].update(protected=False),
            lambda e: e["branch"]["commit"].update(sha="8"*40),
            lambda e: e["event"].update(action="requested"),
            lambda e: e["event"]["workflow_run"].update(id=123),
            lambda e: e["event"]["workflow"].update(id=1),
            lambda e: e["event"]["workflow_run"].update(workflow_id=1),
            lambda e: e["event"]["workflow_run"].update(run_attempt=2),
            lambda e: e["event"]["workflow_run"].update(event="pull_request"),
            lambda e: e["event"]["workflow_run"]["head_repository"].update(id=1),
            lambda e: e["parent"].update(event="workflow_dispatch"),
            lambda e: e["parent"].update(id=CI),
            lambda e: e["parent"].update(run_attempt=2),
            lambda e: e["parent"].update(head_sha="7"*40),
            lambda e: e["parent"].update(path="other.yml"),
            lambda e: e["parent"].update(workflow_id=1),
            lambda e: e["ci"].update(workflow_id=1),
            lambda e: e["ci"].update(run_attempt=2),
            lambda e: e["ci"].update(event="repository_dispatch"),
            lambda e: e["jobs"].update(total_count=99),
            lambda e: e["jobs"]["jobs"][0]["steps"][0].update(conclusion="failure"),
            lambda e: e["artifacts"]["artifacts"][0].update(expired=True),
            lambda e: e["artifacts"]["artifacts"][0]["workflow_run"].update(id=PARENT),
            lambda e: e.update(receipt=b"not actual ZIP"),
        ):
            args = fixture()
            change(args[-1])
            self.refusal(*args)

    def test_reread_explicit_ci_artifact_identity_archive_digest_and_size(self):
        args=fixture()
        first=s.rehearse(*args)
        args[-1]["artifacts"]["artifacts"][0]["id"]+=1
        second=s.rehearse(*args)
        self.assertNotEqual(first["proofSha256"],second["proofSha256"])
        with self.assertRaises(s.Unconfirmed):
            s.confirm_same(first,second)
        args=fixture()
        first=s.rehearse(*args)
        with zipfile.ZipFile(io.BytesIO(args[-1]["receipt"]),"r") as old:
            inner=old.read("checked-image-ci-receipt.json")
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,"w",compression=zipfile.ZIP_DEFLATED) as new:
            new.writestr("checked-image-ci-receipt.json",inner)
        raw=stream.getvalue()
        args[-1]["receipt"]=raw
        args[-1]["artifacts"]["artifacts"][0].update(size_in_bytes=len(raw),digest="sha256:"+hashlib.sha256(raw).hexdigest())
        second=s.rehearse(*args)
        self.assertNotEqual(first["proofSha256"],second["proofSha256"])
        with self.assertRaises(s.Unconfirmed):
            s.confirm_same(first,second)

    def test_reread_detects_changed_material_but_never_authorizes(self):
        args = fixture()
        first = s.rehearse(*args)
        args[-1]["reviews"][0]["body"] += "\nFictional edited after initial read."
        second = s.rehearse(*args)
        self.assertNotEqual(first["proofSha256"], second["proofSha256"])
        with self.assertRaises(s.Unconfirmed):
            s.confirm_same(first, second)
        for k in FALSE_FLAGS:
            forged = dict(first, **{k: True})
            with self.assertRaises(s.Unconfirmed):
                s.confirm_same(forged, forged)


if __name__ == "__main__":
    unittest.main()
