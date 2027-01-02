"""Private candidate assembly for supplied TEST sender inventory bytes only.

Preserve original response-byte identities before any flattening. No native
transport, clocks, persistent storage, proof issuer, policy/private-data
acquisition or operational caller. Inputs are invented in tests. Candidate
bounds and matching declared references never qualify actual provenance,
coverage, currentness, continuity, admission or authority.
"""
from dataclasses import asdict, dataclass
import hashlib
import json
import math
import re
from urllib.parse import unquote_to_bytes

from independent_sender_evidence_contract import (_ExpectedPolicyCoordinates,
                                                   _Selection, _hex, _valid_selection)

# Existing reviewed revision list cap (azure_test.py); the additional limits
# bound this supplied-byte seam only, not the deployed API or actual admission.
_MAX_PAGES = 100
_MAX_REVISIONS = 10000
_MAX_BODY_BYTES = 512 * 1024
_MAX_TOTAL_BYTES = 16 * 1024 * 1024
_MAX_NODES = 200000
_MAX_DEPTH = 32
_MAX_STRING = 16384
_MAX_LITERAL = 128
_API_VERSION = "2025-07-01"
_ROLE_NAME = "intelliman-sender-test"
_FAILURE = "Independent sender native receipt candidate is malformed or mismatched."
_APP_ID = re.compile(r"/subscriptions/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
                     r"/resourceGroups/rg-intelliman-test/providers/Microsoft\.App/containerApps/" + _ROLE_NAME)


@dataclass(frozen=True, slots=True)
class _Context:
    selection: _Selection
    expected_policy: _ExpectedPolicyCoordinates
    app_id: str
    observation_identity_sha256: str
    initial_request_route_sha256: str
    # Independent opaque provenance declarations; these are not route pins.
    expected_page_provenance: tuple[str, ...]
    desired_reference_sha256: str
    active_point_reference_sha256: str
    selected_revision_identity_sha256: str
    active_point_revision_identity_sha256: str
    # Independent expected (parent, exact route, opaque provenance) references
    # in flattened list order. The route is derived again from the exact parent.
    expected_replica_requests: tuple[tuple[str, str, str], ...]


@dataclass(frozen=True, slots=True)
class _SuppliedBody:
    # Declared successful response and independently expected original byte
    # pin. Neither declares actual provider status nor authenticates origin.
    status: int
    length: int
    sha256: str
    raw: bytes


@dataclass(frozen=True, slots=True)
class _RevisionPage:
    ordinal: int
    predecessor_sha256: str | None
    request_route_sha256: str
    request_provenance_sha256: str
    body: _SuppliedBody


@dataclass(frozen=True, slots=True)
class _ReplicaCollection:
    parent_revision_identity_sha256: str
    request_route_sha256: str
    request_provenance_sha256: str
    body: _SuppliedBody


@dataclass(frozen=True, slots=True)
class _PageReceipt:
    ordinal: int
    predecessor_sha256: str | None
    request_route_sha256: str
    request_provenance_sha256: str
    continuation_sha256: str | None
    body_sha256: str
    body_length: int
    revision_identities: tuple[str, ...]
    receipt_sha256: str


@dataclass(frozen=True, slots=True)
class _ReplicaReceipt:
    parent_revision_identity_sha256: str
    request_route_sha256: str
    request_provenance_sha256: str
    body_sha256: str
    body_length: int
    receipt_sha256: str


@dataclass(frozen=True, slots=True)
class _UnqualifiedReceiptAssembly:
    context_sha256: str
    revision_pages: tuple[_PageReceipt, ...]
    replica_receipts: tuple[_ReplicaReceipt, ...]
    selected_revision_identity_sha256: str
    inventory_candidate_sha256: str

    @property
    def actual_provenance_verified(self):
        return False

    @property
    def actual_completeness_verified(self):
        return False

    @property
    def actual_currentness_verified(self):
        return False

    @property
    def actual_continuity_verified(self):
        return False

    @property
    def authority_verified(self):
        return False


def _require(condition):
    if not condition:
        raise ValueError(_FAILURE)


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _identity(role, value):
    # Candidate receipt domain and serialization; never a raw body rewrite.
    return _sha(b"intelliman-sender-native-candidate-v1\0" + role.encode("ascii") + b"\0"
                + json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False,
                             separators=(",", ":")).encode("ascii"))


def _resource_identity(app_id):
    return _identity("app-id", app_id.lower())


def _revision_identity(app_id, name):
    return _identity("revision-id", (app_id + "/revisions/" + name).lower())


