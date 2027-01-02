"""Invented HTTP bodies through the actual fixed producer adapter, no network."""
from dataclasses import replace
import hashlib
import http.client
import io
import json
import ssl
import unittest
from unittest.mock import patch
import uuid

import independent_sender_native_producer as producer
from independent_sender_evidence_contract import _Selection
from independent_sender_native_receipts import _resource_identity, _revision_identity


APP = "/subscriptions/00000000-0000-4000-8000-000000000001/resourceGroups/rg-intelliman-test/providers/Microsoft.App/containerApps/intelliman-sender-test"
ORIGIN = "https://management.azure.com"
QUERY = "?api-version=2025-07-01"
SELECTED = "intelliman-sender-test--fictional-current"
OLDER = "intelliman-sender-test--fictional-older"
PAGES = APP + "/revisions" + QUERY
POINT = APP + "/revisions/" + SELECTED + QUERY
REPLICA_SELECTED = APP + "/revisions/" + SELECTED + "/replicas" + QUERY
REPLICA_OLDER = APP + "/revisions/" + OLDER + "/replicas" + QUERY
CONTINUE = ORIGIN + PAGES + "&pageSize=1&skipToken=fictional%2Bcursor%3D"
TOKEN = "fictional-token-never-used"


def scope():
    return producer._ReadScope(_Selection("TEST", "sender", "SourcePublicationV3", "1"*40,
                    "2"*64, "sha256:"+"3"*64, _resource_identity(APP)), APP, "4"*64, "5"*64, "6"*64)


def desired():
    return {"id": APP, "name": "intelliman-sender-test", "type": "Microsoft.App/containerApps",
            "properties": {"latestRevisionName": SELECTED, "latestReadyRevisionName": SELECTED,
                           "opaquePrivateFixture": "never display raw marker Ω"}}


def row(name=SELECTED, active=True):
    return {"id": APP+"/revisions/"+name, "name": name,
            "type": "Microsoft.App/containerApps/revisions", "properties": {"active": active}}


def body(value):
    # Include real representation bytes not produced by canonical JSON output.
    return (json.dumps(value, ensure_ascii=False, indent=1) + "\n").encode("utf-8")


class Headers:
    defects = ()


class Response:
    def __init__(self, value, provider, *, status=200, headers=(), remove=(), raw=None, length=None, short=False):
        self.raw = body(value) if raw is None else raw
        self.status = status
        self.headers = Headers()
        self.fields = [("Content-Length", str(len(self.raw))), ("Content-Type", "application/json; charset=utf-8"),
                       ("x-ms-request-id", provider)]
        self.fields = [(name,val) for name,val in self.fields if name.lower() not in remove] + list(headers)
        self.length = len(self.raw) if length is None else length
        self.chunked = False
        self.offset = 0
        self.closed = False
        self.short = short
        self.read_calls = 0

    def getheaders(self): return list(self.fields)
    def isclosed(self): return self.closed
    def __enter__(self): return self
    def __exit__(self, *args): self.closed = True

    def read1(self, maximum):
        self.read_calls += 1
        if self.short and self.read_calls > 1:
            return b""
        if self.short:
            maximum = min(maximum, 1)
        raw = self.raw[self.offset:self.offset + min(maximum, 19)]
        self.offset += len(raw)
        self.length -= len(raw)
        if self.length == 0:
            self.closed = True
        return raw


class Socket:
    def __init__(self): self.timeouts = []
    def settimeout(self, value): self.timeouts.append(value)


class Connection:
    def __init__(self, response, calls):
        self.response, self.calls = response, calls
        self.sock = Socket()
        self.closed = False
        self.debug = None

    def set_debuglevel(self, level): self.debug = level

    def request(self, method, target, *, headers):
        if self.debug != 0: raise AssertionError("Private transport debug not disabled")
        self.calls.append((method, target, dict(headers)))

    def getresponse(self):
        if isinstance(self.response, Exception):
            raise self.response
        return self.response() if callable(self.response) else self.response

    def close(self): self.closed = True


