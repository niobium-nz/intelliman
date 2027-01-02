"""Pure supplied metadata for the independent TEST sender catalog source.

No native caller, credential, token, file, role grant or request is opened here.
An actual qualified protected OIDC caller must independently prove the original
current route, transport, identity and owner scope before any data-plane GET.
Historical logical aliases are private candidate inputs, never authority.
"""
from dataclasses import dataclass, field
import hashlib
import json
import math
import re

from independent_sender_catalog_binding import ExpectedHistoricalSelection
from independent_sender_native_receipts import _preflight

_ARM_HOST = "management.azure.com"
_GITHUB_HOST = "api.github.com"
_REPO = "/repos/niobium-nz/intelliman"
_COMMENT_ID = 8011832161
_COMMENT_PATH = _REPO + "/issues/comments/" + str(_COMMENT_ID)
_ISSUE_URL = "https://" + _GITHUB_HOST + _REPO + "/issues/171"
_COMMENT_URL = "https://" + _GITHUB_HOST + _COMMENT_PATH
_COMMENT_NODE = "IC_kwDOWSpR4c8AAAAB3YrbYQ"
_ACTOR = "niobium-nz"
_ACTOR_ID = 202386497
_HISTORICAL_TIME = "2026-12-23T22:47:34Z"
_HISTORICAL_SOURCE = "348a10228871a563d9ddfe653047de48eb5af2c0"
_HISTORICAL_BYTES = 2096
_HISTORICAL_SHA256 = "aa73b3562dc76efa99092b382f68bb636cc2004d405941f2515a1d8ff09e4a6d"
_READ = "Microsoft.Storage/storageAccounts/tableServices/tables/entities/read"
_GUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
_ALIAS = r"[a-z0-9][a-z0-9._-]{0,63}"
_ACTION = r"[A-Za-z0-9.*_/-]{1,256}"
_MAX_METADATA = 96 * 1024
_MAX_PERMISSIONS = 128
_MAX_ACTIONS = 256
_FAILURE = "Independent TEST sender catalog role metadata is unconfirmed."


@dataclass(frozen=True, slots=True)
class SuppliedMetadata:
    """Unqualified request coordinate and original response body."""
    host: str
    method: str
    path: str = field(repr=False)
    status: int
    body: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class PermissionCandidate:
    # Existing ARM management actions and private subscription remain inside
    # the future independently qualified caller; never a public role report.
    _subscription: str = field(repr=False)
    _projection: tuple = field(repr=False)

    @property
    def explicit_table_read_reported(self): return True

    @property
    def actual_permission_verified(self): return False

    @property
    def actual_currentness_verified(self): return False

    @property
    def actual_provenance_verified(self): return False

    @property
    def actual_data_access_verified(self): return False

    @property
    def authority_verified(self): return False


@dataclass(frozen=True, slots=True)
class HistoricalCandidate:
    _selection: ExpectedHistoricalSelection = field(repr=False)

    def private_expected_selection(self):
        return self._selection

    @property
    def actual_provenance_verified(self): return False

    @property
    def actual_approval_verified(self): return False

    @property
    def actual_currentness_verified(self): return False

    @property
    def actual_provider_membership_verified(self): return False

    @property
    def authority_verified(self): return False


def _require(value):
    if not value:
        raise ValueError(_FAILURE)


def _matches(pattern, value):
    return type(value) is str and re.fullmatch(pattern, value) is not None


def permission_path(subscription):
    """One exact TEST Sender Table permission metadata route, no selectors."""
    _require(_matches(_GUID, subscription) and subscription != "00000000-0000-0000-0000-000000000000")
    return (f"/subscriptions/{subscription}/resourceGroups/rg-intelliman-test"
            "/providers/Microsoft.Storage/storageAccounts/intellimanstdtest"
            "/tableServices/default/tables/WhatsAppSenderOnboarding"
            "/providers/Microsoft.Authorization/permissions?api-version=2022-04-01")


def _unique(pairs):
    result, folded = {}, set()
    for name, value in pairs:
        _require(name.casefold() not in folded)
        folded.add(name.casefold())
        result[name] = value
    return result


def _nonfinite(_value):
    raise ValueError(_FAILURE)


def _finite(value):
    number = float(value)
    _require(math.isfinite(number))
    return number


def _parse(raw):
    _require(type(raw) is bytes and 0 < len(raw) <= _MAX_METADATA)
    _preflight(raw)
    value = json.loads(raw.decode("utf-8", "strict"), object_pairs_hook=_unique,
                       parse_float=_finite, parse_constant=_nonfinite)
    stack = [value]
    while stack:
        node = stack.pop()
        if type(node) is str:
            node.encode("utf-8", "strict")
        elif type(node) is dict:
            stack.extend(node.keys())
            stack.extend(node.values())
        elif type(node) is list:
            stack.extend(node)
    return value


