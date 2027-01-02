"""Private declaration-only ownership boundary for an independent TEST sender.

No native reader, authority issuer, policy body, model verifier or operational
caller. The typed declaration aligns opaque expected reference identities only.
A consistent declaration deliberately cannot establish any of the actual proof
obligations; the supplied-model verifier remains separate and unchanged.
"""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class _Selection:
    environment: str
    role: str
    queue_contract: str
    source_commit: str
    release_record_sha256: str
    image_digest: str
    resource_identity_sha256: str


@dataclass(frozen=True)
class _ExpectedPolicyCoordinates:
    binding_reference_sha256: str
    policy_reference_sha256: str
    approved_custody_reference_sha256: str


@dataclass(frozen=True)
class _PolicyCustodyDeclaration:
    selection: _Selection
    binding_reference_sha256: str
    policy_reference_sha256: str
    approved_custody_reference_sha256: str


@dataclass(frozen=True)
class _NativeReferenceDeclaration:
    role: str
    selection: _Selection
    observation_identity_sha256: str
    reference_sha256: str


@dataclass(frozen=True)
class _NativeModelDeclaration:
    references: tuple[_NativeReferenceDeclaration, ...]
    revision_identities: tuple[str, ...]
    selected_revision_identity: str
    active_point_revision_identity: str


_ROLES = ("desired-app", "revision-inventory", "selected-point")
_MISSING = ("independently-approved-private-sender-policy-custody",
            "authenticated-native-observation-provenance",
            "complete-current-native-model-and-replica-evidence",
            "actual-sender-authority-and-policy-continuity")


class _UnqualifiedOwnershipDeclaration:
    """No success/issuer/actual proof handle, even for matching declarations."""
    __slots__ = ()

    @property
    def outstanding(self):
        return _MISSING

    def finish(self):
        raise ValueError("Independent sender evidence ownership remains unqualified.")


def _require(value):
    if not value:
        raise ValueError("Independent sender evidence declaration is malformed or mismatched.")


def _hex(value, width):
    return type(value) is str and len(value) == width and re.fullmatch(r"[0-9a-f]+", value) is not None


def _valid_selection(row):
    return (type(row) is _Selection and type(row.environment) is str and row.environment == "TEST"
            and type(row.role) is str and row.role == "sender"
            and type(row.queue_contract) is str and row.queue_contract == "SourcePublicationV3"
            and _hex(row.source_commit, 40) and _hex(row.release_record_sha256, 64)
            and type(row.image_digest) is str and row.image_digest.startswith("sha256:")
            and _hex(row.image_digest[7:], 64) and _hex(row.resource_identity_sha256, 64))


def _declare(expected, expected_policy, expected_observation_identity_sha256, policy, native):
    """Align independently declared coordinates, not acquired or current facts.

    The separate expected policy/custody coordinates and observation identity
    are declarations, not actual approval, a clock, live token or provenance. The revision list is only its
    declared bounded inventory (the 10,000-entry cap bounds this pure seam,
    not an actual runtime/pagination limit). No private bodies are accepted.
    """
    _require(_valid_selection(expected) and _hex(expected_observation_identity_sha256, 64))
    _require(type(expected_policy) is _ExpectedPolicyCoordinates
             and all(_hex(v, 64) for v in (expected_policy.binding_reference_sha256,
                                         expected_policy.policy_reference_sha256,
                                         expected_policy.approved_custody_reference_sha256)))
    _require(type(policy) is _PolicyCustodyDeclaration and _valid_selection(policy.selection)
             and policy.selection == expected
             and all(_hex(v, 64) for v in (policy.binding_reference_sha256,
                                         policy.policy_reference_sha256,
                                         policy.approved_custody_reference_sha256))
             and policy.binding_reference_sha256 == expected_policy.binding_reference_sha256
             and policy.policy_reference_sha256 == expected_policy.policy_reference_sha256
             and policy.approved_custody_reference_sha256 == expected_policy.approved_custody_reference_sha256)
    _require(type(native) is _NativeModelDeclaration and type(native.references) is tuple
             and len(native.references) == len(_ROLES))
    for role, ref in zip(_ROLES, native.references):
        _require(type(ref) is _NativeReferenceDeclaration and type(ref.role) is str and ref.role == role
                 and _valid_selection(ref.selection) and ref.selection == expected
                 and _hex(ref.observation_identity_sha256, 64)
                 and ref.observation_identity_sha256 == expected_observation_identity_sha256
                 and _hex(ref.reference_sha256, 64))
    _require(len({ref.reference_sha256 for ref in native.references}) == len(_ROLES))
    ids = native.revision_identities
    _require(type(ids) is tuple and 0 < len(ids) <= 10000 and all(_hex(v, 64) for v in ids)
             and len(set(ids)) == len(ids)
             and _hex(native.selected_revision_identity, 64)
             and native.selected_revision_identity in ids
             and _hex(native.active_point_revision_identity, 64)
             and native.active_point_revision_identity == native.selected_revision_identity)
    return _UnqualifiedOwnershipDeclaration()
