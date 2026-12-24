#!/usr/bin/env python3
"""Private loopback dashboard for the already-active TEST recovery Dispatcher.

No startup, deployment, generic tunnel, key retrieval, or retry of a browser action.
"""
import argparse
import base64
from dataclasses import dataclass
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
from http.server import ThreadingHTTPServer

# Reuse only the existing bounded terminal frame reader and lifecycle helper;
# do not change the onboarding protocol, request policy or CLI.
from onboarding_test_proxy import Console, Handler, MAX_FRAME

BASE = "/operator/dashboard"
RECOVERY = "/operator/recovery"
READY = b"INTELLIMAN_31_DASHBOARD_BRIDGE_READY"
PREFIX = b"I31 "
MAX_REQUEST_FRAME = 65536
TYPES = {None, "text/html; charset=utf-8", "text/css; charset=utf-8", "text/javascript; charset=utf-8",
         "application/json; charset=utf-8", "application/json", "application/problem+json; charset=utf-8"}


@dataclass(frozen=True)
class Target:
    operation: str | None
    maximum_body: int
    seconds: int
    bearer: bool


TARGETS = {
    **{("GET", path): Target(None, 0, 24, False)
       for path in (BASE, BASE + "/app.js", BASE + "/style.css")},
    **{("GET", path): Target(None, 0, 64, True)
       for path in (BASE + "/api/catalog", RECOVERY + "/admission")},
    ("POST", BASE + "/api/status"): Target("dashboard", 4096, 64, True),
    ("POST", RECOVERY + "/admission/pause"): Target("pause", 1024, 64, True),
    ("POST", RECOVERY + "/admission/resume"): Target("resume", 1024, 64, True),
    **{("POST", path): Target("recovery", 4096, 130, True)
       for path in (RECOVERY + "/resume-job", *(RECOVERY + "/replay/" + op
                    for op in ("preview", "admit", "status", "execute")))},
}


def console_args(subscription):
    if not isinstance(subscription, str) or not re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", subscription):
        raise ValueError("An explicit TEST subscription UUID is required.")
    return ["az", "containerapp", "exec", "--resource-group", "rg-intelliman-test",
            "--name", "intelliman-sender-test", "--container", "dispatcher", "--only-show-errors",
            "--subscription", subscription, "--command",
            "dotnet /app/Intelliman.Server.dll --dashboard-console-bridge"]


def valid_bearer(value):
    return isinstance(value, str) and re.fullmatch(r"Bearer [!-~]{32,128}", value) is not None


class DashboardConsole(Console):
    """One fixed exec process; no reconnection or replay after a transport ambiguity."""
    def __init__(self, subscription):
        argv = console_args(subscription)
        self.lock = threading.Lock()
        self.buffer = bytearray()
        self.failed = False
        self.fd, slave = pty.openpty()
        self.process = None
        try:
            tty.setraw(slave)
            os.set_blocking(self.fd, False)
            self.process = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave)
        except BaseException:
            os.close(self.fd)
            raise
        finally:
            os.close(slave)

    def wait_ready(self):
        self.wait_frame(lambda line: True if line == READY else None, 40)

    def request(self, frame):
        selected = TARGETS.get((frame["method"], frame["path"]))
        if selected is None or selected.operation != frame.get("operation"):
            raise ValueError("Invalid dashboard operation.")
        request_id = secrets.token_hex(12)
        frame = {**frame, "requestId": request_id}
        data = memoryview(base64.b64encode(json.dumps(frame).encode("utf-8")) + b"\n")
        if len(data) > MAX_REQUEST_FRAME + 1:
            raise ValueError("Oversized dashboard frame.")

        def parse(line):
            if not line.startswith(PREFIX):
                return None
            encoded = line[len(PREFIX):]
            if len(encoded) > MAX_FRAME:
                raise ValueError("Oversized console reply.")
            reply = json.loads(base64.b64decode(encoded, validate=True))
            if reply.get("requestId") != request_id:
                return None
            status, media_type = reply["status"], reply["type"]
            if type(status) is not int or not 200 <= status <= 599 or media_type not in TYPES:
                raise ValueError("Unexpected private console reply.")
            body = base64.b64decode(reply["body"], validate=True)
            if len(body) > 1048576:
                raise ValueError("Oversized console reply.")
            return status, media_type, body

        # Never queue another mutation behind an outstanding long action. The
        # caller must deliberately inspect the durable action after uncertainty.
        if not self.lock.acquire(timeout=4):
            raise TimeoutError("The private dashboard is busy.")
        try:
            if self.failed:
                raise OSError("Restart the console only after checking the previous action.")
            end = time.monotonic() + 5
            try:
                while data:
                    remain = end - time.monotonic()
                    if remain <= 0 or not select.select([], [self.fd], [], remain)[1]:
                        raise TimeoutError("The private console pipe did not accept the frame.")
                    try:
                        sent = os.write(self.fd, data)
                    except BlockingIOError:
                        continue
                    if sent <= 0:
                        raise OSError("The private console pipe is closed.")
                    data = data[sent:]
                return self.wait_frame(parse, selected.seconds)
            except (OSError, TimeoutError, ValueError, KeyError, TypeError):
                self.failed = True
                raise
        finally:
            self.lock.release()


