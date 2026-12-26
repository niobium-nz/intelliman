"""Exact compiled catalog shape and fictional configuration regressions."""
from copy import deepcopy
from unittest import TestCase

from check_common_onboarding_catalog import (
    CONTRACT, check_parameters, check_template, fictional_values, read, PARAM_SCHEMA
)


class CommonOnboardingCatalogContractTests(TestCase):
    def model(self):
        model = read(CONTRACT)
        model["metadata"]["_generator"]["templateHash"] = "1"
        return model

    def test_only_derived_compiler_hash_is_ignored(self):
        model = self.model()
        check_template(model)
        model["metadata"]["_generator"]["templateHash"] = "999"
        check_template(model)
        for mutation in (
            lambda x: x.pop("$schema"),
            lambda x: x["metadata"]["_generator"].update(version="foreign"),
            lambda x: x["metadata"].update(extra="foreign"),
            lambda x: x["metadata"]["_generator"].update(templateHash="invalid"),
            lambda x: x["parameters"]["provision"].update(defaultValue=True),
            lambda x: x["parameters"]["workload"].update(allowedValues=["reader", "sender", "other"]),
            lambda x: x["parameters"]["storageAccountName"].update(defaultValue="foreign"),
            lambda x: x["parameters"]["onboardingIdentityName"].update(defaultValue="foreign"),
            lambda x: x["variables"].update(enabled="[parameters('provision')]"),
            lambda x: x["variables"].update(tableName="OtherCatalog"),
            lambda x: x["variables"].update(contributor="[subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'other')]"),
            lambda x: x["resources"][0].update(condition=True),
            lambda x: x["resources"][1].update(condition=True),
            lambda x: x["resources"][1].update(scope="[resourceGroup().id]"),
            lambda x: x["resources"][1].update(name="foreign"),
            lambda x: x["resources"][1]["properties"].update(principalId="foreign"),
            lambda x: x["resources"][1]["properties"].update(principalType="User"),
            lambda x: x["resources"][1]["properties"].update(roleDefinitionId="foreign"),
            lambda x: x["resources"][1].update(dependsOn=[]),
            lambda x: x["resources"].append({"type": "Microsoft.Authorization/roleAssignments"}),
            lambda x: x.update(outputs={"foreign": {"type": "string", "value": "foreign"}}),
        ):
            changed = self.model()
            mutation(changed)
            with self.assertRaises(ValueError):
                check_template(changed)

    def test_four_distinct_inert_fictional_bindings(self):
        seen = set()
        for stage in ("TEST", "PROD"):
            for workload in ("reader", "sender"):
                values = fictional_values(stage, workload)
                seen.add(values["onboardingIdentityName"])
                self.assertFalse(values["provision"])
                model = {"$schema": PARAM_SCHEMA, "contentVersion": "1.0.0.0",
                         "parameters": {k: {"value": v} for k, v in values.items()}}
                check_parameters(model, values)
                for field in values:
                    other = deepcopy(model)
                    other["parameters"][field]["value"] = True if field == "provision" else "foreign"
                    with self.assertRaises(ValueError):
                        check_parameters(other, values)
        self.assertEqual(4, len(seen))
        with self.assertRaises(ValueError):
            fictional_values("LOCAL", "reader")
        with self.assertRaises(ValueError):
            fictional_values("TEST", "other")
