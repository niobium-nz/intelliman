"""Original-byte invented wire fixtures; all HTTP is intercepted, no real token."""
from dataclasses import replace
from contextlib import contextmanager
import http.client
import io
import os
from pathlib import Path
import signal
import tempfile
import time
import unittest
from unittest.mock import patch

import independent_sender_catalog_binding as binding
import independent_sender_catalog_role as role
import independent_sender_catalog_transport as transport
from test_independent_sender_catalog_binding import _EXPECTED, _ADDRESS, _IDENTITY, _package
from test_independent_sender_catalog_role import _SUB, _arm

_FICTIONAL = "fictional-no-real-token"


class _Socket:
    def __init__(self, wire):
        self.wire = wire
        self.timeouts = []

    def makefile(self, mode):
        return io.BytesIO(self.wire)

    def settimeout(self, timeout):
        self.timeouts.append(timeout)


class _Connection:
    def __init__(self, wire):
        self.sock = _Socket(wire)
        self.calls = []
        self.closed = False
        self.debug = None

    def set_debuglevel(self, value):
        self.debug = value

    def request(self, method, target, *, headers):
        if self.debug != 0:
            raise AssertionError("Private transport debug not disabled")
        self.calls.append((method, target, dict(headers)))

    def getresponse(self):
        value = http.client.HTTPResponse(self.sock)
        value.begin()
        return value

    def close(self):
        self.closed = True


def _encode(status, headers, body):
    prefix = f"HTTP/1.1 {status} Invented\r\n".encode("ascii")
    raw = b"".join(k.encode("ascii")+b": "+v.encode("ascii")+b"\r\n" for k, v in headers)
    return prefix + raw + b"\r\n" + body


def _metadata_wire(body, status=200, headers=()):
    return _encode(status, (("Content-Type", "application/json; charset=utf-8"),
                            ("Content-Length", str(len(body))), *headers), body)


