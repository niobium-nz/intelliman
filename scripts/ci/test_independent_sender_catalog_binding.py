"""Invented original Table envelopes; no real account, token, file or request."""
from dataclasses import FrozenInstanceError, replace
import hashlib
import json
import unittest
from urllib.parse import quote

import independent_sender_catalog_binding as binding
import catalog_worker_inputs as catalog

_ACCOUNT = "fictional-sending"
_GROUP = "fictional-recipient"
_SLOT = "im-" + "a" * 32
_IDENTITY = "invented-account-only@example.invalid"
_ADDRESS = "1234567890@g.us"
_STAMP = "2027-01-01T00:00:00.1234567Z"
_ETAG = 'W/"opaque-invented-etag"'
_ACCOUNT_PARTITION = "Test-Sender-accounts"
_GROUP_PARTITION = "Test-Sender-groups-" + _ACCOUNT
_ROOT = "/WhatsAppSenderOnboarding"
_BASE = "PartitionKey,RowKey,Timestamp"
_ACCOUNT_FIELDS = _BASE + ",RuntimeSlot,LinkState"
_EXPECTED = binding.ExpectedHistoricalSelection(_ACCOUNT, _GROUP)


def _account(alias=_ACCOUNT, slot=_SLOT, state="Linked", stamp=_STAMP):
    return {"PartitionKey": _ACCOUNT_PARTITION, "RowKey": alias, "Timestamp": stamp,
            "RuntimeSlot": slot, "LinkState": state}


def _group(alias=_GROUP, stamp=_STAMP):
    return {"PartitionKey": _GROUP_PARTITION, "RowKey": alias, "Timestamp": stamp}


def _query(partition, fields, partition_cursor=None, row_cursor=None):
    uri = (_ROOT + "()?$filter=PartitionKey%20eq%20%27" + partition + "%27"
           + "&$select=" + fields + "&$top=64")
    if partition_cursor is not None:
        uri += "&NextPartitionKey=" + quote(partition_cursor, safe="")
        if row_cursor is not None:
            uri += "&NextRowKey=" + quote(row_cursor, safe="")
    return uri


def _point(partition, alias, fields):
    return _ROOT + "(PartitionKey='" + partition + "',RowKey='" + alias + "')?$select=" + fields


def _response(path, body, n, *, headers=(), raw=None):
    if raw is None:
        raw = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return binding.SuppliedResponse(
        "intellimanstdtest.table.core.windows.net", "GET", path, 200,
        (("Content-Type", "application/json;odata=nometadata;streaming=true;charset=utf-8"),
         ("Content-Length", str(len(raw))), ("x-ms-version", "2019-02-02"),
         ("x-ms-request-id", "aaaaaaaa-bbbb-cccc-dddd-" + f"{n:012d}"), *headers), raw)


def _with_body(response, body):
    raw = json.dumps(body, separators=(",", ":")).encode()
    return _with_raw(response, raw)


def _with_raw(response, raw):
    headers = tuple((k, str(len(raw)) if k.lower() == "content-length" else v)
                    for k, v in response.headers)
    return replace(response, headers=headers, body=raw)


def _with_header(response, name, value):
    return replace(response, headers=tuple((k, v) for k, v in response.headers if k.lower() != name.lower())
                   + ((name, value),))


def _sample(n, paged=False):
    account = _account()
    cancelled = _account("fictional-cancelled", "im-" + "c" * 32, "Cancelled")
    group = _group()
    account_path = _query(_ACCOUNT_PARTITION, _ACCOUNT_FIELDS)
    group_path = _query(_GROUP_PARTITION, _BASE)
    point_account = _point(_ACCOUNT_PARTITION, _ACCOUNT, _ACCOUNT_FIELDS + ",VerifiedAccountId")
    point_group = _point(_GROUP_PARTITION, _GROUP, _BASE + ",GroupAddress")
    if paged:
        # Independent documented partition cursor only then nonempty paired
        # opaque cursor; one valid empty intermediate page.
        return (
            _response(account_path, {"value": [cancelled]}, n,
                      headers=(("x-ms-continuation-NextPartitionKey", "1!8!a+/?"),)),
            _response(_query(_ACCOUNT_PARTITION, _ACCOUNT_FIELDS, "1!8!a+/?"), {"value": []}, n+1,
                      headers=(("x-ms-continuation-NextPartitionKey", "opaque/second"),
                               ("x-ms-continuation-NextRowKey", "row+?&="))),
            _response(_query(_ACCOUNT_PARTITION, _ACCOUNT_FIELDS, "opaque/second", "row+?&="),
                      {"value": [account]}, n+2),
            _response(point_account, {**account, "VerifiedAccountId": _IDENTITY}, n+3,
                      headers=(("ETag", _ETAG),)),
            _response(group_path, {"value": []}, n+4,
                      headers=(("x-ms-continuation-NextPartitionKey", "group-next"),)),
            _response(_query(_GROUP_PARTITION, _BASE, "group-next"), {"value": [group]}, n+5),
            _response(point_group, {**group, "GroupAddress": _ADDRESS}, n+6,
                      headers=(("ETag", _ETAG),)))
    return (
        _response(account_path, {"value": [account, cancelled]}, n),
        _response(point_account, {**account, "VerifiedAccountId": _IDENTITY}, n+1,
                  headers=(("ETag", _ETAG),)),
        _response(group_path, {"value": [group]}, n+2),
        _response(point_group, {**group, "GroupAddress": _ADDRESS}, n+3,
                  headers=(("ETag", _ETAG),)))


