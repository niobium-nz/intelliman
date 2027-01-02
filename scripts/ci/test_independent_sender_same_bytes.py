"""Invented same-byte integration; independent expected digests, no native access."""
from copy import deepcopy
from dataclasses import FrozenInstanceError, asdict, replace
import hashlib
import json
import unittest
from unittest.mock import patch

import independent_sender_same_bytes as receipt
import independent_sender_evidence_contract as declaration
import independent_sender_native_receipts as native
import independent_sender_policy_receipts as policy
import independent_sender_singleton_receipts as singleton
from test_independent_sender_native import synthetic
from test_prepared_sender_standby import CLIENT, IMAGE, WORKER


_API = "2025-07-01"
_HOST = "https://management.azure.com"


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _digest(domain, role, fields):
    canonical = json.dumps(fields, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return _sha(domain.encode("ascii") + b"\0" + role.encode("ascii") + b"\0" + canonical)


def _nd(role, fields):
    return _digest("intelliman-sender-native-candidate-v1", role, fields)


def _pd(role, fields):
    return _digest("intelliman-sender-policy-candidate-v1", role, fields)


def _json(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode("ascii")


def _pin(raw):
    return policy._RawPin(len(raw), _sha(raw))


def _body(raw):
    return native._SuppliedBody(200, len(raw), _sha(raw), raw)


def _route(app, suffix=""):
    return _sha((_HOST + app + suffix + "?api-version=" + _API).encode("ascii"))


def _fixture(*, retained=False, active_template=False, one_page=False, alter=None,
             desired_suffix=b"", continuation_collision=False):
    # Existing invented complete model fixture, not a real account or host.
    # Add one independently named inactive Stopped row so both original page
    # order and variable selected-list-template observations are exercised.
    _, app, revisions, point, binding, routing = synthetic("TEST", retained)
    inactive = deepcopy(revisions[0])
    inactive["name"] += "-inactive"
    inactive["id"] += "-inactive"
    inactive["properties"]["active"] = False
    revisions.insert(0, inactive)
    if active_template:
        revisions[1]["properties"]["template"] = deepcopy(point["properties"]["template"])
    if alter is not None:
        alter(app, revisions, point, binding, routing)
    app_id = app["id"]
    selected_name = revisions[1]["name"]
    selection = declaration._Selection("TEST", "sender", "SourcePublicationV3", "1" * 40, "2" * 64,
                                      IMAGE.split("@", 1)[1], _nd("app-id", app_id.lower()))
    observation = "3" * 64
    b, p = _json(binding), _json(routing)
    policy_scope = [asdict(selection), observation]
    policy_revision = _pd("policy-revision", routing["revision"])
    binding_ref = _pd("binding-receipt", [policy_scope, _sha(b), len(b)])
    policy_ref = _pd("policy-receipt", [policy_scope, binding_ref, policy_revision, _sha(p), len(p)])
    approval = "4" * 64
    expected_policy = declaration._ExpectedPolicyCoordinates(binding_ref, policy_ref, approval)
    policy_context = policy._PolicyContext(selection, observation, _pin(b), _pin(p), policy_revision, expected_policy)
    custody = declaration._PolicyCustodyDeclaration(selection, binding_ref, policy_ref, approval)
    row_ids = tuple(_nd("revision-id", row["id"].lower()) for row in revisions)
    selected = row_ids[1]
    first = _route(app_id, "/revisions")
    link = _HOST + app_id + "/revisions?api-version=" + _API + "&pageSize=1&skipToken=fictional%2Bcursor"
    continued = _sha(link.encode("ascii"))
    page_provenance = tuple(_sha(f"fictional-page-origin-{i}".encode("ascii")) for i in range(1 if one_page else 2))
    replica_expected = tuple((identity, _route(app_id, "/revisions/" + row["name"] + "/replicas"),
                              _sha(f"fictional-replica-origin-{i}".encode("ascii")))
                             for i, (identity, row) in enumerate(zip(row_ids, revisions)))
    singleton_raw = (_json(app) + desired_suffix, _json(point))
    singleton_roles = ("desired-app", "selected-point")
    singleton_routes = (_route(app_id), _route(app_id, "/revisions/" + selected_name))
    singleton_provenances = (_sha(b"fictional-desired-origin") if not continuation_collision else continued,
                             _sha(b"fictional-point-origin"))
    singleton_expected = tuple(singleton._SingletonExpectation(role, route, provenance, 200, len(raw), _sha(raw))
                                for role, route, provenance, raw in zip(singleton_roles, singleton_routes,
                                                                       singleton_provenances, singleton_raw))
    singleton_supplied = tuple(singleton._SingletonBody(row.role, row.request_route_sha256,
                                    row.request_provenance_sha256, _body(raw))
                               for row, raw in zip(singleton_expected, singleton_raw))
    singleton_scope = [asdict(selection), asdict(expected_policy), _API, observation, selected]
    desired, selected_point = tuple(_nd(row.role + "-byte-receipt", [singleton_scope, row.request_route_sha256,
                          row.request_provenance_sha256, row.status, row.sha256, row.length]) for row in singleton_expected)
    context = native._Context(selection, expected_policy, app_id, observation, first, page_provenance,
                             desired, selected_point, selected, selected, replica_expected)
    context_sha = _nd("context", [asdict(selection), asdict(expected_policy), _API, observation,
                    first, page_provenance, desired, selected_point, selected, selected, replica_expected])
    if one_page:
        page_values, page_ids, incoming, outgoing = ([{"value": revisions}], [row_ids], [None], [None])
    else:
        page_values = [{"value": [revisions[0]], "nextLink": link}, {"value": [revisions[1]], "nextLink": None}]
        page_ids, incoming, outgoing = [row_ids[:1], row_ids[1:]], [None, continued], [continued, None]
    pages, page_receipts = [], []
    for ordinal, (value, ids, predecessor, continuation, provenance) in enumerate(
            zip(page_values, page_ids, incoming, outgoing, page_provenance), start=1):
        route = first if ordinal == 1 else predecessor
        raw = _json(value)
        pages.append(native._RevisionPage(ordinal, predecessor, route, provenance, _body(raw)))
        page_receipts.append(_nd("revision-page", [context_sha, ordinal, predecessor, route, provenance,
                             continuation, _sha(raw), len(raw), list(ids)]))
    empty = b'{"value":[]}'
    replicas = tuple(native._ReplicaCollection(parent, route, provenance, _body(empty))
                     for parent, route, provenance in replica_expected)
    replica_receipts = [_nd("empty-replica-collection", [context_sha, parent, route, provenance, _sha(empty), len(empty)])
                        for parent, route, provenance in replica_expected]
    inventory = _nd("inventory", [context_sha, list(row_ids), selected, page_receipts + replica_receipts])
    refs = tuple(declaration._NativeReferenceDeclaration(role, selection, observation, digest)
                 for role, digest in zip(("desired-app", "revision-inventory", "selected-point"),
                                         (desired, inventory, selected_point)))
    declared = declaration._NativeModelDeclaration(refs, row_ids, selected, selected)
    client, worker = CLIENT.encode("ascii"), WORKER.encode("utf-8")
    expected = receipt._CompositionExpectation(context, policy_context, declared, singleton_expected, _pin(client), _pin(worker))
    supplied = receipt._CompositionSources(custody, b, p, tuple(pages), replicas, singleton_supplied, client, worker)
    # Independently calculated final role-bound digest of this complete
    # candidate; no implementation helper or generated receipt used.
    categorical = {"suppliedSelectedSenderStoppedModelMatches": True, "suppliedReadyRevisionMatches": True,
        "suppliedRevisionReplicaCountsZero": True, "suppliedActiveListTemplateObserved": active_template,
        "suppliedInactiveStoppedStateCount": 1, "selectedSecretReferenceNamesMatch": True,
        "completeNativeInventoryVerified": False, "currentNativeStateVerified": False,
        "actualSecretValuesVerified": False, "actualSenderAuthorityVerified": False,
        "policyContinuityVerified": False, "installationAuthorized": False, "activationAuthorized": False}
    all_json = (b, p, *(item.body.raw for item in pages), *(item.body.raw for item in replicas), *singleton_raw)
    count, total = len(all_json), sum(map(len, all_json)) + len(client) + len(worker)
    policy_result = {"binding_reference_sha256": binding_ref, "policy_reference_sha256": policy_ref,
                      "binding_byte_length": len(b), "policy_byte_length": len(p)}
    singleton_result = {"desired_reference_sha256": desired, "active_point_reference_sha256": selected_point,
                         "desired_byte_length": len(singleton_raw[0]), "active_point_byte_length": len(singleton_raw[1])}
    digest = _nd("same-original-byte-composition", [context_sha, asdict(policy_context), asdict(declared),
                    asdict(expected.managed_client_pin), asdict(expected.worker_source_pin), policy_result,
                    singleton_result, inventory, categorical, count, total, len(row_ids)])
    return expected, supplied, (digest, count, total, len(row_ids))


class IndependentSenderSameByteTests(unittest.TestCase):
    def refuse(self, expected, supplied):
        try:
            receipt._compose(expected, supplied)
        except ValueError as error:
            self.assertEqual(str(error), receipt._FAILURE)
            self.assertIsNone(error.__cause__)
            self.assertIsNone(error.__context__)
        else:
            self.fail("Same-byte candidate should have refused")

    def assert_unqualified(self, got):
        for flag in ("actual_approval_verified", "actual_custody_verified", "actual_provenance_verified",
                     "actual_completeness_verified", "actual_currentness_verified", "actual_continuity_verified",
                     "authority_verified", "installation_authorized", "activation_authorized"):
            self.assertIs(getattr(got, flag), False)
        self.assertFalse(hasattr(got, "finish"))
        self.assertFalse(hasattr(got, "__dict__"))

    def test_exact_same_original_bytes_digests_and_existing_full_model_variants(self):
        for retained in (False, True):
            for template in (False, True):
                for one_page in (False, True):
                    with self.subTest(retained=retained, template=template, one_page=one_page):
                        e, s, expected_result = _fixture(retained=retained, active_template=template, one_page=one_page)
                        got = receipt._compose(e, s)
                        self.assertEqual((got.composition_sha256, got.json_body_count, got.total_byte_length, got.revision_count), expected_result)
                        self.assert_unqualified(got)
                        self.assertEqual(set(asdict(got)), {"composition_sha256", "json_body_count", "total_byte_length", "revision_count"})
                        for private in (CLIENT, WORKER, IMAGE, e.native_context.app_id, "owner-alias", "Page-A", "@g.us", "fictional%2Bcursor"):
                            self.assertNotIn(private, repr(got))
                        with self.assertRaises(FrozenInstanceError):
                            got.revision_count = 0
                        self.assertEqual(got, receipt._compose(e, s))

    def test_original_format_and_independently_expected_inventory_are_not_rebound(self):
        e, s, expected = _fixture()
        changed_e, changed_s, changed = _fixture(desired_suffix=b" \n")
        self.assertNotEqual(expected[0], changed[0])
        self.assertEqual(receipt._compose(changed_e, changed_s).composition_sha256, changed[0])
        self.refuse(e, changed_s)
        self.refuse(changed_e, s)
        d = e.native_declaration
        changed_ref = replace(d.references[1], reference_sha256="f" * 64)
        for bad in (replace(d, references=(d.references[0], changed_ref, d.references[2])),
                    replace(d, references=d.references[::-1]), replace(d, revision_identities=d.revision_identities[::-1]),
                    replace(d, selected_revision_identity=d.revision_identities[0]),
                    replace(d, active_point_revision_identity=d.revision_identities[0]),
                    replace(d, references=(d.references[0], d.references[1], replace(d.references[2], observation_identity_sha256="e" * 64)))):
            self.refuse(replace(e, native_declaration=bad), s)
        self.refuse(e, replace(s, revision_pages=s.revision_pages[::-1]))
        self.refuse(e, replace(s, replica_collections=s.replica_collections[::-1]))
        self.refuse(e, replace(s, singleton_bodies=s.singleton_bodies[::-1]))

    def test_consistent_individual_receipts_cannot_pass_detached_policy_or_wrong_model(self):
        def changed_policy(_app, _rows, _point, _binding, routing):
            routing["revision"] = "fictional-other-policy"
        def changed_destinations(_app, _rows, _point, _binding, routing):
            routing["routes"][0]["destinations"].reverse()
        def changed_point(_app, _rows, point, _binding, _routing):
            point["properties"]["template"]["containers"][0]["image"] = IMAGE[:-1] + "d"
        def running(_app, rows, _point, _binding, _routing):
            rows[0]["properties"]["runningState"] = "Running"
        def replica_counter(_app, rows, _point, _binding, _routing):
            rows[1]["properties"]["replicas"] = 1
        for change in (changed_policy, changed_destinations, changed_point, running, replica_counter):
            with self.subTest(change=change.__name__):
                e, s, _ = _fixture(alter=change)
                # All independent receipt predicates can agree even though
                # the unchanged full verifier must refuse those same bytes.
                self.assertFalse(policy._assemble(e.policy_context, s.custody, s.binding_bytes, s.policy_bytes).authority_verified)
                self.assertFalse(native._assemble(e.native_context, s.revision_pages, s.replica_collections).authority_verified)
                self.assertFalse(singleton._assemble(e.native_context, e.singleton_expectations, s.singleton_bodies).authority_verified)
                self.refuse(e, s)

    def test_full_actual_continuation_route_and_singleton_provenance_union(self):
        e, s, _ = _fixture(continuation_collision=True)
        # A continuation-derived request coordinate was not in the singleton
        # context's finite known-route set. Both isolated checks agree.
        self.assertFalse(native._assemble(e.native_context, s.revision_pages, s.replica_collections).authority_verified)
        self.assertFalse(singleton._assemble(e.native_context, e.singleton_expectations, s.singleton_bodies).authority_verified)
        self.assertEqual(s.revision_pages[1].request_route_sha256, e.singleton_expectations[0].request_provenance_sha256)
        self.refuse(e, s)

    def test_role_scope_and_separate_expected_client_worker_pins(self):
        e, s, _ = _fixture()
        self.refuse(replace(e, policy_context=replace(e.policy_context, observation_identity_sha256="a" * 64)), s)
        self.refuse(replace(e, policy_context=replace(e.policy_context, selection=replace(e.policy_context.selection, role="monitor"))), s)
        self.refuse(e, replace(s, custody=replace(s.custody, approved_custody_reference_sha256="a" * 64)))
        self.refuse(e, replace(s, managed_client_bytes=b"a" * 36))
        self.refuse(e, replace(s, worker_source_bytes=b"other fictional worker"))
        self.refuse(e, replace(s, binding_bytes=s.binding_bytes+b" "))
        self.refuse(e, replace(s, policy_bytes=s.policy_bytes+b" "))
        # A separate well-formed repin cannot be selected from the supplied
        # model; changing only the independent scalar still refuses it.
        for client in (b"99999999-2222-3333-4444-555555555555", b"AAAAAAAA-2222-3333-4444-555555555555",
                       b"00000000-0000-0000-0000-000000000000"):
            self.refuse(replace(e, managed_client_pin=_pin(client)), replace(s, managed_client_bytes=client))
        for worker in (b"other fictional worker", b"\xff", b"", b"x"*16385):
            self.refuse(replace(e, worker_source_pin=_pin(worker)), replace(s, worker_source_bytes=worker))

    def test_global_original_byte_and_lexical_bounds_precede_any_assembly(self):
        e, s, _ = _fixture()
        raw_json_count = len(s.binding_bytes)+len(s.policy_bytes)+sum(len(item.body.raw) for item in
                         s.revision_pages+s.replica_collections+s.singleton_bodies)
        # Lowered fixture joint limit: native JSON bodies still fit, joint
        # total fails only because the independently pinned scalars count.
        with patch.object(native, "_MAX_TOTAL_BYTES", raw_json_count), patch.object(policy, "_assemble") as a, \
             patch.object(native, "_assemble") as b, patch.object(singleton, "_assemble") as c:
            self.refuse(e, s)
            a.assert_not_called(); b.assert_not_called(); c.assert_not_called()
        def large(app, rows, _point, _binding, _routing):
            rows[0]["fictionalOpaque"] = [0] * 100000
            app["fictionalOpaque"] = [1] * 100000
        e, s, _ = _fixture(alter=large)
        with patch.object(policy, "_assemble") as a, patch.object(native, "_assemble") as b, patch.object(singleton, "_assemble") as c:
            self.refuse(e, s)
            a.assert_not_called(); b.assert_not_called(); c.assert_not_called()

    def test_complete_existing_model_categorical_result_must_be_exact_type_and_value(self):
        e, s, _ = _fixture(active_template=True)
        # Exercise the real unchanged model verifier, then verify its returned
        # categories are not independently fabricated or overclaimed by C.
        with patch.object(receipt.model, "verify_supplied_stopped", wraps=receipt.model.verify_supplied_stopped) as verify:
            receipt._compose(e, s)
            args = verify.call_args.args
            self.assertEqual(args[0], e.native_context.app_id.rsplit("Microsoft.App/containerApps/",1)[0])
            self.assertEqual(args[1], "TEST")
            self.assertEqual(args[2], json.loads(s.singleton_bodies[0].body.raw))
            self.assertEqual(args[3], [row for page in s.revision_pages for row in json.loads(page.body.raw)["value"]])
            self.assertEqual(args[4], json.loads(s.singleton_bodies[1].body.raw))
            self.assertEqual(args[5:9], (CLIENT,json.loads(s.binding_bytes),json.loads(s.policy_bytes),IMAGE))
            self.assertEqual(args[9], WORKER)
            real = receipt.model.verify_supplied_stopped(*args)
        for delta in ({"actualSenderAuthorityVerified": True}, {"activationAuthorized": 0},
                      {"suppliedInactiveStoppedStateCount": True}, {"suppliedActiveListTemplateObserved": False},
                      {"suppliedSelectedSenderStoppedModelMatches": 1}, {"unexpected": False}):
            with patch.object(receipt.model, "verify_supplied_stopped", return_value=dict(real, **delta)):
                self.refuse(e, s)
        with patch.object(receipt.model, "verify_supplied_stopped", return_value={k:v for k,v in real.items() if k!="installationAuthorized"}):
            self.refuse(e, s)

    def test_malformed_repin_never_leaks_original_parser_or_model_error(self):
        e, s, _ = _fixture()
        bad = replace(s.revision_pages[0], body=_body(b'{"fictional-private":"\xff"}'))
        self.refuse(e, replace(s, revision_pages=(bad,s.revision_pages[1])))
        with patch.object(receipt.model, "verify_supplied_stopped", side_effect=ValueError("fictional-private-model")):
            self.refuse(e, s)


if __name__ == "__main__":
    unittest.main()
