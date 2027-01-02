"""Invented protected caller fixtures only; no actual network or credentials."""
import base64
from copy import deepcopy
from dataclasses import replace
import hashlib
import io
import http.client
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace

import independent_sender_native_caller as caller
from checked_release_pin import role_normalized
from independent_sender_evidence_contract import _Selection
from independent_sender_native_receipts import _resource_identity, _sha
from independent_sender_native_producer import _CapturedResponse, _UnqualifiedCapture, _scope_digest

SHA = "a" * 40
TENANT, SUB, CLIENT = ("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
                       "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
                       "cccccccc-cccc-cccc-cccc-cccccccccccc")
APP = f"/subscriptions/{SUB}/resourceGroups/rg-intelliman-test/providers/Microsoft.App/containerApps/intelliman-sender-test"
BLOB = b"invented future reviewed workflow\n"
BLOB_SHA = hashlib.sha1(b"blob " + str(len(BLOB)).encode() + b"\0" + BLOB).hexdigest()
RECORD = role_normalized({"attempt": 1, "environment": "TEST", "image": "docker.io/niobiumnz/intelliman@sha256:" + "d" * 64,
                          "image_id": "sha256:" + "e" * 64, "queueContract": "SourcePublicationV3",
                          "role": "sender", "run": 100, "source": "f" * 40}, "sender-test")
SELECTION = _Selection("TEST", "sender", "SourcePublicationV3", "f" * 40, _sha(RECORD), "sha256:" + "d" * 64, _resource_identity(APP))


