#!/usr/bin/env python3
"""Loopback-only tests for the private TEST proxy; the Azure console is simulated."""
import http.client
from threading import Thread
import unittest

import onboarding_test_proxy as local


class FakeConsole:
    def __init__(self):
        self.calls = []

    def request(self, frame):
        self.calls.append(frame)
        return 200, "application/json", b"{}"


class PrivateProxyTests(unittest.TestCase):
    def setUp(self):
        self.server = local.ThreadingHTTPServer(("127.0.0.1", 0), local.Handler)
        self.fake = self.server.console = FakeConsole()
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_port
        self.client = http.client.HTTPConnection("127.0.0.1", self.port, timeout=4)

    def tearDown(self):
        self.client.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(4)

    def request(self, method, url, headers=None, body=None):
        self.client.request(method, url, headers=headers or {}, body=body)
        response = self.client.getresponse()
        copy = response.status, response.headers
        response.read()
        return copy

    def test_azure_exec_launches_one_fixed_executable_without_shell_quotes(self):
        argv = local.console_args()
        self.assertEqual(argv[-2:], ["--command", "dotnet /tmp/intelliman-onboarding-release/Intelliman.Server.dll --onboarding-console-bridge"])
        self.assertNotIn("bash", argv[-1])

    def test_catalog_smoke_console_is_same_image_test_only(self):
        fixture="01234567-89ab-cdef-0123-456789abcdef"
        for values in ({}, {"environment":"PROD","subscription":fixture}, {"legacy":True,"subscription":fixture}):
            with self.assertRaises(ValueError): local.console_args(catalog_smoke=True,**values)
        args=local.console_args(subscription=fixture,catalog_smoke=True)
        self.assertEqual(args[args.index("--name")+1],"intelliman-catalog-smoke-test")
        self.assertEqual(args[args.index("--resource-group")+1],"rg-intelliman-test")
        self.assertEqual(args[-1],"dotnet /app/Intelliman.Server.dll --onboarding-console-bridge")

    def test_prod_requires_explicit_subscription_and_excludes_test_or_legacy_target(self):
        fixture = "01234567-89ab-cdef-0123-456789abcdef"
        with self.assertRaises(ValueError):
            local.console_args(environment="PROD")
        with self.assertRaises(ValueError):
            local.console_args(legacy=True, environment="PROD", subscription=fixture)
        with self.assertRaises(ValueError):
            local.console_args(environment="PROD", subscription="test")
        args = local.console_args(environment="PROD", subscription=fixture)
        self.assertEqual(args[args.index("--resource-group") + 1], "rg-intelliman-prod")
        self.assertEqual(args[args.index("--name") + 1], "intelliman-onboarding-prod")
        self.assertEqual(args[args.index("--subscription") + 1], fixture)
        self.assertEqual(args[-2:], ["--command", "dotnet /app/Intelliman.Server.dll --onboarding-console-bridge"])
        self.assertNotIn("test", " ".join(args))

    def test_private_proxy_preserves_auth_and_no_store(self):
        alias = local.BASE + "/api/accounts/reader/groups"
        headers = {
            "Origin": f"http://127.0.0.1:{self.port}",
            "Authorization": "Bearer " + "a" * 40,
            "Content-Type": "application/json",
            "X-Intelliman-Operation": "onboarding",
        }
        status, result = self.request("POST", alias, headers, '{"alias":"north"}')
        self.assertEqual(status, 200)
        self.assertEqual(result["Cache-Control"], "private, no-store")
        self.assertEqual(self.fake.calls[0]["authorization"], headers["Authorization"])
        self.assertEqual(self.fake.calls[0]["path"], alias)
        self.assertEqual(self.fake.calls[0]["body"], '{"alias":"north"}')

    def test_legacy_path_requires_opt_in_test_catalog_and_exact_historical_alias(self):
        url = local.BASE + "/api/legacy/old/groups"
        self.assertEqual(self.request("GET", url)[0], 503)
        owner = self.server.legacy = FakeConsole()
        self.assertEqual(self.request("GET", url)[0], 404)
        self.assertFalse(owner.calls)

        normal = self.server.console
        catalog = {"environment": "TEST", "role": "Sender", "legacyAccounts": [{"alias": "old"}]}
        def verify(frame):
            normal.calls.append(frame)
            if frame["authorization"] != "Bearer " + "a" * 40:
                return 401, None, b""
            return 200, "application/json", local.json.dumps(catalog).encode()
        normal.request = verify
        self.assertEqual(self.request("GET", url)[0], 401)
        token = {"Authorization": "Bearer " + "a" * 40}
        self.assertEqual(self.request("GET", url.replace("/old/", "/different/"), token)[0], 404)
        catalog["environment"] = "PROD"
        self.assertEqual(self.request("GET", url, token)[0], 404)
        self.assertFalse(owner.calls)
        catalog["environment"] = "TEST"
        self.assertEqual(self.request("GET", url, token)[0], 200)
        self.assertEqual(owner.calls, [{"method": "GET", "path": "/operator/whatsapp/old/legacy-catalog/groups",
                                       "authorization": None, "body": None}])
        token.update({"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json",
                      "X-Intelliman-Operation": "onboarding"})
        self.assertEqual(self.request("POST", url, token, '{"alias":"north","choice":"fixture"}')[0], 200)
        self.assertIsNone(owner.calls[-1]["authorization"])
        self.assertEqual(owner.calls[-1]["body"], '{"alias":"north","choice":"fixture"}')
        self.assertEqual(self.request("GET", url.replace("/groups", "/qr"), token)[0], 404)
        self.assertEqual(len(owner.calls), 2)

    def test_accounts_enable_live_legacy_controls_only_with_exact_opted_in_bridge(self):
        url = local.BASE + "/api/accounts"
        catalog = {"environment": "TEST", "role": "Sender", "legacyAccounts": [{"alias": "old"}],
                   "legacyGroupChecks": False}
        self.fake.request = lambda _: (200, "application/json", local.json.dumps(catalog).encode())
        def read():
            self.client.request("GET", url)
            result = self.client.getresponse()
            self.assertEqual(result.status, 200)
            return local.json.loads(result.read())
        self.assertIs(read()["legacyGroupChecks"], False)
        self.server.legacy = FakeConsole()
        self.assertIs(read()["legacyGroupChecks"], True)
        catalog["environment"] = "PROD"
        self.assertIs(read()["legacyGroupChecks"], False)
        self.assertFalse(self.server.legacy.calls)

    def test_rejects_other_origin_path_or_host_without_reaching_azure(self):
        self.assertEqual(self.request("GET", local.BASE, {"Host": "outside.invalid"})[0], 404)
        self.assertEqual(self.request("GET", local.BASE + "?other=prod")[0], 404)
        self.assertEqual(self.request("POST", "/api/sendText", body="{}")[0], 404)
        self.assertEqual(self.request("POST", local.BASE + "/api/accounts", {
            "Origin": "https://not-the-local-operator.invalid",
            "Content-Type": "application/json",
            "X-Intelliman-Operation": "onboarding",
        }, "{}")[0], 400)
        self.assertFalse(self.fake.calls)


if __name__ == "__main__":
    unittest.main()