class NativeProducerTests(unittest.TestCase):
    def setUp(self):
        self.calls, self.connections, self.responses = [], [], []
        self.clock = 100.0
        self.serial = 0
        self.ids = 0
        def factory(host, *, timeout, context):
            self.assertTrue(context.check_hostname)
            self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
            self.assertIsNone(context.keylog_filename)
            self.assertEqual(host, "management.azure.com")
            self.assertTrue(0 < timeout <= 30)
            self.assertTrue(self.responses, "unexpected extra native GET")
            conn = Connection(self.responses.pop(0), self.calls)
            self.connections.append(conn)
            return conn
        def uuid4():
            self.ids += 1
            return uuid.UUID(f"00000000-0000-4000-8000-{self.ids:012d}")
        self.http = patch.object(producer.http.client, "HTTPSConnection", side_effect=factory)
        self.time = patch.object(producer.time, "monotonic", side_effect=lambda: self.clock)
        self.uuid = patch.object(producer.uuid, "uuid4", side_effect=uuid4)
        for patcher in (self.http,self.time,self.uuid):
            patcher.start()
            self.addCleanup(patcher.stop)

    def add(self, value, **kwargs):
        self.serial += 1
        result = Response(value, kwargs.pop("provider", f"fictional-native-{self.serial}"), **kwargs)
        self.responses.append(result)
        return result

    def good(self, *, multiple=True):
        expected = [self.add(desired())]
        if multiple:
            expected += [self.add({"value":[row(OLDER,False)],"nextLink":CONTINUE}),
                         self.add({"value":[row()]})]
        else:
            expected += [self.add({"value":[row()]})]
        expected += [self.add(row())]
        if multiple:
            expected += [self.add({"value":[]})]
        expected += [self.add({"value":[]})]
        return expected

    def refused(self, expected_calls, current=None, token=TOKEN):
        with self.assertRaisesRegex(ValueError, "^Independent sender native readback is unconfirmed[.]$") as failed:
            producer._capture(current or scope(), token)
        self.assertIsNone(failed.exception.__cause__)
        self.assertIsNone(failed.exception.__context__)
        self.assertEqual(len(self.calls), expected_calls)
        self.assertTrue(all(c.closed for c in self.connections))

    def test_actual_adapter_fixed_order_original_bytes_and_parent_receipts(self):
        expected = self.good()
        result = producer._capture(scope(), TOKEN)
        self.assertEqual([(method,target) for method,target,headers in self.calls], [
            ("GET",APP+QUERY),("GET",PAGES),("GET",CONTINUE[len(ORIGIN):]),("GET",POINT),
            ("GET",REPLICA_OLDER),("GET",REPLICA_SELECTED)])
        responses = (result.desired,*result.revision_pages,result.selected_point,*result.replica_collections)
        for (method,target,headers), observed, original in zip(self.calls,responses,expected):
            self.assertEqual(headers["Authorization"], "Bearer "+TOKEN)
            self.assertEqual(headers["Accept-Encoding"], "identity")
            self.assertEqual(observed.route_sha256, hashlib.sha256((ORIGIN+target).encode()).hexdigest())
            self.assertEqual(observed.raw, original.raw)
            self.assertEqual(observed.sha256, hashlib.sha256(original.raw).hexdigest())
            self.assertEqual((observed.status, observed.length),(200,len(original.raw)))
            self.assertNotIn(TOKEN, repr(observed)); self.assertNotIn("never display",repr(observed))
        self.assertEqual(len({o.native_request_sha256 for o in responses}),6)
        self.assertEqual(len({o.client_request_sha256 for o in responses}),6)
        self.assertEqual(len({o.response_reference_sha256 for o in responses}),6)
        self.assertEqual(result.revision_pages[1].predecessor_sha256,result.revision_pages[1].route_sha256)
        self.assertEqual(result.ordered_revision_identities,(_revision_identity(APP,OLDER),_revision_identity(APP,SELECTED)))
        a,b=result.replica_collections
        self.assertEqual(a.sha256,b.sha256)
        self.assertNotEqual(a.parent_sha256,b.parent_sha256);self.assertNotEqual(a.response_reference_sha256,b.response_reference_sha256)
        self.assertEqual(result.selected_point.parent_sha256,result.selected_revision_identity_sha256)
        self.assertFalse(any(getattr(result, name) for name in ("actual_provenance_verified","actual_completeness_verified",
                     "actual_currentness_verified","actual_continuity_verified","authority_verified")))
        self.assertNotIn(APP,repr(result));self.assertNotIn("fictional-native-",repr(result));self.assertNotIn(CONTINUE,repr(result))
        self.assertEqual(self.responses,[]);self.assertTrue(all(c.closed for c in self.connections))

    def test_single_page_fixed_first_route_and_explicit_empty_replica(self):
        self.good(multiple=False)
        result=producer._capture(scope(),TOKEN)
        self.assertEqual(len(result.revision_pages),1);self.assertEqual(len(result.replica_collections),1)
        self.assertIsNone(result.revision_pages[0].predecessor_sha256);self.assertEqual(self.calls[1][1],PAGES)

    def test_wrong_scope_and_credential_refuse_before_request(self):
        for bad in (replace(scope(),app_id=APP.replace("-test","-prod")),
                    replace(scope(),selection=replace(scope().selection,resource_identity_sha256="7"*64)),
                    replace(scope(),caller_scope_sha256=scope().account_scope_sha256),
                    replace(scope(),selection=replace(scope().selection,role="monitor"))):
            with self.subTest(bad=bad): self.refused(0,bad)
        for token in ("", "bad\r\nAuthorization: other", "not ascii Ω"):
            with self.subTest(token=token): self.refused(0,token=token)

    def test_ambient_ca_override_presence_refuses_before_transport(self):
        # Replace only the process-side fixture mapping; do not change real
        # environment variables, trust files or inspect any actual values.
        for key in ("SSL_CERT_FILE", "SSL_CERT_DIR"):
            for value in ("", "invented-ca-override"):
                with self.subTest(key=key,value=value), patch.object(producer.os,"environ",{key:value}):
                    self.refused(0)
        self.assertEqual(self.connections,[])

    def test_transport_rechecks_exact_not_caller_path(self):
        req=producer._request(scope(),"desired-app",1)
        with self.assertRaises(ValueError):producer._check_request(scope(),replace(req,target="/foreign"))
        with self.assertRaises(ValueError):producer._check_request(scope(),replace(req,target=req.target+"&filter=bad"))
        self.assertEqual(self.calls,[])

    def test_ambiguous_or_unsupported_native_response_never_reads_or_retries(self):
        cases=[{"status":302},{"status":403},{"status":429},
               {"remove":("content-length",)}, {"headers":[("content-length","17")]},
               {"headers":[("Transfer-Encoding","chunked")]},{"headers":[("Content-Encoding","gzip")]},
               {"headers":[("Content-Range","bytes 0-2/3")]}, {"headers":[("x-ms-error-code","failure")]},
               {"remove":("x-ms-request-id",),"headers":[("x-ms-correlation-request-id","shared")]},
               {"headers":[("X-MS-REQUEST-ID","another")]}, {"provider":"bad value"},
               {"headers":[("x-ms-client-request-id","wrong-echo")]}, {"length":5},
               {"remove":("content-length",),"headers":[("Content-Length","9999999")]},
               {"remove":("content-type",),"headers":[("Content-Type","text/html")]}]
        for index,case in enumerate(cases,1):
            response=self.add(desired(),**case); self.refused(index)
            self.assertEqual(response.read_calls,0)

    def test_same_native_id_case_variants_or_self_echo_are_not_provenance(self):
        self.add(desired(),provider="native-repeat")
        self.add({"value":[row()]},provider="NATIVE-repeat")
        self.refused(2)
        self.add(desired(),provider="00000000-0000-4000-8000-000000000003")
        self.refused(3)

    def test_transport_loss_truncation_and_raw_parser_exception_are_redacted(self):
        self.responses.append(http.client.HTTPException("private body/token "+TOKEN));self.refused(1)
        self.add(desired(),short=True);self.refused(2)
        self.add(None,raw=b'{"private":"never display marker",');self.refused(3)
        self.add(None,raw=b'{"id":"bad utf8 \xff"}');self.refused(4)

    def test_foreign_filtered_or_repeated_continuations_stop_before_next_get(self):
        for count,link in enumerate((CONTINUE.replace("management.azure.com","other.invalid"),
                          CONTINUE.replace("-test/revisions","-prod/revisions"),
                          CONTINUE+"&filter=bad",CONTINUE.replace("2025-07-01","2024-01-01")),1):
            self.add(desired());self.add({"value":[row(OLDER,False)],"nextLink":link});self.refused(count*2)
        self.add(desired());self.add({"value":[row(OLDER,False)],"nextLink":CONTINUE})
        self.add({"value":[row()],"nextLink":CONTINUE.replace("%2B","%2b")});self.refused(11)

    def test_revisions_point_and_replica_correspondence_is_not_assumed(self):
        self.add(desired());self.add({"value":[row(OLDER,True)]});self.refused(2)
        self.add(desired());self.add({"value":[row(),row()]});self.refused(4)
        self.add(desired());self.add({"value":[row()]});self.add(row(SELECTED,False));self.refused(7)
        self.add(desired());self.add({"value":[row()]});self.add(row());self.add({"value":[],"nextLink":"unexpected"});self.refused(11)
        self.add(desired());self.add({"value":[row()]});self.add(row());self.add({"value":[{}]});self.refused(15)

    def test_marks_contradictory_app_and_row_before_more_requests(self):
        bad=desired();bad["Properties"]={};self.add(bad);self.refused(1)
        self.add(desired());bad=row();bad["properties"]["truncated"]=True
        self.add({"value":[bad]});self.refused(3)

    def test_body_and_cumulative_caps_checked_before_additional_native_reads(self):
        first=self.add(desired())
        with patch.object(producer,"_MAX_BODY_BYTES",len(first.raw)-1): self.refused(1)
        first=self.add(desired());second=self.add({"value":[row()]})
        with patch.object(producer,"_MAX_TOTAL_BYTES",len(first.raw)+len(second.raw)-1):self.refused(3)
        self.assertEqual(second.read_calls,0)
        self.add(desired())
        with patch.object(producer,"_MAX_NODES",1):self.refused(4)
        self.add(desired());self.add({"value":[row(OLDER,False)],"nextLink":CONTINUE})
        with patch.object(producer,"_MAX_PAGES",1):self.refused(6)
        self.add(desired());self.add({"value":[row(OLDER,False),row()]})
        with patch.object(producer,"_MAX_REVISIONS",1):self.refused(8)

    def test_shared_deadline_ends_mid_body_and_never_retries(self):
        response=self.add(desired());original=response.read1
        def timed_out(maximum):
            raw=original(maximum);self.clock+=121;return raw
        response.read1=timed_out
        self.refused(1)
        self.assertEqual(response.read_calls,1)

    def test_real_httpresponse_parser_in_memory_framing(self):
        class MemorySocket:
            def __init__(self, raw): self.raw = raw
            def makefile(self, mode): return io.BytesIO(self.raw)
        raw = body(desired())
        header = b"HTTP/1.1 200 OK\r\nContent-Length: " + str(len(raw)).encode() + b"\r\nx-ms-request-id: fictional-frame\r\n"
        def parse(wire):
            response=http.client.HTTPResponse(MemorySocket(wire));response.begin();return response
        self.responses.append(lambda:parse(header+b"\r\n"+raw))
        self.add({"value":[row()]});self.add(row());self.add({"value":[]})
        self.assertEqual(producer._capture(scope(),TOKEN).desired.raw,raw)
        for count,wire in enumerate((header+b"content-length: 1\r\n\r\n"+raw,header+b"\r\n"+raw[:-1]),5):
            self.responses.append(lambda wire=wire:parse(wire));self.refused(count)

    def test_provider_request_id_echo_exact_when_present(self):
        self.good(multiple=False)
        self.responses[0].fields.append(("x-ms-client-request-id","00000000-0000-4000-8000-000000000001"))
        result=producer._capture(scope(),TOKEN);self.assertEqual(len(result.replica_collections),1)


if __name__ == "__main__":
    unittest.main()