def _table_wire(response):
    return _encode(response.status, response.headers, response.body)


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.deadline = time.monotonic() + 120

    def refusal(self, call):
        with self.assertRaisesRegex(ValueError, "^Independent TEST sender catalog transport is unconfirmed\\.$") as error:
            call()
        self.assertIsNone(error.exception.__cause__)

    def mock(self, *wires):
        calls, remaining = [], list(wires)

        def factory(host, *, timeout, context):
            self.assertGreater(timeout, 0)
            self.assertLessEqual(timeout, 30)
            self.assertTrue(context.check_hostname)
            self.assertIsNone(context.keylog_filename)
            if not remaining:
                raise AssertionError("Unexpected extra mocked request")
            connection = _Connection(remaining.pop(0))
            calls.append((host, connection))
            return connection

        @contextmanager
        def intercept():
            # Exercise the complete HTTP child path in-process with invented
            # wire only; dedicated tests below exercise the real supervisor.
            with patch.object(transport.http.client, "HTTPSConnection", side_effect=factory), \
                 patch.object(transport, "_supervise", side_effect=lambda bound, operation: operation(bound)):
                yield
        return intercept(), calls, remaining

    def test_fixed_historical_metadata_get_length_and_chunked(self):
        body = b'{"invented":true}'
        chunked = _encode(200, (("Content-Type", "application/json; charset=utf-8"),
                                ("Transfer-Encoding", "chunked")),
                          format(len(body), "x").encode()+b"\r\n"+body+b"\r\n0\r\n\r\n")
        for wire in (_metadata_wire(body), chunked):
            mock, calls, remaining = self.mock(wire)
            with patch.dict(os.environ, {}, clear=True), mock:
                got = transport._historical(_FICTIONAL, self.deadline)
            self.assertEqual(got.body, body)
            self.assertNotIn("invented", repr(got))
            self.assertEqual(calls[0][0], "api.github.com")
            conn = calls[0][1]
            self.assertTrue(conn.closed)
            self.assertEqual(conn.calls[0][:2], ("GET", "/repos/niobium-nz/intelliman/issues/comments/8011832161"))
            self.assertEqual(conn.calls[0][2]["Authorization"], "Bearer "+_FICTIONAL)
            self.assertNotIn("x-ms-client-request-id", conn.calls[0][2])
            self.assertEqual(remaining, [])

    def test_fixed_native_metadata_original_length_chunk_and_refusal(self):
        body=b'{"invented":true}'
        chunked=_encode(200,(("Content-Type","application/vnd.github+json"),("Transfer-Encoding","chunked")),
                        format(len(body),"x").encode()+b"\r\n"+body+b"\r\n0\r\n\r\n")
        for wire in (_metadata_wire(body),chunked):
            mock,calls,remaining=self.mock(wire)
            with patch.dict(os.environ,{},clear=True),mock:
                self.assertEqual(transport._native_metadata("/branches/main",_FICTIONAL,self.deadline),{"invented":True})
            host,conn=calls[0];self.assertEqual(host,"api.github.com");self.assertTrue(conn.closed)
            self.assertEqual(conn.calls[0][:2],("GET","/repos/niobium-nz/intelliman/branches/main"))
            self.assertNotIn("x-ms-client-request-id",conn.calls[0][2]);self.assertEqual(remaining,[])
        mock,calls,remaining=self.mock(_metadata_wire(body,headers=(("Link","<next>"),)))
        with patch.dict(os.environ,{},clear=True),mock:self.refusal(lambda:transport._native_metadata("/branches/main",_FICTIONAL,self.deadline))
        self.assertEqual(len(calls),1);self.assertEqual(remaining,[])
        with patch.object(transport.http.client,"HTTPSConnection") as connect:
            self.refusal(lambda:transport._native_metadata("/branches/other",_FICTIONAL,self.deadline));connect.assert_not_called()

    def test_exact_permission_metadata_get_original_response(self):
        invented = _arm()
        mock, calls, remaining = self.mock(_metadata_wire(invented.body))
        with patch.dict(os.environ, {}, clear=True), mock:
            got = transport._permission(_SUB, _FICTIONAL, self.deadline)
        self.assertEqual(got, invented)
        result = role.derive_supplied_permission(_SUB, got)
        self.assertIs(result.explicit_table_read_reported, True)
        self.assertIs(result.actual_permission_verified, False)
        self.assertEqual(calls[0][0], "management.azure.com")
        self.assertEqual(calls[0][1].calls[0][:2], ("GET", role.permission_path(_SUB)))
        self.assertIn("x-ms-client-request-id", calls[0][1].calls[0][2])
        self.assertEqual(remaining, [])

    def test_complete_table_route_chain_originals_same_byte_replay(self):
        original = _package(True)
        mock, calls, remaining = self.mock(*(_table_wire(row) for row in original))
        with patch.dict(os.environ, {}, clear=True), mock:
            captured = transport._collect(_EXPECTED, _FICTIONAL, self.deadline)
        self.assertEqual(captured.original_responses, original)
        self.assertEqual(captured.binding, binding.derive_candidate(_EXPECTED, original))
        self.assertEqual(captured.binding.private_binding()["destinationGroups"], {_EXPECTED.group_alias: _ADDRESS})
        self.assertEqual(len(calls), len(original))
        self.assertEqual(remaining, [])
        for private in (_EXPECTED.account_alias, _EXPECTED.group_alias, _IDENTITY, _ADDRESS):
            self.assertNotIn(private, repr(captured))
        for name in ("actual_provenance_verified", "actual_completeness_verified", "actual_currentness_verified",
                     "actual_custody_verified", "actual_provider_membership_verified", "authority_verified"):
            self.assertIs(getattr(captured, name), False)
        for entry, record in zip(calls, original):
            host, conn = entry
            self.assertEqual(host, "intellimanstdtest.table.core.windows.net")
            self.assertTrue(conn.closed)
            self.assertEqual(conn.calls[0][:2], ("GET", record.path))
            headers = conn.calls[0][2]
            self.assertEqual(headers["x-ms-version"], "2019-02-02")
            self.assertEqual(headers["DataServiceVersion"], "3.0")
            self.assertEqual(headers["MaxDataServiceVersion"], "3.0")
            self.assertEqual(headers["Accept"], "application/json;odata=nometadata")
            self.assertEqual(headers["Authorization"], "Bearer "+_FICTIONAL)
        client_ids = [conn.calls[0][2]["x-ms-client-request-id"] for _, conn in calls]
        self.assertEqual(len(set(client_ids)), len(client_ids))

    def test_table_forbidden_paths_refuse_before_any_connection(self):
        with patch.object(transport.http.client, "HTTPSConnection") as connect:
            live = transport._LiveResponses(_EXPECTED, _FICTIONAL, self.deadline)
            for path in ("https://wrong.invalid", "/WhatsAppReaderOnboarding", _package()[1].path,
                         _package()[0].path+"&extra=x"):
                self.refusal(lambda: self._get_private(live, path))
            connect.assert_not_called()

    def _get_private(self, live, path):
        # Private internal gate throws fixed binding/transport exception;
        # no actual public entrypoint exercises it.
        try:
            return live.get(path)
        except Exception:
            pass
        raise ValueError(transport._FAILURE) from None

    def test_table_denial_or_partial_prefix_no_next_or_replay(self):
        original = _package(True)
        first = original[0]
        for wire in (_table_wire(replace(first, status=403)),
                     _table_wire(replace(first, status=401)),
                     _table_wire(first)[:-1],
                     _table_wire(replace(first, headers=first.headers+(("Content-Length", "1"),))),
                     _table_wire(replace(first, headers=first.headers+(("Content-Encoding", "gzip"),))),
                     _table_wire(replace(first, headers=first.headers+(("x-ms-version", "wrong"),)))):
            mock, calls, remaining = self.mock(wire)
            with patch.dict(os.environ, {}, clear=True), mock:
                self.refusal(lambda: transport._collect(_EXPECTED, _FICTIONAL, self.deadline))
            self.assertEqual(len(calls), 1)
            self.assertTrue(calls[0][1].closed)
        # Genuine first prefix and second repeated native provider ID refuse
        # before any third request, even if the body itself looks valid.
        second = original[1]
        provider = next(v for k,v in first.headers if k=="x-ms-request-id")
        second = replace(second, headers=tuple((k, provider if k=="x-ms-request-id" else v)
                                               for k,v in second.headers))
        mock, calls, remaining = self.mock(_table_wire(first), _table_wire(second))
        with patch.dict(os.environ, {}, clear=True), mock:
            self.refusal(lambda: transport._collect(_EXPECTED, _FICTIONAL, self.deadline))
        self.assertEqual(len(calls), 2)

    def test_metadata_framing_failure_never_follows_or_retries(self):
        body = b'{"invented":true}'
        chunked = _encode(200, (("Content-Type", "application/json"), ("Transfer-Encoding", "chunked")),
                          format(len(body), "x").encode()+b"\r\n"+body+b"\r\n0\r\n\r\n")
        for wire in (_metadata_wire(body, 302, (("Location", "https://wrong.invalid"),)),
                     _metadata_wire(body, 403),
                     _metadata_wire(body, headers=(("Content-Length","1"),)),
                     _metadata_wire(body, headers=(("Link", "<https://wrong.invalid>;rel=next"),)),
                     _metadata_wire(body)[:-1], chunked[:-2], chunked[:-2]+b"X-Trailer: bad\r\n\r\n"):
            mock, calls, remaining = self.mock(wire)
            with patch.dict(os.environ, {}, clear=True), mock:
                self.refusal(lambda: transport._historical(_FICTIONAL, self.deadline))
            self.assertEqual(len(calls), 1)
            self.assertTrue(calls[0][1].closed)
        mock, calls, remaining = self.mock(chunked)
        with patch.dict(os.environ, {}, clear=True), mock:
            self.refusal(lambda: transport._permission(_SUB, _FICTIONAL, self.deadline))
        self.assertEqual(len(calls), 1)

    def test_independent_absolute_request_deadline(self):
        observed = []
        wire = transport._Wire(200, (("Content-Length", "1"),), b"x")
        def stop(deadline, _operation):
            observed.append(deadline)
            return wire
        with patch.dict(os.environ, {}, clear=True), patch.object(transport, "_supervise", side_effect=stop):
            start = time.monotonic()
            got = transport._read_wire("historical", _FICTIONAL, start+100)
            self.assertEqual(got, wire)
            self.assertGreaterEqual(observed[-1], start+29)
            self.assertLessEqual(observed[-1], time.monotonic()+30)
            short = time.monotonic()+1
            transport._read_wire("historical", _FICTIONAL, short)
            self.assertEqual(observed[-1], short)

    def test_actual_local_supervisor_private_pipe_and_slow_drip_hard_stop(self):
        wire = transport._Wire(200, (("Content-Type", "application/json"),), b'{"invented":true}')
        result = transport._supervise(time.monotonic()+3, lambda _deadline: wire)
        self.assertEqual(result, wire)
        # An invented getresponse internal read loop ignores socket inactivity
        # timers (a byte would arrive every few ms) and never returns. The
        # finite parent kills the exact local child, independently of that loop.
        class SlowConnection(_Connection):
            def getresponse(self):
                while True:
                    time.sleep(0.01)
        pids = []
        original_fork = os.fork
        def fork():
            pid = original_fork()
            if pid:
                pids.append(pid)
            return pid
        with patch.dict(os.environ, {}, clear=True), patch.object(transport.os, "fork", side_effect=fork), \
             patch.object(transport.http.client, "HTTPSConnection", return_value=SlowConnection(b"")):
            start = time.monotonic()
            self.refusal(lambda: transport._historical(_FICTIONAL, start+0.2))
            self.assertLess(time.monotonic()-start, 2.5)
        self.assertEqual(len(pids), 1)
        with self.assertRaises(ChildProcessError):
            os.waitpid(pids[0], os.WNOHANG)

    def test_ambient_reaper_native_thread_or_missing_pidfd_refuse_before_fork(self):
        wire = transport._Wire(200, (("Content-Type", "application/json"),), b"x")
        for handler in (signal.SIG_IGN, lambda *_: None, None):
            with patch.object(transport.signal, "getsignal", return_value=handler), \
                 patch.object(transport.os, "fork") as fork:
                self.refusal(lambda: self._supervisor_refusal(lambda _: wire))
                fork.assert_not_called()
        with patch.object(transport.os, "listdir", return_value=[str(os.getpid()), "other"]), \
             patch.object(transport.os, "fork") as fork:
            self.refusal(lambda: self._supervisor_refusal(lambda _: wire))
            fork.assert_not_called()
        with patch.object(transport.os, "pidfd_open", None), patch.object(transport.os, "fork") as fork:
            self.refusal(lambda: self._supervisor_refusal(lambda _: wire))
            fork.assert_not_called()

    def _supervisor_refusal(self, operation):
        try:
            return transport._supervise(time.monotonic()+2, operation)
        except Exception:
            pass
        raise ValueError(transport._FAILURE) from None

    def test_failed_pidfd_has_no_go_byte_and_no_child_request(self):
        with tempfile.TemporaryDirectory(prefix="fictional-pidfd-no-go-") as directory:
            marker = Path(directory)/"entered-invented-request"
            def operation(_deadline):
                marker.write_text("invented")
                return transport._Wire(200, (("Content-Type", "application/json"),), b"x")
            with patch.object(transport.os, "pidfd_open", side_effect=OSError("invented unavailable")), \
                 patch.object(transport.signal, "pidfd_send_signal") as kill:
                self.refusal(lambda: self._supervisor_refusal(operation))
                kill.assert_not_called()
            self.assertFalse(marker.exists())

    def test_invalid_scope_token_deadline_or_ambient_ca_no_connection(self):
        for key in ("SSL_CERT_FILE", "SSL_CERT_DIR"):
            with patch.dict(os.environ, {key:""}, clear=True), patch.object(transport.http.client, "HTTPSConnection") as connect:
                self.refusal(lambda: transport._historical(_FICTIONAL, self.deadline))
                connect.assert_not_called()
        with patch.dict(os.environ, {}, clear=True), patch.object(transport.http.client, "HTTPSConnection") as connect:
            self.refusal(lambda: transport._permission("not-guid", _FICTIONAL, self.deadline))
            self.refusal(lambda: transport._historical("bad\nheader", self.deadline))
            self.refusal(lambda: transport._historical(_FICTIONAL, time.monotonic()-1))
            self.refusal(lambda: transport._historical(_FICTIONAL, time.monotonic()+9999))
            self.refusal(lambda: transport._collect(replace(_EXPECTED, account_alias="other/path"), _FICTIONAL, self.deadline))
            connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
