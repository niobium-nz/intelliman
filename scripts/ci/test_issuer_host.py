"""IM-111 (#17). Loopback TLS with disposable keys. No real issuer, account or Azure calls."""
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

from edge_assertion_fixture import DisposableIssuer, openssl

COMMAND = Path(__file__).resolve().parents[1] / "direct" / "edge" / "check_issuer_host.py"
SPEC = importlib.util.spec_from_file_location("host", COMMAND)
host = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(host)
DOMAIN = "issuer.example.org"
PREFIX = "/project/intelliman-edge-test/"
ROOT = "https://" + DOMAIN + PREFIX


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.requests.append((self.path, dict(self.headers)))
        status, headers, data = self.server.replies[self.path]
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)


class HostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.pins = temp / "pins"
        cls.pins.mkdir(mode=0o700)
        cls.pair = DisposableIssuer(cls.pins, dedicated=True).bindings
        for role, entry in cls.pair.items():
            entry.update(issuer=ROOT + role + "/", subject="TEST_private-marker-" + role)
        cert, key = temp / "server.crt", temp / "server.key"
        openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=" + DOMAIN,
                "-addext", "subjectAltName=DNS:" + DOMAIN, "-keyout", str(key), "-out", str(cert))
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        cls.trust = ssl.create_default_context(cafile=str(cert))
        cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        cls.addClassCleanup(cls.server.server_close)
        cls.server.socket = context.wrap_socket(cls.server.socket, server_side=True)
        thread = Thread(target=cls.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join, 5)
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.addCleanup(os.umask, os.umask(0o077))
        self.enterContext(patch.dict(os.environ, HOME=str(home), INTELLIMAN_EDGE_IDENTITY_ROOT=str(home / "runtime"),
                                     EDGE_FEDERATION="private-marker", HTTPS_PROXY="https://proxy.invalid",
                                     SSLKEYLOGFILE=str(home / "unused.log")))
        root = home / "runtime" / host.issuer.POD
        root.mkdir(parents=True, mode=0o700)
        self.settings = root / "bindings.json"
        self.settings.write_text(json.dumps(self.pair))
        for role in self.pair:
            shutil.copy(self.pins / (role + ".pem"), root)
        self.server.requests = []
        self.server.replies = {}
        for name, data in host.issuer.public_files(host.issuer.load()).items():
            media = "application/jwk-set+json" if name.name == "jwks" else "application/json; charset=utf-8"
            headers = [("Content-Type", media), ("Content-Length", str(len(data)))]
            self.server.replies[PREFIX + name.as_posix()] = (200, headers, data)
        self.first = PREFIX + "storage/.well-known/openid-configuration"
        self.addr = self.enterContext(patch.object(host, "address", return_value=(
            socket.AF_INET, self.server.server_address)))
        self.tls = self.enterContext(patch.object(host.ssl, "create_default_context", return_value=self.trust))
        self.log = self.enterContext(redirect_stdout(io.StringIO()))
        self.err = self.enterContext(redirect_stderr(io.StringIO()))

    def invoke(self, *args, expected=2):
        result = host.main(list(args) if args else ["TEST", ROOT])
        self.assertEqual(result, expected)
        combined = self.log.getvalue() + self.err.getvalue()
        for marker in (DOMAIN, "private-marker", "PRIVATE KEY", "PUBLIC KEY", "eyJ", str(self.settings)):
            self.assertNotIn(marker, combined)
        self.assertFalse((Path.home() / "unused.log").exists())

    def test_only_exact_four_public_requests_without_private_keys_or_ambient_authorization(self):
        with patch.object(host.issuer, "assertion", side_effect=AssertionError) as signing:
            self.invoke(expected=0)
            signing.assert_not_called()
        self.addr.assert_called_once_with(DOMAIN)
        self.assertEqual([p for p, _ in self.server.requests], list(self.server.replies))
        for _, headers in self.server.requests:
            self.assertEqual(headers, {"Host": DOMAIN, "Accept-Encoding": "identity",
                                       "Connection": "close", "Cache-Control": "no-cache"})
        self.assertNotIn("EDGE_FEDERATION", os.environ)
        self.assertIn("four expected TEST issuer documents", self.log.getvalue())

    def test_missing_wrong_or_non_test_issuer_refused_before_dns(self):
        for args in (["PROD", ROOT], ["TEST"], ["TEST", ROOT + "?query"], ["TEST", ROOT, "extra"],
                     ["TEST", ROOT.replace("https:", "http:")], ["TEST", ROOT.replace("project/", "")]):
            self.invoke(*args)
        self.settings.write_text(json.dumps(self.pair).replace(DOMAIN, "issuer.invalid"))
        self.invoke("TEST", ROOT.replace(DOMAIN, "issuer.invalid"))
        self.addr.assert_not_called()

    def test_mismatched_certificate_hostname_and_untrusted_certificate(self):
        self.settings.write_text(json.dumps(self.pair).replace(DOMAIN, "other.example.org"))
        self.invoke("TEST", ROOT.replace(DOMAIN, "other.example.org"))
        self.settings.write_text(json.dumps(self.pair))
        self.tls.return_value = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.invoke()
        self.assertEqual(self.server.requests, [])

    def test_reject_disabled_certificate_validation_before_connecting(self):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        self.tls.return_value = context
        self.invoke()
        self.assertEqual(self.server.requests, [])

    def test_redirect_error_and_remote_key_location_never_followed(self):
        _, headers, data = self.server.replies[self.first]
        for status in (301, 302, 307, 404, 500):
            self.server.replies[self.first] = status, headers + [("Location", ROOT + "other")], data
            self.invoke()
        self.server.replies[self.first] = 200, headers, data.replace(b"openid/v1/jwks", b"openid/v1/fake")
        self.invoke()
        self.assertEqual([p for p, _ in self.server.requests], [self.first] * 6)

    def test_role_key_swap_is_rejected(self):
        last = PREFIX + "publisher/openid/v1/jwks"
        self.server.replies[last] = self.server.replies[PREFIX + "storage/openid/v1/jwks"]
        self.invoke()
        self.assertEqual(len(self.server.requests), 4)

    def test_reject_ambiguous_headers_encoding_length_or_wrong_bytes(self):
        _, headers, data = self.server.replies[self.first]
        for fields, body in ((headers + headers, data), (headers + [("Content-Encoding", "gzip")], data),
                             (headers + [("Transfer-Encoding", "chunked")], data),
                             ([("Content-Type", "text/html"), headers[1]], data),
                             ([headers[0], ("Content-Length", "999999999")], data),
                             (headers, data[:-1]), (headers, data[:-1] + b" ")):
            self.server.replies[self.first] = 200, fields, body
            self.invoke()
        self.assertEqual(len(self.server.requests), 7)

    def test_allow_chunked_json_with_exact_contents(self):
        _, headers, data = self.server.replies[self.first]
        chunk = b"%x\r\n" % len(data) + data + b"\r\n0\r\n\r\n"
        self.server.replies[self.first] = 200, [headers[0], ("Transfer-Encoding", "chunked")], chunk
        self.invoke(expected=0)

    def test_changed_local_binding_fails_final_check(self):
        self.addr.side_effect = lambda host: self.change_binding()
        self.invoke()
        self.assertEqual(len(self.server.requests), 4)

    def change_binding(self):
        self.settings.write_text(json.dumps(self.pair).replace("private-marker", "private-marker-2"))
        return socket.AF_INET, self.server.server_address

    def test_failure_has_no_body_url_or_exception_details_and_no_second_attempt(self):
        self.addr.side_effect = TimeoutError(ROOT + "private-marker")
        self.invoke()
        self.addr.assert_called_once_with(DOMAIN)
        self.assertEqual(self.server.requests, [])