def _response(value, host, path):
    # Receipt coordinates are still supplied, not proof of actual provenance.
    # The future native caller checks original HTTP headers/framing/deadline.
    _require(type(value) is SuppliedMetadata
             and all(type(v) is str for v in (value.host, value.method, value.path))
             and value.host == host and value.method == "GET" and value.path == path
             and type(value.status) is int and value.status == 200)
    return _parse(value.body)


def _actions(value):
    _require(type(value) is list and len(value) <= _MAX_ACTIONS
             and all(_matches(_ACTION, item) for item in value)
             and len({item.casefold() for item in value}) == len(value))
    return tuple(sorted(value))


def _permission(value, subscription):
    payload = _response(value, _ARM_HOST, permission_path(subscription))
    _require(type(payload) is dict and set(payload) in ({"value"}, {"value", "nextLink"})
             and payload.get("nextLink") in (None, ""))
    rows = payload["value"]
    _require(type(rows) is list and 0 < len(rows) <= _MAX_PERMISSIONS)
    projection, present = [], False
    for row in rows:
        mgmt = {"actions", "notActions"}
        data = {"dataActions", "notDataActions"}
        _require(type(row) is dict and set(row) in (mgmt, mgmt | data))
        actions, not_actions = _actions(row["actions"]), _actions(row["notActions"])
        # Microsoft's documented management-only shape may omit BOTH
        # data fields. It never grants the read action. A half-pair is not
        # interpreted or normalized into a permission.
        if set(row) == mgmt:
            projection.append((actions, not_actions, False, (), ()))
            continue
        data_actions, exclusions = _actions(row["dataActions"]), _actions(row["notDataActions"])
        # Scope is the exact resource-scoped response, not assignment
        # provenance or other resources. Require explicit literal read only.
        _require(data_actions in ((), (_READ,)) and not exclusions)
        present |= bool(data_actions)
        projection.append((actions, not_actions, True, data_actions, exclusions))
    _require(present)
    # Exact projected records repeated independently by the future caller.
    # Duplicate rows do not confer stronger evidence and are rejected.
    _require(len(set(projection)) == len(projection))
    return PermissionCandidate(subscription, tuple(sorted(projection)))


def derive_supplied_permission(subscription, supplied):
    """Explicit narrow entity-read action reported only; no actual authority."""
    try:
        return _permission(supplied, subscription)
    except (ValueError, TypeError, KeyError, OverflowError, UnicodeError, RecursionError):
        raise ValueError(_FAILURE) from None


def _logical_pair(body):
    # Body identity is independently pinned by the caller below. The prose is
    # evidence, not instructions. Extract only two canonical logical aliases;
    # never the group display label or an underlying provider identity.
    start = "On exact source [`348a102`](https://github.com/niobium-nz/intelliman/commit/" + _HISTORICAL_SOURCE + "),"
    _require(sum(line.startswith(start) for line in body.splitlines()) == 1)
    account = re.findall(r"the owner-linked account `(" + _ALIAS + r")` reached provider Working", body)
    group = re.findall(r"saved the inert logical alias `(" + _ALIAS + r")` under that account", body)
    pair = re.findall(r"the composite reference resolved `(" + _ALIAS + r") / (" + _ALIAS + r")`", body)
    _require(len(account) == len(group) == len(pair) == 1 and pair[0] == (account[0], group[0]))
    return ExpectedHistoricalSelection(account[0], group[0])


def _historical(supplied, body_size, body_digest):
    # Internal pure parser tests use invented body evidence. Only the fixed
    # public function below qualifies the actual pinned historical record.
    _require(type(body_size) is int and 0 < body_size <= 16384
             and _matches(r"[a-f0-9]{64}", body_digest))
    value = _response(supplied, _GITHUB_HOST, _COMMENT_PATH)
    _require(type(value) is dict and type(value.get("id")) is int
             and value["id"] == _COMMENT_ID and value.get("node_id") == _COMMENT_NODE
             and value.get("url") == _COMMENT_URL and value.get("issue_url") == _ISSUE_URL
             and value.get("author_association") == "OWNER"
             and value.get("created_at") == value.get("updated_at") == _HISTORICAL_TIME
             and type(value.get("user")) is dict)
    user = value["user"]
    _require(type(user.get("id")) is int and user["id"] == _ACTOR_ID
             and user.get("login") == _ACTOR and user.get("type") == "User")
    body = value.get("body")
    _require(type(body) is str)
    raw = body.encode("utf-8", "strict")
    _require(len(raw) == body_size and hashlib.sha256(raw).hexdigest() == body_digest)
    return HistoricalCandidate(_logical_pair(body))


def derive_supplied_historical_selection(supplied):
    """Fixed immutable historical logical pair, never actual current approval."""
    try:
        return _historical(supplied, _HISTORICAL_BYTES, _HISTORICAL_SHA256)
    except (ValueError, TypeError, KeyError, OverflowError, UnicodeError, RecursionError):
        raise ValueError(_FAILURE) from None
