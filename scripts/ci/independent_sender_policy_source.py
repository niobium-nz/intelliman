"""Private owner-held TEST sender policy source, not an admitted operation.

A future independently qualified role custodian must retain both borrowed
descriptors, their exclusive lifetime and independently approved source
coordinates throughout. No path lookup, open, close, remote export, caller,
issuer or actual approval/custody is supplied here. Tests use invented files.
"""
from dataclasses import asdict, dataclass, field
import fcntl
import hashlib
import json
import os
import stat

from independent_sender_evidence_contract import (
    _ExpectedPolicyCoordinates, _PolicyCustodyDeclaration, _Selection, _hex, _valid_selection,
)
from independent_sender_policy_receipts import (
    _MAX_BODY_BYTES, _PolicyContext, _RawPin, _UnqualifiedPolicyReceiptAssembly, _assemble,
    _coordinates,
)

_FAILURE = "Independent sender policy source is unconfirmed."
_READ_BLOCK = 4096


@dataclass(frozen=True, slots=True)
class _FileEpoch:
    device: int
    inode: int
    mode: int
    uid: int
    size: int
    links: int
    mtime_ns: int
    ctime_ns: int


@dataclass(frozen=True, slots=True)
class _ExpectedFileSource:
    role: str
    source_reference_sha256: str
    epoch: _FileEpoch = field(repr=False)


@dataclass(frozen=True, slots=True)
class _PolicySourceExpectation:
    context: _PolicyContext
    custodian_reference_sha256: str
    holder_uid: int = field(repr=False)
    binding: _ExpectedFileSource
    policy: _ExpectedFileSource


@dataclass(frozen=True, slots=True)
class _BorrowedFile:
    role: str
    source_reference_sha256: str
    descriptor: int = field(repr=False)


@dataclass(frozen=True, slots=True)
class _BorrowedPolicySources:
    selection: _Selection
    observation_identity_sha256: str
    custodian_reference_sha256: str
    binding: _BorrowedFile
    policy: _BorrowedFile


@dataclass(frozen=True, slots=True)
class _CapturedPolicyFile:
    role: str
    source_observation_sha256: str
    length: int
    sha256: str
    raw: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class _UnqualifiedPolicySource:
    binding: _CapturedPolicyFile
    policy: _CapturedPolicyFile
    receipts: _UnqualifiedPolicyReceiptAssembly
    observation_candidate_sha256: str

    @property
    def actual_approval_verified(self): return False

    @property
    def actual_custody_verified(self): return False

    @property
    def actual_provenance_verified(self): return False

    @property
    def actual_currentness_verified(self): return False

    @property
    def actual_continuity_verified(self): return False

    @property
    def authority_verified(self): return False


def _require(condition):
    if not condition:
        raise ValueError(_FAILURE)


def _natural(value):
    return type(value) is int and value >= 0


def _digest(role, value):
    return hashlib.sha256(b"intelliman-sender-policy-source-observation-v1\0"
                          + role.encode("ascii") + b"\0"
                          + json.dumps(value, sort_keys=True, ensure_ascii=True,
                                       allow_nan=False, separators=(",", ":")).encode("ascii")).hexdigest()


def _epoch(info):
    # Only actual ordinary fstat metadata from the borrowed descriptor.
    _require(type(info) is os.stat_result)
    return _FileEpoch(info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_size,
                      info.st_nlink, info.st_mtime_ns, info.st_ctime_ns)


def _valid_epoch(value, holder_uid, pin):
    return (type(value) is _FileEpoch
            and all(_natural(v) for v in (value.device, value.inode, value.mode, value.uid, value.size,
                                           value.links, value.mtime_ns, value.ctime_ns))
            and value.inode > 0 and value.mode in (stat.S_IFREG | 0o400, stat.S_IFREG | 0o600)
            and value.uid == holder_uid and value.links == 1
            and type(pin) is _RawPin and type(pin.length) is int
            and 0 < pin.length <= _MAX_BODY_BYTES and pin.length == value.size
            and _hex(pin.sha256, 64))


def _inode(value):
    return value.device, value.inode