class AddressTests(unittest.TestCase):
    def resolve(self, *answers):
        results = [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "",
                    (ip, 443, 0, 0) if ":" in ip else (ip, 443)) for ip in answers]
        with patch.object(socket, "getaddrinfo", return_value=results):
            return host.address(DOMAIN)

    def test_reject_private_multicast_and_mixed_destinations(self):
        for ip in ("127.0.0.1", "::1", "169.254.169.254", "10.0.0.1", "224.0.0.1", "::ffff:127.0.0.1",
                   "fe80::1", "ff02::1", "fd00::1", "fec0::1", "100.64.0.1", "0.0.0.0"):
            with self.subTest(ip=ip), self.assertRaises(ValueError):
                self.resolve("93.184.216.34", ip)
        with self.assertRaises(ValueError):
            self.resolve()

    def test_special_purpose_destinations_do_not_depend_on_python_version(self):
        for ip in ("192.0.0.8", "192.88.99.2", "192.31.196.1", "168.63.129.16",
                   "2001:3::1", "2002::1", "2620:4f:8000::1", "3fff:fff::1"):
            with self.subTest(ip=ip), self.assertRaises(ValueError):
                self.resolve("93.184.216.34", ip)

    def test_select_one_public_address_without_connecting(self):
        self.assertEqual(self.resolve("93.184.216.34"), (socket.AF_INET, ("93.184.216.34", 443)))
        self.assertEqual(self.resolve("2606:2800:220:1::1"), (socket.AF_INET6, ("2606:2800:220:1::1", 443, 0, 0)))
