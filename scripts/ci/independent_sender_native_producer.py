"""Private fixed TEST sender ARM readback producer, not an admitted operation.

A future reviewed protected role caller must independently qualify its exact
scope, native identity and credential before using this source. No entry point,
credential acquisition, workflow, private policy acquisition or admission is
provided here. Tests use only invented, intercepted HTTP responses.
"""
from dataclasses import asdict, dataclass, field
import hashlib
import http.client
import json
import os
import re
import ssl
import time
import uuid

from independent_sender_evidence_contract import _Selection, _hex, _valid_selection
from independent_sender_native_receipts import (
    _API_VERSION, _APP_ID, _MAX_BODY_BYTES, _MAX_NODES, _MAX_PAGES, _MAX_REVISIONS,
    _MAX_TOTAL_BYTES, _ROLE_NAME, _continuation, _fixed_request_route_digest,
    _parse_raw, _preflight, _resource_identity, _revision_identity, _row_coordinates,
    _sha,
)
from independent_sender_singleton_receipts import _desired_name, _fixed_route_digest, _singleton_root

_HOST = "management.azure.com"
_ORIGIN = "https://" + _HOST
_QUERY = "?api-version=" + _API_VERSION
_DEADLINE_SECONDS = 120
_REQUEST_TIMEOUT_SECONDS = 30
_READ_BLOCK = 65536
_FAILURE = "Independent sender native readback is unconfirmed."
# Separate actual native response identity from a shared correlation ID or
# the client-generated request ID. Unknown provider representation refuses.
_PROVIDER_ID = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
_BEARER = re.compile(r"[A-Za-z0-9._~+/-]+=*")
_NAME = re.compile(_ROLE_NAME + r"--[a-z0-9-]+")


@dataclass(frozen=True, slots=True)
class _ReadScope:
    selection: _Selection
    app_id: str = field(repr=False)
    observation_identity_sha256: str
    caller_scope_sha256: str
    account_scope_sha256: str


@dataclass(frozen=True, slots=True)
class _Request:
    role: str
    ordinal: int
    parent_sha256: str | None
    predecessor_sha256: str | None
    target: str = field(repr=False)
    route_sha256: str


@dataclass(frozen=True, slots=True)
class _CapturedResponse:
    role: str
    ordinal: int
    parent_sha256: str | None
    predecessor_sha256: str | None
    route_sha256: str
    client_request_sha256: str
    native_request_sha256: str
    response_reference_sha256: str
    status: int
    length: int
    sha256: str
    raw: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class _UnqualifiedCapture:
    observation_scope_sha256: str
    desired: _CapturedResponse
    revision_pages: tuple[_CapturedResponse, ...]
    selected_point: _CapturedResponse
    replica_collections: tuple[_CapturedResponse, ...]
    ordered_revision_identities: tuple[str, ...]
    selected_revision_identity_sha256: str
    observation_candidate_sha256: str

    # A captured body is not an independently qualified current snapshot,
    # custodian, approval, installed state or authority. No C expectation or
    # actual proof is constructed by this producer.
    @property
    def actual_provenance_verified(self): return False

    @property
    def actual_completeness_verified(self): return False

    @property
    def actual_currentness_verified(self): return False

    @property
    def actual_continuity_verified(self): return False

    @property
    def authority_verified(self): return False


def _require(condition):
    if not condition:
        raise ValueError(_FAILURE)


def _digest(role, value):
    return hashlib.sha256(b"intelliman-sender-native-observation-v1\0" + role.encode("ascii") + b"\0"
                          + json.dumps(value, sort_keys=True, ensure_ascii=True,
                                       allow_nan=False, separators=(",", ":")).encode("ascii")).hexdigest()


def _scope_digest(scope):
    _require(type(scope) is _ReadScope and _valid_selection(scope.selection)
             and type(scope.app_id) is str and _APP_ID.fullmatch(scope.app_id) is not None
             and _resource_identity(scope.app_id) == scope.selection.resource_identity_sha256)
    refs = (scope.observation_identity_sha256, scope.caller_scope_sha256, scope.account_scope_sha256)
    _require(all(_hex(value, 64) for value in refs) and len(set(refs)) == len(refs))
    # Supplied independently expected coordinates are NOT self-issued authority.
    return _digest("scope", (asdict(scope.selection), _API_VERSION, refs))


