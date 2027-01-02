"""Invented reference declarations only. No real native or private inputs."""
from dataclasses import replace
import unittest

import independent_sender_evidence_contract as contract


def _keys():
    selection = contract._Selection("TEST", "sender", "SourcePublicationV3", "1" * 40,
                                    "2" * 64, "sha256:" + "3" * 64, "4" * 64)
    observation = "5" * 64
    expected_policy = contract._ExpectedPolicyCoordinates("6" * 64, "7" * 64, "8" * 64)
    policy = contract._PolicyCustodyDeclaration(selection, "6" * 64, "7" * 64, "8" * 64)
    refs = tuple(contract._NativeReferenceDeclaration(role, selection, observation, digest * 64)
                 for role, digest in zip(("desired-app", "revision-inventory", "selected-point"), "abc"))
    native = contract._NativeModelDeclaration(refs, ("d" * 64, "e" * 64), "e" * 64, "e" * 64)
    return (selection, expected_policy, observation, policy, native)


class IndependentSenderEvidenceDeclarationTests(unittest.TestCase):
    def refuse(self, expected=None, expected_policy=None, observation=None, policy=None, native=None):
        s, e, o, p, n = _keys()
        with self.assertRaisesRegex(ValueError, "declaration is malformed or mismatched"):
            contract._declare(s if expected is None else expected, e if expected_policy is None else expected_policy,
                              o if observation is None else observation, p if policy is None else policy,
                              n if native is None else native)

    def test_matching_declarations_never_create_actual_proof(self):
        declaration = contract._declare(*_keys())
        self.assertEqual(declaration.outstanding, (
            "independently-approved-private-sender-policy-custody",
            "authenticated-native-observation-provenance",
            "complete-current-native-model-and-replica-evidence",
            "actual-sender-authority-and-policy-continuity"))
        self.assertFalse(hasattr(declaration, "__dict__"))
        with self.assertRaisesRegex(ValueError, "remains unqualified"):
            declaration.finish()

    def test_selection_and_policy_declarations_are_role_local(self):
        s, e, _, p, _ = _keys()
        for changes in ({"environment": "PROD"}, {"role": "monitor"}, {"queue_contract": "legacy"},
                        {"source_commit": "bad"}, {"release_record_sha256": ""}, {"image_digest": "mutable"},
                        {"resource_identity_sha256": "bad"}):
            with self.subTest(changes=changes):
                self.refuse(expected=replace(s, **changes))
        for changes in ({"selection": replace(s, release_record_sha256="9" * 64)},
                        {"selection": replace(s, resource_identity_sha256="9" * 64)},
                        {"binding_reference_sha256": ""}, {"policy_reference_sha256": "bad"},
                        {"approved_custody_reference_sha256": ""}):
            with self.subTest(changes=changes):
                self.refuse(policy=replace(p, **changes))
        self.refuse(policy={"claimedApproved": True})
        self.refuse(expected_policy={"claimedApproved": True})
        for field in ("binding_reference_sha256", "policy_reference_sha256", "approved_custody_reference_sha256"):
            with self.subTest(substituted=field):
                self.refuse(policy=replace(p, **{field: "9" * 64}))
                self.refuse(expected_policy=replace(e, **{field: "9" * 64}))
                self.refuse(expected_policy=replace(e, **{field: "bad"}))

    def test_native_reference_roles_must_be_exact_and_distinct(self):
        s, _, _, _, n = _keys()
        r = n.references
        for refs in (r[:2], (r[1], r[0], r[2]), (r[0], r[0], r[2]),
                     (r[0], replace(r[1], reference_sha256=r[0].reference_sha256), r[2]),
                     (r[0], replace(r[1], observation_identity_sha256="f" * 64), r[2]),
                     (r[0], replace(r[1], selection=replace(s, source_commit="9" * 40)), r[2]),
                     (r[0], r[1], replace(r[2], selection=replace(s, image_digest="sha256:" + "9" * 64))),
                     (r[0], r[1], replace(r[2], reference_sha256="bad"))):
            with self.subTest(refs=refs):
                self.refuse(native=replace(n, references=refs))
        self.refuse(observation="f" * 64)
        self.refuse(native={"claimedComplete": True, "claimedCurrent": True})

    def test_declared_inventory_and_point_must_align(self):
        _, _, _, _, n = _keys()
        for changes in ({"revision_identities": ()}, {"revision_identities": ["e" * 64]},
                        {"revision_identities": ("e" * 64, "e" * 64)}, {"revision_identities": ("bad",)},
                        {"revision_identities": ("d" * 64,)}, {"selected_revision_identity": "f" * 64},
                        {"active_point_revision_identity": "d" * 64}):
            with self.subTest(changes=changes):
                self.refuse(native=replace(n, **changes))

    def test_declared_inventory_bound_and_missing_inputs(self):
        s, e, o, p, n = _keys()
        refs = tuple(format(i, "064x") for i in range(1, 10001))
        selected = refs[-1]
        bounded = replace(n, revision_identities=refs, selected_revision_identity=selected,
                          active_point_revision_identity=selected)
        self.assertEqual(len(contract._declare(s, e, o, p, bounded).outstanding), 4)
        self.refuse(native=replace(bounded, revision_identities=refs + ("f" * 64,)))
        for i in range(5):
            args = list(_keys()); args[i] = None
            with self.subTest(missing=i), self.assertRaisesRegex(ValueError, "declaration is malformed or mismatched"):
                contract._declare(*args)

    def test_self_consistent_other_declared_coordinates_are_still_not_evidence(self):
        s, e, _, p, n = _keys()
        # Matching invented digests do not establish genuine provenance,
        # private approval, actual current inventory or sender authority.
        other = "f" * 64
        n = replace(n, references=tuple(replace(r, observation_identity_sha256=other) for r in n.references))
        result = contract._declare(s, replace(e, approved_custody_reference_sha256=other), other,
                                   replace(p, approved_custody_reference_sha256=other), n)
        self.assertEqual(len(result.outstanding), 4)
        with self.assertRaises(ValueError):
            result.finish()
