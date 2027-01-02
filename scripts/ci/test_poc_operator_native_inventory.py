"""Invented fixed-role protocol and intercepted native HTTP tests only."""
from copy import deepcopy
from dataclasses import replace
import http.client
import io
import ssl
import unittest
from unittest.mock import patch
import uuid

import poc_operator_native_inventory as inventory
from hosted_operator_policy import allowed_hosts
from onboarding_release_schema import COMMON
from test_hosted_operator_policy import expect, meta
from test_independent_sender_native_producer import Connection, Response, body

TOKEN = "fictional-bearer-never-network"


def fixture():
    model = replace(expect(), schema=COMMON, configured_stable_host=inventory._STABLE_HOST)
    scope = inventory._ReadScope(model, "1"*64, "2"*64, "3"*64, "4"*64)
    app, auth, rows = meta(model)
    props = app["properties"]
    props["configuration"]["ingress"]["customDomains"] = [
        {"name": model.stable_host, "bindingType": "SniEnabled",
         "certificateId": model.environment_id + "/managedCertificates/fictional"}]
    env = props["template"]["containers"][0]["env"]
    for item in env:
        if item["name"] == "AllowedHosts":
            item["value"] = allowed_hosts(model.stable_host)
        if item["name"] == model.prefix + "HostedAccess__Host":
            item["value"] = model.stable_host
    auth["properties"]["login"]["allowedExternalRedirectUrls"] = ["https://" + model.stable_host]
    active = rows[0]
    active["properties"]["template"] = deepcopy(props["template"])
    older_name = model.name + "--older"
    older = {"id": model.app_id + "/revisions/" + older_name, "name": older_name,
             "properties": {"active": False, "replicas": 0, "provisioningError": "past fictional failure"}}
    tags = {"id": model.app_id + "/providers/Microsoft.Resources/tags/default",
            "properties": {"tags": {"example": "fictional"}}}
    link = inventory._ORIGIN + model.app_id + "/revisions?api-version=2025-07-01&pageSize=1&skipToken=fictional%2Bcursor"
    return scope, app, auth, tags, active, older, link