def _fixed_request_route_digest(app_id, revision_name=None):
    # A non-executable digest of the exact documented unfiltered coordinate.
    # The raw string is never returned, logged, passed to an adapter or used
    # to form a request. Opaque provenance is a separate declaration.
    path = app_id + "/revisions"
    if revision_name is not None:
        path += "/" + revision_name + "/replicas"
    return _sha(("https://management.azure.com" + path + "?api-version=" + _API_VERSION).encode("ascii"))


def _context_digest(context):
    _require(type(context) is _Context and _valid_selection(context.selection)
             and type(context.expected_policy) is _ExpectedPolicyCoordinates
             and type(context.app_id) is str and _APP_ID.fullmatch(context.app_id) is not None
             and _resource_identity(context.app_id) == context.selection.resource_identity_sha256)
    _require(all(_hex(v, 64) for v in (context.observation_identity_sha256,
                context.initial_request_route_sha256, context.desired_reference_sha256,
                context.active_point_reference_sha256, context.selected_revision_identity_sha256,
                context.active_point_revision_identity_sha256,
                context.expected_policy.binding_reference_sha256,
                context.expected_policy.policy_reference_sha256,
                context.expected_policy.approved_custody_reference_sha256)))
    _require(context.selected_revision_identity_sha256 == context.active_point_revision_identity_sha256
             and context.desired_reference_sha256 != context.active_point_reference_sha256
             and context.initial_request_route_sha256 == _fixed_request_route_digest(context.app_id))
    requests, page_provenance = context.expected_replica_requests, context.expected_page_provenance
    _require(type(requests) is tuple and 0 < len(requests) <= _MAX_REVISIONS
             and type(page_provenance) is tuple and 0 < len(page_provenance) <= _MAX_PAGES
             and all(_hex(v, 64) for v in page_provenance))
    for coordinates in requests:
        _require(type(coordinates) is tuple and len(coordinates) == 3
                 and all(_hex(v, 64) for v in coordinates))
    _require(len({p for p, _, _ in requests}) == len(requests)
             and len({r for _, r, _ in requests} | {context.initial_request_route_sha256}) == len(requests) + 1
             and len({provenance for _, _, provenance in requests} | set(page_provenance)) ==
                 len(requests) + len(page_provenance))
    # Bind only digests to the supplied scope. No raw app ID leaves the seam.
    return _identity("context", [asdict(context.selection), asdict(context.expected_policy),
                     _API_VERSION, context.observation_identity_sha256,
                     context.initial_request_route_sha256, page_provenance, context.desired_reference_sha256,
                     context.active_point_reference_sha256, context.selected_revision_identity_sha256,
                     context.active_point_revision_identity_sha256, requests])


def _preflight(raw):
    """Bound JSON token count/depth/string and literal size before json.loads.

    This is only a bounded lexical scan; the strict parser below owns JSON
    grammar, duplicate keys and numeric validity. Never echo raw input.
    """
    text = raw.decode("utf-8", "strict")
    depth = nodes = pos = 0
    while pos < len(text):
        ch = text[pos]
        if ch in " \r\n\t,:":
            pos += 1
            continue
        if ch in "{[":
            depth += 1
            _require(depth <= _MAX_DEPTH)
            pos += 1
            nodes += 1
        elif ch in "}]":
            depth -= 1
            _require(depth >= 0)
            pos += 1
        elif ch == '"':
            start = pos
            pos += 1
            while pos < len(text) and text[pos] != '"':
                pos += 2 if text[pos] == "\\" else 1
                _require(pos - start <= _MAX_STRING + 1)
            _require(pos < len(text))
            pos += 1
            nodes += 1
        else:
            start = pos
            while pos < len(text) and text[pos] not in ' \r\n\t,:{}[]"':
                pos += 1
                _require(pos - start <= _MAX_LITERAL)
            _require(pos > start)
            nodes += 1
        _require(nodes <= _MAX_NODES)
    _require(depth == 0)
    return nodes


def _unique(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result)
        result[key] = value
    return result


def _finite(value):
    number = float(value)
    _require(math.isfinite(number))
    return number


def _nonfinite(_):
    raise ValueError(_FAILURE)


def _parse(body):
    return _parse_raw(body.raw)


