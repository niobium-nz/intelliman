"""Private supplied singleton-byte receipt candidates for the TEST sender.

Only align independent declarations and invented supplied bytes. No acquisition,
transport, private reader, storage, native clock, caller, issuer or authority.
The existing supplied-model verifier and actual evidence gates remain separate.
"""
from dataclasses import asdict, dataclass

from independent_sender_evidence_contract import _hex
from independent_sender_native_receipts import (_API_VERSION, _MAX_BODY_BYTES, _MAX_NODES,
                                                _ROLE_NAME, _SuppliedBody, _clean_metadata,
                                                _context_digest, _identity, _parse_raw, _preflight,
                                                _row_coordinates, _sha)


_FAILURE = "Independent sender singleton receipt candidate is malformed or mismatched."
_ROLES = ("desired-app", "selected-point")


@dataclass(frozen=True, slots=True)
class _SingletonExpectation:
    role: str
    request_route_sha256: str
    request_provenance_sha256: str
    status: int
    length: int
    sha256: str


@dataclass(frozen=True, slots=True)
class _SingletonBody:
    role: str
    request_route_sha256: str
    request_provenance_sha256: str
    body: _SuppliedBody


@dataclass(frozen=True, slots=True)
class _UnqualifiedSingletonReceiptAssembly:
    desired_reference_sha256: str
    active_point_reference_sha256: str
    desired_byte_length: int
    active_point_byte_length: int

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


def _fixed_route_digest(app_id, revision_name=None):
    # Hash exact fixed-API coordinates privately; no request, path or adapter
    # argument leaves this pure seam. Opaque provenance is separately pinned.
    path = app_id if revision_name is None else app_id + "/revisions/" + revision_name
    return _sha(("https://management.azure.com" + path + "?api-version=" + _API_VERSION).encode("ascii"))


def _check_body(role, expected, supplied):
    _require(type(expected) is _SingletonExpectation and type(supplied) is _SingletonBody
             and type(expected.role) is str and expected.role == role
             and type(supplied.role) is str and supplied.role == role)
    _require(all(_hex(v, 64) for v in (expected.request_route_sha256, expected.request_provenance_sha256,
                supplied.request_route_sha256, supplied.request_provenance_sha256,
                expected.sha256))
             and expected.request_route_sha256 == supplied.request_route_sha256
             and expected.request_provenance_sha256 == supplied.request_provenance_sha256)
    body = supplied.body
    _require(type(body) is _SuppliedBody and type(expected.status) is int and expected.status == 200
             and type(body.status) is int and body.status == expected.status
             and type(expected.length) is int and 0 < expected.length <= _MAX_BODY_BYTES
             and type(body.length) is int and body.length == expected.length
             and type(body.raw) is bytes and len(body.raw) == expected.length
             and _hex(body.sha256, 64) and body.sha256 == expected.sha256 == _sha(body.raw))


def _singleton_root(value):
    _clean_metadata(value, {"id", "name", "type", "properties", "value", "nextLink"})
    _require("value" not in value and "nextLink" not in value)


def _desired_name(context, desired):
    _singleton_root(desired)
    _require(type(desired.get("id")) is str and desired["id"].isascii()
             and desired["id"].lower() == context.app_id.lower()
             and type(desired.get("name")) is str and desired["name"].isascii()
             and desired["name"].lower() == _ROLE_NAME
             and ("type" not in desired or type(desired["type"]) is str
                  and desired["type"].isascii() and desired["type"].lower() == "microsoft.app/containerapps"))
    properties = desired.get("properties")
    _clean_metadata(properties, {"latestRevisionName", "latestReadyRevisionName"})
    # Omission is never a positive declared app/name/revision identity. The
    # optional type field contributes no evidence of its own when absent.
    _require(type(properties.get("latestRevisionName")) is str
             and properties["latestRevisionName"] == properties.get("latestReadyRevisionName"))
    return properties["latestRevisionName"]


def _assemble_checked(context, expected, supplied):
    # Validate the exact existing TEST role context. The digest of the full
    # context contains the two expected receipt references; do not include it
    # in their construction, which would be circular.
    _context_digest(context)
    _require(type(expected) is tuple and len(expected) == 2
             and type(supplied) is tuple and len(supplied) == 2)
    for role, pin, body in zip(_ROLES, expected, supplied):
        _check_body(role, pin, body)
    old_routes = {context.initial_request_route_sha256, *(r[1] for r in context.expected_replica_requests)}
    old_provenances = {*context.expected_page_provenance, *(r[2] for r in context.expected_replica_requests)}
    routes = {pin.request_route_sha256 for pin in expected}
    provenances = {pin.request_provenance_sha256 for pin in expected}
    refs = {context.desired_reference_sha256, context.active_point_reference_sha256}
    body_pins = {pin.sha256 for pin in expected}
    _require(len(routes) == len(provenances) == len(refs) == len(body_pins) == 2
             and routes.isdisjoint(old_routes) and provenances.isdisjoint(old_provenances)
             and (routes | old_routes).isdisjoint(provenances | old_provenances)
             and (refs | body_pins).isdisjoint(routes | old_routes | provenances | old_provenances)
             and refs.isdisjoint(body_pins))
    # Both original byte pins, then both lexical preflights, before either
    # materialized JSON object. The shared parser owns exact grammar.
    nodes = sum(_preflight(item.body.raw) for item in supplied)
    _require(nodes <= _MAX_NODES)
    desired = _parse_raw(supplied[0].body.raw)
    point = _parse_raw(supplied[1].body.raw)
    selected_name = _desired_name(context, desired)
    _singleton_root(point)
    point_identity, active, _ = _row_coordinates(context.app_id, point)
    _require(active is True and selected_name == point["name"]
             and point_identity == context.selected_revision_identity_sha256
             and point_identity == context.active_point_revision_identity_sha256
             and expected[0].request_route_sha256 == _fixed_route_digest(context.app_id)
             and expected[1].request_route_sha256 == _fixed_route_digest(context.app_id, point["name"]))
    # Independent expected references are comparisons only, never self-pins.
    scope = [asdict(context.selection), asdict(context.expected_policy), _API_VERSION,
             context.observation_identity_sha256, context.selected_revision_identity_sha256]
    receipts = tuple(_identity(role + "-byte-receipt", [scope, pin.request_route_sha256,
                         pin.request_provenance_sha256, pin.status, pin.sha256, pin.length])
                     for role, pin in zip(_ROLES, expected))
    _require(receipts == (context.desired_reference_sha256, context.active_point_reference_sha256))
    # Actual continuation/route/provenance union with the original ordered
    # list and replica receipts belongs to a later same-byte composition.
    # These declarations never establish actual observation or admission.
    return _UnqualifiedSingletonReceiptAssembly(*receipts, expected[0].length, expected[1].length)


def _assemble(context, expected, supplied):
    """Align only the desired and selected-point *candidate* receipt digests."""
    try:
        return _assemble_checked(context, expected, supplied)
    except (ValueError, UnicodeError, TypeError, KeyError, OverflowError, RecursionError):
        # Parser errors can retain original private bytes. Do not chain/log
        # them and discard references to the supplied body on the outer frame.
        pass
    del context, expected, supplied
    raise ValueError(_FAILURE) from None
