"""Prospective fixed private TEST sender catalog original-byte transport.

No executable entrypoint, workflow, token acquisition, authorization or live
invocation. A future independently qualified role caller alone may connect the
existing exact protected OIDC context to these bounded fixed source seams.
"""
from dataclasses import dataclass, field
import base64
import errno
from email.utils import formatdate
import http.client
import json
import os
import re
import selectors
import signal
import ssl
import threading
import time
import uuid

import independent_sender_catalog_binding as catalog
import independent_sender_catalog_role as role
from independent_sender_native_producer import _BEARER

_FAILURE = "Independent TEST sender catalog transport is unconfirmed."
_TIMEOUT = 30
_MAX_DEADLINE = 300
_MAX_METADATA = 96 * 1024
_MAX_HEADER_BYTES = 16 * 1024
_MAX_PIPE = 256 * 1024
_CLEANUP_SECONDS = 1


@dataclass(frozen=True, slots=True)
class _Wire:
    status: int
    headers: tuple[tuple[str, str], ...] = field(repr=False)
    body: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class _CatalogCapture:
    binding: catalog.BindingCandidate = field(repr=False)
    original_responses: tuple[catalog.SuppliedResponse, ...] = field(repr=False)

    @property
    def actual_provenance_verified(self): return False

    @property
    def actual_completeness_verified(self): return False

    @property
    def actual_currentness_verified(self): return False

    @property
    def actual_custody_verified(self): return False

    @property
    def actual_provider_membership_verified(self): return False

    @property
    def authority_verified(self): return False


def _require(value):
    if not value:
        raise ValueError(_FAILURE)


def _remaining(deadline):
    _require(type(deadline) in (int, float) and deadline <= time.monotonic() + _MAX_DEADLINE)
    seconds = deadline - time.monotonic()
    _require(seconds > 0)
    return min(seconds, _TIMEOUT)


def _token(value, maximum):
    _require(type(value) is str and 0 < len(value) <= maximum
             and _BEARER.fullmatch(value) is not None)
    return value


def _expected(value):
    _require(type(value) is catalog.ExpectedHistoricalSelection
             and catalog._matches(catalog._ALIAS, value.account_alias)
             and catalog._matches(catalog._ALIAS, value.group_alias))
    return value


def _table_route(expected, phase, cursor):
    _expected(expected)
    partition = "Test-Sender-groups-" + expected.account_alias
    if phase == 0:
        return catalog._query(catalog._ACCOUNT_LIST, catalog.ACCOUNTS, cursor)
    if phase == 1:
        _require(cursor is None)
        return catalog._point(catalog._ACCOUNT_POINT, catalog.ACCOUNTS, expected.account_alias)
    if phase == 2:
        return catalog._query(catalog._BASE, partition, cursor)
    _require(phase == 3 and cursor is None)
    return catalog._point(catalog._GROUP_POINT, partition, expected.group_alias)


def _cursor_valid(cursor):
    # Internally only a cursor from the immediately preceding exact original
    # response reaches the next route. Revalidate its supported shape here.
    _require(cursor is None or (type(cursor) is tuple and len(cursor) == 2
             and catalog._cursor({name: value for name, value in zip(catalog._CONTINUATION, cursor)
                                  if value is not None}) == cursor))


def _request(kind, *, subscription=None, expected=None, phase=None, cursor=None, native_path=None):
    # Fixed route construction, never a caller-supplied URL or request path.
    if kind == "native":
        # Only the already documented protected sender caller's exact native
        # repo, branch, workflow blob/definition and current first-attempt
        # run/jobs routes. No general GitHub path or non-GET operation.
        _require(subscription is expected is phase is cursor is None and type(native_path) is str
                 and (native_path in ("", "/branches/main", "/actions/workflows/independent-sender-native-readback.yml",
                                      "/environments/test", "/environments/test/deployment-branch-policies")
                      or re.fullmatch(r"/contents/\.github/workflows/independent-sender-native-readback\.yml\?ref=[a-f0-9]{40}", native_path) is not None
                      or re.fullmatch(r"/actions/runs/[1-9][0-9]{0,17}(?:/approvals|/attempts/1(?:/jobs\?per_page=100)?)?", native_path) is not None))
        return role._GITHUB_HOST, role._REPO + native_path
    _require(native_path is None)
    if kind == "historical":
        _require(subscription is expected is phase is cursor is None)
        return role._GITHUB_HOST, role._COMMENT_PATH
    if kind == "permission":
        _require(expected is phase is cursor is None)
        return role._ARM_HOST, role.permission_path(subscription)
    _require(kind == "table" and subscription is None and type(phase) is int and 0 <= phase <= 3)
    _cursor_valid(cursor)
    return catalog.HOST, _table_route(expected, phase, cursor)


