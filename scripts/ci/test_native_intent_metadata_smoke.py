"""Guarded entrypoint and transport fixtures; no real token/network/native run."""
import copy
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import intent_native_metadata_smoke as source
import native_intent_metadata_smoke as smoke
from test_intent_native_metadata_smoke import fixture


SOURCE = "9"*40
RUN = 9901


def environment(temp):
    return {"GITHUB_ACTIONS": "true", "RUNNER_KIND": "github-hosted",
            "GITHUB_REPOSITORY": source.REPO, "GITHUB_REPOSITORY_ID": str(source.REPO_ID),
            "GITHUB_REF": "refs/heads/main", "GITHUB_REF_PROTECTED": "true",
            "GITHUB_EVENT_NAME": "push", "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_WORKFLOW_REF": smoke.WORKFLOW_REF, "GITHUB_WORKFLOW_SHA": SOURCE,
            "GITHUB_SHA": SOURCE, "GITHUB_RUN_ID": str(RUN), "GH_TOKEN": "fictional-no-live-token",
            "RUNNER_TEMP": temp, "GITHUB_TOKEN": "fictional-unused", "AZURE_CLIENT_SECRET": "fictional-unused"}


def response(value, *, status=200, br=b"\r\n", extra=b""):
    return b"HTTP/2.0 " + str(status).encode() + b" fixture" + br + b"Content-Type: application/json" + br + extra + br + json.dumps(value).encode()


class Fake:
    def __init__(self):
        self.evidence, self.expected = fixture()
        self.calls = []
        self.counts = {}
        self.config = None
        self.failure = None
        self.late = None

    def __call__(self, args, env, limit):
        assert env["GH_TOKEN"] == "fictional-no-live-token"
        assert env["GH_HOST"] == "github.com"
        assert "GITHUB_TOKEN" not in env and "AZURE_CLIENT_SECRET" not in env
        assert env["GH_CONFIG_DIR"] == env["HOME"] and Path(env["HOME"]).is_dir()
        self.config = env["HOME"]
        assert args[:7] == ["gh", "api", "--hostname", "github.com", "-H",
                            "X-GitHub-Api-Version: " + smoke.API_VERSION, "--method"]
        self.calls.append(args)
        if args[7] == "POST":
            assert args[8:] == ["--include", "graphql", "-f", "query=" + source.THREAD_QUERY]
            key = "threads"
        else:
            assert args[7] == "GET"
            path = args[-1]
            if path == f"/repos/{source.REPO}/branches/main":
                key = "branch"
            elif path == f"/repos/{source.REPO}/actions/runs/{RUN}/attempts/1":
                key = "self"
            else:
                exact = [k for k,v in source.GET_PATHS.items() if path == "/repos/" + source.REPO + "/" + v]
                assert len(exact) == 1
                key = exact[0]
            assert args[8:] == ([path] if key == "receipt" else ["--include", path])
        self.counts[key] = self.counts.get(key, 0) + 1
        if key == self.failure:
            return 1, response({"message": "fictional hidden denial"}, status=403)
        if key == "branch":
            data = {"name": "main", "protected": True, "commit": {"sha": SOURCE}}
        elif key == "self":
            repo = {"id": source.REPO_ID, "full_name": source.REPO}
            data = {"id": RUN, "repository": repo, "head_repository": dict(repo), "head_sha": SOURCE,
                    "head_branch": "main", "event": "push", "path": smoke.WORKFLOW,
                    "run_attempt": 1, "status": "in_progress"}
        else:
            data = copy.deepcopy(self.evidence[key])
        if self.late and self.late[0] == key and self.counts[key] == 2:
            self.late[1](data)
        if key == "receipt":
            assert limit == self.expected.size
            return 0, data
        assert limit == smoke.MAX_JSON + smoke.MAX_HEADER
        return 0, response(data)


class NativeSmokeFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env = environment(self.temp.name)

    def execute(self, fake, env=None):
        with patch.object(smoke, "HISTORICAL_RECEIPT", fake.expected):
            return smoke.smoke(self.env if env is None else env, SOURCE, execute=fake)

    def test_exact_native_guarded_fixed_reads_fictional_transport_only(self):
        fake = Fake()
        got = self.execute(fake)
        self.assertEqual("historical-native-metadata-transport-fixture-only", got["classification"])
        self.assertTrue(got["fixtureShapeVerified"])
        self.assertFalse(got["nativeTransportVerified"])
        self.assertFalse(got["historicalMetadataVerified"])
        # This is a synthetic transport fixture, never actual native or
        # operational evidence; the wrapper's real CLI is not invoked.
        for flag in ("operationAuthorityVerified", "installedStateVerified", "dispatchAuthorized"):
            self.assertFalse(got[flag])
        self.assertEqual(set(fake.counts), set(source.GET_PATHS) | {"threads", "branch", "self"})
        self.assertEqual(fake.counts["receipt"], 1)
        for key in set(fake.counts) - {"receipt"}:
            self.assertEqual(2, fake.counts[key], key)
        self.assertFalse(Path(fake.config).exists())
        self.assertEqual(set(Path(self.temp.name).iterdir()), set())

    def test_wrong_source_or_event_refuses_before_any_native_reads(self):
        for field, bad in (
            ("GITHUB_REF_PROTECTED", "false"), ("GITHUB_EVENT_NAME", "workflow_dispatch"),
            ("GITHUB_EVENT_NAME", "pull_request"), ("GITHUB_RUN_ATTEMPT", "2"),
            ("GITHUB_WORKFLOW_REF", "wrong"), ("GITHUB_WORKFLOW_SHA", "8"*40),
            ("GITHUB_REPOSITORY", "fork/repo"), ("GITHUB_REPOSITORY_ID", "1"),
            ("RUNNER_KIND", "self-hosted"), ("GITHUB_REF", "refs/heads/feature/x"),
            ("GITHUB_RUN_ID", "../other"), ("GH_TOKEN", ""), ("RUNNER_TEMP", "relative"),
        ):
            with self.subTest(field=field):
                fake = Fake()
                with self.assertRaises(smoke.Stop) as err:
                    self.execute(fake, {**self.env, field: bad})
                self.assertEqual("native-source", err.exception.stage)
                self.assertEqual([], fake.calls)
        with self.assertRaises(source.Unconfirmed):
            smoke.source_context(self.env, "8"*40)

    def test_refused_permission_https_status_without_receipt_or_retry(self):
        fake = Fake()
        fake.failure = "permission"
        with self.assertRaises(smoke.Stop) as err:
            self.execute(fake)
        self.assertEqual(("metadata-permission", 403), (err.exception.stage, err.exception.status))
        self.assertEqual(1, fake.counts["permission"])
        self.assertNotIn("receipt", fake.counts)

    def test_bad_eligibility_or_artifact_metadata_refuses_before_download(self):
        for change in (lambda f: f.evidence["permission"].update(permission="read"),
                       lambda f: f.evidence["artifacts"]["artifacts"][0].update(expired=True)):
            fake = Fake()
            change(fake)
            with self.assertRaises(smoke.Stop) as err:
                self.execute(fake)
            self.assertEqual("historical-evidence", err.exception.stage)
            self.assertNotIn("receipt", fake.counts)

    def test_late_objection_revoked_permission_or_moving_main_holds(self):
        for key, change, stage in (
            ("reviews", lambda x: x[0].update(state="DISMISSED"), "completion-evidence"),
            ("permission", lambda x: x.update(permission="read"), "completion-evidence"),
            ("threads", lambda x: x.update(errors=[{"message": "fictional"}]), "completion-evidence"),
            ("branch", lambda x: x["commit"].update(sha="8"*40), "native-current-main"),
            ("self", lambda x: x.update(run_attempt=2), "native-self-run"),
        ):
            fake = Fake()
            fake.late = key, change
            with self.assertRaises(smoke.Stop) as err:
                self.execute(fake)
            self.assertEqual(stage, err.exception.stage)
            self.assertEqual(1, fake.counts["receipt"])

    def test_included_http_json_headers_and_complete_page(self):
        for br in (b"\n", b"\r\n"):
            self.assertEqual({"ok": True}, smoke.json_response(response({"ok": True}, br=br), 0, "metadata-pr"))
        for value in (
            b"not a response", response({}, extra=b"Link: <https://example.invalid>; rel=next\r\n"),
            b"HTTP/2 200 OK\nContent-Type: application/json\n\n{\"a\":1,\"a\":2}",
            b"HTTP/2 200 OK\nContent-Type: text/html\n\n{}",
            b"HTTP/2 302 Found\nContent-Type: application/json\n\n{}",
            b"HTTP/2 200 OK\nContent-Type: application/json\nContent-Type: application/json\n\n{}",
        ):
            with self.subTest(value=value[:30]), self.assertRaises((source.Unconfirmed, smoke.Stop, ValueError)):
                smoke.json_response(value, 0, "metadata-pr")

    def test_raw_bounded_command_without_token_or_network(self):
        env = {"PATH": os.defpath}
        self.assertEqual((0, b"ok"), smoke.bounded_command([sys.executable, "-c", "print('ok',end='')"], env, 2))
        with self.assertRaises(source.Unconfirmed):
            smoke.bounded_command([sys.executable, "-c", "print('x'*5000)"], env, 10)
        with self.assertRaises(source.Unconfirmed):
            smoke.bounded_command([sys.executable, "-c", "import time; time.sleep(5)"], env, 10, timeout=0.05)
        self.assertEqual((1, b""), smoke.bounded_command(
            [sys.executable, "-c", "import sys; sys.stderr.write('fictional secret'); sys.exit(1)"], env, 10))

    def test_workflow_does_not_run_feature_or_allow_write(self):
        path = Path(__file__).resolve().parents[2] / smoke.WORKFLOW
        text = path.read_text()
        self.assertIn("branches: [main]", text)
        self.assertIn("- '" + smoke.WORKFLOW + "'", text)
        for expected in ("contents: read", "actions: read", "pull-requests: read", "github.ref_protected",
                         "github.run_attempt == 1", "persist-credentials: false", "GH_TOKEN: "):
            self.assertIn(expected, text)
        for forbidden in ("workflow_dispatch", "workflow_run", "pull_request:", "schedule:", "secrets.",
                          "id-token:", ": write", "azure/login", "environment:", "upload-artifact",
                          "intelliman-hosted-operator-promotion"):
            self.assertNotIn(forbidden, text)


if __name__ == "__main__":
    unittest.main()
