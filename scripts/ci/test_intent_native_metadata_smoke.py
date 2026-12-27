"""Fictional payloads plus an actual in-memory bounded receipt ZIP.

Historical public #245 IDs identify the proposed read-only sample only.
Nothing here represents a genuine review, native response or action.
"""
import copy
import hashlib
import io
import json
import unittest
import zipfile
from dataclasses import replace

from ci_checked_image_receipt import JOBS, VERIFY, create
import intent_native_metadata_smoke as s


def review_body(**changes):
    # Synthetic marker solely to test exact historical receipt parsing.
    marker = {"head_sha": s.HEAD, "base_sha": s.BASE, "merge_base_sha": s.BASE,
              "model": "fixture-model", "reasoning_effort": "low",
              "review_depth": "exhaustive", "code_review": "pass", "security_review": "pass",
              "unresolved_findings": 0, "known_findings_reconciled": True, "reconciled_review_ids": [],
              **changes}
    return "Fictional fixture only. <!-- intelliman-independent-review:v1 " + json.dumps(marker) + " -->"


def fixture():
    repo = {"full_name": s.REPO, "id": s.REPO_ID}
    author = {"login": s.AUTHOR, "id": s.AUTHOR_ID, "type": "User"}
    reviewer = {"login": s.REVIEWER, "id": s.REVIEWER_ID, "type": "User"}
    file = {"filename": s.PIN, "sha": s.PIN_BLOB, "status": "modified"}
    commit = {"tree": {"sha": s.TREE}}
    ci_value = create(repository=s.REPO, ref="refs/heads/main", source=s.MERGED, event="push",
                      run=str(s.CI_RUN), attempt="1", ordinary="sha256:" + "1"*64,
                      ordinary_archive="2"*64, optional="sha256:" + "3"*64, optional_archive="4"*64)
    raw = json.dumps(ci_value, sort_keys=True).encode()
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("checked-image-ci-receipt.json", raw)
    body = stream.getvalue()
    expectation = s.ReceiptExpectation(s.CI_ARTIFACT, len(body), "sha256:" + hashlib.sha256(body).hexdigest(),
                                       "sha256:" + hashlib.sha256(raw).hexdigest())
    evidence = {
        "pr": {"number": s.PR, "id": s.PR_ID, "node_id": s.PR_NODE, "state": "closed",
               "merged": True, "merged_at": "2026-12-27T07:57:32Z", "merge_commit_sha": s.MERGED,
               "user": author, "head": {"sha": s.HEAD, "repo": dict(repo)},
               "base": {"ref": "main", "sha": s.BASE, "repo": dict(repo)}},
        "merge": {"sha": s.MERGED, "commit": copy.deepcopy(commit), "parents": [{"sha": s.BASE}],
                  "files": [dict(file)]},
        "compare": {"base_commit": {"sha": s.BASE}, "merge_base_commit": {"sha": s.BASE},
                    "status": "ahead", "ahead_by": 1, "behind_by": 0, "total_commits": 1,
                    "commits": [{"sha": s.HEAD, "commit": copy.deepcopy(commit)}], "files": [dict(file)]},
        "reviews": [{"id": s.REVIEW_ID, "state": "APPROVED", "commit_id": s.HEAD, "user": dict(reviewer),
                     "author_association": "COLLABORATOR", "submitted_at": "2026-12-27T07:55:46Z",
                     "body": review_body()}],
        "inline": [], "issue": [],
        "permission": {"permission": "write", "user": dict(reviewer)},
        "threads": {"data": {"repository": {"nameWithOwner": s.REPO, "databaseId": s.REPO_ID,
                    "pullRequest": {"id": s.PR_NODE, "number": s.PR, "merged": True,
                    "mergeCommit": {"oid": s.MERGED}, "reviewThreads": {"totalCount": 0,
                    "pageInfo": {"hasNextPage": False}, "nodes": []}}}}},
        "ci": {"repository": dict(repo), "head_repository": dict(repo), "id": s.CI_RUN,
               "head_sha": s.MERGED, "head_branch": "main", "event": "push", "path": VERIFY,
               "run_attempt": 1, "status": "completed", "conclusion": "success"},
        "jobs": {"total_count": len(JOBS), "jobs": [
            {"name": name, "head_sha": s.MERGED, "run_id": s.CI_RUN, "run_attempt": 1,
             "status": "completed", "conclusion": "success",
             "steps": [{"name": step, "conclusion": "success"} for step in steps]}
            for name, steps in JOBS.items()]},
        "artifacts": {"total_count": 1, "artifacts": [
            {"name": f"checked-image-ci-receipt-{s.MERGED}-1", "id": s.CI_ARTIFACT,
             "size_in_bytes": len(body), "digest": expectation.archive_digest, "expired": False,
             "workflow_run": {"id": s.CI_RUN, "repository_id": s.REPO_ID,
                              "head_repository_id": s.REPO_ID, "head_sha": s.MERGED,
                              "head_branch": "main"}}]},
        "receipt": body,
    }
    return evidence, expectation