def _header_pairs(response):
    _require(type(response.status) is int and response.status == 200 and not response.headers.defects)
    pairs = tuple(response.getheaders())
    values, total = {}, 0
    _require(0 < len(pairs) <= 64)
    for name, value in pairs:
        _require(type(name) is str and 0 < len(name) <= 128
                 and re.fullmatch(catalog._HEADER, name) is not None and type(value) is str
                 and len(value) <= 4096 and all(32 <= ord(c) <= 126 for c in value))
        total += len(name) + len(value)
        values.setdefault(name.lower(), []).append(value)
    _require(total <= _MAX_HEADER_BYTES and not {"content-range", "location", "trailer",
                                                "x-ms-error-code", "www-authenticate"}.intersection(values))
    relevant = ("content-length", "transfer-encoding", "content-encoding", "content-type",
                "x-ms-client-request-id", "x-ms-request-id")
    _require(all(len(values.get(key, ())) <= 1 for key in relevant))
    return pairs, values


def _read_wire_child(kind, bearer, deadline, **coordinates):
    host, path = _request(kind, **coordinates)
    _token(bearer, 4096 if kind in ("historical", "native") else 16384)
    _require("SSL_CERT_FILE" not in os.environ and "SSL_CERT_DIR" not in os.environ)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs(ssl.Purpose.SERVER_AUTH)
    _require(context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
             and context.keylog_filename is None)
    connection = http.client.HTTPSConnection(host, timeout=_remaining(deadline), context=context)
    client_id = None if kind in ("historical", "native") else str(uuid.uuid4())
    headers = {"Authorization": "Bearer " + bearer, "Accept": "application/json",
               "Accept-Encoding": "identity"}
    if kind in ("historical", "native"):
        headers.update({"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
                        "User-Agent": "intelliman-independent-sender"})
    else:
        headers["x-ms-client-request-id"] = client_id
    if kind == "table":
        headers.update({"Accept": "application/json;odata=nometadata", "x-ms-version": catalog.VERSION,
                        "x-ms-date": formatdate(usegmt=True), "DataServiceVersion": "3.0",
                        "MaxDataServiceVersion": "3.0"})
    try:
        connection.set_debuglevel(0)
        connection.request("GET", path, headers=headers)
        socket = connection.sock
        _require(socket is not None)
        socket.settimeout(_remaining(deadline))
        with connection.getresponse() as response:
            _remaining(deadline)
            pairs, values = _header_pairs(response)
            if kind in ("historical", "native"):
                _require("link" not in values)
            encodings = values.get("content-encoding", [])
            _require(encodings == [] if kind == "table" else encodings in ([], ["identity"]))
            if client_id is not None:
                _require(values.get("x-ms-client-request-id", []) in ([], [client_id]))
                provider = values.get("x-ms-request-id", [])
                _require(not provider or (len(provider) == 1 and provider[0].lower() != client_id
                         and re.fullmatch(r"[!-~]{1,128}", provider[0]) is not None))
            if kind == "table":
                # Pure replay will again require exact OData metadata and
                # native provider request id, including uniqueness.
                _require(len(values.get("x-ms-request-id", [])) == 1)
                catalog._content_type(values.get("content-type", [""])[0])
            else:
                media = values.get("content-type", [])
                allowed = r"application/(?:json|vnd\.github\+json)" if kind in ("historical", "native") else r"application/json"
                _require(len(media) == 1 and re.fullmatch(allowed + r"(?:\s*;\s*charset\s*=\s*(?:utf-8|\"utf-8\"))?",
                                                         media[0], re.I | re.ASCII) is not None)
            lengths = values.get("content-length", [])
            transfers = values.get("transfer-encoding", [])
            maximum = catalog.MAX_BODY if kind == "table" else _MAX_METADATA
            data = bytearray()
            if lengths:
                _require(len(lengths) == 1 and not transfers and not response.chunked
                         and re.fullmatch(r"[1-9][0-9]{0,5}", lengths[0]) is not None)
                size = int(lengths[0])
                _require(0 < size <= maximum and response.length == size)
                while len(data) < size:
                    socket.settimeout(_remaining(deadline))
                    block = response.read1(min(16384, size - len(data)))
                    _remaining(deadline)
                    _require(type(block) is bytes and 0 < len(block) <= min(16384, size - len(data)))
                    data.extend(block)
                _require(response.length == 0 and response.isclosed())
            else:
                # Existing GitHub metadata transport supports bounded,
                # trailer-free chunk framing. Table/ARM remain strict length.
                _require(kind in ("historical", "native") and transfers == ["chunked"] and response.chunked
                         and response.fp is not None)
                stream = response.fp
                for _ in range(4096):
                    socket.settimeout(_remaining(deadline))
                    line = stream.readline(16)
                    _require(re.fullmatch(rb"(?:0|[1-9a-fA-F][0-9a-fA-F]{0,5})\r\n", line) is not None)
                    size = int(line[:-2], 16)
                    _require(len(data) + size <= maximum)
                    socket.settimeout(_remaining(deadline))
                    if size == 0:
                        _require(stream.read(2) == b"\r\n")
                        break
                    block = stream.read(size)
                    socket.settimeout(_remaining(deadline))
                    _require(len(block) == size and stream.read(2) == b"\r\n")
                    data.extend(block)
                else:
                    _require(False)
            _remaining(deadline)
            _require(0 < len(data) <= maximum)
            return _Wire(200, pairs, bytes(data))
    finally:
        connection.close()



