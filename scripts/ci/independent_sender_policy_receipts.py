"""Private supplied-byte sender-policy receipt candidates, never custody proof.

The sender's role-local supplying custodian retains the original bytes and
approval records. This seam validates invented supplied bytes against separate
declarations. No file/secret reader, route, transport, storage, keys, native
observation, operational caller or issuer.
"""
from dataclasses import asdict, dataclass
import hashlib
import json

import catalog_worker_inputs as catalog
import independent_sender_policy as sender
from independent_sender_evidence_contract import (_ExpectedPolicyCoordinates,
                                                   _PolicyCustodyDeclaration,
                                                   _Selection, _hex, _valid_selection)
from independent_sender_native_receipts import _parse_raw, _preflight


# Same per-input byte limit as the existing catalog input reader; this pure
# seam does not invoke that reader, and imposes no actual deployment limit.
_MAX_BODY_BYTES = 65536
_FAILURE = "Independent sender policy receipt candidate is malformed or mismatched."


@dataclass(frozen=True, slots=True)
class _RawPin:
    length: int
    sha256: str


@dataclass(frozen=True, slots=True)
class _PolicyContext:
    selection: _Selection
    observation_identity_sha256: str
    binding_pin: _RawPin
    policy_pin: _RawPin
    expected_policy_revision_sha256: str
    expected_policy: _ExpectedPolicyCoordinates


@dataclass(frozen=True, slots=True)
class _UnqualifiedPolicyReceiptAssembly:
    binding_reference_sha256: str
    policy_reference_sha256: str
    binding_byte_length: int
    policy_byte_length: int

    @property
    def actual_approval_verified(self):
        return False

    @property
    def actual_custody_verified(self):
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
    # A separate candidate domain from native inventory, no raw data emitted.
    return _sha(b"intelliman-sender-policy-candidate-v1\0" + role.encode("ascii") + b"\0"
                + json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False,
                             separators=(",", ":")).encode("ascii"))


def _check_raw(pin, raw):
    _require(type(pin) is _RawPin and type(raw) is bytes
             and type(pin.length) is int and 0 < pin.length <= _MAX_BODY_BYTES
             and pin.length == len(raw) and _hex(pin.sha256, 64)
             and _sha(raw) == pin.sha256)


def _coordinates(value):
    return (value.binding_reference_sha256, value.policy_reference_sha256,
            value.approved_custody_reference_sha256)


def _assemble_checked(context, custody, binding_bytes, policy_bytes):
    _require(type(context) is _PolicyContext and _valid_selection(context.selection)
             and _hex(context.observation_identity_sha256, 64)
             and _hex(context.expected_policy_revision_sha256, 64)
             and type(context.expected_policy) is _ExpectedPolicyCoordinates
             and type(custody) is _PolicyCustodyDeclaration
             and _valid_selection(custody.selection) and custody.selection == context.selection)
    expected = _coordinates(context.expected_policy)
    supplied = _coordinates(custody)
    _require(all(_hex(v, 64) for v in expected + supplied)
             and len(set(expected)) == len(expected) and supplied == expected)
    # Both exact independent raw pins are checked before any parser runs.
    _check_raw(context.binding_pin, binding_bytes)
    _check_raw(context.policy_pin, policy_bytes)
    # Never stand in one declared receipt role using another role's pin.
    data_pins = {context.binding_pin.sha256, context.policy_pin.sha256,
                 context.expected_policy_revision_sha256}
    _require(len(data_pins) == 3 and data_pins.isdisjoint(expected))
    _preflight(binding_bytes)
    _preflight(policy_bytes)
    binding = _parse_raw(binding_bytes)
    policy = _parse_raw(policy_bytes)
    # Existing pure closed role grammar and cross-binding validations only.
    binding, _ = catalog.binding(binding, "TEST")
    normalized = sender.policy(policy, binding, "TEST")
    revision = _identity("policy-revision", normalized["revision"])
    _require(revision == context.expected_policy_revision_sha256)
    scope = [asdict(context.selection), context.observation_identity_sha256]
    # The digest convention neither reconstructs the original documents nor
    # contains the expected receipt digests or approval reference. Independent
    # expected identities are comparisons, not circular self-references.
    binding_ref = _identity("binding-receipt", [scope, context.binding_pin.sha256,
                                                 context.binding_pin.length])
    policy_ref = _identity("policy-receipt", [scope, binding_ref, revision,
                                               context.policy_pin.sha256, context.policy_pin.length])
    _require(binding_ref == expected[0] and policy_ref == expected[1])
    # Opaque approval/custody reference equality is not its issuance or
    # interpretation. There is no positive proof handle or approval schema.
    return _UnqualifiedPolicyReceiptAssembly(binding_ref, policy_ref,
                                            context.binding_pin.length, context.policy_pin.length)


def _assemble(context, custody, binding_bytes, policy_bytes):
    """Align candidate receipt identities; never acquire or prove actual approval."""
    try:
        return _assemble_checked(context, custody, binding_bytes, policy_bytes)
    except (ValueError, UnicodeError, TypeError, KeyError, OverflowError, RecursionError):
        # Parser failures may retain the original private body. Discard the
        # exception, neither log nor retain it as a chained cause/context.
        pass
    del binding_bytes, policy_bytes
    raise ValueError(_FAILURE) from None