class Fixture:
    def __init__(self, home):
        config = Path(home) / "azure"
        config.mkdir(mode=0o700, exist_ok=True)
        self.expected = caller._ExpectedInvocation(SHA, BLOB_SHA, 11, 22, 33, SELECTION, "8" * 64,
                                                   TENANT, SUB, CLIENT, str(config), home)
        self.env = {"GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY": caller._REPOSITORY,
          "GITHUB_REPOSITORY_ID": str(caller._REPOSITORY_ID), "GITHUB_REF": "refs/heads/main",
          "GITHUB_REF_PROTECTED": "true", "GITHUB_SHA": SHA, "GITHUB_WORKFLOW_SHA": SHA,
          "GITHUB_WORKFLOW_REF": caller._REPOSITORY + "/" + caller._WORKFLOW + "@refs/heads/main",
          "GITHUB_RUN_ID": "22", "GITHUB_RUN_ATTEMPT": "1", "GITHUB_EVENT_NAME": "workflow_dispatch",
          "GITHUB_JOB": caller._JOB, "GITHUB_SERVER_URL": "https://github.com", "GITHUB_API_URL": "https://api.github.com",
          "STAGE": "TEST", "RESOURCE_GROUP": caller._GROUP, "LOCATION": "westus2",
          "AZURE_RESOURCE_PREFIX": "intelliman", "EXPECTED_TENANT": TENANT, "EXPECTED_SUBSCRIPTION": SUB,
          "EXPECTED_CLIENT": CLIENT, "AZURE_CONFIG_DIR": str(config), "HOME": home, "GH_TOKEN": "invented-gh-token",
          "GITHUB_TOKEN": "other-invented-token", "HTTPS_PROXY": "invented-proxy", "PYTHONPATH": "invented-path"}
        repo = {"id": caller._REPOSITORY_ID, "full_name": caller._REPOSITORY}
        self.branch = {"name": "main", "protected": True, "commit": {"sha": SHA}}
        self.run = {"id": 22, "workflow_id": 11, "path": caller._WORKFLOW, "head_branch": "main",
                    "head_sha": SHA, "event": "workflow_dispatch", "run_attempt": 1, "status": "in_progress",
                    "conclusion": None, "repository": repo, "head_repository": repo}
        self.latest = deepcopy(self.run)
        self.job = {"id": 33, "run_id": 22, "run_attempt": 1, "head_sha": SHA, "head_branch": "main",
                    "name": caller._JOB, "status": "in_progress", "conclusion": None,
                    "steps": [{"name": name, "number": n, "status": "completed" if n < 3 else "in_progress",
                               "conclusion": "success" if n < 3 else None} for n, name in enumerate(caller._STEPS, 1)]}
        self.routes = {"": repo | {"default_branch": "main"}, "/branches/main": self.branch,
          "/contents/" + caller._WORKFLOW + "?ref=" + SHA: {"type": "file", "path": caller._WORKFLOW,
            "name": "independent-sender-native-readback.yml", "sha": BLOB_SHA, "encoding": "base64", "content": base64.b64encode(BLOB).decode(), "size": len(BLOB)},
          "/actions/workflows/independent-sender-native-readback.yml": {"id": 11, "name": caller._WORKFLOW_NAME,
            "path": caller._WORKFLOW, "state": "active"}, "/actions/runs/22": self.latest, "/actions/runs/22/attempts/1": self.run,
          "/actions/runs/22/attempts/1/jobs?per_page=100": {"total_count": 1, "jobs": [self.job]}}
        self.account = {"environmentName": "AzureCloud", "state": "Enabled", "tenantId": TENANT,
                        "id": SUB, "user": {"type": "servicePrincipal", "name": CLIENT}}
        self.group = {"id": f"/subscriptions/{SUB}/resourceGroups/rg-intelliman-test", "location": "westus2", "name": "rg-intelliman-test"}
        self.calls = []
        self.capture_mutation = lambda: None
        self.checkout = SHA
        self.checked_blob = BLOB_SHA
        self.checked_record = RECORD
        self.dirty = b""
        self.bearer = "invented.arm.bearer"

    def metadata(self, path, token, deadline):
        assert token == "invented-gh-token" and path in self.routes
        self.calls.append(("native", path))
        return deepcopy(self.routes[path])

    def command(self, args, env, deadline):
        self.calls.append(("command", args))
        assert "GH_TOKEN" not in env and "GITHUB_TOKEN" not in env and "PYTHONPATH" not in env and "HTTPS_PROXY" not in env
        assert env["PATH"] == "/usr/bin:/bin"
        if args[0] == caller._GIT:
            assert "AZURE_CONFIG_DIR" not in env
            if args[1:] == ("rev-parse", "HEAD"): return (self.checkout + "\n").encode()
            if args[1:] == ("rev-parse", "HEAD:" + caller._WORKFLOW): return (self.checked_blob + "\n").encode()
            if args[1:] == ("show", "HEAD:scripts/ci/sender-release-test.json"): return self.checked_record
            if args[1:] == ("-c", "core.fsmonitor=false", "status", "--porcelain=v1", "--untracked-files=all"): return self.dirty
            raise AssertionError("unexpected git command")
        assert args[0] == caller._AZ
        assert env["AZURE_CONFIG_DIR"] == self.expected.azure_config_dir and env["AZURE_EXTENSION_USE_DYNAMIC_INSTALL"] == "no"
        assert set(env) == {"PATH", "HOME", "LANG", "LC_ALL", "AZURE_CONFIG_DIR", "AZURE_EXTENSION_USE_DYNAMIC_INSTALL",
                            "AZURE_CORE_COLLECT_TELEMETRY", "AZURE_CORE_ONLY_SHOW_ERRORS"}
        assert args[-3:] == ("--only-show-errors", "--output", "json")
        commands = {("account", "show"): self.account,
            ("group", "show", "--name", caller._GROUP, "--subscription", SUB): self.group,
            ("account", "get-access-token", "--resource", "https://management.azure.com/", "--subscription", SUB, "--query", "accessToken"): self.bearer}
        return json.dumps(commands[args[1:-3]]).encode()

    def capture(self, scope, bearer):
        assert scope.app_id == APP and scope.selection == SELECTION and bearer == self.bearer
        self.calls.append(("capture", scope))
        self.capture_mutation()
        body = _CapturedResponse("desired-app", 1, None, None, "1"*64, "2"*64, "3"*64, "4"*64, 200, 2, _sha(b"{}"), b"{}")
        return _UnqualifiedCapture(_scope_digest(scope), body, (body,), body, (body,), ("5"*64,), "5"*64, "6"*64)

    def run_call(self, expected=None, raw=RECORD):
        with patch.object(caller, "_metadata", self.metadata), patch.object(caller, "_bounded_command", self.command), \
                patch.object(caller, "_trusted_executable", side_effect=lambda value: value), patch.object(caller, "_capture", self.capture):
            return caller._call(self.expected if expected is None else expected, raw, self.env)

    def azure_calls(self):
        return [v for kind, v in self.calls if kind == "command" and v[0] == caller._AZ]

    def token_calls(self):
        return [v for v in self.azure_calls() if v[2] == "get-access-token"]

    def capture_calls(self):
        return [v for kind, v in self.calls if kind == "capture"]