def _parse_raw(raw):
    # Callers must have checked their full supplied byte pins and preflighted
    # all bodies before materializing JSON. No source acquisition here.
    value = json.loads(raw.decode("utf-8", "strict"), object_pairs_hook=_unique,
                       parse_float=_finite, parse_constant=_nonfinite)
    # Reject JSON escaped unpaired surrogates as well as invalid physical UTF-8.
    # Bounded by the already checked token/depth/scalar limits.
    stack = [value]
    while stack:
        node = stack.pop()
        if type(node) is str:
            node.encode("utf-8", "strict")
        elif type(node) is list:
            stack.extend(node)
        elif type(node) is dict:
            stack.extend(node.keys())
            stack.extend(node.values())
    return value


def _check_supplied_bodies(pages, replicas):
    _require(type(pages) is tuple and 0 < len(pages) <= _MAX_PAGES
             and type(replicas) is tuple and 0 < len(replicas) <= _MAX_REVISIONS)
    for page in pages:
        _require(type(page) is _RevisionPage and type(page.ordinal) is int
                 and _hex(page.request_route_sha256, 64) and _hex(page.request_provenance_sha256, 64)
                 and (page.predecessor_sha256 is None or _hex(page.predecessor_sha256, 64)))
    for receipt in replicas:
        _require(type(receipt) is _ReplicaCollection and _hex(receipt.parent_revision_identity_sha256, 64)
                 and _hex(receipt.request_route_sha256, 64) and _hex(receipt.request_provenance_sha256, 64))
    bodies = tuple(p.body for p in pages) + tuple(r.body for r in replicas)
    size = nodes = 0
    for body in bodies:
        _require(type(body) is _SuppliedBody and type(body.status) is int and body.status == 200
                 and type(body.raw) is bytes and 0 < len(body.raw) <= _MAX_BODY_BYTES
                 and type(body.length) is int and body.length == len(body.raw)
                 and _hex(body.sha256, 64) and _sha(body.raw) == body.sha256)
        size += body.length
        _require(size <= _MAX_TOTAL_BYTES)
    # All input bodies are bounded before any JSON object is materialized.
    for body in bodies:
        nodes += _preflight(body.raw)
        _require(nodes <= _MAX_NODES)


def _recognized_keys(row, recognized):
    folded = {k.casefold() for k in recognized}
    _require(type(row) is dict and all(k.casefold() not in folded or k in recognized for k in row))


_CONTRADICTIONS = frozenset({"error", "errors", "truncated", "success"})


def _clean_metadata(row, fields):
    # Only recognized metadata: arbitrary native model fields remain opaque
    # and covered by the original body pin, not interpreted or projected.
    _recognized_keys(row, set(fields) | _CONTRADICTIONS)
    _require("error" not in row
             and ("errors" not in row or type(row["errors"]) is list and not row["errors"])
             and ("truncated" not in row or row["truncated"] is False)
             and ("success" not in row or row["success"] is True))


def _row_coordinates(app_id, row):
    _clean_metadata(row, {"id", "name", "type", "properties"})
    _require(type(row.get("name")) is str
             and len(row["name"]) <= 128
             and re.fullmatch(_ROLE_NAME + r"--[a-z0-9-]+", row["name"]) is not None
             and type(row.get("id")) is str and row["id"].isascii()
             and row["id"].lower() == (app_id + "/revisions/" + row["name"]).lower()
             and ("type" not in row or type(row["type"]) is str
                  and row["type"].isascii() and row["type"].lower() == "microsoft.app/containerapps/revisions"))
    properties = row.get("properties")
    _clean_metadata(properties, {"active"})
    _require(type(properties.get("active")) is bool)
    return (_revision_identity(app_id, row["name"]), properties["active"],
            _fixed_request_route_digest(app_id, row["name"]))


def _continuation(app_id, link):
    # Validate only supplied continuation data against the existing reviewed
    # fixed scope/version grammar (azure_test.revision_pages). No request,
    # transport or raw link/cursor is generated for a caller.
    _require(type(link) is str)
    prefix = "https://management.azure.com" + app_id + "/revisions?api-version=" + _API_VERSION
    match = re.fullmatch(re.escape(prefix) + r"&pageSize=([1-9][0-9]{0,3})&skipToken="
                         r"((?:[A-Za-z0-9_=+/-]|%2[BbFf]|%3[Dd]){1,2048})", link)
    _require(match is not None)
    return int(match[1]), _sha(link.encode("ascii")), _sha(unquote_to_bytes(match[2]))


