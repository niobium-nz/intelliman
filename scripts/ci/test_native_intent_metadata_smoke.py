"""Actual local Git/subprocess and fictional HTTPS; no live token/network."""
import copy
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import intent_native_metadata_smoke as source
import native_intent_metadata_smoke as smoke
from test_intent_native_metadata_smoke import fixture, review_body

SOURCE = "9"*40
RUN = 9901
STORAGE = "fixtureacct.blob.core.windows.net"
LOCATION = f"https://{STORAGE}/public/receipt?sig=fictional"
TOKEN = "fictional-no-live-token"


def environment(diagnostic=False, qualification=False):
    workflow, base, _ = smoke.activation(diagnostic, qualification)
    return {"GITHUB_ACTIONS": "true", "RUNNER_KIND": "github-hosted",
            "GITHUB_REPOSITORY": source.REPO, "GITHUB_REPOSITORY_ID": str(source.REPO_ID),
            "GITHUB_REF": "refs/heads/main", "GITHUB_REF_PROTECTED": "true",
            "GITHUB_EVENT_NAME": "push", "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_WORKFLOW_REF": source.REPO + "/" + workflow + "@refs/heads/main", "GITHUB_WORKFLOW_SHA": SOURCE,
            "GITHUB_SHA": SOURCE, "GITHUB_RUN_ID": str(RUN), "SMOKE_READ_TOKEN": TOKEN,
            "PUSH_BEFORE": base, "PUSH_AFTER": SOURCE, "PUSH_REF": "refs/heads/main",
            "PUSH_CREATED": "false", "PUSH_DELETED": "false", "PUSH_FORCED": "false"}


def fictional_git(*args, limit, diagnostic=False, qualification=False):
    workflow, base, paths = smoke.activation(diagnostic, qualification)
    if args[:2] == ("cat-file", "-t"):
        assert args[2] in (SOURCE, base)
        return b"commit\n"
    if args[:2] == ("cat-file", "-p"):
        assert args[2] == SOURCE
        return ("tree " + "1"*40 + "\nparent " + base + "\n\nfixture").encode()
    if args[0] == "diff-tree":
        assert args[-2:] == (base, SOURCE)
        assert "--ignore-submodules=none" in args
        return b"\0".join(path.encode() for path in sorted(paths)) + b"\0"
    if args[0] == "ls-tree":
        assert args[-2:] == ("--", workflow)
        return b"" if args[2] == base else (
            b"100644 blob " + b"2"*40 + b"\t" + workflow.encode() + b"\0")
    raise AssertionError(args)


class Response:
    def __init__(self, status=200, headers=None, *, value=None, raw=None):
        self.status = status
        self.raw = json.dumps(value).encode() if raw is None else raw
        self.headers = headers if headers is not None else [
            ("Content-Type", "application/json"), ("Content-Length", str(len(self.raw)))]
        self.reads = []
        self.closed = False

    def getheaders(self):
        return self.headers

    def read(self, limit):
        self.reads.append(limit)
        return self.raw[:limit]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.closed = True


