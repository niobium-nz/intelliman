"""Pure supplied TEST sender Table binding candidate, never an actual reader.

The historical logical selection is independent of the supplied current
inventory. No token, file, provider, network, runner or custody is opened here.
Private supplied values, original response bytes and the result are not logged.
"""
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import json
import re
from urllib.parse import quote

import catalog_worker_inputs as catalog

HOST = "intellimanstdtest.table.core.windows.net"
TABLE = "WhatsAppSenderOnboarding"
ACCOUNTS = "Test-Sender-accounts"
VERSION = "2019-02-02"
PAGE_ROWS = 64
MAX_ROWS = 512
MAX_PAGES = 16
MAX_BODY = 96 * 1024
MAX_RESPONSES = 2 * (2 * MAX_PAGES + 2)
MAX_HEADER_BYTES = 16 * 1024
_FAILURE = "Independent TEST sender catalog binding is unconfirmed."
_ALIAS = r"[a-z0-9][a-z0-9._-]{0,63}"
_SLOT = r"im-[a-f0-9]{32}"
_GUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
_TIMESTAMP = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,7})?Z"
_HEADER = r"[!#$%&'*+.^_`|~0-9A-Za-z-]+"
_ETAG = r'(?:W/)?"[\x21\x23-\x7e]{1,512}"'
_BASE = ("PartitionKey", "RowKey", "Timestamp")
_ACCOUNT_LIST = (*_BASE, "RuntimeSlot", "LinkState")
_ACCOUNT_POINT = (*_ACCOUNT_LIST, "VerifiedAccountId")
_GROUP_POINT = (*_BASE, "GroupAddress")
_CONTINUATION = ("x-ms-continuation-nextpartitionkey", "x-ms-continuation-nextrowkey")


@dataclass(frozen=True, slots=True)
class ExpectedHistoricalSelection:
    account_alias: str = field(repr=False)
    group_alias: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class SuppliedResponse:
    """Unqualified supplied request coordinate and original response metadata.

    A future separately qualified native caller must establish real transport,
    actual authentication, local source, full response framing and provenance.
    No request bearer or credential is included in this contract.
    """
    host: str
    method: str
    path: str = field(repr=False)
    status: int
    headers: tuple[tuple[str, str], ...] = field(repr=False)
    body: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class BindingCandidate:
    _account_alias: str = field(repr=False)
    _slot: str = field(repr=False)
    _fingerprint: str = field(repr=False)
    _group_alias: str = field(repr=False)
    _group_address: str = field(repr=False)

    def private_binding(self):
        """Fresh owner-private dictionary for the existing pure schema."""
        return {"environment": "TEST", "accountAlias": self._account_alias,
                "slot": self._slot, "accountFingerprint": self._fingerprint,
                "destinationGroups": {self._group_alias: self._group_address}}

    @property
    def actual_approval_verified(self): return False

    @property
    def actual_custody_verified(self): return False

    @property
    def actual_provenance_verified(self): return False

    @property
    def actual_currentness_verified(self): return False

    @property
    def actual_provider_membership_verified(self): return False

    @property
    def actual_continuity_verified(self): return False

    @property
    def authority_verified(self): return False


def _require(condition):
    if not condition:
        raise ValueError(_FAILURE)


def _matches(pattern, value):
    return type(value) is str and re.fullmatch(pattern, value) is not None


def _timestamp(value):
    _require(_matches(_TIMESTAMP, value))
    # Validate the calendar; retain the exact original string, including
    # precision, for comparison rather than truncate it to Python microseconds.
    datetime.fromisoformat(value[:-1] + "+00:00")
    return value


def _exact(value, fields):
    _require(type(value) is dict and set(value) == set(fields))


def _unique(pairs):
    result, folded = {}, set()
    for key, value in pairs:
        _require(key.casefold() not in folded)
        folded.add(key.casefold())
        result[key] = value
    return result


def _invalid_number(_):
    raise ValueError(_FAILURE)


