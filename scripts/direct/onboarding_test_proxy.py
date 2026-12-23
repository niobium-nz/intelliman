#!/usr/bin/env python3
"""Private loopback browser connection to the TEST operator, over Azure exec."""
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
                     rf"(?:qr|status|cancel|pause|groups(?:/check|/{ALIAS}/reference)?))?))?")
READY = b"INTELLIMAN_171_BRIDGE_READY"
PREFIX = b"I171 "
CONTENT_POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                  "img-src 'self' blob:; frame-ancestors 'none'; form-action 'none'; base-uri 'none'")
MAX_FRAME = 2 * 1024 * 1024
TYPES = {"text/html; charset=utf-8", "text/css; charset=utf-8", "text/javascript; charset=utf-8",
         "application/json; charset=utf-8", "application/json", "image/png",
         "application/problem+json; charset=utf-8"}


def console_args():
    # Azure exec splits argv; don't wrap the transport in a quoted shell command.
    return ["az", "containerapp", "exec", "--resource-group", "rg-intelliman-test",
            "--name", "intelliman-onboarding-test", "--container", "operator", "--only-show-errors",
            "--command", "dotnet /tmp/intelliman-onboarding-release/Intelliman.Server.dll --onboarding-console-bridge"]


class Console:
    def __init__(self):
        self.lock = threading.Lock()
        self.buffer = bytearray()
        self.fd, slave = pty.openpty()
        tty.setraw(slave)
        self.process = None
        try:
            # This executable and all remote identifiers are fixed. Console data never becomes shell arguments.
            self.process = subprocess.Popen(console_args(), stdin=slave, stdout=slave, stderr=slave)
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
        raise TimeoutError("The private TEST console did not return its expected frame.")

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
                    raise OSError("Private TEST console pipe is closed")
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
        if self.headers.get("Host") != localhost or not ALLOWED.fullmatch(self.path):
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
            self.reply(*self.server.console.request({
                "method": method, "path": self.path, "authorization": auth, "body": body
            }))
        except (OSError, TimeoutError, ValueError, KeyError, TypeError):
            self.reply(503)

    def do_GET(self):
        self.forward("GET")

    def do_POST(self):
        self.forward("POST")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0, help="Local loopback port; 0 chooses a free port.")
    options = parser.parse_args()
    if not 0 <= options.port <= 65535:
        parser.error("port must be 0 through 65535")
    console = Console()
    try:
        console.wait_ready()
        with ThreadingHTTPServer(("127.0.0.1", options.port), Handler) as server:
            server.console = console
            print(f"Private TEST operator: http://127.0.0.1:{server.server_port}{BASE}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        console.close()


if __name__ == "__main__":
    main()
