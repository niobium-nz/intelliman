"""Invented desired/point bodies and independently written expected digest pins."""
from dataclasses import FrozenInstanceError, asdict, replace
import hashlib
import json
import unittest
from unittest.mock import patch

import independent_sender_singleton_receipts as receipt
from independent_sender_evidence_contract import _ExpectedPolicyCoordinates, _Selection
from independent_sender_native_receipts import _Context, _SuppliedBody


_APP = ("/subscriptions/11111111-1111-4111-8111-111111111111/resourceGroups/rg-intelliman-test/"
        "providers/Microsoft.App/containerApps/intelliman-sender-test")
_NAME = "intelliman-sender-test--fictional-selected"
_OTHER = "intelliman-sender-test--fictional-other"
_PREFIX = "https://management.azure.com"
_API = "?api-version=2025-07-01"
_ROLES = ("desired-app", "selected-point")


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _digest(role, fields):
    canonical = json.dumps(fields, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return _sha(b"intelliman-sender-native-candidate-v1\0" + role.encode("ascii") + b"\0" + canonical)


def _json(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode("ascii")


def _body(value):
    raw = value if type(value) is bytes else _json(value)
    return _SuppliedBody(200, len(raw), _sha(raw), raw)


def _route(path):
    return _sha((_PREFIX + path + _API).encode("ascii"))


def _refs(context, pins):
    scope = [asdict(context.selection), asdict(context.expected_policy), "2025-07-01",
             context.observation_identity_sha256, context.selected_revision_identity_sha256]
    return tuple(_digest(role + "-byte-receipt", [scope, pin.request_route_sha256,
                         pin.request_provenance_sha256, pin.status, pin.sha256, pin.length])
                 for role, pin in zip(_ROLES, pins))


def _repin_refs(context, pins):
    desired, point = _refs(context, pins)
    return replace(context, desired_reference_sha256=desired, active_point_reference_sha256=point)


def _fixture(*, app_id=_APP, name=_NAME):
    selection = _Selection("TEST", "sender", "SourcePublicationV3", "1" * 40, "2" * 64,
                           "sha256:" + "3" * 64, _digest("app-id", app_id.lower()))
    policy = _ExpectedPolicyCoordinates("4" * 64, "5" * 64, "6" * 64)
    selected = _digest("revision-id", (app_id + "/revisions/" + name).lower())
    initial = _route(app_id + "/revisions")
    page_prov = (_sha(b"fictional list provenance"),)
    replica_refs = ((selected, _route(app_id + "/revisions/" + name + "/replicas"),
                     _sha(b"fictional replica provenance")),)
    context = _Context(selection, policy, app_id, "7" * 64, initial, page_prov, "8" * 64,
                       "9" * 64, selected, selected, replica_refs)
    desired = {"id": app_id, "name": "intelliman-sender-test", "type": "Microsoft.App/containerApps",
               "properties": {"latestRevisionName": name, "latestReadyRevisionName": name,
                              "privateOpaqueFixture": "fictional-app-value-not-for-output"}}
    point = {"id": app_id + "/revisions/" + name, "name": name,
             "type": "Microsoft.App/containerApps/revisions", "properties": {"active": True,
                    "privateOpaqueFixture": "fictional-point-value-not-for-output"}}
    bodies = (_body(desired), _body(point))
    routes = (_route(app_id), _route(app_id + "/revisions/" + name))
    provenance = (_sha(b"fictional desired provenance"), _sha(b"fictional point provenance"))
    pins = tuple(receipt._SingletonExpectation(role, route, origin, body.status, body.length, body.sha256)
                 for role, route, origin, body in zip(_ROLES, routes, provenance, bodies))
    supplied = tuple(receipt._SingletonBody(role, route, origin, body)
                     for role, route, origin, body in zip(_ROLES, routes, provenance, bodies))
    return _repin_refs(context, pins), pins, supplied


def _repin_body(c, pins, supplied, index, value):
    body = _body(value)
    pins = tuple(replace(p, status=body.status, length=body.length, sha256=body.sha256) if i == index else p
                 for i, p in enumerate(pins))
    supplied = tuple(replace(p, body=body) if i == index else p for i, p in enumerate(supplied))
    return _repin_refs(c, pins), pins, supplied


def _repin_request(c, pins, supplied, index, **change):
    pins = tuple(replace(p, **change) if i == index else p for i, p in enumerate(pins))
    supplied = tuple(replace(p, **change) if i == index else p for i, p in enumerate(supplied))
    return _repin_refs(c, pins), pins, supplied


class IndependentSenderSingletonReceiptTests(unittest.TestCase):
    def refuse(self, c, pins, supplied):
        try:
            receipt._assemble(c, pins, supplied)
        except ValueError as error:
            self.assertEqual(str(error), receipt._FAILURE)
            self.assertIsNone(error.__cause__)
            self.assertIsNone(error.__context__)
        else:
            self.fail("Expected an unqualified singleton refusal")

    def assert_unqualified(self, result):
        self.assertFalse(result.actual_provenance_verified)
        self.assertFalse(result.actual_completeness_verified)
        self.assertFalse(result.actual_currentness_verified)
        self.assertFalse(result.actual_continuity_verified)
        self.assertFalse(result.authority_verified)
        self.assertFalse(hasattr(result, "__dict__"))
        self.assertFalse(hasattr(result, "finish"))

    def test_independent_original_byte_pins_exact_scope_and_frozen_digest_output(self):
        c, pins, supplied = _fixture()
        got = receipt._assemble(c, pins, supplied)
        self.assertEqual((got.desired_reference_sha256, got.active_point_reference_sha256), _refs(c, pins))
        self.assertEqual((got.desired_byte_length, got.active_point_byte_length), tuple(len(s.body.raw) for s in supplied))
        self.assertEqual(set(asdict(got)), {"desired_reference_sha256", "active_point_reference_sha256",
                                           "desired_byte_length", "active_point_byte_length"})
        for private in (_APP, _NAME, _PREFIX, "fictional-app-value-not-for-output", "fictional-point-value-not-for-output",
                        pins[0].request_provenance_sha256, pins[1].request_provenance_sha256):
            self.assertNotIn(private, repr(got))
        with self.assertRaises(FrozenInstanceError):
            got.desired_byte_length = 0
        self.assertEqual(got, receipt._assemble(c, pins, supplied))
        self.assert_unqualified(got)
        # Each formatting change changes its own raw reference; the other
        # receipt is unchanged. No expected receipt is used in derivation.
        c2, p2, s2 = _repin_body(c, pins, supplied, 0, supplied[0].body.raw + b" \n")
        next_result = receipt._assemble(c2, p2, s2)
        self.assertNotEqual(next_result.desired_reference_sha256, got.desired_reference_sha256)
        self.assertEqual(next_result.active_point_reference_sha256, got.active_point_reference_sha256)
        self.assert_unqualified(next_result)
        self.refuse(c, p2, s2)

    def test_different_expected_scope_observation_selection_and_roles_refuse(self):
        c, p, s = _fixture()
        for bad in (replace(c, selection=replace(c.selection, environment="PROD")),
                    replace(c, selection=replace(c.selection, role="monitor")),
                    replace(c, selection=replace(c.selection, source_commit="a" * 40)),
                    replace(c, expected_policy=replace(c.expected_policy, policy_reference_sha256="a" * 64)),
                    replace(c, observation_identity_sha256="a" * 64),
                    replace(c, active_point_revision_identity_sha256="a" * 64),
                    replace(c, desired_reference_sha256="a" * 64),
                    replace(c, active_point_reference_sha256=c.desired_reference_sha256),
                    replace(c, selected_revision_identity_sha256="a" * 64, active_point_revision_identity_sha256="a" * 64)):
            self.refuse(bad, p, s)
        for bad_p, bad_s in ((p[::-1], s), (p, s[::-1]), (p[:1], s), (p, s + s[:1]),
                             ((replace(p[0], role="selected-point"), p[1]), s),
                             (p, (replace(s[0], role="selected-point"), s[1]))):
            self.refuse(c, bad_p, bad_s)
        # Repin the full selected identity to a different valid named revision;
        # the independent point's original name/identity must still refuse.
        different = _digest("revision-id", (_APP + "/revisions/" + _OTHER).lower())
        other = replace(c, selected_revision_identity_sha256=different, active_point_revision_identity_sha256=different)
        self.refuse(_repin_refs(other, p), p, s)

    def test_jointly_repinned_wrong_routes_and_provenance_collisions_refuse(self):
        c, p, s = _fixture()
        wrong = (_sha((_PREFIX + _APP + _API + "&filter=fictional").encode("ascii")),
                 _sha((_PREFIX + _APP + "?api-version=2024-03-01").encode("ascii")),
                 _route(_APP.replace("rg-intelliman-test", "rg-intelliman-prod")),
                 _route(_APP + "/revisions/" + _OTHER))
        for route in wrong[:3]:
            self.refuse(*_repin_request(c, p, s, 0, request_route_sha256=route))
        self.refuse(*_repin_request(c, p, s, 1, request_route_sha256=wrong[-1]))
        for provenance in (p[1].request_provenance_sha256, p[0].request_route_sha256,
                           p[1].request_route_sha256, c.initial_request_route_sha256,
                           c.expected_page_provenance[0], c.expected_replica_requests[0][1],
                           c.expected_replica_requests[0][2], p[0].sha256):
            self.refuse(*_repin_request(c, p, s, 0, request_provenance_sha256=provenance))
        # A changed independently declared nonconflicting opaque provenance is
        # only another candidate identity, never proof of real origin.
        c2, p2, s2 = _repin_request(c, p, s, 0, request_provenance_sha256="a" * 64)
        self.assert_unqualified(receipt._assemble(c2, p2, s2))
        self.refuse(c, p2, s2)

    def test_raw_expectation_and_supplied_status_length_hash_before_parse(self):
        c, p, s = _fixture()
        with patch.object(receipt, "_parse_raw") as parse:
            for bad in (replace(p[1], status=True), replace(p[1], status=201), replace(p[1], length=True),
                        replace(p[1], length=p[1].length + 1), replace(p[1], sha256="a" * 64),
                        replace(p[1], request_provenance_sha256="a" * 64)):
                self.refuse(c, (p[0], bad), s)
            for bad in (replace(s[1].body, status=True), replace(s[1].body, length=True),
                        replace(s[1].body, sha256="a" * 64), replace(s[1].body, raw=s[1].body.raw + b" "),
                        replace(s[1].body, raw=bytearray(s[1].body.raw))):
                self.refuse(c, p, (s[0], replace(s[1], body=bad)))
            self.refuse(*_repin_body(c, p, s, 1, b"[" * 33 + b"]" * 33))
            self.refuse(*_repin_body(c, p, s, 1, b" " * (512 * 1024 + 1)))
            # Each body fits its byte limit and individual token cap; their
            # union exceeds the shared cap before either is materialized.
            c2, p2, s2 = _repin_body(c, p, s, 0, b"[" + b"0," * 119999 + b"0]")
            self.refuse(*_repin_body(c2, p2, s2, 1, b"[" + b"1," * 119999 + b"1]"))
            parse.assert_not_called()

    def test_exact_desired_and_point_coordinates_even_when_wholly_repinned(self):
        c, p, s = _fixture()
        desired, point = (json.loads(x.body.raw) for x in s)
        for delta in ({"id": _APP + "/other"}, {"id": _APP.replace("1111-1111", "2222-1111", 1)},
                      {"name": "intelliman-monitor-test"}, {"name": "intelliman-sender-prod"},
                      {"type": "Microsoft.App/containerApps/revisions"}, {"id": None}, {"name": None}):
            self.refuse(*_repin_body(c, p, s, 0, dict(desired, **delta)))
        for field in ("id", "name", "properties"):
            self.refuse(*_repin_body(c, p, s, 0, {k: v for k, v in desired.items() if k != field}))
        for delta in ({"latestRevisionName": _OTHER, "latestReadyRevisionName": _OTHER},
                      {"latestReadyRevisionName": _OTHER}, {"latestRevisionName": None}):
            self.refuse(*_repin_body(c, p, s, 0, dict(desired, properties=dict(desired["properties"], **delta))))
        self.refuse(*_repin_body(c, p, s, 0, dict(desired, properties={"latestRevisionName": _NAME})))
        for delta in ({"id": _APP + "/revisions/" + _OTHER}, {"name": _OTHER}, {"type": "Microsoft.App/containerApps"},
                      {"properties": {"active": False}}, {"properties": {"active": 1}}, {"properties": {}}):
            self.refuse(*_repin_body(c, p, s, 1, dict(point, **delta)))
        # Genuine optional type omission and canonical case-insensitive ARM
        # coordinates agree with the existing supplied-model grammar. They
        # cannot establish actual response identity/provenance on their own.
        changed = {k: v for k, v in desired.items() if k != "type"}
        changed.update(id=_APP.upper(), name="INTELLIMAN-SENDER-TEST")
        c2, p2, s2 = _repin_body(c, p, s, 0, changed)
        self.assert_unqualified(receipt._assemble(c2, p2, s2))

    def test_recognized_contradictions_wrappers_case_aliases_and_opaque_fields(self):
        c, p, s = _fixture()
        for index, item in enumerate(s):
            value = json.loads(item.body.raw)
            for metadata in ({"error": None}, {"errors": ["fictional"]}, {"truncated": True}, {"success": False},
                             {"success": 1}, {"Errors": []}, {"ID": value["id"]}, {"Properties": {}},
                             {"value": []}, {"NextLink": None}, {"nextLink": None}):
                self.refuse(*_repin_body(c, p, s, index, dict(value, **metadata)))
            for metadata in ({"error": None}, {"errors": {}}, {"truncated": 0}, {"success": None}, {"Success": True},
                             {"Active" if index else "LatestRevisionName": _NAME}):
                self.refuse(*_repin_body(c, p, s, index, dict(value, properties=dict(value["properties"], **metadata))))
            opaque = dict(value, arbitraryNativeModelFixture={"nested": {"error": "not a recognized root field"}},
                          errors=[], truncated=False, success=True)
            self.assert_unqualified(receipt._assemble(*_repin_body(c, p, s, index, opaque)))

    def test_strict_json_rejects_raw_and_nested_ambiguity_without_chained_body(self):
        c, p, s = _fixture()
        for raw in (b'{"name":"fictional", "name":"shadow"}', b'{"x":NaN}', b'{"x":1e999}',
                    b'{"x":"\\ud800"}', b'{"x":"\xff"}', b'{"x":"fictional-private-truncated', b'{}{}',
                    b'{"x":{"same":1,"same":2}}', b'{"x":"' + b'a' * 16385 + b'"}', b'{"x":' + b'1' * 129 + b'}'):
            self.refuse(*_repin_body(c, p, s, 1, raw))

    def test_independent_declared_list_references_not_confused_with_singletons(self):
        c, p, s = _fixture()
        # Existing inventory's declarations and parser are unchanged. This
        # seam cannot claim cross-receipt continuation union or actual proof.
        for bad in (replace(c, initial_request_route_sha256=p[0].request_route_sha256),
                    replace(c, expected_page_provenance=(p[1].request_provenance_sha256,)),
                    replace(c, expected_replica_requests=((c.expected_replica_requests[0][0],
                            p[0].request_route_sha256, c.expected_replica_requests[0][2]),))):
            self.refuse(bad, p, s)
        changed = replace(c, expected_page_provenance=("b" * 64,))
        # Singleton refs intentionally exclude list declarations; their
        # original continuation-role union remains a future same-byte check.
        self.assertEqual(receipt._assemble(c, p, s), receipt._assemble(changed, p, s))


if __name__ == "__main__":
    unittest.main()