class DashboardHandler(Handler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def reply(self, status, media_type=None, body=b""):
        self.send_response(status)
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
            "frame-ancestors 'none'; form-action 'none'; base-uri 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if media_type:
            self.send_header("Content-Type", media_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def forward(self, method):
        target = TARGETS.get((method, self.path))
        localhost = f"127.0.0.1:{self.server.server_port}"
        # BaseHTTPRequestHandler normalizes // paths; require the actual request
        # target to match our exact allowlist before considering the body.
        request_line = self.requestline.split(" ")
        if (target is None or len(request_line) != 3 or request_line[1] != self.path
                or self.headers.get_all("Host") != [localhost]
                or any(name.lower() == "forwarded" or name.lower().startswith("x-forwarded-")
                       for name in self.headers.keys())):
            self.reply(404)
            return

        def single(name):
            values = self.headers.get_all(name, [])
            if len(values) > 1:
                raise ValueError("Ambiguous header.")
            return values[0] if values else None

        try:
            origin = single("Origin")
            operation = single("X-Intelliman-Operation")
            auth = single("Authorization")
            size = single("Content-Length")
            content_type = single("Content-Type")
            if (self.headers.get_all("Transfer-Encoding") or (origin is not None and origin != "http://" + localhost)
                    or operation != target.operation or (target.bearer and auth is None)
                    or (auth is not None and not valid_bearer(auth))):
                raise ValueError("Invalid private dashboard request.")
            body = None
            if target.maximum_body:
                if (origin != "http://" + localhost or content_type is None
                        or self.headers.get_content_type() != "application/json"
                        or size is None or not re.fullmatch(r"[0-9]{1,4}", size)
                        or not 2 <= int(size) <= target.maximum_body):
                    raise ValueError("Invalid private dashboard body.")
                raw = self.rfile.read(int(size))
                if len(raw) != int(size):
                    raise ValueError("Incomplete private dashboard body.")
                body = raw.decode("utf-8")
            elif size not in (None, "0"):
                raise ValueError("GET body is not supported.")
        except (ValueError, OSError, UnicodeError):
            self.reply(400)
            return

        try:
            response = self.server.console.request({"method": method, "path": self.path,
                "authorization": auth, "body": body, "operation": operation})
        except (OSError, TimeoutError, ValueError, KeyError, TypeError):
            response = (503, None, b"")
        # Do not try another response or console call if the browser disconnected.
        try:
            self.reply(*response)
        except OSError:
            self.close_connection = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--subscription", required=True, help="Explicit TEST subscription UUID.")
    parser.add_argument("--port", type=int, default=0, help="Local loopback port; 0 chooses a free port.")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("port must be 0 through 65535")
    try:
        console_args(args.subscription)
    except ValueError as error:
        parser.error(str(error))
    console = None
    try:
        console = DashboardConsole(args.subscription)
        console.wait_ready()
        with ThreadingHTTPServer(("127.0.0.1", args.port), DashboardHandler) as server:
            server.console = console
            print(f"Private TEST recovery dashboard: http://127.0.0.1:{server.server_port}{BASE}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except (OSError, TimeoutError, ValueError):
        parser.exit(2, "No active private TEST recovery dashboard console verified. No worker was started.\n")
    finally:
        if console is not None:
            console.close()


if __name__ == "__main__":
    main()
