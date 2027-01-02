"""Private composition of supplied TEST sender receipts and the same model bytes.

No native acquisition, file reader, actual runtime, credential selection,
transport, storage, issuer or operational caller. Relative declaration/model
correspondence never establishes actual proof, authority or admission.
"""
from dataclasses import asdict, dataclass
import re

import independent_sender_evidence_contract as declaration
import independent_sender_native as model
import independent_sender_native_receipts as native
import independent_sender_policy_receipts as policy
import independent_sender_singleton_receipts as singleton


_FAILURE = "Independent sender same-byte candidate is malformed or mismatched."
_CLIENT = re.compile(rb"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_ZERO_CLIENT = b"00000000-0000-0000-0000-000000000000"
_APP_SUFFIX = "Microsoft.App/containerApps/" + native._ROLE_NAME
_IMAGE_PREFIX = "docker.io/niobiumnz/intelliman@"


@dataclass(frozen=True, slots=True)
class _CompositionExpectation:
    native_context: native._Context
    policy_context: policy._PolicyContext
    # Independent expected inventory digest and ordered revision identities
    # live here, not extracted from the derived candidate receipts.
    native_declaration: declaration._NativeModelDeclaration
    singleton_expectations: tuple[singleton._SingletonExpectation, ...]
    managed_client_pin: policy._RawPin
    worker_source_pin: policy._RawPin


@dataclass(frozen=True, slots=True)
class _CompositionSources:
    custody: declaration._PolicyCustodyDeclaration
    binding_bytes: bytes
    policy_bytes: bytes
    revision_pages: tuple[native._RevisionPage, ...]
    replica_collections: tuple[native._ReplicaCollection, ...]
    singleton_bodies: tuple[singleton._SingletonBody, ...]
    managed_client_bytes: bytes
    worker_source_bytes: bytes


@dataclass(frozen=True, slots=True)
class _UnqualifiedSameByteComposition:
    composition_sha256: str
    json_body_count: int
    total_byte_length: int
    revision_count: int

    @property
    def actual_approval_verified(self):
        return False

    @property
    def actual_custody_verified(self):
        return False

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

    @property
    def installation_authorized(self):
        return False

    @property
    def activation_authorized(self):
        return False


def _require(condition):
    if not condition:
        raise ValueError(_FAILURE)


def _check_scalar(pin, raw, *, maximum):
    # Independent original byte lengths and hashes, never pins inferred from
    # the parsed model. Decode only after the entire composed input is bounded.
    _require(type(pin) is policy._RawPin and type(pin.length) is int
             and 0 < pin.length <= maximum and type(raw) is bytes
             and len(raw) == pin.length and declaration._hex(pin.sha256, 64)
             and native._sha(raw) == pin.sha256)


def _preflight_all(expected, supplied):
    _require(type(expected) is _CompositionExpectation and type(supplied) is _CompositionSources
             and type(expected.policy_context) is policy._PolicyContext
             and type(expected.native_declaration) is declaration._NativeModelDeclaration
             and type(supplied.custody) is declaration._PolicyCustodyDeclaration)
    ctx = expected.native_context
    native._context_digest(ctx)
    # One common immutable selected role, policy coordinates and observation.
    pctx = expected.policy_context
    _require(declaration._valid_selection(pctx.selection) and pctx.selection == ctx.selection
             and pctx.expected_policy == ctx.expected_policy
             and pctx.observation_identity_sha256 == ctx.observation_identity_sha256)
    policy._check_raw(pctx.binding_pin, supplied.binding_bytes)
    policy._check_raw(pctx.policy_pin, supplied.policy_bytes)
    # Existing body count/type/hash/length/status and lexical bounds are
    # retained. This call materializes no JSON objects.
    native._check_supplied_bodies(supplied.revision_pages, supplied.replica_collections)
    _require(type(expected.singleton_expectations) is tuple and len(expected.singleton_expectations) == 2
             and type(supplied.singleton_bodies) is tuple and len(supplied.singleton_bodies) == 2)
    for role, pin, body in zip(singleton._ROLES, expected.singleton_expectations, supplied.singleton_bodies):
        singleton._check_body(role, pin, body)
    _check_scalar(expected.managed_client_pin, supplied.managed_client_bytes, maximum=36)
    _check_scalar(expected.worker_source_pin, supplied.worker_source_bytes, maximum=native._MAX_STRING)
    raw_bodies = ((supplied.binding_bytes, supplied.policy_bytes)
                  + tuple(row.body.raw for row in supplied.revision_pages)
                  + tuple(row.body.raw for row in supplied.replica_collections)
                  + tuple(row.body.raw for row in supplied.singleton_bodies))
    # The joint cap is private composition only, not a new provider limit.
    # Include the independently pinned scalar input bytes in the byte cap,
    # but only the JSON input bodies in the lexical JSON node cap.
    total = sum(map(len, raw_bodies)) + len(supplied.managed_client_bytes) + len(supplied.worker_source_bytes)
    _require(total <= native._MAX_TOTAL_BYTES)
    nodes = 0
    for raw in raw_bodies:
        nodes += native._preflight(raw)
        _require(nodes <= native._MAX_NODES)
    return len(raw_bodies), total


def _check_complete_reference_union(expected, policy_result, native_result, singleton_result):
    # Include the actual supplied continuation-derived incoming request
    # coordinates, not merely the context's initial/provenance declarations.
    inventory_receipts = native_result.revision_pages + native_result.replica_receipts
    routes = tuple(row.request_route_sha256 for row in inventory_receipts) + tuple(
        row.request_route_sha256 for row in expected.singleton_expectations)
    provenances = tuple(row.request_provenance_sha256 for row in inventory_receipts) + tuple(
        row.request_provenance_sha256 for row in expected.singleton_expectations)
    _require(len(set(routes)) == len(routes) and len(set(provenances)) == len(provenances)
             and set(routes).isdisjoint(provenances))
    receipt_roles = (policy_result.binding_reference_sha256, policy_result.policy_reference_sha256,
                     expected.policy_context.expected_policy.approved_custody_reference_sha256,
                     singleton_result.desired_reference_sha256, native_result.inventory_candidate_sha256,
                     singleton_result.active_point_reference_sha256) + tuple(row.receipt_sha256 for row in inventory_receipts)
    # Same empty replica BODY bytes may legitimately repeat. Their distinct
    # parent-bound receipt identities must not repeat or stand in for another
    # role or the independently declared provenance/request coordinates.
    _require(len(set(receipt_roles)) == len(receipt_roles)
             and set(receipt_roles).isdisjoint((*routes, *provenances)))


def _check_native_declaration(expected, supplied, policy_result, native_result, singleton_result):
    ctx = expected.native_context
    declared = expected.native_declaration
    _require(type(declared.references) is tuple and len(declared.references) == 3
             and all(type(row) is declaration._NativeReferenceDeclaration for row in declared.references))
    # Match derived role refs to independent declaration, not a declaration
    # freshly manufactured from our candidate output.
    derived = (singleton_result.desired_reference_sha256, native_result.inventory_candidate_sha256,
               singleton_result.active_point_reference_sha256)
    ids = tuple(identity for page in native_result.revision_pages for identity in page.revision_identities)
    _require(tuple(row.reference_sha256 for row in declared.references) == derived
             and type(declared.revision_identities) is tuple and declared.revision_identities == ids
             and declared.selected_revision_identity == native_result.selected_revision_identity_sha256 == ctx.selected_revision_identity_sha256
             and declared.active_point_revision_identity == ctx.active_point_revision_identity_sha256
             and policy_result.binding_reference_sha256 == ctx.expected_policy.binding_reference_sha256
             and policy_result.policy_reference_sha256 == ctx.expected_policy.policy_reference_sha256)
    unresolved = declaration._declare(ctx.selection, ctx.expected_policy, ctx.observation_identity_sha256,
                                      supplied.custody, declared)
    _require(type(unresolved) is declaration._UnqualifiedOwnershipDeclaration
             and unresolved.outstanding == declaration._MISSING)
    return ids


def _categorical_model_result(context, supplied):
    # Same exact immutable original bytes, never accepting a second set of
    # caller-parsed dictionaries or detached projection/receipt handles.
    binding = native._parse_raw(supplied.binding_bytes)
    routing = native._parse_raw(supplied.policy_bytes)
    desired = native._parse_raw(supplied.singleton_bodies[0].body.raw)
    point = native._parse_raw(supplied.singleton_bodies[1].body.raw)
    revisions = [row for page in supplied.revision_pages for row in native._parse_raw(page.body.raw)["value"]]
    _require(context.app_id.endswith(_APP_SUFFIX) and _CLIENT.fullmatch(supplied.managed_client_bytes) is not None
             and supplied.managed_client_bytes != _ZERO_CLIENT)
    managed_client = supplied.managed_client_bytes.decode("ascii", "strict")
    worker = supplied.worker_source_bytes.decode("utf-8", "strict")
    scope = context.app_id[:-len(_APP_SUFFIX)]
    image = _IMAGE_PREFIX + context.selection.image_digest
    actual = model.verify_supplied_stopped(scope, "TEST", desired, revisions, point, managed_client, binding,
                                           routing, image, worker)
    active, = (row for row in revisions if row["properties"]["active"] is True)
    expected = {"suppliedSelectedSenderStoppedModelMatches": True, "suppliedReadyRevisionMatches": True,
                "suppliedRevisionReplicaCountsZero": True,
                "suppliedActiveListTemplateObserved": "template" in active["properties"],
                "suppliedInactiveStoppedStateCount": sum(row["properties"]["active"] is False
                    and row["properties"].get("runningState") == "Stopped" for row in revisions),
                "selectedSecretReferenceNamesMatch": True,
                "completeNativeInventoryVerified": False, "currentNativeStateVerified": False,
                "actualSecretValuesVerified": False, "actualSenderAuthorityVerified": False,
                "policyContinuityVerified": False, "installationAuthorized": False, "activationAuthorized": False}
    _require(type(actual) is dict and set(actual) == set(expected)
             and all(type(actual[key]) is type(value) and actual[key] == value for key, value in expected.items()))
    return expected


def _compose_checked(expected, supplied):
    body_count, total = _preflight_all(expected, supplied)
    ctx = expected.native_context
    policy_result = policy._assemble(expected.policy_context, supplied.custody, supplied.binding_bytes, supplied.policy_bytes)
    native_result = native._assemble(ctx, supplied.revision_pages, supplied.replica_collections)
    singleton_result = singleton._assemble(ctx, expected.singleton_expectations, supplied.singleton_bodies)
    _check_complete_reference_union(expected, policy_result, native_result, singleton_result)
    ids = _check_native_declaration(expected, supplied, policy_result, native_result, singleton_result)
    categories = _categorical_model_result(ctx, supplied)
    # All independently expected role/reference coordinates and scalar pins
    # enter the digest, but the original raw values and source bodies do not.
    digest = native._identity("same-original-byte-composition", [native_result.context_sha256,
        asdict(expected.policy_context), asdict(expected.native_declaration),
        asdict(expected.managed_client_pin), asdict(expected.worker_source_pin),
        asdict(policy_result), asdict(singleton_result), native_result.inventory_candidate_sha256,
        categories, body_count, total, len(ids)])
    return _UnqualifiedSameByteComposition(digest, body_count, total, len(ids))


def _compose(expected, supplied):
    """Compose only relative candidates and the exact unchanged supplied verifier."""
    try:
        return _compose_checked(expected, supplied)
    except (ValueError, UnicodeError, TypeError, KeyError, OverflowError, RecursionError, AttributeError, IndexError, RuntimeError):
        # No retained original parser/model exception, raw data, or chained
        # cause/context can leave the boundary on a rejected candidate.
        pass
    del expected, supplied
    raise ValueError(_FAILURE) from None
