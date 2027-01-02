"""Invented private-role bytes only. No operational source, account or issuer."""
from copy import deepcopy
from dataclasses import FrozenInstanceError, asdict, replace
import hashlib
import json
import unittest
from unittest.mock import patch

from independent_sender_evidence_contract import (_ExpectedPolicyCoordinates,
                                                   _PolicyCustodyDeclaration, _Selection)
import independent_sender_policy_receipts as receipt


_BINDING = {"environment": "TEST", "accountAlias": "fictional-sender",
            "slot": "im-" + "1" * 32, "accountFingerprint": "2" * 64,
            "destinationGroups": {"fictional-north": "111222333@g.us",
                                  "fictional-south": "444555666@g.us"}}
_POLICY = {"revision": "fictional-routing-1",
           "routes": [{"provider": "FacebookPage", "sourceId": "invented-page",
                       "destinations": ["fictional-north"]},
                      {"provider": "WhatsApp", "sourceId": "invented-reader",
                       "destinations": ["fictional-south", "fictional-north"]}],
           "retainedLegacy": None}
_SELECTION = _Selection("TEST", "sender", "SourcePublicationV3", "a" * 40, "b" * 64,
                       "sha256:" + "c" * 64, "d" * 64)
_OBSERVATION = "e" * 64
_APPROVAL = "f" * 64


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _json(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":")).encode("ascii")


def _digest(role, value):
    # Independent expectation calculation, not the assembler's helper.
    canonical = json.dumps(value, sort_keys=True, ensure_ascii=True,
                           separators=(",", ":")).encode("ascii")
    return _sha(b"intelliman-sender-policy-candidate-v1\x00" + role.encode("ascii") + b"\x00" + canonical)


def _pin(raw):
    return receipt._RawPin(len(raw), _sha(raw))


def _inputs(binding=None, policy=None, *, binding_bytes=None, policy_bytes=None,
            revision=None, selection=_SELECTION, observation=_OBSERVATION):
    binding = deepcopy(_BINDING if binding is None else binding)
    policy = deepcopy(_POLICY if policy is None else policy)
    b = _json(binding) if binding_bytes is None else binding_bytes
    p = _json(policy) if policy_bytes is None else policy_bytes
    scope = [asdict(selection), observation]
    revision_sha = _digest("policy-revision", policy["revision"] if revision is None else revision)
    binding_ref = _digest("binding-receipt", [scope, _sha(b), len(b)])
    policy_ref = _digest("policy-receipt", [scope, binding_ref, revision_sha, _sha(p), len(p)])
    expected = _ExpectedPolicyCoordinates(binding_ref, policy_ref, _APPROVAL)
    context = receipt._PolicyContext(selection, observation, _pin(b), _pin(p),
                                     revision_sha, expected)
    custody = _PolicyCustodyDeclaration(selection, binding_ref, policy_ref, _APPROVAL)
    return context, custody, b, p