def _name(value):
    _require(type(value) is str and len(value) <= 128 and _NAME.fullmatch(value) is not None)
    return value


def _request(scope, role, ordinal, *, name=None, link=None):
    # The only target construction. No public URL/method inputs or generic
    # operation. Existing continuation validation uses exact wire spelling;
    # never unquote/re-encode the target used for the actual GET.
    _require(type(ordinal) is int and ordinal > 0)
    parent = None
    predecessor = None
    if role == "desired-app":
        _require(ordinal == 1 and name is None and link is None)
        target = scope.app_id + _QUERY
    elif role == "revision-page":
        _require(ordinal <= _MAX_PAGES and name is None and (link is None) == (ordinal == 1))
        if link is None:
            target = scope.app_id + "/revisions" + _QUERY
        else:
            _, predecessor, _ = _continuation(scope.app_id, link)
            target = link[len(_ORIGIN):]
    else:
        _require(role in ("selected-point", "replica-collection") and link is None)
        _require((ordinal == 1 if role == "selected-point" else ordinal <= _MAX_REVISIONS))
        name = _name(name)
        parent = _revision_identity(scope.app_id, name)
        target = scope.app_id + "/revisions/" + name
        if role == "replica-collection":
            target += "/replicas"
        target += _QUERY
    route = _sha((_ORIGIN + target).encode("ascii"))
    if role == "desired-app":
        _require(route == _fixed_route_digest(scope.app_id))
    elif role == "revision-page":
        _require(route == (_fixed_request_route_digest(scope.app_id) if link is None else predecessor))
    elif role == "selected-point":
        _require(route == _fixed_route_digest(scope.app_id, name))
    else:
        _require(route == _fixed_request_route_digest(scope.app_id, name))
    return _Request(role, ordinal, parent, predecessor, target, route)


def _check_request(scope, request):
    # Recheck the fixed route at the actual transport boundary, not merely
    # a caller-supplied digest or assertion that a generic path is permitted.
    _require(type(request) is _Request and type(request.target) is str)
    if request.role == "desired-app":
        expected = _request(scope, request.role, request.ordinal)
    elif request.role == "revision-page":
        expected = _request(scope, request.role, request.ordinal,
                            link=None if request.ordinal == 1 else _ORIGIN + request.target)
    else:
        suffix = "/replicas" if request.role == "replica-collection" else ""
        match = re.fullmatch(re.escape(scope.app_id + "/revisions/") + r"([a-z0-9-]{1,128})"
                             + re.escape(suffix + _QUERY), request.target)
        _require(match is not None)
        expected = _request(scope, request.role, request.ordinal, name=match[1])
    _require(request == expected)


def _remaining(deadline):
    remaining = deadline - time.monotonic()
    _require(remaining > 0)
    return min(remaining, _REQUEST_TIMEOUT_SECONDS)


def _headers(response, client_id, maximum):
    _require(type(response.status) is int and response.status == 200 and not response.headers.defects)
    # Inspect all occurrences, including differently-cased names. Strict
    # Content-Length proves the representation boundary only in the supported
    # uncompressed/unambiguous framing. No implied support for other forms.
    relevant = ("content-length", "transfer-encoding", "content-encoding", "content-range",
                "content-type", "x-ms-request-id", "x-ms-client-request-id", "x-ms-error-code")
    fields = {key: [] for key in relevant}
    for name, value in response.getheaders():
        key = name.lower()
        if key in fields:
            fields[key].append(value)
    _require(all(len(values) <= 1 for values in fields.values())
             and not fields["transfer-encoding"] and not fields["content-range"]
             and not fields["x-ms-error-code"] and fields["content-encoding"] in ([], ["identity"]))
    length = fields["content-length"]
    _require(len(length) == 1 and type(length[0]) is str and re.fullmatch(r"[1-9][0-9]{0,6}", length[0]) is not None)
    size = int(length[0])
    _require(0 < size <= maximum and response.length == size and not response.chunked)
    media = fields["content-type"]
    _require(not media or re.fullmatch(r'application/json(?:\s*;\s*charset\s*=\s*(?:utf-8|"utf-8"))?',
                                     media[0], re.ASCII | re.I) is not None)
    ids = fields["x-ms-request-id"]
    _require(len(ids) == 1 and type(ids[0]) is str and _PROVIDER_ID.fullmatch(ids[0]) is not None
             and ids[0].casefold() != client_id and fields["x-ms-client-request-id"] in ([], [client_id]))
    return size, ids[0]


