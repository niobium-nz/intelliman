"""Synthetic checks for the fully reviewed unbound model and parameter contract."""
from copy import deepcopy
from unittest import TestCase

from check_common_hosting_foundation import CONTRACT, check_parameters, check_template, fictional_values, read, PARAM_SCHEMA


class HostingFoundationContractTests(TestCase):
    def model(self):
        model = read(CONTRACT)
        model["metadata"]["_generator"]["templateHash"] = "1"
        return model

    def test_only_compiler_hash_is_ignored(self):
        model = self.model()
        check_template(model)
        model["metadata"]["_generator"]["templateHash"] = "999"
        check_template(model)
        for mutation in (
            lambda x: x["metadata"]["_generator"].update(version="0.0.0"),
            lambda x: x["metadata"].update(extra="unreviewed"),
            lambda x: x["metadata"]["_generator"].update(templateHash="not-a-hash"),
            lambda x: x["parameters"]["provision"].update(defaultValue=True),
            lambda x: x["parameters"]["senderStorageAccountName"].update(defaultValue="other"),
            lambda x: x["resources"][1].update(condition=True),
            lambda x: x["resources"][2]["properties"].update(allowBlobPublicAccess=True),
            lambda x: x["resources"][2]["properties"].update(allowSharedKeyAccess=False),
            lambda x: x["resources"][4]["properties"]["azureFile"].update(accountKey="[listKeys('other', '2024-01-01')]"),
            lambda x: x["resources"][4]["properties"]["azureFile"].update(accountName="foreign"),
            lambda x: x["resources"].append({"type": "Microsoft.Authorization/roleAssignments"}),
            lambda x: x.update(outputs={"secret": {"type": "string", "value": "fixture"}}),
        ):
            changed = self.model()
            mutation(changed)
            with self.assertRaises(ValueError):
                check_template(changed)

    def test_fictional_bindings_keep_explicit_context_inert_and_distinct(self):
        for stage in ("TEST", "PROD"):
            values = fictional_values(stage)
            model = {"$schema": PARAM_SCHEMA, "contentVersion": "1.0.0.0",
                     "parameters": {k: {"value": v} for k, v in values.items()}}
            check_parameters(model, values)
            for field in values:
                other = deepcopy(model)
                other["parameters"][field]["value"] = True if field == "provision" else "foreign"
                with self.assertRaises(ValueError):
                    check_parameters(other, values)
        self.assertNotEqual(fictional_values("TEST"), fictional_values("PROD"))