class MetadataFixture(unittest.TestCase):
    def refused(self, evidence, expected):
        with self.assertRaisesRegex(s.Unconfirmed, "^Historical metadata fixture unconfirmed\\.$"):
            s.rehearse(evidence, expected)

    def test_fixture_only_no_transport_or_authority(self):
        value, expected = fixture()
        got = s.rehearse(value, expected)
        self.assertEqual({"schema": 1, "classification": "historical-metadata-fixture-only",
                          "readOnlyFixtureShape": True, "nativeTransportVerified": False,
                          "operationAuthorityVerified": False, "installedStateVerified": False,
                          "dispatchAuthorized": False}, got)
        self.refused(value, s.HISTORICAL_RECEIPT)
        self.assertNotIn("mutation", s.THREAD_QUERY)
        self.assertTrue(all(not p.startswith("http") and "dispatch" not in p for p in s.GET_PATHS.values()))

    def test_moving_live_base_is_not_the_historical_comparison(self):
        value, expected = fixture()
        value["pr"]["base"]["sha"] = "9"*40
        self.assertTrue(s.rehearse(value, expected)["readOnlyFixtureShape"])
        value["merge"]["parents"][0]["sha"] = "9"*40
        self.refused(value, expected)

    def test_pr_and_merge_provenance(self):
        for operator in (
            lambda x: x["pr"].update(merged=False), lambda x: x["pr"].update(number=True),
            lambda x: x["pr"]["head"]["repo"].update(id=1),
            lambda x: x["pr"]["base"].update(ref="feature/fork"),
            lambda x: x["pr"]["user"].update(id=s.REVIEWER_ID),
            lambda x: x["merge"]["parents"].append({"sha": s.HEAD}),
            lambda x: x["merge"]["commit"]["tree"].update(sha="9"*40),
            lambda x: x["merge"]["files"].append({"filename": "other"}),
            lambda x: x["compare"]["merge_base_commit"].update(sha="9"*40),
            lambda x: x["compare"]["commits"][0]["commit"]["tree"].update(sha="9"*40),
        ):
            value, expected = fixture()
            operator(value)
            self.refused(value, expected)

    def test_formal_review_exact_identity_and_no_late_or_dismissed_records(self):
        for field, bad in (("state", "DISMISSED"), ("state", "COMMENTED"),
                           ("commit_id", "9"*40), ("id", True),
                           ("author_association", "NONE"), ("submitted_at", "2026-12-27T07:58:00Z"),
                           ("body", review_body(base_sha="9"*40)), ("body", review_body(unresolved_findings=1))):
            value, expected = fixture()
            value["reviews"][0][field] = bad
            self.refused(value, expected)
        for operator in (lambda x: x["reviews"][0]["user"].update(id=1),
                         lambda x: x["reviews"].append(dict(x["reviews"][0], state="CHANGES_REQUESTED")),
                         lambda x: x["reviews"].clear(),
                         lambda x: x["permission"].update(permission="read"),
                         lambda x: x["permission"]["user"].update(login="wrong"),
                         lambda x: x["issue"].append({"body": "Fictional late objection"}),
                         lambda x: x["inline"].append({"id": 1})):
            value, expected = fixture()
            operator(value)
            self.refused(value, expected)

    def test_graphql_partial_wrong_repository_or_unresolved_threads_refuse(self):
        for case in ("errors", "wrong_rep", "wrong_pr", "more_pages", "count", "nodes"):
            value, expected = fixture()
            repo = value["threads"]["data"]["repository"]
            pr = repo["pullRequest"]
            threads = pr["reviewThreads"]
            if case == "errors": value["threads"]["errors"] = [{"message": "fictional"}]
            elif case == "wrong_rep": repo["databaseId"] = 1
            elif case == "wrong_pr": pr["id"] = "wrong"
            elif case == "more_pages": threads["pageInfo"]["hasNextPage"] = True
            elif case == "count": threads["totalCount"] = True
            elif case == "nodes": threads["nodes"] = [{"id": "fictional", "isResolved": False}]
            self.refused(value, expected)

    def test_graphql_errors_requires_absent_or_actual_empty_list(self):
        value, expected = fixture()
        value["threads"]["errors"] = []
        self.assertTrue(s.rehearse(value, expected)["readOnlyFixtureShape"])
        for bad in (None, False, 0, "", {}, [None]):
            with self.subTest(bad=bad):
                value, expected = fixture()
                value["threads"]["errors"] = bad
                self.refused(value, expected)

    def test_wrong_native_ci_or_receipt_custody_refuse(self):
        for operator in (
            lambda x: x["ci"].update(run_attempt=2),
            lambda x: x["ci"].update(event="pull_request"),
            lambda x: x["ci"]["repository"].update(id=1),
            lambda x: x["jobs"].update(total_count=99),
            lambda x: x["jobs"]["jobs"][0]["steps"][0].update(conclusion="skipped"),
            lambda x: x["artifacts"]["artifacts"][0].update(expired=True),
            lambda x: x["artifacts"]["artifacts"][0]["workflow_run"].update(id=1),
            lambda x: x.update(receipt=b"fictional not a ZIP"),
        ):
            value, expected = fixture()
            operator(value)
            self.refused(value, expected)
        value, expected = fixture()
        self.refused(value, replace(expected, receipt_sha256="sha256:" + "9"*64))

    def test_corrupt_matching_archive_fails_fixed_stop(self):
        value, expected = fixture()
        body = b"fictional ZIP corruption"
        digest = "sha256:" + hashlib.sha256(body).hexdigest()
        value["receipt"] = body
        value["artifacts"]["artifacts"][0].update(size_in_bytes=len(body), digest=digest)
        self.refused(value, replace(expected, size=len(body), archive_digest=digest))

    def test_unknown_evidence_and_missing_material_hold(self):
        value, expected = fixture()
        value["token"] = "fictional forbidden input"
        self.refused(value, expected)
        value, expected = fixture()
        del value["threads"]
        self.refused(value, expected)
        self.refused([], expected)


if __name__ == "__main__":
    unittest.main()
