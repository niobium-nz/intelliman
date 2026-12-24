"""Loopback browser/console fixtures for the distinct TEST-only dashboard transport."""
import base64
import http.client
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "direct"))
import dashboard_test_proxy as local
import onboarding_test_proxy as onboarding

BASE = local.BASE
REC = local.RECOVERY
KEY = "Bearer " + "a" * 64
ID = "0123456789abcdef01234567"
SUB = "01234567-89ab-cdef-0123-456789abcdef"


class FakeConsole:
    def __init__(self):
        self.calls = []
        self.fail = False

    def request(self, frame):
        self.calls.append(frame)
        if self.fail:
            raise TimeoutError("synthetic lost reply")
        return 200, "application/json", b"{}"


class DashboardProxyTests(unittest.TestCase):
    def setUp(self):
        self.server = local.ThreadingHTTPServer(("127.0.0.1", 0), local.DashboardHandler)
        self.fake = self.server.console = FakeConsole()
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_port
        self.origin = f"http://127.0.0.1:{self.port}"
        self.client = http.client.HTTPConnection("127.0.0.1", self.port, timeout=4)

    def tearDown(self):
        self.client.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(4)

    def request(self, method, url, headers=None, body=None):
        self.client.request(method, url, headers=headers or {}, body=body)
        result = self.client.getresponse()
        status, headers = result.status, result.headers
        result.read()
        return status, headers

    def headers(self, operation=None):
        headers = {"Origin": self.origin, "Authorization": KEY}
        if operation:
            headers.update({"Content-Type": "application/json", "X-Intelliman-Operation": operation})
        return headers

    def test_exact_allowed_browser_methods_paths_and_purposes_pass_once(self):
        for method, path, operation in [
            ("GET", BASE, None), ("GET", BASE + "/app.js", None), ("GET", BASE + "/style.css", None),
            ("GET", BASE + "/api/catalog", None), ("GET", REC + "/admission", None),
            ("POST", BASE + "/api/status", "dashboard"), ("POST", REC + "/admission/pause", "pause"),
            ("POST", REC + "/admission/resume", "resume"), ("POST", REC + "/resume-job", "recovery"),
            *[("POST", REC + "/replay/" + op, "recovery") for op in ("preview", "admit", "status", "execute")],
        ]:
            with self.subTest(method=method, path=path):
                asset = path in (BASE, BASE + "/app.js", BASE + "/style.css")
                headers = {} if asset else self.headers(operation)
                body = '{"fixture":true}' if operation else None
                status, reply = self.request(method, path, headers, body)
                self.assertEqual(status, 200)
                self.assertEqual(reply["Cache-Control"], "private, no-store")
                self.assertIn("frame-ancestors 'none'", reply["Content-Security-Policy"])
                self.assertEqual(self.fake.calls[-1], {"method": method, "path": path,
                    "authorization": None if asset else KEY, "body": body, "operation": operation})
        self.assertEqual(len(self.fake.calls), 13)

    def test_reject_scope_origin_method_purpose_and_non_json_without_call(self):
        for method, path, headers, body in [
            ("GET", BASE, {"Host": "outside.invalid"}, None),
            ("GET", "//operator/dashboard", {}, None),
            ("GET", BASE + "?environment=PROD", {}, None),
            ("GET", BASE + "/%61pp.js", {}, None),
            ("GET", BASE + "/../whatsapp/onboarding", {}, None),
            ("GET", BASE, {"X-Forwarded-Host": "localhost"}, None),
            ("GET", BASE, {"Origin": "https://outside.invalid"}, None),
            ("GET", BASE + "/api/catalog", {}, None),
            ("GET", REC + "/admission", {"Authorization": "Bearer short"}, None),
            ("GET", REC + "/replay/execute", self.headers(), None),
            ("POST", BASE + "/api/catalog", self.headers("dashboard"), "{}"),
            ("POST", "/operator/dead-letter/execute", self.headers("recovery"), "{}"),
            ("POST", "/operator/whatsapp/onboarding/api/accounts/private/qr", self.headers("onboarding"), "{}"),
            ("POST", "/operator/group-administration", self.headers("recovery"), "{}"),
            ("POST", REC + "/admission/resume", self.headers("pause"), "{}"),
            ("POST", REC + "/replay/execute", self.headers("dashboard"), "{}"),
            ("POST", REC + "/replay/execute", {**self.headers("recovery"), "Origin": "http://localhost"}, "{}"),
            ("POST", REC + "/replay/execute", {**self.headers("recovery"), "Authorization": ""}, "{}"),
            ("POST", BASE + "/api/status", {**self.headers("dashboard"), "Content-Type": "text/plain"}, "{}"),
            ("POST", REC + "/admission/pause", self.headers("pause"), "x" * 1025),
            ("POST", REC + "/replay/execute", self.headers("recovery"), "x" * 4097),
            ("POST", REC + "/replay/execute", self.headers("recovery"), ""),
        ]:
            with self.subTest(method=method, path=path):
                self.assertIn(self.request(method, path, headers, body)[0], (400, 404))
        self.assertFalse(self.fake.calls)

    def test_gate_uses_existing_endpoint_body_budget_and_get_has_no_operation(self):
        body = json.dumps({"actionId": "10000000-0000-4000-8000-000000000001",
                           "reason": "reason " * 75}, ensure_ascii=False)
        self.assertTrue(512 < len(body.encode("utf-8")) <= 1024)
        self.assertEqual(self.request("POST", REC + "/admission/pause", self.headers("pause"), body)[0], 200)
        self.assertEqual(self.fake.calls[-1]["body"], body)
        before = len(self.fake.calls)
        self.assertEqual(self.request("GET", BASE + "/api/catalog", self.headers("dashboard"))[0], 400)
        self.assertEqual(len(self.fake.calls), before)
        self.assertEqual(self.request("GET", BASE + "/api/catalog", self.headers())[0], 200)
        self.assertIsNone(self.fake.calls[-1]["operation"])

    def test_reject_duplicate_headers_and_chunked_or_get_body(self):
        def duplicate(name, value):
            self.client.putrequest("POST", REC + "/replay/execute")
            for header, item in self.headers("recovery").items():
                self.client.putheader(header, item)
            self.client.putheader(name, value)
            self.client.putheader("Content-Length", "2")
            self.client.endheaders(b"{}")
            response = self.client.getresponse()
            self.assertIn(response.status, (400, 404))
            response.read()
        duplicate("Authorization", KEY)
        duplicate("X-Intelliman-Operation", "recovery")
        duplicate("Origin", self.origin)
        self.assertEqual(self.request("GET", BASE, body="{}")[0], 400)
        self.assertEqual(self.request("POST", REC + "/replay/execute",
            {**self.headers("recovery"), "Transfer-Encoding": "chunked"}, "2\r\n{}\r\n0\r\n\r\n")[0], 400)
        self.assertFalse(self.fake.calls)

    def test_timeout_returns_unavailable_without_automatically_resending(self):
        self.fake.fail = True
        status, _ = self.request("POST", REC + "/replay/execute", self.headers("recovery"), "{}")
        self.assertEqual(status, 503)
        self.assertEqual(len(self.fake.calls), 1)