def _https_read(scope, request, bearer, client_id, deadline, maximum):
    _check_request(scope, request)
    # Refuse ambient OpenSSL CA override presence without reading or changing
    # either value. A separately approved trust scheme is outside this source.
    _require("SSL_CERT_FILE" not in os.environ and "SSL_CERT_DIR" not in os.environ)
    # Use the ordinary verified system TLS trust, never a caller-provided
    # context or ambient HTTP debug/proxy/redirect path.
    # Construct ordinary verified system trust without create_default_context
    # enabling ambient SSLKEYLOGFILE session-key export.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs(ssl.Purpose.SERVER_AUTH)
    _require(context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
             and context.keylog_filename is None)
    connection = http.client.HTTPSConnection(_HOST, timeout=_remaining(deadline), context=context)
    try:
        connection.set_debuglevel(0)
        connection.request("GET", request.target, headers={"Authorization": "Bearer " + bearer,
                            "Accept": "application/json", "Accept-Encoding": "identity",
                            "x-ms-client-request-id": client_id})
        socket = connection.sock
        _require(socket is not None)
        socket.settimeout(_remaining(deadline))
        with connection.getresponse() as response:
            _remaining(deadline)
            size, provider_id = _headers(response, client_id, maximum)
            chunks = []
            total = 0
            while total < size:
                socket.settimeout(_remaining(deadline))
                chunk = response.read1(min(_READ_BLOCK, size - total))
                _remaining(deadline)
                _require(type(chunk) is bytes and 0 < len(chunk) <= min(_READ_BLOCK, size - total))
                total += len(chunk)
                chunks.append(chunk)
            # HTTPResponse must positively complete the exact declared
            # representation; EOF before length, chunked/trailered data and
            # ambiguous framing cannot produce a receipt.
            _require(total == size and response.length == 0 and response.isclosed())
            return b"".join(chunks), provider_id
    finally:
        connection.close()


class _CaptureBudget:
    def __init__(self, scope, bearer):
        self.scope = scope
        self.scope_sha256 = _scope_digest(scope)
        self.bearer = bearer
        self.deadline = time.monotonic() + _DEADLINE_SECONDS
        self.bytes = self.nodes = 0
        self.routes = set()
        self.client_ids = set()
        self.native_ids = set()
        self.refs = set()

    def read(self, request):
        _remaining(self.deadline)
        _require(request.route_sha256 not in self.routes and self.nodes < _MAX_NODES)
        maximum = min(_MAX_BODY_BYTES, _MAX_TOTAL_BYTES - self.bytes)
        _require(maximum > 0)
        client = str(uuid.uuid4())
        _require(client not in self.client_ids and client not in self.native_ids)
        # Track the attempt before any request. A failure is terminal; there
        # is never an automatic resubmission or alternate acquisition path.
        self.routes.add(request.route_sha256)
        self.client_ids.add(client)
        raw, native = _https_read(self.scope, request, self.bearer, client, self.deadline, maximum)
        native_key = native.casefold()
        _require(native_key not in self.native_ids and native_key not in self.client_ids)
        self.native_ids.add(native_key)
        self.bytes += len(raw)
        self.nodes += _preflight(raw)
        _require(self.bytes <= _MAX_TOTAL_BYTES and self.nodes <= _MAX_NODES)
        _remaining(self.deadline)
        client_sha = _digest("client-request", client)
        native_sha = _digest("native-request", native)
        body_sha = _sha(raw)
        reference = _digest("response", (self.scope_sha256, request.role, request.ordinal,
                            request.parent_sha256, request.predecessor_sha256, request.route_sha256,
                            client_sha, native_sha, 200, len(raw), body_sha))
        _require(reference not in self.refs and reference not in self.routes)
        self.refs.add(reference)
        captured = _CapturedResponse(request.role, request.ordinal, request.parent_sha256,
                    request.predecessor_sha256, request.route_sha256, client_sha, native_sha,
                    reference, 200, len(raw), body_sha, raw)
        # Each original body is bounded and lexically checked before its
        # necessary next-coordinate JSON parse. No reserialized raw evidence.
        value = _parse_raw(raw)
        _remaining(self.deadline)
        return captured, value


