"""IM-111 (#185). Guard both existing identities, scope and private role bindings."""
from copy import deepcopy
from unittest import TestCase

from check_common_edge_trust import CONTRACT, check_legacy, fictional_values, legacy_contract
from check_common_hosting_foundation import PARAM_SCHEMA, check_parameters, check_template, read


class EdgeTrustTests(TestCase):
    def test_compiled_contract_limits_the_pair_to_the_exact_group_and_namespace(self):
        model = read(CONTRACT)
        model["metadata"]["_generator"]["templateHash"] = "1"
        check_template(model, contract=CONTRACT)
        self.assertEqual({"type": "secureObject"}, model["parameters"]["bindings"])
        self.assertIs(model["parameters"]["provision"]["defaultValue"], False)
        self.assertEqual(2, len(model["resources"]))
        for mutate in (
            lambda m: m["parameters"]["provision"].update(defaultValue=True),
            lambda m: m["parameters"]["bindings"].update(type="object"),
            lambda m: m["parameters"]["identityNamespace"].update(allowedValues=["other"]),
            lambda m: m["variables"].update(owningGroup=True),
            lambda m: m["variables"].update(owningNamespace=True),
            lambda m: m["variables"].update(enabled="[parameters('provision')]"),
            lambda m: m["resources"][0].update(condition=True),
            lambda m: m["resources"][1].update(name=m["resources"][0]["name"]),
            lambda m: m["resources"][0]["properties"].update(audiences=["other"]),
            lambda m: m["resources"][0]["properties"].update(issuer="[parameters('bindings').publisher.issuer]"),
            lambda m: m["resources"][1]["properties"].update(subject="[parameters('bindings').storage.subject]"),
            lambda m: m["resources"].append({"type": "Microsoft.Authorization/roleAssignments"}),
            lambda m: m.update(outputs={"extra": {"type": "object", "value": "[parameters('bindings')]"}}),
        ):
            changed = deepcopy(model)
            mutate(changed)
            with self.assertRaises(ValueError):
                check_template(changed, contract=CONTRACT)

    def test_fictional_bindings_cannot_cross_roles_or_environments(self):
        with self.assertRaises(ValueError):
            fictional_values("LOCAL")
        subjects = set()
        for stage, other in (("TEST", "PROD"), ("PROD", "TEST")):
            values = fictional_values(stage)
            self.assertIs(values["provision"], False)
            self.assertEqual(stage.lower(), values["identityNamespace"])
            self.assertTrue(values["owningResourceGroupId"].endswith("/rg-intelliman-" + stage.lower()))
            params = {"$schema": PARAM_SCHEMA, "contentVersion": "1.0.0.0",
                      "parameters": {name: {"value": value} for name, value in values.items()}}
            check_parameters(params, values)
            for name, value in fictional_values(other).items():
                if value != values[name]:
                    changed = deepcopy(params)
                    changed["parameters"][name]["value"] = value
                    with self.assertRaises(ValueError):
                        check_parameters(changed, values)
            pair = values["bindings"]
            subjects.update(item["subject"] for item in pair.values())
            changed = deepcopy(params)
            changed["parameters"]["bindings"]["value"] = {"storage": pair["publisher"], "publisher": pair["storage"]}
            with self.assertRaises(ValueError):
                check_parameters(changed, values)
        self.assertEqual(4, len(subjects))

    def test_legacy_scope_and_secure_parameters_are_preserved(self):
        for stage, other in (("TEST", "PROD"), ("PROD", "TEST")):
            model = legacy_contract(stage)
            model["metadata"]["_generator"]["templateHash"] = "42"
            check_legacy(model, stage)
            with self.assertRaises(ValueError):
                check_legacy(model, other)
            for mutate in (
                lambda m: m["parameters"]["bindings"].update(type="object"),
                lambda m: m["resources"][0].update(name="foreign", condition=True),
                lambda m: m["resources"][1]["properties"].update(subject="[parameters('bindings').storage.subject]"),
                lambda m: m["resources"][1]["properties"].update(audiences=[]),
                lambda m: m["resources"].pop(),
            ):
                changed = deepcopy(model)
                mutate(changed)
                with self.assertRaises(ValueError):
                    check_legacy(changed, stage)
