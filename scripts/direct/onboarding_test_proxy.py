#!/usr/bin/env python3
"""Private loopback browser connection to an explicitly selected TEST or PROD operator over Azure exec."""
import argparse
import base64
import json
import os
import pty
import re
import secrets
import select
import subprocess
import threading
import time
import tty
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = "/operator/whatsapp/onboarding"
ALIAS = r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}"
ALLOWED = re.compile(BASE + rf"(?:/(?:style\.css|app\.js|api/accounts(?:/{ALIAS}/"
                     rf"(?:qr|status|refresh|cancel|pause|groups(?:/check|/export|/{ALIAS}/reference)?))?))?")
LEGACY = re.compile(BASE + r"/api/legacy/([A-Za-z0-9][A-Za-z0-9._-]{0,127})/groups")
READY = b"INTELLIMAN_171_BRIDGE_READY"
PREFIX = b"I171 "
CONTENT_POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                  "img-src 'self' blob:; frame-ancestors 'none'; form-action 'none'; base-uri 'none'")
MAX_FRAME = 2 * 1024 * 1024
TYPES = {"text/html; charset=utf-8", "text/css; charset=utf-8", "text/javascript; charset=utf-8",
         "application/json; charset=utf-8", "application/json", "image/png",
         "application/problem+json; charset=utf-8"}


def console_args(legacy=False, environment="TEST", subscription=None, catalog_smoke=False):
    if environment not in ("TEST", "PROD") or legacy and environment != "TEST":
        raise ValueError("Invalid private operator scope")
    if subscription is not None and not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", subscription):
        raise ValueError("Invalid subscription ID")
    if catalog_smoke and (environment != "TEST" or legacy or subscription is None):
        raise ValueError("The catalog smoke target requires an explicit TEST subscription")
    if environment == "PROD" and subscription is None:
        raise ValueError("PROD requires the explicit target subscription")
    stage = environment.lower()
    result = ["az", "containerapp", "exec", "--resource-group", f"rg-intelliman-{stage}",
              "--name", ("intelliman-sender-test" if legacy else "intelliman-catalog-smoke-test" if catalog_smoke else f"intelliman-onboarding-{stage}"),
              "--container", "dispatcher" if legacy else "operator", "--only-show-errors"]
    if subscription is not None:
        result += ["--subscription", subscription]
    # Azure exec splits argv; do not wrap the fixed command in shell quotes.
    if legacy:
        command = "dotnet /app/Intelliman.Server.dll --onboarding-legacy-console-bridge"
    elif environment == "TEST" and not catalog_smoke:
        command = "dotnet /tmp/intelliman-onboarding-release/Intelliman.Server.dll --onboarding-console-bridge"
    else:
        command = "dotnet /app/Intelliman.Server.dll --onboarding-console-bridge"
    return result + ["--command", command]