def _package(paged=False):
    return _sample(1, paged) + _sample(100)


class CatalogBindingTests(unittest.TestCase):
    def reject(self, package, expected=_EXPECTED):
        with self.assertRaisesRegex(ValueError, "^Independent TEST sender catalog binding is unconfirmed\\.$") as thrown:
            binding.derive_candidate(expected, package)
        self.assertIsNone(thrown.exception.__cause__)

    def alter(self, index, replacement, package=None):
        supplied = list(_package() if package is None else package)
        supplied[index] = replacement(supplied[index])
        self.reject(tuple(supplied))

    def test_private_candidate_only_exact_original_projection(self):
        result = binding.derive_candidate(_EXPECTED, _package())
        expected = {"environment": "TEST", "accountAlias": _ACCOUNT, "slot": _SLOT,
                    "accountFingerprint": hashlib.sha256(_IDENTITY.encode("utf-8")).hexdigest(),
                    "destinationGroups": {_GROUP: _ADDRESS}}
        self.assertEqual(expected, result.private_binding())
        catalog.binding(result.private_binding(), "TEST")
        for key in ("actual_approval_verified", "actual_custody_verified", "actual_provenance_verified",
                    "actual_currentness_verified", "actual_provider_membership_verified",
                    "actual_continuity_verified", "authority_verified"):
            self.assertIs(getattr(result, key), False)
        for rendered in (repr(result), repr(_EXPECTED), repr(_package())):
            for private in (_ACCOUNT, _GROUP, _IDENTITY, _ADDRESS, _ETAG, expected["accountFingerprint"]):
                self.assertNotIn(private, rendered)
        with self.assertRaises(FrozenInstanceError):
            result._slot = "forbidden"
        result.private_binding()["destinationGroups"].clear()
        self.assertEqual(result.private_binding(), expected)

    def test_complete_paged_before_and_unpaged_after_are_same_observation(self):
        # Provider may page differently for the same rows. Sample equality is
        # exact projected row state/ETags, not provider cursor or request id.
        self.assertEqual(binding.derive_candidate(_EXPECTED, _package(True)),
                         binding.derive_candidate(_EXPECTED, _package()))
        self.assertIn("NextPartitionKey=1%218%21a%2B%2F%3F", _package(True)[1].path)
        self.assertIn("NextRowKey=row%2B%3F%26%3D", _package(True)[2].path)

    def test_historical_selection_independently_pinned(self):
        self.reject(_package(), replace(_EXPECTED, account_alias="different-owner"))
        self.reject(_package(), replace(_EXPECTED, group_alias="different-recipient"))
        self.reject(_package(), replace(_EXPECTED, group_alias="Fictional-recipient"))
        self.reject(_package(), {"account_alias": _ACCOUNT, "group_alias": _GROUP})

    def test_ambiguous_linked_pending_cancelled_never_selected(self):
        for row in (_account("other", "im-"+"b"*32),
                    _account("pending", "im-"+"b"*32, "Pending"),
                    _account("other", _SLOT, "Cancelled"),
                    _account("other", "im-"+"b"*32, "linked")):
            self.alter(0, lambda r: _with_body(r, {"value": [_account(), row]}))
        self.alter(0, lambda r: _with_body(r, {"value": [_account(state="Cancelled")]}))
        self.alter(0, lambda r: _with_body(r, {"value": [{**_account(), "VerifiedAccountId": _IDENTITY}]}))
        self.alter(0, lambda r: _with_body(r, {"value": [_account(), _account()]}))
        self.alter(0, lambda r: _with_body(r, {"value": [_account(), _account(_ACCOUNT.upper())]}))

    def test_exact_group_selection_and_scope(self):
        for rows in ([], [_group(), _group("other")], [_group("other")],
                     [_group(), _group(_GROUP.upper())], [{**_group(), "GroupAddress": _ADDRESS}],
                     [{**_group(), "PartitionKey": "Test-Reader-groups-fictional-sending"}]):
            self.alter(2, lambda r: _with_body(r, {"value": rows}))
        self.alter(2, lambda r: _with_body(r, {"value": [_group()], "odata.nextLink": "https://wrong.invalid"}))

    def test_point_exact_keys_state_fingerprint_and_group_schema(self):
        for extra in ({"RowKey": "other"}, {"RuntimeSlot": "im-"+"b"*32},
                      {"LinkState": "Pending"}, {"Timestamp": "2027-01-01T00:00:00.1234568Z"},
                      {"VerifiedAccountId": None}, {"VerifiedAccountId": ""}, {"VerifiedAccountId": "a\u0000b"},
                      {"VerifiedAccountId": "a"*2049}, {"PartitionKey": "Prod-Sender-accounts"}):
            self.alter(1, lambda r: _with_body(r, {**_account(), "VerifiedAccountId": _IDENTITY, **extra}))
        for extra in ({"GroupAddress": "wrong@example.invalid"}, {"GroupLabel": "unneeded label"},
                      {"Timestamp": "2027-01-01T00:00:00.1234568Z"}, {"RowKey": "other"}):
            self.alter(3, lambda r: _with_body(r, {**_group(), "GroupAddress": _ADDRESS, **extra}))

    def test_metadata_and_framing_fail_closed(self):
        for key, value in (("Content-Length", "0"), ("Content-Length", "0001"), ("Content-Length", "1"),
                           ("Transfer-Encoding", "chunked"), ("Content-Encoding", "gzip"),
                           ("Content-Range", "bytes 0-1/3"), ("Location", "https://wrong.invalid"),
                           ("Trailer", "x-ms-request-id"), ("x-ms-error-code", "AuthorizationFailure"),
                           ("www-authenticate", "Bearer"), ("Content-Type", "application/xml"),
                           ("Content-Type", "application/json;charset=latin1"),
                           ("Content-Type", "application/json;odata=fullmetadata"),
                           ("Content-Type", "application/json;charset=utf-8;CHARSET=utf-8"),
                           ("x-ms-version", "2020-01-01"), ("x-ms-request-id", "not-native"),
                           ("x-ms-request-id", "00000000-0000-0000-0000-000000000000"),
                           ("DataServiceVersion", "2.0"), ("x-ms-continuation-NextTableName", "wrong")):
            self.alter(0, lambda r: _with_header(r, key, value))
        self.alter(0, lambda r: replace(r, headers=r.headers+(("content-length", str(len(r.body))),)))
        self.alter(1, lambda r: replace(r, headers=tuple((k,v) for k,v in r.headers if k!="ETag")))
        self.alter(1, lambda r: _with_header(r, "ETag", "not-a-tag"))
        self.alter(1, lambda r: replace(r, headers=r.headers+(("etag", 'W/"other"'),)))
        self.alter(1, lambda r: _with_header(r, "X-MS-Request-ID", _package()[0].headers[3][1]))
        self.alter(0, lambda r: _with_header(r, "x-ms-request-id", "a\r\nsecret"))

    def test_exact_original_route_and_all_responses(self):
        for kwargs in ({"host": "intellimanstdprod.table.core.windows.net"}, {"method": "POST"},
                       {"path": _package()[0].path.replace("WhatsAppSender", "WhatsAppReader")},
                       {"path": _package()[0].path+"&untrusted=yes"}, {"status": 403},
                       {"status": 401}, {"status": 206}, {"status": True}):
            self.alter(0, lambda r: replace(r, **kwargs))
        self.reject(_package()[:-1])
        self.reject(_package()+(_package()[-1],))
        self.reject(list(_package()))

    def test_continuation_missing_loop_and_mismatch(self):
        original = _package(True)
        for header in ("", "null", "bad\tvalue"):
            self.alter(0, lambda r: _with_header(r, "x-ms-continuation-NextPartitionKey", header), original)
        self.alter(0, lambda r: replace(r, headers=tuple((k,v) for k,v in r.headers
                                                       if k != "x-ms-continuation-NextPartitionKey")
                                       + (("x-ms-continuation-NextRowKey", "row-only"),)), original)
        self.alter(1, lambda r: replace(r, path=r.path.replace("%2B", "+")), original)
        self.alter(1, lambda r: replace(r, headers=tuple((k,v) for k,v in r.headers
                                                       if not k.startswith("x-ms-continuation"))
                                       + (("x-ms-continuation-NextPartitionKey", "1!8!a+/?"),)), original)
        self.alter(1, lambda r: _with_body(r, {"value": [_account("fictional-cancelled", "im-"+"c"*32, "Cancelled")]}), original)
        self.alter(0, lambda r: replace(r, headers=tuple((k,v) for k,v in r.headers
                                                       if not k.startswith("x-ms-continuation"))), original)
        self.alter(1, lambda r: _with_header(r, "x-ms-continuation-NextPartitionKey", "x"*1025), original)

    def test_page_and_full_inventory_limits(self):
        def paged_accounts(total, n, pages=None, force_continuation=False):
            rows = [_account("cancelled-" + str(i), "im-" + f"{i:032x}", "Cancelled")
                    for i in range(total-1)] + [_account()]
            batches = [rows[i:i+64] for i in range(0, len(rows), 64)] if pages is None else ([[]]*(pages-1) + [rows])
            before, previous = [], None
            for index, batch in enumerate(batches):
                cursor = "cursor-" + str(index)
                path = _query(_ACCOUNT_PARTITION, _ACCOUNT_FIELDS, previous)
                has_next = index+1 < len(batches) or force_continuation
                before.append(_response(path, {"value": batch}, n+index,
                                        headers=(("x-ms-continuation-NextPartitionKey",cursor),) if has_next else ()))
                previous = cursor
            return tuple(before) + _sample(n+30)[1:]
        valid = paged_accounts(512, 1) + paged_accounts(512, 100)
        self.assertEqual(binding.derive_candidate(_EXPECTED, valid).private_binding()["slot"], _SLOT)
        self.reject(paged_accounts(513, 1) + paged_accounts(513, 100))
        valid_pages = paged_accounts(2, 1, pages=16)
        matching_after = paged_accounts(2, 100)
        self.assertEqual(binding.derive_candidate(_EXPECTED, valid_pages + matching_after).private_binding()["slot"], _SLOT)
        self.reject(paged_accounts(2, 1, pages=16, force_continuation=True)+matching_after)
        self.reject(paged_accounts(2, 1, pages=17)+matching_after)

    def test_strict_json_and_bounds(self):
        for raw in (b'{"value":[],"value":[]}', b'{"value":[],"Value":[]}',
                    b'{"value":[{"RowKey":"a","rowkey":"b"}]}', b'{"value":[NaN]}',
                    b'{"value":["\xff"]}', b'\xef\xbb\xbf{"value":[]}',
                    b'{' + b' '*binding.MAX_BODY, b'{"value":['+b'['*1000+b']'*1000+b']}'):
            self.alter(0, lambda r: _with_raw(r, raw))
        self.alter(0, lambda r: _with_body(r, {"value":[_account(str(i), "im-"+f"{i:032x}", "Cancelled")
                                                     for i in range(65)]}))
        self.alter(0, lambda r: _with_header(r, "x-extra", "x"*4097))

    def test_bracket_preserves_exact_versions_and_identity(self):
        self.alter(5, lambda r: _with_header(r, "ETag", 'W/"new-version"'))
        self.alter(5, lambda r: _with_body(r, {**_account(), "VerifiedAccountId": "changed-fingerprint"}))
        self.alter(7, lambda r: _with_body(r, {**_group(), "GroupAddress": "987654321@g.us"}))
        self.alter(7, lambda r: _with_header(r, "ETag", 'W/"new-version"'))
        self.alter(4, lambda r: _with_body(r, {"value": [_account()]}))
        self.alter(6, lambda r: _with_body(r, {"value": [_group(), _group("late-alias")]}))
        # All later group checks agree semantically, but exact timestamp
        # precision drift must not be hidden by datetime normalization.
        raw = list(_package())
        changed = _group(stamp="2027-01-01T00:00:00.1234568Z")
        raw[6] = _with_body(raw[6], {"value": [changed]})
        raw[7] = _with_body(raw[7], {**changed, "GroupAddress": _ADDRESS})
        self.reject(tuple(raw))

    def test_timestamp_invalid_and_non_native_ordinary_shape(self):
        for stamp in ("2027-02-30T00:00:00Z", "2027-01-01T00:00:00+00:00",
                      "2027-01-01T00:00:00.12345678Z", 0):
            self.alter(0, lambda r: _with_body(r, {"value": [_account(stamp=stamp)]}))


if __name__ == "__main__":
    unittest.main()