def _pipe_bytes(wire):
    _require(type(wire) is _Wire and wire.status == 200 and type(wire.body) is bytes
             and 0 < len(wire.body) <= _MAX_METADATA)
    value = json.dumps({"status": wire.status, "headers": wire.headers,
                        "body": base64.b64encode(wire.body).decode("ascii")},
                       ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    _require(0 < len(value) <= _MAX_PIPE)
    return value


def _pipe_wire(raw):
    _require(type(raw) is bytes and 0 < len(raw) <= _MAX_PIPE)
    value = json.loads(raw.decode("ascii"), object_pairs_hook=catalog._unique,
                       parse_constant=catalog._invalid_number)
    _require(type(value) is dict and set(value) == {"status", "headers", "body"}
             and type(value["status"]) is int and value["status"] == 200
             and type(value["headers"]) is list and 0 < len(value["headers"]) <= 64
             and type(value["body"]) is str)
    headers, size = [], 0
    for row in value["headers"]:
        _require(type(row) is list and len(row) == 2 and all(type(v) is str for v in row)
                 and re.fullmatch(catalog._HEADER, row[0]) and len(row[0]) <= 128
                 and len(row[1]) <= 4096 and all(32 <= ord(c) <= 126 for c in row[1]))
        size += len(row[0]) + len(row[1])
        headers.append(tuple(row))
    body = base64.b64decode(value["body"], validate=True)
    _require(size <= _MAX_HEADER_BYTES and 0 < len(body) <= _MAX_METADATA
             and base64.b64encode(body).decode("ascii") == value["body"])
    return _Wire(200, tuple(headers), body)


def _child_private_pipe(read_fd, write_fd):
    # A forked child executes only this inherited fixed source under the same
    # owning uid. It has no new executable, role, shell, login or alternate
    # route. Give it one local private pipe and no inherited console or other
    # open descriptors. No bearer, response or traceback reaches stdout/stderr.
    os.close(read_fd)
    if write_fd != 3:
        os.dup2(write_fd, 3, inheritable=False)
        os.close(write_fd)
    for name in os.listdir("/proc/self/fd"):
        if name.isdecimal() and int(name) > 3:
            try:
                os.close(int(name))
            except OSError as error:
                # The listdir's own now-closed descriptor can be present.
                _require(error.errno == errno.EBADF)
    null = os.open(os.devnull, os.O_RDWR | os.O_CLOEXEC)
    try:
        for fd in (0, 1, 2):
            if null != fd:
                os.dup2(null, fd, inheritable=False)
    finally:
        if null > 3:
            os.close(null)
    return 3


def _bounded_reap(pid, pidfd):
    # Sole cleanup signal through the exact acquired kernel pidfd, never a
    # numeric PID or process group. If pidfd acquisition failed, the private
    # go pipe was never opened and the child exits on EOF without any request.
    # A failed cleanup is terminal; no retry or alternate route.
    got, _ = os.waitpid(pid, os.WNOHANG)
    if got == pid:
        return
    _require(got == 0)
    if pidfd is not None:
        try:
            signal.pidfd_send_signal(pidfd, signal.SIGKILL, None, 0)
        except ProcessLookupError:
            pass
    expires = time.monotonic() + _CLEANUP_SECONDS
    while time.monotonic() < expires:
        got, _ = os.waitpid(pid, os.WNOHANG)
        if got == pid:
            return
        _require(got == 0)
        time.sleep(min(0.01, max(0, expires-time.monotonic())))
    raise ValueError(_FAILURE)


def _supervise(deadline, operation):
    # Socket inactivity timeouts cannot bound getaddrinfo, TLS establishment,
    # header parsing or a slow-drip internal buffered read. An exact local
    # single-request child under the same role is supervised by an absolute
    # parent monotonic deadline; on expiry the entire child is killed.
    # Refuse non-Linux/non-single-thread conditions rather than fork shared
    # runtime state in an unsupported context. No process or network retry.
    _require(threading.current_thread() is threading.main_thread()
             and threading.active_count() == 1 and callable(operation)
             and os.path.isdir("/proc/self/fd")
             and os.listdir("/proc/self/task") == [str(os.getpid())]
             and signal.getsignal(signal.SIGCHLD) == signal.SIG_DFL
             and callable(getattr(os, "pidfd_open", None))
             and callable(getattr(signal, "pidfd_send_signal", None)))
    _remaining(deadline)
    read_fd, write_fd = os.pipe2(os.O_CLOEXEC)
    try:
        go_read, go_write = os.pipe2(os.O_CLOEXEC)
    except BaseException:
        os.close(read_fd)
        os.close(write_fd)
        raise
    try:
        pid = os.fork()
    except BaseException:
        for fd in (read_fd, write_fd, go_read, go_write):
            os.close(fd)
        raise
    if pid == 0:
        try:
            # Child cannot enter any DNS/TLS/request helper until the parent
            # owns the exact kernel pidfd and grants this one private go byte.
            # An absent/failed pidfd or expired deadline closes go on EOF.
            os.close(go_write)
            _require(os.read(go_read, 1) == b"1")
            os.close(go_read)
            output = _child_private_pipe(read_fd, write_fd)
            wire = _pipe_bytes(operation(deadline))
            offset = 0
            while offset < len(wire):
                n = os.write(output, wire[offset:])
                _require(n > 0)
                offset += n
            os.close(output)
            os._exit(0)
        except BaseException:
            os._exit(2)
    os.close(write_fd)
    os.close(go_read)
    reaped, pidfd = False, None
    try:
        # No numeric signal fallback if the real kernel pidfd is unavailable.
        # Before this point the child is blocked on the private go pipe.
        pidfd = os.pidfd_open(pid, 0)
        _require(type(pidfd) is int and pidfd >= 0)
        _remaining(deadline)
        _require(os.write(go_write, b"1") == 1)
        os.close(go_write)
        go_write = None
        os.set_blocking(read_fd, False)
        data = bytearray()
        with selectors.DefaultSelector() as selector:
            selector.register(read_fd, selectors.EVENT_READ)
            while True:
                _require(bool(selector.select(_remaining(deadline))))
                block = os.read(read_fd, min(16384, _MAX_PIPE + 1 - len(data)))
                _remaining(deadline)
                if not block:
                    break
                data.extend(block)
                _require(len(data) <= _MAX_PIPE)
        # EOF is not by itself successful completion. Read only the exact
        # child's wait status without allowing an unbounded reap.
        while True:
            _remaining(deadline)
            got, status = os.waitpid(pid, os.WNOHANG)
            if got == pid:
                reaped = True
                _require(os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0)
                break
            _require(got == 0)
            time.sleep(min(0.01, _remaining(deadline)))
        result = _pipe_wire(bytes(data))
        _remaining(deadline)
        return result
    finally:
        # If pidfd acquisition failed, closing go first prevents any request.
        if go_write is not None:
            os.close(go_write)
        os.close(read_fd)
        try:
            if not reaped:
                _bounded_reap(pid, pidfd)
        finally:
            if pidfd is not None:
                os.close(pidfd)


def _read_wire(kind, bearer, deadline, **coordinates):
    # The earlier request budget is independent of the caller's global
    # deadline, not a resettable timeout per socket call.
    _request(kind, **coordinates)
    _token(bearer, 4096 if kind in ("historical", "native") else 16384)
    _require("SSL_CERT_FILE" not in os.environ and "SSL_CERT_DIR" not in os.environ)
    _remaining(deadline)
    request_deadline = min(deadline, time.monotonic() + _TIMEOUT)
    return _supervise(request_deadline, lambda bound: _read_wire_child(kind, bearer, bound, **coordinates))


def _native_metadata(path, bearer, deadline):
    """Fixed native GitHub metadata, original complete wire under hard bound."""
    try:
        wire = _read_wire("native", bearer, deadline, native_path=path)
        # Use the existing independently reviewed native strict JSON parser.
        # No supplied metadata is promoted or output by the transport.
        from independent_sender_native_caller import _json
        return _json(wire.body)
    except Exception:
        pass
    raise ValueError(_FAILURE) from None


def _historical(bearer, deadline):
    """Prospective fixed public metadata source; result still supplied/unqualified."""
    try:
        wire = _read_wire("historical", bearer, deadline)
        return role.SuppliedMetadata(role._GITHUB_HOST, "GET", role._COMMENT_PATH, wire.status, wire.body)
    except Exception:
        pass
    raise ValueError(_FAILURE) from None


def _permission(subscription, bearer, deadline):
    """Prospective resource-scoped management metadata source only."""
    try:
        wire = _read_wire("permission", bearer, deadline, subscription=subscription)
        return role.SuppliedMetadata(role._ARM_HOST, "GET", role.permission_path(subscription),
                                     wire.status, wire.body)
    except Exception:
        pass
    raise ValueError(_FAILURE) from None


class _LiveResponses:
    # A second route-state boundary: even if the pure parser requests an
    # unexpected path, only the exact known initial/continuation/selected
    # point sequence can get to the native transport. No caller URL or retry.
    def __init__(self, expected, bearer, deadline):
        self.expected = _expected(expected)
        self.bearer = _token(bearer, 16384)
        self.deadline = deadline
        self.phase = 0
        self.cursor = None
        self.cursors = set()
        self.page_count = 0
        self.ids = set()
        self.original = []

    def get(self, path):
        _require(self.phase < 8 and len(self.original) < catalog.MAX_RESPONSES)
        part = self.phase % 4
        expected_path = _table_route(self.expected, part, self.cursor)
        _require(type(path) is str and path == expected_path)
        if part in (0, 2):
            _require(self.page_count < catalog.MAX_PAGES)
            self.page_count += 1
        wire = _read_wire("table", self.bearer, self.deadline, expected=self.expected,
                          phase=part, cursor=self.cursor)
        supplied = catalog.SuppliedResponse(catalog.HOST, "GET", expected_path, wire.status,
                                            wire.headers, wire.body)
        _require(type(wire.body) is bytes and 0 < len(wire.body) <= catalog.MAX_BODY)
        headers = catalog._headers(supplied, self.ids)
        parsed = catalog._json(supplied.body)
        self.original.append(supplied)
        next_cursor = catalog._cursor(headers)
        if next_cursor is not None:
            _require(part in (0, 2) and next_cursor not in self.cursors
                     and self.page_count < catalog.MAX_PAGES)
            self.cursors.add(next_cursor)
            self.cursor = next_cursor
        else:
            self.phase += 1
            self.cursor = None
            self.cursors.clear()
            self.page_count = 0
        return headers, parsed


def _collect(expected, storage_bearer, deadline):
    """Prospective fixed Table read source; no actual current authority.

    The future protected caller must qualify the existing actual role before
    obtaining this Storage bearer, and fence the exact source/role again
    after this source seam. Original bytes stay role-private in memory.
    """
    try:
        _remaining(deadline)
        live = _LiveResponses(expected, storage_bearer, deadline)
        first = catalog._sample(expected, live)
        second = catalog._sample(expected, live)
        _require(first == second and live.phase == 8 and live.cursor is None)
        original = tuple(live.original)
        replay = catalog.derive_candidate(expected, original)
        _require(replay == first[-1])
        _remaining(deadline)
        return _CatalogCapture(replay, original)
    except Exception:
        pass
    raise ValueError(_FAILURE) from None