class Fake:
    def __init__(self, diagnostic=False, qualification=False):
        self.workflow = smoke.activation(diagnostic, qualification)[0]
        self.evidence, self.expected = fixture()
        self.calls = []
        self.counts = {}
        self.responses = []
        self.closed = []
        self.failure = None
        self.late = None
        self.redirect = None
        self.location = LOCATION
        self.second_redirect = False
        self.bad_header = None

    def __call__(self, host, timeout):
        assert timeout == 20
        fake = self

        class Connection:
            def request(self, method, path, body=None, headers=None):
                assert headers is not None and headers["Accept-Encoding"] == "identity"
                fake.calls.append((host, method, path, dict(headers)))
                if host == STORAGE:
                    assert method == "GET" and path == "/public/receipt?sig=fictional"
                    assert body is None and "Authorization" not in headers and "X-GitHub-Api-Version" not in headers
                    key = "storage"
                else:
                    assert host == smoke.API_HOST and headers["Authorization"] == "Bearer " + TOKEN
                    if method == "POST":
                        assert path == "/graphql" and json.loads(body) == {"query": source.THREAD_QUERY}
                        key = "threads"
                    else:
                        assert method == "GET" and body is None
                        if path == f"/repos/{source.REPO}/branches/main":
                            key = "branch"
                        elif path == f"/repos/{source.REPO}/actions/runs/{RUN}/attempts/1":
                            key = "self"
                        else:
                            exact = [k for k,v in source.GET_PATHS.items() if path == "/repos/" + source.REPO + "/" + v]
                            assert len(exact) == 1
                            key = exact[0]
                    assert headers["X-GitHub-Api-Version"] == (smoke.PR_API_VERSION if key == "pr" else smoke.API_VERSION)
                fake.counts[key] = fake.counts.get(key, 0) + 1
                if key == fake.failure:
                    outcome = Response(403, value={"message": "fictional hidden denial"})
                elif key == fake.redirect:
                    outcome = Response(302, [("Location", LOCATION)], value={"fictional": "redirect"})
                elif key == "receipt":
                    outcome = Response(302, [("Location", fake.location)], value={"fictional": "redirect"})
                elif key == "storage":
                    if fake.second_redirect:
                        outcome = Response(302, [("Location", LOCATION)], value={"fictional": "redirect"})
                    else:
                        raw = fake.evidence["receipt"]
                        outcome = Response(headers=[("Content-Type", "application/octet-stream"),
                                                    ("Content-Length", str(len(raw)))], raw=raw)
                else:
                    if key == "branch":
                        data = {"name": "main", "protected": True, "commit": {"sha": SOURCE}}
                    elif key == "self":
                        repo = {"id": source.REPO_ID, "full_name": source.REPO}
                        data = {"id": RUN, "repository": repo, "head_repository": dict(repo), "head_sha": SOURCE,
                                "head_branch": "main", "event": "push", "path": fake.workflow,
                                "run_attempt": 1, "status": "in_progress"}
                    else:
                        data = copy.deepcopy(fake.evidence[key])
                    # GitHub REST 2026-03-10 removes merge_commit_sha from pull requests.
                    if key == "pr" and headers["X-GitHub-Api-Version"] == "2026-03-10":
                        data.pop("merge_commit_sha", None)
                    if fake.late and fake.late[0] == key and fake.counts[key] == 2:
                        fake.late[1](data)
                    outcome = Response(value=data)
                    if fake.bad_header and fake.bad_header[0] == key:
                        outcome.headers.extend(fake.bad_header[1])
                self.outcome = outcome
                fake.responses.append((key, outcome))

            def getresponse(self):
                return self.outcome

            def close(self):
                fake.closed.append(host)

        return Connection()