class DashboardTerminalTests(unittest.TestCase):
    def test_fixed_test_target_does_not_change_existing_onboarding_target(self):
        args = local.console_args(SUB)
        self.assertEqual(args, ["az", "containerapp", "exec", "--resource-group", "rg-intelliman-test",
            "--name", "intelliman-sender-test", "--container", "dispatcher", "--only-show-errors", "--subscription", SUB,
            "--command", "dotnet /app/Intelliman.Server.dll --dashboard-console-bridge"])
        for invalid in (None, "prod", "", SUB + "; echo fixture"):
            with self.assertRaises(ValueError):
                local.console_args(invalid)
        self.assertEqual(onboarding.console_args()[-1],
                         "dotnet /tmp/intelliman-onboarding-release/Intelliman.Server.dll --onboarding-console-bridge")
        self.assertEqual(onboarding.console_args(legacy=True)[-1],
                         "dotnet /app/Intelliman.Server.dll --onboarding-legacy-console-bridge")

    @staticmethod
    def terminal():
        # No subprocess, socket, PTY, Azure CLI or provider. Fake only the
        # byte transport underneath the real request/frame implementation.
        value = object.__new__(local.DashboardConsole)
        value.fd = 99
        value.failed = False
        value.lock = threading.Lock()
        return value

    @staticmethod
    def frame():
        return {"method": "POST", "path": REC + "/replay/execute", "authorization": KEY,
                "body": "{}", "operation": "recovery"}

    @staticmethod
    def reply(id):
        return local.PREFIX + base64.b64encode(json.dumps({"requestId": id, "status": 200,
            "type": "application/json", "body": base64.b64encode(b"{}").decode()}).encode())

    def test_terminal_correlates_replay_reply_and_keeps_110_second_inner_budget(self):
        terminal = self.terminal()
        written = []
        def wait(parse, seconds):
            self.assertEqual(seconds, 130)
            self.assertIsNone(parse(self.reply("stale-id")))
            return parse(self.reply(ID))
        terminal.wait_frame = wait
        with patch.object(local.select, "select", return_value=([], [99], [])), \
             patch.object(local.secrets, "token_hex", return_value=ID), \
             patch.object(local.os, "write", side_effect=lambda _, data: written.append(bytes(data)) or len(data)):
            self.assertEqual(terminal.request(self.frame()), (200, "application/json", b"{}"))
        self.assertEqual(len(written), 1)
        self.assertEqual(json.loads(base64.b64decode(written[0])), {**self.frame(), "requestId": ID})
        self.assertFalse(terminal.failed)

    def test_terminal_transport_failure_refuses_further_write_until_explicit_restart(self):
        terminal = self.terminal()
        terminal.wait_frame = lambda *_: (_ for _ in ()).throw(TimeoutError("synthetic"))
        with patch.object(local.select, "select", return_value=([], [99], [])), \
             patch.object(local.os, "write", side_effect=lambda _, data: len(data)) as write:
            with self.assertRaises(TimeoutError):
                terminal.request(self.frame())
            self.assertTrue(terminal.failed)
            with self.assertRaises(OSError):
                terminal.request(self.frame())
        self.assertEqual(write.call_count, 1)


if __name__ == "__main__":
    unittest.main()