def _collect(scope, bearer):
    _require(type(bearer) is str and 0 < len(bearer) <= 16384 and _BEARER.fullmatch(bearer) is not None)
    budget = _CaptureBudget(scope, bearer)
    desired, desired_value = budget.read(_request(scope, "desired-app", 1))
    selected = _name(_desired_name(scope, desired_value))
    selected_identity = _revision_identity(scope.app_id, selected)
    pages, revision_names, revision_ids = [], [], []
    seen_revisions, seen_cursors = set(), set()
    link, page_size, active_identity = None, None, None
    while True:
        ordinal = len(pages) + 1
        _require(ordinal <= _MAX_PAGES)
        page, value = budget.read(_request(scope, "revision-page", ordinal, link=link))
        _require(type(value) is dict and set(value) in ({"value"}, {"value", "nextLink"})
                 and type(value["value"]) is list and bool(value["value"]))
        rows = value["value"]
        _require(len(revision_ids) + len(rows) <= _MAX_REVISIONS
                 and (page_size is None or len(rows) <= page_size))
        for row in rows:
            identity, active, _ = _row_coordinates(scope.app_id, row)
            _require(identity not in seen_revisions)
            revision_ids.append(identity)
            revision_names.append(row["name"])
            seen_revisions.add(identity)
            if active:
                _require(active_identity is None and identity == selected_identity and row["name"] == selected)
                active_identity = identity
        pages.append(page)
        link = value.get("nextLink")
        if link is None:
            break
        size, route, cursor = _continuation(scope.app_id, link)
        _require(ordinal < _MAX_PAGES and page_size in (None, size) and len(rows) <= size
                 and cursor not in seen_cursors and route not in budget.routes)
        page_size = size
        seen_cursors.add(cursor)
    _require(active_identity == selected_identity)
    point, point_value = budget.read(_request(scope, "selected-point", 1, name=selected))
    _singleton_root(point_value)
    point_identity, active, _ = _row_coordinates(scope.app_id, point_value)
    _require(active is True and point_identity == selected_identity and point_value["name"] == selected)
    replicas = []
    for ordinal, (name, identity) in enumerate(zip(revision_names, revision_ids), start=1):
        replica, value = budget.read(_request(scope, "replica-collection", ordinal, name=name))
        _require(replica.parent_sha256 == identity and type(value) is dict and set(value) == {"value"}
                 and type(value["value"]) is list and not value["value"])
        replicas.append(replica)
    observed = (desired, *pages, point, *replicas)
    routes = {item.route_sha256 for item in observed}
    provenance = {item.response_reference_sha256 for item in observed}
    _require(len(routes) == len(provenance) == len(observed) and routes.isdisjoint(provenance))
    digest = _digest("capture", (budget.scope_sha256, revision_ids, selected_identity,
                                [item.response_reference_sha256 for item in observed]))
    _remaining(budget.deadline)
    return _UnqualifiedCapture(budget.scope_sha256, desired, tuple(pages), point, tuple(replicas),
                               tuple(revision_ids), selected_identity, digest)


def _capture(scope, bearer):
    """One private capture, not a caller/admission or actual-evidence issuer.

    No actual caller exists. A future protected role integration must qualify
    the supplied scope/identity/credential and retain originals only within
    its independently approved private custody. This module never claims
    supplied coordinates authenticate it. No partial result leaves a failure.
    """
    try:
        return _collect(scope, bearer)
    except Exception:
        # Do not chain raw HTTP/JSON/Unicode errors, header values, request
        # paths, body or credentials, or return a partial captured observation.
        pass
    del scope, bearer
    raise ValueError(_FAILURE) from None