def _check_expectation(expected, custody, supplied):
    # Align independent role/custodian/selection and raw declarations before
    # even sampling either descriptor. Do not derive expected facts from it.
    _require(type(expected) is _PolicySourceExpectation
             and type(expected.context) is _PolicyContext
             and _valid_selection(expected.context.selection)
             and type(supplied) is _BorrowedPolicySources
             and _valid_selection(supplied.selection) and supplied.selection == expected.context.selection
             and type(custody) is _PolicyCustodyDeclaration
             and _valid_selection(custody.selection) and custody.selection == expected.context.selection
             and _natural(expected.holder_uid) and expected.holder_uid == os.geteuid())
    c = expected.context
    _require(_hex(c.observation_identity_sha256, 64)
             and _hex(supplied.observation_identity_sha256, 64)
             and supplied.observation_identity_sha256 == c.observation_identity_sha256
             and _hex(expected.custodian_reference_sha256, 64)
             and _hex(supplied.custodian_reference_sha256, 64)
             and supplied.custodian_reference_sha256 == expected.custodian_reference_sha256
             and _hex(c.expected_policy_revision_sha256, 64)
             and type(c.expected_policy) is _ExpectedPolicyCoordinates)
    policy_refs = _coordinates(c.expected_policy)
    custody_refs = _coordinates(custody)
    _require(all(_hex(v, 64) for v in policy_refs + custody_refs)
             and len(set(policy_refs)) == 3 and policy_refs == custody_refs)
    for role, want, actual, pin in (
            ("binding", expected.binding, supplied.binding, c.binding_pin),
            ("policy", expected.policy, supplied.policy, c.policy_pin)):
        _require(type(want) is _ExpectedFileSource and type(actual) is _BorrowedFile
                 and type(want.role) is str and want.role == role
                 and type(actual.role) is str and actual.role == role
                 and _hex(want.source_reference_sha256, 64) and _hex(actual.source_reference_sha256, 64)
                 and actual.source_reference_sha256 == want.source_reference_sha256
                 and _natural(actual.descriptor) and _valid_epoch(want.epoch, expected.holder_uid, pin))
    _require(supplied.binding.descriptor != supplied.policy.descriptor
             and _inode(expected.binding.epoch) != _inode(expected.policy.epoch))
    sources = (expected.custodian_reference_sha256, expected.binding.source_reference_sha256,
               expected.policy.source_reference_sha256)
    other = (c.observation_identity_sha256, c.expected_policy_revision_sha256,
             c.binding_pin.sha256, c.policy_pin.sha256, *policy_refs)
    _require(len(set(sources)) == len(sources) and set(sources).isdisjoint(other)
             and len({c.binding_pin.sha256, c.policy_pin.sha256, c.expected_policy_revision_sha256}) == 3
             and not set(policy_refs).intersection((c.binding_pin.sha256, c.policy_pin.sha256,
                                                     c.expected_policy_revision_sha256)))


def _sample(want, actual, holder_uid, pin):
    # Check flags separately from file mode. O_PATH appears O_RDONLY under
    # O_ACCMODE but is not a readable descriptor. Never fall back to a path.
    flags = fcntl.fcntl(actual.descriptor, fcntl.F_GETFL)
    _require(_natural(flags) and flags & os.O_ACCMODE == os.O_RDONLY
             and not flags & getattr(os, "O_PATH", 0))
    value = _epoch(os.fstat(actual.descriptor))
    _require(_valid_epoch(value, holder_uid, pin) and value == want.epoch)
    return value


def _fence(expected, supplied):
    c = expected.context
    _require(os.geteuid() == expected.holder_uid)
    binding = _sample(expected.binding, supplied.binding, expected.holder_uid, c.binding_pin)
    policy = _sample(expected.policy, supplied.policy, expected.holder_uid, c.policy_pin)
    _require(_inode(binding) != _inode(policy))
    return binding, policy


def _read_original(fd, pin):
    # Bounded positional reads only: no changing either borrowed offset.
    # Explicit end-of-file after the expected bytes is mandatory.
    parts = []
    offset = 0
    while offset < pin.length:
        length = min(_READ_BLOCK, pin.length - offset)
        block = os.pread(fd, length, offset)
        _require(type(block) is bytes and 0 < len(block) <= length)
        parts.append(block)
        offset += len(block)
    end = os.pread(fd, 1, offset)
    _require(type(end) is bytes and end == b"")
    raw = b"".join(parts)
    _require(len(raw) == pin.length and hashlib.sha256(raw).hexdigest() == pin.sha256)
    return raw


def _captured(expected, want, raw, pin, receipt_reference):
    c = expected.context
    identity = _digest(want.role, [asdict(c.selection), c.observation_identity_sha256,
        expected.custodian_reference_sha256, want.source_reference_sha256,
        asdict(want.epoch), pin.length, pin.sha256, receipt_reference,
        c.expected_policy.approved_custody_reference_sha256])
    return _CapturedPolicyFile(want.role, identity, len(raw), pin.sha256, raw)


def _capture_checked(expected, custody, supplied):
    _check_expectation(expected, custody, supplied)
    c = expected.context
    before = _fence(expected, supplied)
    binding_bytes = _read_original(supplied.binding.descriptor, c.binding_pin)
    policy_bytes = _read_original(supplied.policy.descriptor, c.policy_pin)
    _require(_fence(expected, supplied) == before)
    # Existing exact independent pins, strict parser, closed sender policy,
    # revision and receipt identities. Never reconstruct or reserialize raw.
    receipts = _assemble(c, custody, binding_bytes, policy_bytes)
    _require(_fence(expected, supplied) == before)
    binding = _captured(expected, expected.binding, binding_bytes, c.binding_pin,
                        receipts.binding_reference_sha256)
    policy = _captured(expected, expected.policy, policy_bytes, c.policy_pin,
                       receipts.policy_reference_sha256)
    _require(binding.source_observation_sha256 != policy.source_observation_sha256)
    combined = _digest("pair", [binding.source_observation_sha256, policy.source_observation_sha256])
    # Metadata samples plus original-byte pins do not prove pathname origin,
    # an atomic snapshot or current role authority. Same-role private bytes
    # remain ephemeral and are not serialized by this producer.
    return _UnqualifiedPolicySource(binding, policy, receipts, combined)


def _capture(expected, custody, supplied):
    """Read two already-held role-local descriptors; no actual authority."""
    try:
        return _capture_checked(expected, custody, supplied)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, OverflowError, RecursionError):
        # Never retain a raw error or parser/OS exception as the public cause.
        pass
    raise ValueError(_FAILURE) from None