class IndependentSenderPolicyReceiptTests(unittest.TestCase):
    def refuse(self, inputs):
        with self.assertRaises(ValueError) as caught:
            receipt._assemble(*inputs)
        error = caught.exception
        self.assertEqual(str(error), receipt._FAILURE)
        self.assertIsNone(error.__cause__)
        self.assertIsNone(error.__context__)

    def exact(self, inputs):
        context, custody, b, p = inputs
        got = receipt._assemble(*inputs)
        self.assertEqual(got.binding_reference_sha256, context.expected_policy.binding_reference_sha256)
        self.assertEqual(got.policy_reference_sha256, context.expected_policy.policy_reference_sha256)
        self.assertEqual((got.binding_byte_length, got.policy_byte_length), (len(b), len(p)))
        self.assertFalse(got.actual_approval_verified)
        self.assertFalse(got.actual_custody_verified)
        self.assertFalse(got.actual_currentness_verified)
        self.assertFalse(got.actual_continuity_verified)
        self.assertFalse(got.authority_verified)
        self.assertFalse(hasattr(got, "finish"))
        self.assertFalse(hasattr(got, "__dict__"))
        self.assertEqual(set(asdict(got)), {"binding_reference_sha256", "policy_reference_sha256",
                                           "binding_byte_length", "policy_byte_length"})
        for private in ("fictional-sender", "fictional-north", "invented-page",
                        "fictional-routing-1", "111222333@g.us", "im-" + "1" * 32):
            self.assertNotIn(private, repr(got))
        with self.assertRaises(FrozenInstanceError):
            got.binding_reference_sha256 = "0" * 64
        return got

    def test_exact_separate_receipts_and_false_actual_flags(self):
        inputs = _inputs()
        got = self.exact(inputs)
        self.assertNotEqual(got.binding_reference_sha256, got.policy_reference_sha256)

    def test_exact_original_bytes_not_reserialized(self):
        original = self.exact(_inputs())
        new_binding = _json(_BINDING) + b" \n"
        changed = self.exact(_inputs(binding_bytes=new_binding))
        self.assertNotEqual(changed.binding_reference_sha256, original.binding_reference_sha256)
        self.assertNotEqual(changed.policy_reference_sha256, original.policy_reference_sha256)
        changed_policy = self.exact(_inputs(policy_bytes=_json(_POLICY) + b"\n"))
        self.assertEqual(changed_policy.binding_reference_sha256, original.binding_reference_sha256)
        self.assertNotEqual(changed_policy.policy_reference_sha256, original.policy_reference_sha256)

    def test_both_independent_original_pins_before_any_parser(self):
        c, custody, b, p = _inputs()
        with patch.object(receipt, "_parse_raw") as parser:
            for changed in (replace(c, binding_pin=replace(c.binding_pin, sha256="0" * 64)),
                            replace(c, policy_pin=replace(c.policy_pin, length=len(p)+1)),
                            replace(c, binding_pin=replace(c.binding_pin, length=True)),
                            replace(c, policy_pin=replace(c.policy_pin, sha256="A" * 64))):
                self.refuse((changed, custody, b, p))
            self.refuse((c, custody, b+b" ", p))
            self.refuse((c, custody, b, bytearray(p)))
            parser.assert_not_called()

    def test_valid_scope_and_independent_pins_cannot_be_adopted_from_custody(self):
        c, custody, b, p = _inputs()
        for change in ({"environment": "PROD"}, {"role": "monitor"}, {"queue_contract": "legacy"},
                       {"source_commit": "1" * 40}, {"release_record_sha256": "2" * 64},
                       {"image_digest": "sha256:" + "3" * 64}, {"resource_identity_sha256": "4" * 64}):
            with self.subTest(change=change):
                selected = replace(c.selection, **change)
                # Self-consistent selected and supplied role, but original expected receipt refs fixed.
                self.refuse((replace(c, selection=selected), replace(custody, selection=selected), b, p))
        self.refuse((replace(c, observation_identity_sha256="9" * 64), custody, b, p))
        self.refuse((c, replace(custody, selection=replace(c.selection, role="monitor")), b, p))
        for key in ("binding_reference_sha256", "policy_reference_sha256", "approved_custody_reference_sha256"):
            with self.subTest(key=key):
                self.refuse((c, replace(custody, **{key: "0" * 64}), b, p))
        for key in ("binding_reference_sha256", "policy_reference_sha256"):
            # Changing expected and supplied strings together does not change the raw bytes.
            expected = replace(c.expected_policy, **{key: "0" * 64})
            self.refuse((replace(c, expected_policy=expected), replace(custody, **{key: "0" * 64}), b, p))
        self.refuse((replace(c, expected_policy=replace(c.expected_policy, approved_custody_reference_sha256="0" * 64)),
                     custody, b, p))

    def test_opaque_approval_is_distinct_but_not_interpreted(self):
        c, custody, b, p = _inputs()
        for wrong in (c.binding_pin.sha256, c.policy_pin.sha256, c.expected_policy_revision_sha256,
                      custody.binding_reference_sha256, custody.policy_reference_sha256):
            self.refuse((replace(c, expected_policy=replace(c.expected_policy, approved_custody_reference_sha256=wrong)),
                         replace(custody, approved_custody_reference_sha256=wrong), b, p))
        # No approval schema/issuer: a different independently declared opaque ref only aligns
        # bytes to those coordinates, never establishes an actual approval.
        changed = self.exact((replace(c, expected_policy=replace(c.expected_policy, approved_custody_reference_sha256="9" * 64)),
                              replace(custody, approved_custody_reference_sha256="9" * 64), b, p))
        self.assertEqual(changed.binding_reference_sha256, custody.binding_reference_sha256)

    def test_well_formed_replacements_and_revision_mismatch_refuse_even_with_new_raw_pins(self):
        c, custody, b, p = _inputs()
        swapped = deepcopy(_BINDING)
        swapped["accountAlias"] = "another-fictional-account"
        swapped_bytes = _json(swapped)
        self.refuse((replace(c, binding_pin=_pin(swapped_bytes)), custody, swapped_bytes, p))
        changed = deepcopy(_POLICY)
        changed["routes"][0]["destinations"] = ["fictional-south"]
        changed_bytes = _json(changed)
        self.refuse((replace(c, policy_pin=_pin(changed_bytes)), custody, b, changed_bytes))
        self.refuse(_inputs(revision="a-different-independently-declared-revision"))
        # New independent bindings legitimately create a different, still unqualified policy candidate.
        self.assertNotEqual(self.exact(_inputs(binding=swapped)).policy_reference_sha256,
                            custody.policy_reference_sha256)

    def test_existing_closed_binding_and_role_policy_grammar_preserved(self):
        for change in (lambda b: b.update(environment="PROD"),
                       lambda b: b.update(slot="fictional-slot"),
                       lambda b: b.update(accountFingerprint="not-a-hash"),
                       lambda b: b.update(monitorAccount="not-sender-owned"),
                       lambda b: b["destinationGroups"].update({"FICTIONAL-NORTH": "777888999@g.us"}),
                       lambda b: b["destinationGroups"].update({"bad__alias": "777888999@g.us"}),
                       lambda b: b["destinationGroups"].update({"duplicate": "111222333@g.us"})):
            b = deepcopy(_BINDING); change(b)
            with self.subTest(binding=b.keys()):
                self.refuse(_inputs(binding=b))
        for change in (lambda p: p["routes"][0].update(provider="Other"),
                       lambda p: p["routes"][0].update(destinations=["missing"]),
                       lambda p: p["routes"][0].update(destinations=["fictional-north","FICTIONAL-NORTH"]),
                       lambda p: p["routes"][0].update(sourceId="invalid__path"),
                       lambda p: p["routes"].append({"provider":"FacebookPage","sourceId":"INVENTED-PAGE",
                                                   "destinations":["fictional-north"]}),
                       lambda p: p.update(revision="has space"),
                       lambda p: p.update(monitorSources=[]),
                       lambda p: p.update(retainedLegacy={"routingRevision":"old", "accountAlias":"other",
                                                          "destinationGroups":{"legacy":"777888999@g.us"}})):
            p = deepcopy(_POLICY); change(p)
            with self.subTest(policy=p.keys()):
                self.refuse(_inputs(policy=p))
        p = deepcopy(_POLICY)
        p["retainedLegacy"] = {"routingRevision":"old", "accountAlias":_BINDING["accountAlias"],
                               "destinationGroups":{"legacy":"777888999@g.us"}}
        self.exact(_inputs(policy=p))

    def test_repinned_strict_original_json_and_bounds_with_no_raw_exception_chain(self):
        good = _json(_POLICY)
        for malformed in (b'{"revision":"fictional-routing-1","revision":"fictional-other","routes":[],"retainedLegacy":null}',
                          good.replace(b'"sourceId":',b'"sourceId":"duplicate","sourceId":',1),
                          good.replace(b'"routes":',b'"routes":NaN,"ignored":',1),
                          good.replace(b'"routes":',b'"routes":1e999,"ignored":',1),
                          good.replace(b'invented-page',b'raw-private-\xff'),
                          good.replace(b'invented-page',b'raw-private-\\ud800'),
                          good[:-1], b'[]', b'', b'{' + b' ' * 65536 + b'}'):
            with self.subTest(length=len(malformed)):
                self.refuse(_inputs(policy_bytes=malformed))
        # Both lexical bounds checked before materializing even the first body.
        for invalid in (b'['*33+b']'*33, b'"'+b'x'*16385+b'"', b'1'*129):
            with patch.object(receipt,"_parse_raw") as parser:
                self.refuse(_inputs(policy_bytes=invalid))
                parser.assert_not_called()
        bounded = good + b" " * (65536-len(good))
        self.exact(_inputs(policy_bytes=bounded))

    def test_no_read_parameter_or_legacy_operational_call(self):
        with patch.object(receipt.catalog,"read", side_effect=AssertionError("forbidden read")), \
             patch.object(receipt.catalog,"parameters", side_effect=AssertionError("forbidden parameters")), \
             patch.object(receipt.sender,"parameters", side_effect=AssertionError("forbidden parameters")), \
             patch.object(receipt.sender,"template", side_effect=AssertionError("forbidden template")):
            self.exact(_inputs())


if __name__ == "__main__":
    unittest.main()