class NativeCallerTests(unittest.TestCase):
    def fixture(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        return Fixture(temp.name)

    def refuse(self, f, expected=None, raw=RECORD):
        try:
            f.run_call(expected, raw)
        except ValueError as err:
            self.assertEqual(str(err), caller._FAILURE)
            self.assertIsNone(err.__context__)
            self.assertIsNone(err.__cause__)
        else:
            self.fail("unexpected candidate")

    def test_exact_scope_once_and_private_unqualified_result(self):
        f = self.fixture()
        result = f.run_call()
        self.assertEqual(len(f.token_calls()), 1)
        self.assertEqual(len(f.capture_calls()), 1)
        self.assertEqual(len(f.azure_calls()), 7)
        self.assertEqual(result.response_count, 4)
        self.assertEqual(result.selection, SELECTION)
        self.assertEqual(result.observation_identity_sha256, "8" * 64)
        self.assertFalse(result.actual_provenance_verified or result.actual_completeness_verified
                         or result.actual_currentness_verified or result.actual_continuity_verified or result.authority_verified)
        for private in (TENANT, SUB, CLIENT, f.bearer, f.env["GH_TOKEN"], f.expected.azure_config_dir, "raw="):
            self.assertNotIn(private, repr(result))
        self.assertNotIn(SUB, repr(f.expected))
        self.assertEqual(f.capture_calls()[0].caller_scope_sha256, result.caller_scope_sha256)
        self.assertEqual(f.capture_calls()[0].account_scope_sha256, result.account_scope_sha256)

    def test_selected_release_and_source_before_azure(self):
        for bad in (replace(SELECTION, environment="PROD"), replace(SELECTION, resource_identity_sha256="0"*64),
                    replace(SELECTION, source_commit="0"*40), replace(SELECTION, image_digest="sha256:"+"1"*64)):
            f = self.fixture()
            self.refuse(f, replace(f.expected, selection=bad))
            self.assertEqual(f.calls, [])
        f = self.fixture(); self.refuse(f, raw=RECORD+b" "); self.assertEqual(f.calls, [])
        for key, value in (("checkout", "b"*40), ("checked_blob", "b"*40), ("checked_record", RECORD+b" "), ("dirty", b"M invented")):
            f = self.fixture(); setattr(f, key, value); self.refuse(f); self.assertFalse(f.azure_calls())

    def test_environment_scope_and_native_refuse_before_azure(self):
        for key, wrong in (("GITHUB_REPOSITORY_ID", "1"), ("GITHUB_REF", "refs/heads/feature/test"),
                           ("GITHUB_REF_PROTECTED", "false"), ("GITHUB_WORKFLOW_REF", "other"),
                           ("GITHUB_WORKFLOW_SHA", "b"*40), ("GITHUB_RUN_ATTEMPT", "2"), ("GITHUB_JOB", "other"),
                           ("GITHUB_EVENT_NAME", "push"), ("STAGE", "PROD"), ("EXPECTED_CLIENT", SUB),
                           ("AZURE_CONFIG_DIR", "/invented"), ("HOME", "/invented"), ("GH_TOKEN", "bad\n"),
                           ("TEST_CANDIDATE_SHA", "b"*40)):
            f = self.fixture(); f.env[key] = wrong; self.refuse(f); self.assertFalse(f.calls)
        for mutate in (lambda f: f.branch.update(protected=False),
                       lambda f: f.branch["commit"].update(sha="b"*40),
                       lambda f: f.run.update(event="push"), lambda f: f.run.update(run_attempt=True),
                       lambda f: f.run.update(head_repository={"id":1,"full_name":"other"}),
                       lambda f: f.run.update(status="completed"), lambda f: f.latest.update(run_attempt=2),
                       lambda f: f.latest.update(head_sha="b"*40), lambda f: f.latest.update(status="completed"), lambda f: f.job.update(id=34),
                       lambda f: f.job.update(head_branch="feature/test"), lambda f: f.job.update(run_attempt=2),
                       lambda f: f.job["steps"][0].update(conclusion="skipped"),
                       lambda f: f.job["steps"][1].update(number=3), lambda f: f.job["steps"].reverse(),
                       lambda f: f.job["steps"].append({"name":"other","number":10,"status":"in_progress"}),
                       lambda f: f.routes["/actions/runs/22/attempts/1/jobs?per_page=100"].update(jobs={"length":1,"0":f.job}),
                       lambda f: f.routes["/contents/"+caller._WORKFLOW+"?ref="+SHA].update(content="YWJj"),
                       lambda f: f.routes["/actions/workflows/independent-sender-native-readback.yml"].update(state="disabled")):
            f = self.fixture(); mutate(f); self.refuse(f); self.assertFalse(f.azure_calls())

    def test_wrong_account_group_or_bearer_refuse(self):
        for mutate in (lambda f: f.account.update(environmentName="AzureUSGovernment"),
                       lambda f: f.account.update(state="Disabled"), lambda f: f.account.update(id=CLIENT),
                       lambda f: f.account.update(tenantId=SUB), lambda f: f.account["user"].update(type="user"),
                       lambda f: f.account["user"].update(name=SUB), lambda f: f.group.update(location="westus"),
                       lambda f: f.group.update(id="/other"), lambda f: f.group.update(name="other")):
            f = self.fixture(); mutate(f); self.refuse(f); self.assertFalse(f.token_calls()); self.assertFalse(f.capture_calls())
        f = self.fixture(); f.bearer = "bad bearer\n"; self.refuse(f)
        self.assertEqual(len(f.token_calls()), 1); self.assertFalse(f.capture_calls())

    def test_post_capture_drift_refuses_no_repeat(self):
        for mutation in (lambda f: f.branch.update(protected=False), lambda f: f.job["steps"][2].update(number=4),
                         lambda f: f.account["user"].update(name=SUB), lambda f: f.env.update(STAGE="PROD"),
                         lambda f: f.latest.update(run_attempt=2),
                         lambda f: setattr(f,"checkout","b"*40)):
            f = self.fixture(); f.capture_mutation = lambda: mutation(f); self.refuse(f)
            self.assertEqual(len(f.capture_calls()),1); self.assertEqual(len(f.token_calls()),1)

    def test_strict_json_and_private_directory(self):
        for raw in (b'{"id":1,"id":2}', b'{"id":1,"\\u0069d":2}', b'{"id":NaN}', b'{"x":"\\ud800"}',
                    b" "*(caller._MAX_METADATA+1), b"["*40+b"0"+b"]"*40):
            with self.assertRaises(ValueError): caller._json(raw)
        f = self.fixture(); os.chmod(f.expected.azure_config_dir,0o755)
        self.refuse(f); self.assertFalse(f.calls)

    def test_bounded_owned_child_local_invented_output_no_network(self):
        # No real git, az, native context or credential. Exercise only the
        # private process boundary using an invented tiny owned Python child.
        deadline = caller.time.monotonic()+3
        command = (sys.executable, "-I", "-S", "-B", "-c", "print('fiction')")
        self.assertEqual(caller._bounded_command(command, {}, deadline), b"fiction\n")
        for text in ("import sys;sys.stderr.write('private invented failure')",
                     "print('x'*200000)", "raise SystemExit(1)"):
            with self.assertRaises(ValueError):
                caller._bounded_command((sys.executable,"-I","-S","-B","-c",text),{},caller.time.monotonic()+3)

    def test_owned_group_cleanup_when_leader_exited_before_pipe_failure(self):
        # Mock only; no live descendant, PID or signal. waitid WNOWAIT keeps
        # the owned leader PID pinned until exact group termination.
        proc = Mock(pid=654321)
        order = []
        proc.wait.side_effect = lambda **kwargs: order.append("wait")
        ended = SimpleNamespace(si_pid=proc.pid, si_code=os.CLD_EXITED, si_status=0)
        with patch.object(caller.os, "waitid", side_effect=lambda *args: order.append("owned") or ended), \
             patch.object(caller.os, "getpgid", return_value=proc.pid), \
             patch.object(caller.os, "killpg", side_effect=lambda *args: order.append("kill")) as kill:
            caller._dispose_command(proc)
            kill.assert_called_once_with(proc.pid, caller.signal.SIGKILL)
            self.assertEqual(order, ["owned", "kill", "wait"])
            proc.poll.assert_not_called()
        with patch.object(caller.os,"waitid",side_effect=ChildProcessError), \
             patch.object(caller.os,"killpg") as kill:
            with self.assertRaises(ChildProcessError): caller._dispose_command(proc)
            kill.assert_not_called()
        proc = Mock(pid=654321)
        fake_selector = Mock()
        fake_selector.get_map.return_value = {"fictional-pipe": True}
        fake_selector.select.return_value = []
        fake_context = Mock()
        fake_context.__enter__ = Mock(return_value=fake_selector)
        fake_context.__exit__ = Mock(return_value=False)
        with patch.object(caller.subprocess, "Popen", return_value=proc), \
             patch.object(caller.selectors, "DefaultSelector", return_value=fake_context), \
             patch.object(caller.os, "waitid", return_value=ended), \
             patch.object(caller.os, "getpgid", return_value=proc.pid), \
             patch.object(caller.os, "killpg") as kill:
            with self.assertRaises(ValueError):
                caller._bounded_command(("fictional-command",), {}, caller.time.monotonic()+1)
            kill.assert_called_once_with(proc.pid, caller.signal.SIGKILL)
            proc.wait.assert_called_once_with(timeout=5)
            proc.stdout.close.assert_called_once()
            proc.stderr.close.assert_called_once()
            proc.poll.assert_not_called()

    def test_intercepted_fixed_metadata_transport_and_framing(self):
        class MemorySocket:
            def __init__(self, wire): self.wire = wire
            def makefile(self, mode): return io.BytesIO(self.wire)
        class Connection:
            def __init__(self, wire): self.wire = wire; self.sock = None; self.closed = False; self.calls = []
            def request(self, method, target, headers): self.calls.append((method, target, headers))
            def getresponse(self):
                response = http.client.HTTPResponse(MemorySocket(self.wire))
                response.begin()
                return response
            def close(self): self.closed = True
        raw = b'{"invented":true}'
        prefix = b"HTTP/1.1 200 OK\r\nContent-Length: " + str(len(raw)).encode() + b"\r\n"
        complete = prefix + b"\r\n" + raw
        chunked = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n" + format(len(raw),"x").encode() + b"\r\n" + raw + b"\r\n0\r\n\r\n"
        with patch.dict(os.environ, {}, clear=True):
            for wire in (complete, chunked):
                c = Connection(wire)
                with patch.object(caller.http.client, "HTTPSConnection", return_value=c) as conn:
                    self.assertEqual(caller._metadata("/branches/main", "fictional-credential", caller.time.monotonic()+3), {"invented":True})
                    self.assertEqual(conn.call_args.args[0], "api.github.com")
                    self.assertEqual(c.calls[0][0:2], ("GET", "/repos/niobium-nz/intelliman/branches/main"))
                    self.assertEqual(c.calls[0][2]["Authorization"], "Bearer fictional-credential")
                    self.assertTrue(c.closed)
            for wire in (prefix+b"content-length: 1\r\n\r\n"+raw, prefix+b"\r\n"+raw[:-1],
                         prefix+b"Link: <invented>; rel=next\r\n\r\n"+raw,
                         prefix+b"Content-Encoding: gzip\r\n\r\n"+raw,
                         b"HTTP/1.1 302 Found\r\nContent-Length: 0\r\n\r\n",
                         chunked[:-7], chunked[:-2], chunked[:-2]+b"X-Fiction: omitted terminal blank\r\n",
                         chunked[:-2]+b"X-Fiction: arbitrary trailer\r\n\r\n",
                         b"HTTP/1.1 200 OK\r\nContent-Length: 999999\r\n\r\n"):
                c = Connection(wire)
                with patch.object(caller.http.client, "HTTPSConnection", return_value=c):
                    with self.assertRaises((ValueError, http.client.HTTPException)):
                        caller._metadata("/branches/main","fictional-credential",caller.time.monotonic()+3)
                    self.assertTrue(c.closed); self.assertEqual(len(c.calls),1)

    def test_nonfixed_metadata_route_refuses_before_transport(self):
        for path in ("/issues", "//other", "/branches/feature", "/contents/other?ref="+SHA,
                     "/actions/runs/22/attempts/2", "/actions/runs/22/attempts/1/jobs?per_page=1",
                     "/branches/main?other=true", "https://other.invalid"):
            with patch.object(caller.http.client, "HTTPSConnection") as connection:
                with self.assertRaises(ValueError):
                    caller._metadata(path, "fictional", caller.time.monotonic()+1)
                connection.assert_not_called()

    def test_ca_override_refuses_before_metadata_transport(self):
        for key in ("SSL_CERT_FILE", "SSL_CERT_DIR"):
            with patch.dict(os.environ,{key:""}), patch.object(caller.http.client, "HTTPSConnection") as connection:
                with self.assertRaises(ValueError): caller._metadata("", "fictional", caller.time.monotonic()+1)
                connection.assert_not_called()


if __name__ == "__main__":
    unittest.main()