def _json(raw):
    return json.loads(raw.decode("utf-8", "strict"), object_pairs_hook=_unique,
                      parse_constant=_invalid_number)


def _query(fields, partition, cursor):
    # Fixed original options, replayed on every page. No caller-supplied URL,
    # query fragment or decoded cursor, and no unrelated table/partition.
    path = ("/" + TABLE + "()?$filter=" + quote("PartitionKey eq '" + partition + "'", safe="")
            + "&$select=" + quote(",".join(fields), safe=",") + "&$top=" + str(PAGE_ROWS))
    if cursor is not None:
        path += "&NextPartitionKey=" + quote(cursor[0], safe="")
        if cursor[1] is not None:
            path += "&NextRowKey=" + quote(cursor[1], safe="")
    return path


def _point(fields, partition, key):
    # All coordinates are fixed or canonical independently selected aliases.
    return ("/" + TABLE + "(PartitionKey='" + partition + "',RowKey='" + key + "')"
            + "?$select=" + quote(",".join(fields), safe=","))


def _content_type(value):
    pieces = value.split(";")
    _require(pieces[0].strip().lower() == "application/json")
    parameters = {}
    for piece in pieces[1:]:
        name, separator, content = piece.strip().partition("=")
        name = name.lower()
        _require(separator and name not in parameters and name in ("charset", "odata", "streaming"))
        parameters[name] = content.lower()
    _require(parameters.get("charset", "utf-8") == "utf-8"
             and parameters.get("odata", "nometadata") == "nometadata"
             and parameters.get("streaming", "true") == "true")


def _headers(response, request_ids):
    _require(type(response.headers) is tuple and 0 < len(response.headers) <= 64)
    values, size = {}, 0
    for header in response.headers:
        _require(type(header) is tuple and len(header) == 2)
        key, value = header
        _require(_matches(_HEADER, key) and len(key) <= 128 and type(value) is str
                 and len(value) <= 4096 and all(32 <= ord(c) <= 126 for c in value))
        key = key.lower()
        _require(key not in values)
        values[key] = value
        size += len(key) + len(value)
    _require(size <= MAX_HEADER_BYTES and not {"transfer-encoding", "content-encoding", "content-range",
                                              "location", "trailer", "x-ms-error-code", "www-authenticate"}.intersection(values))
    # The deliberately supported framing is one exact native Content-Length.
    # Do not infer complete raw framing from a decoded/reassembled body.
    length = values.get("content-length")
    _require(_matches(r"[1-9][0-9]{0,5}", length) and int(length) == len(response.body))
    _content_type(values.get("content-type", ""))
    request_id = values.get("x-ms-request-id")
    _require(_matches(_GUID, request_id) and request_id not in request_ids
             and request_id != "00000000-0000-0000-0000-000000000000"
             and values.get("x-ms-version") == VERSION
             and values.get("dataserviceversion", "3.0;") in ("3.0", "3.0;"))
    request_ids.add(request_id)
    _require(not any(k.startswith("x-ms-continuation-") and k not in _CONTINUATION for k in values))
    return values


def _cursor(values):
    first, second = (values.get(name) for name in _CONTINUATION)
    if first is None and second is None:
        return None
    # A partition cursor with absent row cursor is the documented nullable
    # row case. Explicit empty/textual null, row-only and unsupported forms
    # are not silently treated as a terminal page.
    def opaque(value):
        return (type(value) is str and 0 < len(value) <= 1024 and value.lower() != "null"
                and all(33 <= ord(c) <= 126 for c in value))
    _require(opaque(first) and (second is None or opaque(second)))
    return first, second


class _Responses:
    def __init__(self, supplied):
        _require(type(supplied) is tuple and 0 < len(supplied) <= MAX_RESPONSES)
        self.supplied = supplied
        self.position = 0
        self.ids = set()

    def get(self, path):
        _require(self.position < len(self.supplied))
        response = self.supplied[self.position]
        self.position += 1
        _require(type(response) is SuppliedResponse and type(response.host) is str and type(response.method) is str
                 and type(response.path) is str
                 and response.host == HOST and response.method == "GET" and response.path == path
                 and type(response.status) is int and response.status == 200
                 and type(response.body) is bytes and 0 < len(response.body) <= MAX_BODY)
        headers = _headers(response, self.ids)
        return headers, _json(response.body)


