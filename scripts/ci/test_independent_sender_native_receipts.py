"""Invented response bytes; no real sender, account, native transport or custody."""
from dataclasses import FrozenInstanceError, asdict, replace
import hashlib
import json
import unittest
from unittest.mock import patch

import independent_sender_native_receipts as receipt
from independent_sender_evidence_contract import _ExpectedPolicyCoordinates, _Selection


_APP = ("/subscriptions/11111111-1111-4111-8111-111111111111/resourceGroups/rg-intelliman-test/"
        "providers/Microsoft.App/containerApps/intelliman-sender-test")
_NAME = "intelliman-sender-test--fictional-"
_PREFIX = "https://management.azure.com" + _APP + "/revisions?api-version=2025-07-01"


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _digest(role, fields):
    # Independent expected candidate serialization, not the implementation helper.
    canonical = json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    return _sha(b"intelliman-sender-native-candidate-v1\x00" + role.encode("ascii") + b"\x00" + canonical)


def _json(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _body(value):
    raw = value if type(value) is bytes else _json(value)
    return receipt._SuppliedBody(200, len(raw), _sha(raw), raw)


def _row(suffix, active=False):
    name = _NAME + suffix
    return {"name": name, "id": _APP + "/revisions/" + name,
            "type": "Microsoft.App/containerApps/revisions", "properties": {"active": active,
                "privateUnprojectedFixture": "fictional-model-body-not-for-output"}}


def _revision_ref(suffix):
    return _digest("revision-id", (_APP + "/revisions/" + _NAME + suffix).lower())


def _replica_route(suffix):
    # Independent fixed expected parent route, never a transport call.
    return _APP + "/revisions/" + _NAME + suffix + "/replicas?api-version=2025-07-01"


def _link(token, size=1):
    return _PREFIX + "&pageSize=" + str(size) + "&skipToken=" + token


def _inputs(*, one_page=False, three_pages=False):
    # Separate invented expectations, not extracted from native responses.
    suffixes = ("one", "two", "three") if three_pages else ("one", "two")
    selected = _revision_ref(suffixes[-1])
    selection = _Selection("TEST", "sender", "SourcePublicationV3", "1" * 40, "2" * 64,
                           "sha256:" + "3" * 64, _digest("app-id", _APP.lower()))
    policy = _ExpectedPolicyCoordinates("4" * 64, "5" * 64, "6" * 64)
    initial = _sha(_PREFIX.encode("ascii"))
    page_provenance = tuple(_sha(("fictional page provenance " + str(i)).encode("ascii"))
                           for i in range(1 if one_page else len(suffixes)))
    expected = tuple((_revision_ref(suffix), _sha(("https://management.azure.com" + _replica_route(suffix)).encode("ascii")),
                      _sha(("fictional replica provenance " + suffix).encode("ascii"))) for suffix in suffixes)
    context = receipt._Context(selection, policy, _APP, "7" * 64, initial, page_provenance, "8" * 64, "9" * 64,
                               selected, selected, expected)
    if one_page:
        pages = (receipt._RevisionPage(1, None, initial, page_provenance[0],
                                       _body({"value": [_row("one"), _row("two", True)]})),)
    else:
        pages = []
        incoming = None
        for i, suffix in enumerate(suffixes, start=1):
            last = i == len(suffixes)
            value = {"value": [_row(suffix, last)], "nextLink": None if last else _link("invented%2Bcursor" + str(i))}
            pages.append(receipt._RevisionPage(i, incoming, initial if i == 1 else incoming,
                                               page_provenance[i - 1], _body(value)))
            incoming = None if last else _sha(value["nextLink"].encode("ascii"))
        pages = tuple(pages)
    replicas = tuple(receipt._ReplicaCollection(parent, route, provenance, _body({"value": []}))
                     for parent, route, provenance in expected)
    return context, pages, replicas


def _page_value(page, value):
    return replace(page, body=_body(value))


def _replica_value(replica, value):
    return replace(replica, body=_body(value))


class IndependentSenderNativeReceiptTests(unittest.TestCase):
    def refuse(self, context=None, pages=None, replicas=None):
        c, p, r = _inputs()
        with self.assertRaisesRegex(ValueError, "receipt candidate is malformed or mismatched") as error:
            receipt._assemble(c if context is None else context, p if pages is None else pages, r if replicas is None else replicas)
        self.assertEqual(str(error.exception), receipt._FAILURE)

    def assert_unqualified(self, assembly):
        self.assertFalse(assembly.actual_provenance_verified)
        self.assertFalse(assembly.actual_completeness_verified)
        self.assertFalse(assembly.actual_currentness_verified)
        self.assertFalse(assembly.actual_continuity_verified)
        self.assertFalse(assembly.authority_verified)
        self.assertFalse(hasattr(assembly, "__dict__"))
        self.assertFalse(hasattr(assembly, "finish"))

    def test_exact_ordered_raw_receipts_derive_distinct_parent_bound_identity(self):
        c, p, r = _inputs()
        got = receipt._assemble(c, p, r)
        context_sha = _digest("context", [asdict(c.selection), asdict(c.expected_policy), "2025-07-01",
                             c.observation_identity_sha256, c.initial_request_route_sha256,
                             c.expected_page_provenance, c.desired_reference_sha256, c.active_point_reference_sha256,
                             c.selected_revision_identity_sha256, c.active_point_revision_identity_sha256,
                             c.expected_replica_requests])
        self.assertEqual(got.context_sha256, context_sha)
        ids = [_revision_ref("one"), _revision_ref("two")]
        outgoing = _sha(_link("invented%2Bcursor1").encode("ascii"))
        expected_pages = [_digest("revision-page", [context_sha, 1, None, c.initial_request_route_sha256,
                            c.expected_page_provenance[0], outgoing, _sha(p[0].body.raw), len(p[0].body.raw), ids[:1]]),
                          _digest("revision-page", [context_sha, 2, outgoing, outgoing, c.expected_page_provenance[1], None,
                            _sha(p[1].body.raw), len(p[1].body.raw), ids[1:]])]
        expected_replicas = [_digest("empty-replica-collection", [context_sha, parent, route, provenance,
                            _sha(b'{"value":[]}'), len(b'{"value":[]}')])
                            for parent, route, provenance in c.expected_replica_requests]
        self.assertEqual([x.receipt_sha256 for x in got.revision_pages], expected_pages)
        self.assertEqual([x.receipt_sha256 for x in got.replica_receipts], expected_replicas)
        self.assertEqual(got.inventory_candidate_sha256, _digest("inventory", [context_sha, ids, ids[1],
                                                             expected_pages + expected_replicas]))
        self.assertEqual(got.revision_pages[0].continuation_sha256, outgoing)
        self.assertEqual(got.revision_pages[1].request_route_sha256, outgoing)
        self.assertEqual(got.revision_pages[1].request_provenance_sha256, c.expected_page_provenance[1])
        self.assertNotEqual(got.revision_pages[1].request_route_sha256, got.revision_pages[1].request_provenance_sha256)
        self.assertIsNone(got.revision_pages[-1].continuation_sha256)
        self.assertEqual(got.selected_revision_identity_sha256, ids[1])
        self.assertEqual(got.replica_receipts[0].body_sha256, got.replica_receipts[1].body_sha256)
        self.assertNotEqual(got.replica_receipts[0].receipt_sha256, got.replica_receipts[1].receipt_sha256)
        self.assert_unqualified(got)
        public = repr(asdict(got))
        for private in (_APP, _NAME, "invented%2Bcursor", "fictional-model-body-not-for-output", '{"value":[]}'):
            self.assertNotIn(private, public)
        with self.assertRaises(FrozenInstanceError):
            got.revision_pages[0].ordinal = 2
        with self.assertRaises(FrozenInstanceError):
            got.inventory_candidate_sha256 = "0" * 64
        self.assertEqual(receipt._assemble(c, p, r), got)

    def test_single_page_and_byte_formatting_never_rewrite_original_identity(self):
        c, p, r = _inputs(one_page=True)
        got = receipt._assemble(c, p, r)
        self.assertEqual(len(got.revision_pages), 1)
        changed_page = _page_value(p[0], p[0].body.raw + b" \n")
        changed = receipt._assemble(c, (changed_page,), r)
        self.assertNotEqual(changed.revision_pages[0].body_sha256, got.revision_pages[0].body_sha256)
        self.assertNotEqual(changed.inventory_candidate_sha256, got.inventory_candidate_sha256)
        self.assertEqual(changed.revision_pages[0].body_length, len(p[0].body.raw) + 2)
        self.assert_unqualified(changed)
        other = receipt._assemble(replace(c, observation_identity_sha256="a" * 64), p, r)
        self.assertNotEqual(other.inventory_candidate_sha256, got.inventory_candidate_sha256)
        self.assert_unqualified(other)
        other_policy = receipt._assemble(replace(c, expected_policy=replace(c.expected_policy,
                                            approved_custody_reference_sha256="b" * 64)), p, r)
        self.assertNotEqual(other_policy.inventory_candidate_sha256, got.inventory_candidate_sha256)
        self.assert_unqualified(other_policy)
        # Matching another opaque provenance declaration does not alter the
        # fixed route, nor promote it to origin/currentness/authority.
        altered = "b" * 64
        changed_provenance = receipt._assemble(replace(c, expected_page_provenance=(altered,)),
                          (replace(p[0], request_provenance_sha256=altered),), r)
        self.assertNotEqual(changed_provenance.inventory_candidate_sha256, got.inventory_candidate_sha256)
        self.assertEqual(changed_provenance.revision_pages[0].request_route_sha256, got.revision_pages[0].request_route_sha256)
        self.assert_unqualified(changed_provenance)

    def test_independently_expected_scope_request_and_point_mismatches_refuse(self):
        c, p, r = _inputs()
        for delta in (dict(app_id=_APP.replace("1111-1111", "2222-1111", 1)),
                      dict(selection=replace(c.selection, environment="PROD")),
                      dict(selection=replace(c.selection, role="monitor")),
                      dict(selection=replace(c.selection, resource_identity_sha256="a" * 64)),
                      dict(expected_policy=replace(c.expected_policy, binding_reference_sha256="invalid")),
                      dict(active_point_revision_identity_sha256=_revision_ref("one")),
                      dict(selected_revision_identity_sha256=_revision_ref("one"), active_point_revision_identity_sha256=_revision_ref("one")),
                      dict(desired_reference_sha256=c.active_point_reference_sha256),
                      dict(initial_request_route_sha256="a" * 64),
                      dict(expected_page_provenance=c.expected_page_provenance[:1]),
                      dict(expected_page_provenance=(c.expected_page_provenance[0], c.expected_page_provenance[0])),
                      dict(expected_replica_requests=c.expected_replica_requests[:1]),
                      dict(expected_replica_requests=(c.expected_replica_requests[0], c.expected_replica_requests[0])),
                      dict(expected_replica_requests=(c.expected_replica_requests[0],
                           (*c.expected_replica_requests[1][:2], "a" * 64)))):
            with self.subTest(delta=delta):
                self.refuse(context=replace(c, **delta))
        for bad in (replace(p[0], ordinal=True), replace(p[0], ordinal=2),
                    replace(p[0], predecessor_sha256="a" * 64), replace(p[0], request_route_sha256="a" * 64),
                    replace(p[0], request_provenance_sha256="a" * 64)):
            self.refuse(pages=(bad, p[1]))
        for bad in (replace(p[1], ordinal=1), replace(p[1], predecessor_sha256=None),
                    replace(p[1], request_route_sha256="a" * 64), replace(p[1], predecessor_sha256="a" * 64),
                    replace(p[1], request_provenance_sha256="a" * 64)):
            self.refuse(pages=(p[0], bad))
        self.refuse(pages=p[::-1]); self.refuse(pages=p[:1]); self.refuse(pages=(p[0], p[1], p[1]))

    def test_jointly_repinned_wrong_first_and_parent_route_are_not_provenance(self):
        c, p, r = _inputs()
        # Change both independent expected and supplied route digests. A
        # caller cannot select a filtered or foreign first request this way.
        for wrong in (_PREFIX + "&$filter=fictional", _PREFIX.replace("sender-test", "monitor-test"),
                      _PREFIX.replace("2025-07-01", "2026-01-01"), _PREFIX.replace("management.azure.com", "foreign.invalid")):
            digest = _sha(wrong.encode("ascii"))
            self.refuse(context=replace(c, initial_request_route_sha256=digest),
                        pages=(replace(p[0], request_route_sha256=digest), p[1]), replicas=r)
        route = c.initial_request_route_sha256
        self.refuse(context=replace(c, expected_page_provenance=(route, c.expected_page_provenance[1])),
                    pages=(replace(p[0], request_provenance_sha256=route), p[1]), replicas=r)
        parent, _, provenance = c.expected_replica_requests[1]
        path = "https://management.azure.com" + _replica_route("two")
        for wrong in (path.replace(_NAME + "two", _NAME + "foreign"), path + "&$filter=fictional",
                      path.replace("sender-test", "monitor-test"), path.replace("2025-07-01", "2026-01-01"),
                      path.replace("management.azure.com", "foreign.invalid")):
            digest = _sha(wrong.encode("ascii"))
            expected = (c.expected_replica_requests[0], (parent, digest, provenance))
            self.refuse(context=replace(c, expected_replica_requests=expected), pages=p,
                        replicas=(r[0], replace(r[1], request_route_sha256=digest)))

    def test_revision_envelope_pagination_and_row_contradictions_refuse_with_new_raw_pins(self):
        _, p, _ = _inputs()
        first = json.loads(p[0].body.raw)
        for value in ({"value": []}, {"Value": first["value"], "nextLink": first["nextLink"]},
                      {**first, "error": None}, {**first, "nextLink": None}, {**first, "nextLink": False},
                      {**first, "nextLink": ""}, {**first, "nextLink": _link("x").replace("2025-07-01", "2026-01-01")},
                      {**first, "nextLink": _link("x").replace("sender-test", "monitor-test")},
                      {**first, "nextLink": _link("x").replace("management.azure.com", "foreign.invalid")},
                      {**first, "nextLink": _link("x") + "&$filter=fictional"},
                      {**first, "nextLink": _link("x").replace("Microsoft.App", "microsoft.app")}):
            # Rebind the successor to the changed continuation identity where
            # representable. Scope/format failures must not rely on stale pins.
            successor = p[1]
            if type(value.get("nextLink")) is str and value["nextLink"]:
                digest = _sha(value["nextLink"].encode("ascii"))
                successor = replace(successor, predecessor_sha256=digest, request_route_sha256=digest)
            self.refuse(pages=(_page_value(p[0], value), successor))
        second = json.loads(p[1].body.raw)
        for row in ({**_row("two", True), "id": _APP + "/revisions/foreign"},
                    {**_row("two", True), "name": "intelliman-monitor-test--foreign"},
                    {**_row("two", True), "type": "Microsoft.App/other"},
                    {**_row("two", True), "error": None}, {**_row("two", True), "ID": _row("two", True)["id"]},
                    {**_row("two", True), "properties": {"active": True, "Active": False}},
                    {**_row("two", True), "properties": {"active": 1}},
                    {**_row("two", True), "properties": {"active": True, "error": "fictional"}},
                    {**_row("one", True), "id": _row("one")["id"].upper()}, _row("two", False)):
            self.refuse(pages=(p[0], _page_value(p[1], {**second, "value": [row]})))
        self.refuse(pages=(_page_value(p[0], {**first, "value": [_row("one", True)]}), p[1]))
        self.refuse(pages=(p[0], _page_value(p[1], {**second, "nextLink": _link("unexpected-final")})))

    def test_recognized_row_and_properties_metadata_conflict_and_case_alias_refuse(self):
        c, p, r = _inputs()
        for nested in (False, True):
            for name, value in (("error", None), ("errors", [{}]), ("errors", False), ("truncated", True),
                                ("truncated", 0), ("success", False), ("success", 1), ("Error", None),
                                ("Errors", []), ("Truncated", False), ("Success", True)):
                row = _row("two", True)
                metadata = row["properties"] if nested else row
                metadata[name] = value
                with self.subTest(nested=nested, field=name, value=value):
                    self.refuse(context=c, pages=(p[0], _page_value(p[1], {"value": [row], "nextLink": None})), replicas=r)
            row = _row("two", True)
            metadata = row["properties"] if nested else row
            metadata.update(errors=[], truncated=False, success=True, unrelatedFixture="unprojected")
            good = receipt._assemble(c, (p[0], _page_value(p[1], {"value": [row], "nextLink": None})), r)
            self.assert_unqualified(good)
            metadata["Errors"] = []
            self.refuse(context=c, pages=(p[0], _page_value(p[1], {"value": [row], "nextLink": None})), replicas=r)

    def test_cursor_loop_and_page_size_change_refused_even_with_exact_relinked_bytes(self):
        c, p, r = _inputs(three_pages=True)
        first_link = _link("same+cursor")
        second_link = _link("same%2Bcursor")
        first_sha, second_sha = _sha(first_link.encode("ascii")), _sha(second_link.encode("ascii"))
        first = _page_value(p[0], {"value": [_row("one")], "nextLink": first_link})
        second = _page_value(replace(p[1], predecessor_sha256=first_sha, request_route_sha256=first_sha),
                             {"value": [_row("two")], "nextLink": second_link})
        last = replace(p[2], predecessor_sha256=second_sha, request_route_sha256=second_sha)
        self.refuse(context=c, pages=(first, second, last), replicas=r)
        second_link = _link("other-cursor", 2)
        second_sha = _sha(second_link.encode("ascii"))
        second = _page_value(second, {"value": [_row("two")], "nextLink": second_link})
        last = replace(last, predecessor_sha256=second_sha, request_route_sha256=second_sha)
        self.refuse(context=c, pages=(first, second, last), replicas=r)

    def test_exact_each_explicit_empty_replica_parent_required(self):
        _, _, r = _inputs()
        for bad in (r[:1], r[::-1], (r[0], r[0]), (r[0], r[1], r[1]),
                    (r[0], replace(r[1], parent_revision_identity_sha256="a" * 64)),
                    (r[0], replace(r[1], request_route_sha256=r[0].request_route_sha256)),
                    (r[0], replace(r[1], request_provenance_sha256=r[0].request_provenance_sha256))):
            self.refuse(replicas=bad)
        for value in ({}, {"value": None}, {"value": [{}]}, {"value": [], "nextLink": None},
                      {"value": [], "error": None}, {"Value": []}, {"value": [], "unexpected": True}):
            self.refuse(replicas=(r[0], _replica_value(r[1], value)))

    def test_strict_original_body_pins_utf8_json_and_bounded_input_before_parsing(self):
        c, p, r = _inputs()
        for bad in (replace(p[0].body, status=201), replace(p[0].body, status=True),
                    replace(p[0].body, length=p[0].body.length + 1), replace(p[0].body, sha256="a" * 64),
                    replace(p[0].body, raw=bytearray(p[0].body.raw))):
            self.refuse(pages=(replace(p[0], body=bad), p[1]))
        valid = p[1].body.raw
        row = _json(_row("two", True))
        # Keep the selected row itself valid. Repinning a duplicate or invalid
        # scalar in an opaque sibling must not become a valid raw receipt.
        def sibling(value):
            return b'{"value":[' + row[:-1] + b',"unknownFixture":' + value + b'}],"nextLink":null}'
        for raw in (b'{"value":[' + row + b'],"value":[' + row + b'],"nextLink":null}',
                    b'{"value":[' + row + b'],"\\u0076alue":[' + row + b'],"nextLink":null}',
                    valid + b'\xff', sibling(b'NaN'), sibling(b'1e999999'), sibling(b'"\\ud800"'),
                    valid + b' ' * receipt._MAX_BODY_BYTES,
                    sibling(b'[' * (receipt._MAX_DEPTH + 1) + b'0' + b']' * (receipt._MAX_DEPTH + 1)),
                    sibling(b'"' + b'a' * (receipt._MAX_STRING + 2) + b'"'),
                    sibling(b'1' * (receipt._MAX_LITERAL + 1))):
            self.refuse(pages=(p[0], _page_value(p[1], raw)))
        self.refuse(pages=(p[0],) * (receipt._MAX_PAGES + 1))
        self.refuse(replicas=(r[0],) * (receipt._MAX_REVISIONS + 1))
        size = sum(x.body.length for x in p + r)
        with patch.object(receipt, "_MAX_TOTAL_BYTES", size - 1), patch.object(receipt, "_parse", side_effect=AssertionError("parsed over budget")):
            self.refuse(context=c, pages=p, replicas=r)
        with patch.object(receipt, "_MAX_NODES", 10), patch.object(receipt, "_parse", side_effect=AssertionError("parsed over budget")):
            self.refuse(context=c, pages=p, replicas=r)


if __name__ == "__main__":
    unittest.main()