def _assemble(context, pages, replicas):
    """Produce immutable *candidate* receipt digests, never a native proof.

    Original raw bytes stay with their supplying private custodian. Equal
    empty replica bodies do not imply equal parent-bound receipt identities.
    No matching output establishes an actual snapshot or continuity.
    """
    try:
        scope = _context_digest(context)
        _check_supplied_bodies(pages, replicas)
        _require(len(context.expected_page_provenance) == len(pages))
        all_revisions, seen_revisions, active = [], set(), []
        replica_routes = []
        seen_cursor, page_receipts = set(), []
        next_sha, page_size = None, None
        route_refs, provenance_refs = set(), set()
        for ordinal, page in enumerate(pages, start=1):
            expected_route = context.initial_request_route_sha256 if ordinal == 1 else next_sha
            expected_provenance = context.expected_page_provenance[ordinal - 1]
            _require(page.ordinal == ordinal and page.predecessor_sha256 == next_sha
                     and page.request_route_sha256 == expected_route
                     and page.request_provenance_sha256 == expected_provenance
                     and page.request_route_sha256 not in route_refs
                     and page.request_provenance_sha256 not in provenance_refs)
            route_refs.add(page.request_route_sha256)
            provenance_refs.add(page.request_provenance_sha256)
            page_object = _parse(page.body)
            _require(type(page_object) is dict and set(page_object) in ({"value"}, {"value", "nextLink"})
                     and type(page_object["value"]) is list and bool(page_object["value"]))
            rows = page_object["value"]
            _require(len(all_revisions) + len(rows) <= _MAX_REVISIONS
                     and (page_size is None or len(rows) <= page_size))
            ids = []
            for row in rows:
                identity, is_active, replica_route = _row_coordinates(context.app_id, row)
                _require(identity not in seen_revisions)
                seen_revisions.add(identity)
                ids.append(identity)
                replica_routes.append(replica_route)
                if is_active:
                    active.append(identity)
            link = page_object.get("nextLink")
            outgoing = None
            if link is not None:
                _require(ordinal < len(pages))
                size, outgoing, normalized = _continuation(context.app_id, link)
                _require(page_size in (None, size) and len(rows) <= size and normalized not in seen_cursor)
                page_size = size
                seen_cursor.add(normalized)
            else:
                _require(ordinal == len(pages))
            body_sha, length = page.body.sha256, page.body.length
            digest = _identity("revision-page", [scope, ordinal, next_sha, expected_route, expected_provenance,
                                                 outgoing, body_sha, length, ids])
            page_receipts.append(_PageReceipt(ordinal, next_sha, expected_route, expected_provenance,
                                              outgoing, body_sha, length, tuple(ids), digest))
            all_revisions.extend(ids)
            next_sha = outgoing
        _require(active == [context.selected_revision_identity_sha256])
        _require(len(replicas) == len(all_revisions) == len(context.expected_replica_requests))
        replica_receipts = []
        for parent, exact_route, expected, supplied in zip(all_revisions, replica_routes,
                                                           context.expected_replica_requests, replicas):
            _require(expected[0] == supplied.parent_revision_identity_sha256 == parent
                     and supplied.request_route_sha256 == expected[1] == exact_route
                     and supplied.request_provenance_sha256 == expected[2]
                     and supplied.request_route_sha256 not in route_refs
                     and supplied.request_provenance_sha256 not in provenance_refs)
            route_refs.add(supplied.request_route_sha256)
            provenance_refs.add(supplied.request_provenance_sha256)
            # Fixed 2025-07-01 ReplicaCollection documents only `value`.
            # Unexpected continuation, error or other form cannot imply empty.
            value = _parse(supplied.body)
            _require(type(value) is dict and set(value) == {"value"}
                     and type(value["value"]) is list and not value["value"])
            body_sha, length = supplied.body.sha256, supplied.body.length
            digest = _identity("empty-replica-collection", [scope, parent, expected[1], expected[2], body_sha, length])
            replica_receipts.append(_ReplicaReceipt(parent, expected[1], expected[2], body_sha, length, digest))
        # A route coordinate digest is never its own opaque provenance.
        _require(route_refs.isdisjoint(provenance_refs))
        receipt_ids = tuple(r.receipt_sha256 for r in page_receipts + replica_receipts)
        _require(len(set(receipt_ids)) == len(receipt_ids))
        inventory = _identity("inventory", [scope, all_revisions, active[0], receipt_ids])
        _require(inventory not in receipt_ids and inventory not in
                 (context.desired_reference_sha256, context.active_point_reference_sha256))
        return _UnqualifiedReceiptAssembly(scope, tuple(page_receipts), tuple(replica_receipts), active[0], inventory)
    except (ValueError, UnicodeError, TypeError, KeyError, OverflowError, RecursionError):
        raise ValueError(_FAILURE) from None