class Console:
    def __init__(self, legacy=False, environment="TEST", subscription=None, catalog_smoke=False):
        self.lock = threading.Lock()
        self.buffer = bytearray()
        self.fd, slave = pty.openpty()
        tty.setraw(slave)
        self.process = None
        try:
            # This executable and all remote identifiers are fixed. Console data never becomes shell arguments.
            self.process = subprocess.Popen(console_args(legacy, environment, subscription, catalog_smoke), stdin=slave, stdout=slave, stderr=slave)
        except BaseException:
            os.close(self.fd)
            raise
        finally:
            os.close(slave)

    def close(self):
        os.close(self.fd)
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)

    def wait_frame(self, match, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            cut = self.buffer.find(b"\n")
            if cut >= 0:
                candidate = bytes(self.buffer[:cut]).strip(b"\r")
                del self.buffer[:cut + 1]
                result = match(candidate)
                if result is not None:
                    return result
                continue
            if len(self.buffer) > MAX_FRAME:
                break
            ready, _, _ = select.select([self.fd], [], [], max(0, deadline - time.monotonic()))
            if not ready:
                break
            chunk = os.read(self.fd, 8192)
            if not chunk:
                break
            self.buffer.extend(chunk)
        raise TimeoutError("The private operator console did not return its expected frame.")

    def wait_ready(self):
        self.wait_frame(lambda line: True if line == READY else None, 40)

    def request(self, frame):
        request_id = secrets.token_hex(12)
        frame["requestId"] = request_id

        def parse(line):
            if not line.startswith(PREFIX):
                return None
            encoded = line[len(PREFIX):]
            if len(encoded) > MAX_FRAME:
                raise ValueError("Unexpected private console frame")
            received = json.loads(base64.b64decode(encoded, validate=True))
            if received.get("requestId") != request_id:
                return None  # An earlier timed-out response can never satisfy this request.
            status, media_type = received["status"], received["type"]
            if not isinstance(status, int) or not 200 <= status <= 599 or (media_type is not None and media_type not in TYPES):
                raise ValueError("Unexpected private console reply")
            body = base64.b64decode(received["body"], validate=True)
            if len(body) > 1048576:
                raise ValueError("Unexpected private console reply size")
            return status, media_type, body

        with self.lock:
            data = memoryview(base64.b64encode(json.dumps(frame).encode("utf-8")) + b"\n")
            while data:
                sent = os.write(self.fd, data)
                if sent <= 0:
                    raise OSError("Private operator console pipe is closed")
                data = data[sent:]
            return self.wait_frame(parse, 34)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        # Never log browser headers, QR responses, or provider data.
        return

    def reply(self, status, media_type=None, body=b""):
        self.send_response(status)
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("Content-Security-Policy", CONTENT_POLICY)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if media_type:
            self.send_header("Content-Type", media_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def forward(self, method):
        localhost = f"127.0.0.1:{self.server.server_port}"
        legacy = LEGACY.fullmatch(self.path)
        if self.headers.get("Host") != localhost or (not ALLOWED.fullmatch(self.path) and not legacy):
            self.reply(404)
            return
        body = None
        if method == "POST":
            size = self.headers.get("Content-Length", "")
            if (self.headers.get("Origin") != "http://" + localhost
                    or self.headers.get("X-Intelliman-Operation") != "onboarding"
                    or self.headers.get_content_type() != "application/json"
                    or not re.fullmatch(r"[0-9]{1,4}", size) or not 2 <= int(size) <= 1024):
                self.reply(400)
                return
            try:
                body = self.rfile.read(int(size)).decode("utf-8")
            except (UnicodeError, OSError):
                self.reply(400)
                return
        auth = self.headers.get("Authorization")
        if auth and (len(auth) > 135 or not auth.startswith("Bearer ")):
            self.reply(400)
            return
        try:
            frame = {"method": method, "path": self.path, "authorization": auth, "body": body}
            if legacy:
                target = getattr(self.server, "legacy", None)
                if target is None:
                    self.reply(503)
                    return
                # Re-check the current console's operator capability and the
                # exact historical owner before linking the two private views.
                verified, _, saved = self.server.console.request({
                    "method": "GET", "path": BASE + "/api/accounts", "authorization": auth, "body": None
                })
                if verified != 200:
                    self.reply(verified)
                    return
                scope = json.loads(saved)
                alias = legacy.group(1)
                if (not isinstance(scope, dict) or scope.get("environment") != "TEST"
                        or scope.get("role") != "Sender" or not isinstance(scope.get("legacyAccounts"), list)
                        or not any(isinstance(row, dict) and row.get("alias") == alias
                                   for row in scope["legacyAccounts"])):
                    self.reply(404)
                    return
                frame["path"] = f"/operator/whatsapp/{alias}/legacy-catalog/groups"
                frame["authorization"] = None
                self.reply(*target.request(frame))
                return
            status, media_type, payload = self.server.console.request(frame)
            # The actual product Server advertises no legacy live route. Only
            # this expressly enabled TEST bridge owns that separate capability.
            if (method == "GET" and self.path == BASE + "/api/accounts" and status == 200
                    and getattr(self.server, "legacy", None) is not None):
                scope = json.loads(payload)
                if (isinstance(scope, dict) and scope.get("environment") == "TEST"
                        and scope.get("role") == "Sender" and isinstance(scope.get("legacyAccounts"), list)
                        and scope.get("legacyGroupChecks") is False):
                    scope["legacyGroupChecks"] = True
                    payload = json.dumps(scope, separators=(",", ":")).encode("utf-8")
            self.reply(status, media_type, payload)
        except (OSError, TimeoutError, ValueError, KeyError, TypeError):
            self.reply(503)

    def do_GET(self):
        self.forward("GET")

    def do_POST(self):
        self.forward("POST")


class LegacyConsole:
    """Connect lazily to the original owner only if it is already active."""
    def __init__(self):
        self.connection = None
        self.lock = threading.Lock()

    def request(self, frame):
        with self.lock:
            if self.connection is None:
                next_console = Console(legacy=True)
                try:
                    next_console.wait_ready()
                except BaseException:
                    next_console.close()
                    raise
                self.connection = next_console
            try:
                return self.connection.request(frame)
            except (TimeoutError,OSError):
                self.connection.close()
                self.connection = None
                raise

    def close(self):
        with self.lock:
            if self.connection is not None:
                self.connection.close()
                self.connection = None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0, help="Local loopback port; 0 chooses a free port.")
    parser.add_argument("--environment", choices=("TEST", "PROD"), default="TEST")
    parser.add_argument("--subscription", help="Explicit Azure subscription UUID; required for PROD.")
    parser.add_argument("--with-existing-sender", action="store_true",
                        help="Allow private group edits through the already active original TEST operator.")
    options = parser.parse_args()
    if not 0 <= options.port <= 65535:
        parser.error("port must be 0 through 65535")
    if options.with_existing_sender and (options.environment != "TEST" or options.subscription is not None):
        parser.error("The historical TEST sender bridge uses the existing TEST-only CLI target.")
    try:
        console_args(environment=options.environment, subscription=options.subscription)
    except ValueError as error:
        parser.error(str(error))
    console = Console(environment=options.environment, subscription=options.subscription)
    old = LegacyConsole() if options.with_existing_sender else None
    try:
        console.wait_ready()
        with ThreadingHTTPServer(("127.0.0.1", options.port), Handler) as server:
            server.console = console
            server.legacy = old
            print(f"Private {options.environment} operator: http://127.0.0.1:{server.server_port}{BASE}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        console.close()
        if old is not None:
            old.close()


if __name__ == "__main__":
    main()