class PocOperatorInventoryTests(unittest.TestCase):
    def setUp(self):
        self.scope, self.app, self.auth, self.tags, self.active, self.older, self.link = fixture()
        self.responses, self.calls, self.connections = [], [], []
        self.clock, self.serial, self.ids = 100., 0, 0

        def connect(host, *, timeout, context):
            self.assertEqual(host, "management.azure.com")
            self.assertTrue(0 < timeout <= 30 and context.check_hostname)
            self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
            self.assertIsNone(context.keylog_filename)
            self.assertTrue(self.responses, "unexpected additional intercepted GET")
            conn = Connection(self.responses.pop(0), self.calls)
            self.connections.append(conn)
            return conn

        def uuid4():
            self.ids += 1
            return uuid.UUID(f"00000000-0000-4000-8000-{self.ids:012d}")

        for patcher in (patch.object(inventory.http.client, "HTTPSConnection", side_effect=connect),
                        patch.object(inventory.time, "monotonic", side_effect=lambda: self.clock),
                        patch.object(inventory.uuid, "uuid4", side_effect=uuid4),
                        patch.object(inventory.os, "environ", {})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def add(self, value, **kwargs):
        self.serial += 1
        row = Response(value, kwargs.pop("provider", f"fictional-native-{self.serial}"), **kwargs)
        self.responses.append(row)
        return row

    def before(self):
        for value in (self.app, self.auth, self.tags):
            self.add(value)

    def after(self, *, app=None, auth=None, tags=None):
        for value in (self.app if app is None else app, self.auth if auth is None else auth,
                      self.tags if tags is None else tags):
            self.add(value)

    def pages(self, *, terminal_empty=True):
        if terminal_empty:
            self.add({"value": [self.older], "nextLink": self.link})
            self.add({"value": [self.active], "nextLink": self.link + "2"})
            self.add({"value": []})
        else:
            self.add({"value": [self.older, self.active]})

    def tail(self, *, point=None, replicas=None):
        self.add(self.active if point is None else point)
        for value in (replicas if replicas is not None else [{"value": []}, {"value": []}]):
            self.add(value)

    def refused(self, count, scope=None, token=TOKEN):
        initial = len(self.calls)
        with self.assertRaisesRegex(ValueError, "^TEST onboarding operator native inventory is unconfirmed[.]$") as err:
            inventory._capture(self.scope if scope is None else scope, token)
        self.assertTrue(err.exception.__suppress_context__)
        self.assertEqual(len(self.calls)-initial, count)
        self.assertTrue(all(conn.closed for conn in self.connections))
        self.responses.clear()

    def test_exact_full_prefix_terminal_empty_native_source(self):
        self.before(); self.pages(); self.tail(); self.after()
        got = inventory._capture(self.scope, TOKEN)
        self.assertEqual(got.terminal_category, "terminal-empty-after-full")
        self.assertEqual((got.revision_count, got.observed_replica_count), (2, 0))
        self.assertEqual(len(got.receipts), 12)
        self.assertTrue(all(r.sha256 == inventory._sha(r.raw) and r.length == len(r.raw)
                            and r.status == 200 for r in got.receipts))
        self.assertEqual(len({r.response_reference_sha256 for r in got.receipts}), 12)
        pages = [r for r in got.receipts if r.role == "revision-page"]
        self.assertIsNone(pages[0].predecessor_sha256)
        self.assertEqual([r.predecessor_sha256 for r in pages[1:]],
                         [r.response_reference_sha256 for r in pages[:-1]])
        self.assertEqual(pages[-1].raw, body({"value": []}))
        replicas = [r for r in got.receipts if r.role == "replica-collection"]
        self.assertEqual(replicas[0].sha256, replicas[1].sha256)
        self.assertNotEqual(replicas[0].parent_sha256, replicas[1].parent_sha256)
        self.assertNotEqual(replicas[0].response_reference_sha256, replicas[1].response_reference_sha256)
        self.assertTrue(all(method == "GET" for method, _, _ in self.calls))
        self.assertEqual(self.calls[4][1], self.link[len(inventory._ORIGIN):])
        self.assertEqual(self.calls[5][1], (self.link+"2")[len(inventory._ORIGIN):])
        self.assertEqual(self.calls[0][1], self.calls[-3][1])
        self.assertNotEqual(got.receipts[0].response_reference_sha256, got.receipts[-3].response_reference_sha256)
        self.assertFalse(any((got.actual_provenance_verified, got.actual_currentness_verified,
                              got.actual_completeness_verified, got.actual_stopped_release_verified,
                              got.actual_binding_verified, got.authority_verified)))
        self.assertNotIn(self.active["name"], repr(got))
        self.assertNotIn(TOKEN, repr(got))
        self.assertFalse(self.responses)

    def test_nonempty_final_and_unmodified_existing_old_parser(self):
        self.before(); self.pages(terminal_empty=False); self.tail(); self.after()
        got = inventory._capture(self.scope, TOKEN)
        self.assertEqual(got.terminal_category, "nonempty-final")
        import azure_test
        self.assertEqual(azure_test.revision_page_failure({"value": []}, 1, True),
                         "page-empty-after-full")
        self.assertFalse(got.actual_stopped_release_verified)

    def test_empty_first_continuing_short_null_and_blank_refuse(self):
        for page in ({"value": []}, {"value": [], "nextLink": self.link},
                     {"error": {}, "value": []}, {"Value": []}):
            self.before(); self.add(page); self.refused(4)
        for final in ({"value": [], "nextLink": None}, {"value": [], "nextLink": ""},
                      {"value": [], "nextLink": self.link+"2"}, {"value": [], "truncated": True}):
            self.before(); self.add({"value": [self.active], "nextLink": self.link})
            self.add(final); self.refused(5)
        self.before(); self.add({"value": [self.active], "nextLink": self.link.replace("pageSize=1", "pageSize=2")})
        self.add({"value": []}); self.refused(5)
        self.before(); self.add({"value": [self.older], "nextLink": self.link})
        self.add({"value": [self.active], "nextLink": self.link.replace("pageSize=1", "pageSize=2")})
        self.refused(5)

    def test_foreign_repeated_and_filtered_continuations(self):
        for link in (self.link.replace("management.azure.com", "foreign.invalid"),
                     self.link.replace("-test/revisions", "-prod/revisions"), self.link + "&$filter=active",
                     self.link.replace("2025-07-01", "2026-07-01")):
            self.before(); self.add({"value": [self.active], "nextLink": link}); self.refused(4)
        self.before(); self.add({"value": [self.older], "nextLink": self.link})
        self.add({"value": [self.active], "nextLink": self.link.replace("%2B","%2b")}); self.refused(5)
        self.before(); self.add({"value": [self.active], "nextLink": self.link})
        self.add({"value": [self.active]}); self.refused(5)

    def test_scope_auth_point_replica_and_current_fences(self):
        wrong = deepcopy(self.app); wrong["identity"]["type"] = "SystemAssigned"
        self.add(wrong); self.refused(1)
        wrong = deepcopy(self.auth); wrong["properties"]["platform"]["enabled"] = False
        self.add(self.app); self.add(wrong); self.refused(2)
        wrong = deepcopy(self.active); wrong["properties"]["replicas"] = False
        self.before(); self.add({"value": [wrong]}); self.refused(4)
        wrong = deepcopy(self.active); wrong["properties"]["active"] = False
        self.before(); self.pages(terminal_empty=False); self.add(wrong); self.refused(5)
        wrong = deepcopy(self.active); wrong["properties"]["template"]["containers"][0]["image"] = "foreign"
        self.before(); self.pages(terminal_empty=False); self.add(wrong); self.refused(5)
        active = deepcopy(self.active); point = deepcopy(self.active)
        active["properties"]["template"]["containers"][0]["resources"]["ephemeralStorage"] = "1Gi"
        point["properties"]["template"]["containers"][0]["resources"]["ephemeralStorage"] = "2Gi"
        self.before(); self.add({"value": [self.older, active]}); self.add(point); self.refused(5)
        self.before(); self.pages(terminal_empty=False); self.add(self.active); self.add({"value":[{}]}); self.refused(6)
        changed = deepcopy(self.app); changed["properties"]["latestReadyRevisionName"] += "-different"
        self.before(); self.pages(terminal_empty=False); self.tail(); self.add(changed); self.refused(8)
        changed = deepcopy(self.tags); changed["properties"]["tags"]["example"] = "drifted"
        self.before(); self.pages(terminal_empty=False); self.tail(); self.after(tags=changed); self.refused(10)
        changed = deepcopy(self.auth); changed["properties"]["login"]["tokenStore"]["enabled"] = True
        self.before(); self.pages(terminal_empty=False); self.tail(); self.after(auth=changed); self.refused(9)
        reserved = deepcopy(self.tags); reserved["properties"]["tags"]["INTELLIMAN-operator-fake"] = "unverified"
        self.add(self.app); self.add(self.auth); self.add(reserved); self.refused(3)

    def test_private_raw_failure_and_transport_ambiguity(self):
        for kwargs in ({"status": 302}, {"remove": ("x-ms-request-id",)}, {"headers": [("content-length","1")]},
                       {"headers": [("Transfer-Encoding","chunked")]}, {"short": True},
                       {"raw": b'{"id":"secret","\\u0069d":"another"}'}, {"raw": b'{"x":"\xff"}'}):
            self.add(self.app, **kwargs); self.refused(1)
        bad = deepcopy(self.app); bad["properties"]["configuration"]["Dapr"] = None
        self.add(bad); self.refused(1)
        self.add(self.app, provider="same-native"); self.add(self.auth, provider="SAME-native"); self.refused(2)

    def test_role_and_custody_pins_and_ambient_ca_refuse_before_get(self):
        for scope in (replace(self.scope, expected=expect()),
                      replace(self.scope, expected=replace(expect("PROD"), schema=COMMON,
                                      configured_stable_host="prod.fixture.invalid")),
                      replace(self.scope, caller_scope_sha256=self.scope.account_scope_sha256)):
            self.refused(0,scope)
        self.refused(0, token="bad token")
        for var in ("SSL_CERT_FILE", "SSL_CERT_DIR"):
            with patch.object(inventory.os, "environ", {var: ""}):
                self.refused(0)
        req = inventory._request(self.scope, "desired-before", 1)
        with self.assertRaises(ValueError):
            inventory._https_read(self.scope, replace(req,target="/untrusted"), TOKEN,
                                  "00000000-0000-4000-8000-000000000001", 200, 512)
        self.assertFalse(self.calls)

    def test_aggregate_caps_and_deadline(self):
        first = self.add(self.app)
        with patch.object(inventory, "_MAX_TOTAL_BYTES", len(first.raw)-1):
            self.refused(1)
        self.add(self.app)
        with patch.object(inventory, "_MAX_NODES", 1):
            self.refused(1)
        self.before(); self.add({"value": [self.active], "nextLink": self.link})
        with patch.object(inventory, "_MAX_PAGES", 1):
            self.refused(4)
        self.before(); self.add({"value": [self.older, self.active]})
        with patch.object(inventory, "_MAX_REVISIONS", 1):
            self.refused(4)
        response = self.add(self.app); read = response.read1
        def delayed(maximum):
            raw = read(maximum); self.clock += 121; return raw
        response.read1 = delayed
        self.refused(1)

    def test_in_memory_real_header_and_partial_framing(self):
        class MemorySocket:
            def __init__(self, raw): self.raw = raw
            def makefile(self, mode): return io.BytesIO(self.raw)
        raw = body(self.app)
        head = b"HTTP/1.1 200 OK\r\nContent-Length: " + str(len(raw)).encode() + b"\r\nx-ms-request-id: native-exact-fixture\r\n\r\n"
        def parse(wire):
            response = http.client.HTTPResponse(MemorySocket(wire)); response.begin(); return response
        self.responses.append(lambda:parse(head+raw[:-1]))
        self.refused(1)


if __name__ == "__main__":
    unittest.main()