class NativeSmokeFixture(unittest.TestCase):
    def setUp(self):
        self.env = environment()

    def execute(self, fake, env=None, local_git=fictional_git, diagnostic=False, qualification=False):
        with patch.object(smoke, "HISTORICAL_RECEIPT", fake.expected):
            return smoke.smoke(self.env if env is None else env, SOURCE, connect=fake, read=local_git, diagnostic=diagnostic, qualification=qualification)

    def test_exact_native_guarded_fixed_reads_fictional_transport_only(self):
        fake = Fake()
        got = self.execute(fake)
        self.assertEqual("historical-native-metadata-transport-fixture-only", got["classification"])
        self.assertTrue(got["fixtureShapeVerified"])
        for flag in ("nativeTransportVerified", "historicalMetadataVerified", "operationAuthorityVerified",
                     "installedStateVerified", "dispatchAuthorized"):
            self.assertFalse(got[flag])
        self.assertEqual(set(fake.counts), set(source.GET_PATHS) | {"threads", "branch", "self", "storage"})
        self.assertEqual(fake.counts["receipt"], 1)
        self.assertEqual(fake.counts["storage"], 1)
        for key in set(fake.counts) - {"receipt", "storage"}:
            self.assertEqual(2, fake.counts[key], key)
        for key, response in fake.responses:
            self.assertTrue(response.closed)
            self.assertEqual(response.reads, [] if key == "receipt" else [
                fake.expected.size + 1 if key == "storage" else smoke.MAX_JSON + 1])
        self.assertEqual(len(fake.closed), len(fake.calls))

    def test_wrong_source_or_event_refuses_before_any_native_reads(self):
        for field, bad in (
            ("GITHUB_REF_PROTECTED", "false"), ("GITHUB_EVENT_NAME", "workflow_dispatch"),
            ("GITHUB_EVENT_NAME", "pull_request"), ("GITHUB_RUN_ATTEMPT", "2"),
            ("GITHUB_WORKFLOW_REF", "wrong"), ("GITHUB_WORKFLOW_SHA", "8"*40),
            ("GITHUB_REPOSITORY", "fork/repo"), ("GITHUB_REPOSITORY_ID", "1"),
            ("RUNNER_KIND", "self-hosted"), ("GITHUB_REF", "refs/heads/feature/x"),
            ("GITHUB_RUN_ID", "../other"), ("SMOKE_READ_TOKEN", ""), ("PUSH_BEFORE", "8"*40),
            ("PUSH_AFTER", "8"*40), ("PUSH_REF", "refs/heads/feature/x"),
            ("PUSH_CREATED", "true"), ("PUSH_DELETED", "true"), ("PUSH_FORCED", "true"),
        ):
            with self.subTest(field=field):
                fake = Fake()
                with self.assertRaises(smoke.Stop) as err:
                    self.execute(fake, {**self.env, field: bad})
                self.assertEqual("native-source", err.exception.stage)
                self.assertEqual([], fake.calls)
        with self.assertRaises(source.Unconfirmed):
            smoke.source_context(self.env, "8"*40)
        fake = Fake()
        def unrelated(*args, limit):
            return b"docs/unrelated.md\0" if args[0] == "diff-tree" else fictional_git(*args, limit=limit)
        with self.assertRaises(smoke.Stop) as err:
            self.execute(fake, local_git=unrelated)
        self.assertEqual("native-source", err.exception.stage)
        self.assertFalse(fake.calls)

    def test_refused_permission_https_status_without_receipt_or_retry(self):
        fake = Fake()
        fake.failure = "permission"
        with self.assertRaises(smoke.Stop) as err:
            self.execute(fake)
        self.assertEqual(("metadata-permission", 403), (err.exception.stage, err.exception.status))
        self.assertEqual(1, fake.counts["permission"])
        self.assertNotIn("receipt", fake.counts)
        self.assertEqual([], fake.responses[-1][1].reads)

    def test_metadata_redirect_refused_at_original_api_origin(self):
        for key in ("pr", "threads", "permission", "branch"):
            fake = Fake()
            fake.redirect = key
            with self.assertRaises(smoke.Stop) as err:
                self.execute(fake)
            self.assertEqual(302, err.exception.status)
            self.assertFalse(any(host != smoke.API_HOST for host, *_ in fake.calls))
            self.assertNotIn("receipt", fake.counts)
            self.assertEqual([], fake.responses[-1][1].reads)

    def test_artifact_redirect_storage_hop_strips_token_and_refuses_unknown_origins(self):
        for url in ("http://" + STORAGE + "/x?sig=y", "https://evil.example/x?sig=y",
                    "https://fixtureacct.blob.core.windows.net.evil.example/x?sig=y",
                    "https://user@" + STORAGE + "/x?sig=y", "https://" + STORAGE + ":444/x?sig=y",
                    "https://" + STORAGE + "/x?sig=y#frag", "https://" + STORAGE + "/unsigned",
                    "https://" + STORAGE + "//foreign/x?sig=y", "https://" + STORAGE + "/x?q=\n",
                    "https://api.github.com/x?sig=y"):
            with self.subTest(url=url):
                fake = Fake()
                fake.location = url
                with self.assertRaises(smoke.Stop) as err:
                    self.execute(fake)
                self.assertEqual("metadata-receipt", err.exception.stage)
                self.assertNotIn("storage", fake.counts)
        fake = Fake()
        fake.second_redirect = True
        with self.assertRaises(smoke.Stop) as err:
            self.execute(fake)
        self.assertEqual(("metadata-receipt", 302), (err.exception.stage, err.exception.status))
        self.assertEqual(1, fake.counts["storage"])
        self.assertNotIn("Authorization", fake.calls[-1][3])
        self.assertEqual([], fake.responses[-1][1].reads)

    def test_bad_eligibility_or_artifact_metadata_refuses_before_download(self):
        for change, stage in ((lambda f: f.evidence["permission"].update(permission="read"), "historical-reviewer-eligibility"),
                              (lambda f: f.evidence["artifacts"]["artifacts"][0].update(expired=True), "historical-ci-metadata")):
            fake = Fake()
            change(fake)
            with self.assertRaises(smoke.Stop) as err:
                self.execute(fake)
            self.assertEqual(stage, err.exception.stage)
            self.assertNotIn("receipt", fake.counts)

    def test_late_objection_changed_review_body_revoked_permission_or_moving_main_holds(self):
        for key, change, stage in (
            ("reviews", lambda x: x[0].update(state="DISMISSED"), "completion-review-ledger"),
            ("reviews", lambda x: x[0].update(body=review_body(model="changed-valid-fixture")), "completion-changed-review"),
            ("permission", lambda x: x.update(permission="read"), "completion-reviewer-eligibility"),
            ("threads", lambda x: x.update(errors=[{"message": "fictional"}]), "completion-graphql-reported-errors"),
            ("branch", lambda x: x["commit"].update(sha="8"*40), "native-current-main"),
            ("self", lambda x: x.update(run_attempt=2), "native-self-run"),
        ):
            fake = Fake()
            fake.late = key, change
            with self.assertRaises(smoke.Stop) as err:
                self.execute(fake)
            self.assertEqual(stage, err.exception.stage)
            self.assertEqual(1, fake.counts["receipt"])

    def test_malformed_graphql_false_like_errors_hold_before_archive(self):
        for bad in (None, False, 0, "", {}, [None]):
            with self.subTest(bad=bad):
                fake = Fake()
                fake.evidence["threads"]["errors"] = bad
                with self.assertRaises(smoke.Stop) as err:
                    self.execute(fake)
                self.assertEqual("historical-graphql-reported-errors" if isinstance(bad, list) else
                                 "historical-graphql-envelope", err.exception.stage)
                self.assertNotIn("receipt", fake.counts)
        fake = Fake()
        fake.late = "threads", lambda x: x.update(errors=None)
        with self.assertRaises(smoke.Stop) as err:
            self.execute(fake)
        self.assertEqual("completion-graphql-envelope", err.exception.stage)
        self.assertEqual(1, fake.counts["receipt"])

    def test_diagnostic_exact_separate_source_and_fixed_read_boundary(self):
        fake = Fake(diagnostic=True)
        diagnostic_git = lambda *args, limit: fictional_git(*args, limit=limit, diagnostic=True)
        result = self.execute(fake, environment(True), diagnostic_git, True)
        self.assertTrue(result["fixtureShapeVerified"])
        self.assertFalse(result["dispatchAuthorized"])
        self.assertFalse(result["operationAuthorityVerified"])
        self.assertFalse(result["installedStateVerified"])
        self.assertEqual(set(fake.counts), set(source.GET_PATHS) | {"threads", "branch", "self", "storage"})
        for env, mode, read in ((environment(), True, diagnostic_git), (environment(True), False, fictional_git),
                                ({**environment(True), "GITHUB_RUN_ATTEMPT": "2"}, True, diagnostic_git),
                                ({**environment(True), "PUSH_BEFORE": smoke.ACTIVATION_BASE}, True, diagnostic_git)):
            blocked = Fake(diagnostic=mode)
            with self.assertRaises(smoke.Stop) as err:
                self.execute(blocked, env, read, mode)
            self.assertEqual("native-source", err.exception.stage)
            self.assertEqual([], blocked.calls)

    def test_qualification_version_pin_preserves_required_merge_proof(self):
        qualification_git = lambda *args, limit: fictional_git(*args, limit=limit, qualification=True)
        fake = Fake(qualification=True)
        result = self.execute(fake, environment(qualification=True), qualification_git, qualification=True)
        self.assertTrue(result["fixtureShapeVerified"])
        self.assertFalse(result["dispatchAuthorized"])
        self.assertFalse(result["operationAuthorityVerified"])
        pr_path = f"/repos/{source.REPO}/{source.GET_PATHS['pr']}"
        pr_reads = [c for c in fake.calls if c[2] == pr_path]
        self.assertEqual(2, len(pr_reads))
        self.assertTrue(all(c[1] == "GET" and c[3]["X-GitHub-Api-Version"] == "2022-11-28" for c in pr_reads))
        self.assertTrue(all(c[3]["X-GitHub-Api-Version"] == "2026-03-10" for c in fake.calls
                            if c[0] == smoke.API_HOST and c[2] != pr_path))
        # Reproduce exact previous native historical-pr refusal when the
        # documented newer response omits the mandatory merge_commit_sha.
        previous = Fake(qualification=True)
        with patch.object(smoke, "PR_API_VERSION", "2026-03-10"), self.assertRaises(smoke.Stop) as err:
            self.execute(previous, environment(qualification=True), qualification_git, qualification=True)
        self.assertEqual("historical-pr", err.exception.stage)
        self.assertNotIn("receipt", previous.counts)
        for value in (None, "0"*40):
            bad = Fake(qualification=True)
            bad.evidence["pr"]["merge_commit_sha"] = value
            with self.assertRaises(smoke.Stop) as err:
                self.execute(bad, environment(qualification=True), qualification_git, qualification=True)
            self.assertEqual("historical-pr", err.exception.stage)
            self.assertNotIn("receipt", bad.counts)
        bad = Fake(qualification=True)
        bad.late = "pr", lambda row: row.pop("merge_commit_sha")
        with self.assertRaises(smoke.Stop) as err:
            self.execute(bad, environment(qualification=True), qualification_git, qualification=True)
        self.assertEqual("completion-pr", err.exception.stage)
        self.assertEqual(1, bad.counts["receipt"])

    def test_qualification_source_is_separate_and_cannot_reuse_previous_attempt(self):
        qualification_git = lambda *args, limit: fictional_git(*args, limit=limit, qualification=True)
        for env, diagnostic, qualification, read in (
            (environment(), False, True, qualification_git),
            (environment(True), False, True, qualification_git),
            (environment(qualification=True), False, False, fictional_git),
            (environment(qualification=True), True, True, qualification_git),
            ({**environment(qualification=True), "GITHUB_RUN_ATTEMPT": "2"}, False, True, qualification_git),
            ({**environment(qualification=True), "PUSH_BEFORE": smoke.DIAGNOSTIC_BASE}, False, True, qualification_git),
        ):
            fake = Fake(qualification=True)
            with self.assertRaises(smoke.Stop) as err:
                self.execute(fake, env, read, diagnostic, qualification)
            self.assertEqual("native-source", err.exception.stage)
            self.assertEqual([], fake.calls)

    def test_fixed_substage_diagnostics_refuse_without_response_or_authority(self):
        cases = (
            ("pr", lambda f: f.evidence["pr"].update(merged=False)),
            ("review-ledger", lambda f: f.evidence["reviews"][0].update(state="DISMISSED")),
            ("reviewer-eligibility", lambda f: f.evidence["permission"].update(permission="read")),
            ("graphql-envelope", lambda f: f.evidence["threads"].update(errors=None)),
            ("graphql-reported-errors", lambda f: f.evidence["threads"].update(errors=[{"message": "private-fixture"}])),
            ("graphql-forbidden", lambda f: f.evidence["threads"].update(errors=[{"type": "FORBIDDEN", "message": "private-fixture"}])),
            ("graphql-not-found", lambda f: f.evidence["threads"].update(errors=[{"type": "NOT_FOUND", "message": "private-fixture"}])),
            ("graphql-identity", lambda f: f.evidence["threads"]["data"]["repository"].update(databaseId=0)),
            ("graphql-threads", lambda f: f.evidence["threads"]["data"]["repository"]["pullRequest"]["reviewThreads"].update(totalCount=1)),
            ("ci-metadata", lambda f: f.evidence["ci"].update(run_attempt=2)),
            ("archive-sha", lambda f: f.evidence.update(receipt=b"x"*len(f.evidence["receipt"]))),
            ("receipt-content", lambda f: setattr(f, "expected", replace(f.expected, receipt_sha256="sha256:"+"0"*64))),
        )
        for suffix, change in cases:
            with self.subTest(suffix=suffix):
                fake = Fake(diagnostic=True)
                change(fake)
                with self.assertRaises(smoke.Stop) as err:
                    self.execute(fake, environment(True), lambda *a, limit: fictional_git(*a, limit=limit, diagnostic=True), True)
                self.assertEqual("historical-" + suffix, err.exception.stage)
                self.assertEqual("Historical metadata smoke unconfirmed.", str(err.exception))
                self.assertIsNone(err.exception.status)
                self.assertEqual(suffix in ("archive-sha", "receipt-content"), "receipt" in fake.counts)

    def test_unexpected_headers_body_and_paginated_metadata_fail_closed(self):
        for header in (("Link", "<https://example.invalid>; rel=next"), ("Location", LOCATION),
                       ("Content-Type", "application/json"), ("Content-Encoding", "gzip"),
                       ("Content-Length", "999999999")):
            fake = Fake()
            fake.bad_header = "pr", [header]
            with self.assertRaises(smoke.Stop):
                self.execute(fake)
            self.assertEqual([], fake.responses[-1][1].reads)
            self.assertNotIn("receipt", fake.counts)
        raw = b"x" * 20
        r = Response(headers=[], raw=raw)
        with self.assertRaises(source.Unconfirmed):
            smoke.bounded_body(r, {}, 10)
        self.assertEqual([11], r.reads)
        for headers in ({"content-length": ["21"]},
                        {"content-length": ["20"], "transfer-encoding": ["chunked"]},
                        {"content-encoding": ["gzip"]}):
            with self.assertRaises(source.Unconfirmed):
                smoke.bounded_body(Response(headers=[], raw=raw), headers, 20)

    def test_raw_bounded_command_without_token_or_network(self):
        env = {"PATH": os.defpath}
        self.assertEqual((0, b"ok"), smoke.bounded_command([sys.executable, "-c", "print('ok',end='')"], env, 2))
        with self.assertRaises(source.Unconfirmed):
            smoke.bounded_command([sys.executable, "-c", "print('x'*5000)"], env, 10)
        with self.assertRaises(source.Unconfirmed):
            smoke.bounded_command([sys.executable, "-c", "import time; time.sleep(5)"], env, 10, timeout=0.05)
        self.assertEqual((1, b""), smoke.bounded_command(
            [sys.executable, "-c", "import sys; sys.stderr.write('fictional secret'); sys.exit(1)"], env, 10))

    def test_workflow_has_exact_own_delta_and_separate_token_free_guard(self):
        for mode in ((False, False), (True, False), (False, True)):
            self.check_workflow(*mode)

    def check_workflow(self, diagnostic, qualification):
        workflow, _, _ = smoke.activation(diagnostic, qualification)
        path = Path(__file__).resolve().parents[2] / workflow
        text = path.read_text()
        self.assertIn("branches: [main]", text)
        self.assertIn("- '" + workflow + "'", text)
        for expected in ("contents: read", "actions: read", "pull-requests: read", "github.ref_protected",
                         "github.run_attempt == 1", "persist-credentials: false", "fetch-depth: 2",
                         "PUSH_BEFORE:", "PUSH_AFTER:", "PUSH_FORCED:", "--check-push-source"):
            self.assertIn(expected, text)
        self.assertEqual(1, text.count("SMOKE_READ_TOKEN:"))
        self.assertLess(text.index("--check-push-source"), text.index("SMOKE_READ_TOKEN:"))
        for forbidden in ("workflow_dispatch", "workflow_run", "pull_request:", "schedule:", "secrets.",
                          "id-token:", ": write", "azure/login", "environment:", "upload-artifact", "GH_TOKEN:"):
            self.assertNotIn(forbidden, text)