def _row(row, fields, partition):
    _exact(row, fields)
    _require(row["PartitionKey"] == partition and _matches(_ALIAS, row["RowKey"]))
    _timestamp(row["Timestamp"])
    if "RuntimeSlot" in fields:
        _require(_matches(_SLOT, row["RuntimeSlot"])
                 and row["LinkState"] in ("Pending", "Linked", "Cancelled"))
    return tuple(row[name] for name in fields)


def _inventory(responses, fields, partition):
    rows, seen, cursors, cursor = [], set(), set(), None
    for _ in range(MAX_PAGES):
        headers, value = responses.get(_query(fields, partition, cursor))
        _require("etag" not in headers)
        _exact(value, ("value",))
        page = value["value"]
        _require(type(page) is list and len(page) <= PAGE_ROWS and len(rows) + len(page) <= MAX_ROWS)
        for item in page:
            row = _row(item, fields, partition)
            key = row[1]
            _require(key not in seen)
            seen.add(key)
            rows.append(row)
        cursor = _cursor(headers)
        if cursor is None:
            return tuple(sorted(rows, key=lambda row: row[1]))
        _require(cursor not in cursors)
        cursors.add(cursor)
    raise ValueError(_FAILURE)


def _selected_point(responses, fields, partition, selected):
    headers, value = responses.get(_point(fields, partition, selected[1]))
    _require(_cursor(headers) is None and _matches(_ETAG, headers.get("etag")))
    row = _row(value, fields, partition)
    _require(row[:-1] == selected)
    return headers["etag"], row


def _sample(expected, responses):
    accounts = _inventory(responses, _ACCOUNT_LIST, ACCOUNTS)
    _require(len({row[3] for row in accounts}) == len(accounts)
             and not any(row[4] == "Pending" for row in accounts))
    linked = [row for row in accounts if row[4] == "Linked"]
    _require(len(linked) == 1 and linked[0][1] == expected.account_alias)
    account = _selected_point(responses, _ACCOUNT_POINT, ACCOUNTS, linked[0])
    identity = account[1][-1]
    _require(type(identity) is str and 0 < len(identity.encode("utf-8", "strict")) <= 2048
             and identity == identity.strip() and identity.isprintable())
    partition = "Test-Sender-groups-" + expected.account_alias
    groups = _inventory(responses, _BASE, partition)
    _require(len(groups) == 1 and groups[0][1] == expected.group_alias)
    group = _selected_point(responses, _GROUP_POINT, partition, groups[0])
    # Validate the private receiving address using the existing deployed-shape
    # grammar, not provider membership or an independently approved policy.
    result = BindingCandidate(expected.account_alias, linked[0][3],
                              hashlib.sha256(identity.encode("utf-8")).hexdigest(),
                              expected.group_alias, group[1][-1])
    catalog.binding(result.private_binding(), "TEST")
    return accounts, account, groups, group, result


def derive_candidate(expected, supplied):
    """Complete two matching independently supplied samples; no actual proof.

    The two observations are not an atomic native snapshot, and the expected
    historical names do not establish the underlying link or provider group.
    """
    try:
        _require(type(expected) is ExpectedHistoricalSelection
                 and _matches(_ALIAS, expected.account_alias)
                 and _matches(_ALIAS, expected.group_alias))
        responses = _Responses(supplied)
        first, second = _sample(expected, responses), _sample(expected, responses)
        _require(first == second and responses.position == len(responses.supplied))
        return first[-1]
    except (ValueError, TypeError, KeyError, OverflowError, UnicodeError, RecursionError):
        # Do not echo unknown JSON/header fields, response coordinates, hashes,
        # provider IDs or exception text.
        raise ValueError(_FAILURE) from None