class ActualGitDelta(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.env = {"PATH": os.defpath, "HOME": t.name, "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ALLOW_PROTOCOL": "",
                    "GIT_AUTHOR_NAME": "fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
                    "GIT_COMMITTER_NAME": "fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid"}
        self.git("init", "-q")
        self.write("initial.md")
        self.base = self.commit("fixture initial base")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, env=self.env, check=True,
                              capture_output=True, timeout=10).stdout.decode().strip()

    def write(self, path):
        dest = self.root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("fictional")

    def commit(self, label):
        self.git("add", ".")
        self.git("-c", "commit.gpgsign=false", "commit", "-qm", label)
        return self.git("rev-parse", "HEAD")

    def exact_delta(self):
        for path in smoke.ACTIVATION_PATHS:
            self.write(path)
        return self.commit("fictional one-time smoke addition")

    def guard(self, head, diagnostic=False, qualification=False):
        old = os.getcwd()
        try:
            os.chdir(self.root)
            with patch.object(smoke, "QUALIFICATION_BASE" if qualification else "DIAGNOSTIC_BASE" if diagnostic else "ACTIVATION_BASE", self.base):
                smoke.confirm_activation_delta(head, diagnostic=diagnostic, qualification=qualification)
        finally:
            os.chdir(old)

    def test_exact_one_time_immutable_squash_positive(self):
        self.guard(self.exact_delta())

    def test_actual_distinct_diagnostic_addition_guard(self):
        self.write(smoke.WORKFLOW)
        self.base = self.commit("original smoke retained unchanged")
        for path in smoke.DIAGNOSTIC_PATHS:
            self.write(path)
        head = self.commit("fictional separate diagnostic addition")
        self.guard(head, True)
        with self.assertRaises(source.Unconfirmed):
            self.guard(head)
        self.write("docs/unrelated.md")
        later = self.commit("unrelated later push")
        with self.assertRaises(source.Unconfirmed):
            self.guard(later, True)

    def test_actual_distinct_qualification_addition_guard(self):
        self.write(smoke.WORKFLOW)
        self.write(smoke.DIAGNOSTIC_WORKFLOW)
        self.base = self.commit("both older workflows retained")
        for path in smoke.QUALIFICATION_PATHS:
            self.write(path)
        head = self.commit("fictional separate version qualification addition")
        self.guard(head, qualification=True)
        with self.assertRaises(source.Unconfirmed):
            self.guard(head, diagnostic=True)
        with self.assertRaises(source.Unconfirmed):
            self.guard(head)
        self.write("docs/unrelated.md")
        later = self.commit("unrelated later push")
        with self.assertRaises(source.Unconfirmed):
            self.guard(later, qualification=True)

    def test_filter_fallback_unrelated_or_mixed_push_refuses(self):
        self.write("docs/unrelated.md")
        unrelated = self.commit("unrelated path")
        with self.assertRaises(source.Unconfirmed):
            self.guard(unrelated)
        self.git("reset", "--hard", self.base)
        self.write("docs/unrelated.md")
        for path in smoke.ACTIVATION_PATHS:
            self.write(path)
        mixed = self.commit("mixed push")
        with self.assertRaises(source.Unconfirmed):
            self.guard(mixed)

    def test_wrong_existing_workflow_or_wrong_parent_or_mode_refuses(self):
        exact = self.exact_delta()
        self.write("another.md")
        later = self.commit("later unrelated push retaining workflow")
        with self.assertRaises(source.Unconfirmed):
            self.guard(later)
        tree = self.git("rev-parse", exact + "^{tree}")
        merge = self.git("commit-tree", tree, "-p", self.base, "-p", exact, "-m", "merge commit")
        with self.assertRaises(source.Unconfirmed):
            self.guard(merge)
        self.git("reset", "--hard", self.base)
        for path in smoke.ACTIVATION_PATHS:
            self.write(path)
        (self.root / smoke.WORKFLOW).chmod(0o755)
        wrong_mode = self.commit("executable workflow path")
        with self.assertRaises(source.Unconfirmed):
            self.guard(wrong_mode)


if __name__ == "__main__":
    unittest.main()
