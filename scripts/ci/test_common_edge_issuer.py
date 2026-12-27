"""Fail closed on changes to issuer exposure, scope, compiler and owning bindings."""
from copy import deepcopy
from unittest import TestCase

from check_common_edge_issuer import CONTRACT, fictional_values
from check_common_hosting_foundation import PARAM_SCHEMA, check_parameters, check_template, read


class CommonEdgeIssuerTests(TestCase):
    def test_public_access_is_limited_to_known_documents_on_dedicated_storage(self):
        model = read(CONTRACT)
        model["metadata"]["_generator"]["templateHash"] = "1"
        check_template(model, contract=CONTRACT)
        model["metadata"]["_generator"]["templateHash"] = "999"
        check_template(model, contract=CONTRACT)
        for mutate in (
            lambda x: x["metadata"]["_generator"].update(version="other"),
            lambda x: x["metadata"]["_generator"].update(templateHash="invalid"),
            lambda x: x["parameters"]["provision"].update(defaultValue=True),
            lambda x: x["parameters"]["issuerNamespace"].update(allowedValues=["test", "prod", "other"]),
            lambda x: x["parameters"]["owningResourceGroupId"].update(defaultValue="foreign"),
            lambda x: x["variables"].update(enabled="[parameters('provision')]"),
            lambda x: x["variables"].update(accountName="applicationstorage"),
            lambda x: x["resources"][0].update(condition=True),
            lambda x: x["resources"][0].update(location="foreign"),
            lambda x: x["resources"][0]["properties"].update(allowSharedKeyAccess=True),
            lambda x: x["resources"][0]["properties"].update(allowCrossTenantReplication=True),
            lambda x: x["resources"][0]["properties"].update(supportsHttpsTrafficOnly=False),
            lambda x: x["resources"][0]["properties"].update(minimumTlsVersion="TLS1_0"),
            lambda x: x["resources"][1].update(condition=True),
            lambda x: x["resources"][1].update(name="other/default/media"),
            lambda x: x["resources"][1]["properties"].update(publicAccess="Container"),
            lambda x: x["resources"][1].update(dependsOn=[]),
            lambda x: x["resources"].append({"type": "Microsoft.Authorization/roleAssignments"}),
            lambda x: x.update(outputs={"extra": {"type": "string", "value": "other"}}),
        ):
            changed = deepcopy(model)
            mutate(changed)
            with self.assertRaises(ValueError):
                check_template(changed, contract=CONTRACT)

    def test_fictional_profiles_are_inert_and_cannot_be_interchanged(self):
        with self.assertRaises(ValueError):
            fictional_values("LOCAL")
        for stage, other in (("TEST", "PROD"), ("PROD", "TEST")):
            values = fictional_values(stage)
            self.assertIs(values["provision"], False)
            self.assertEqual(stage.lower(), values["issuerNamespace"])
            self.assertNotEqual(values["owningResourceGroupId"], fictional_values(other)["owningResourceGroupId"])
            model = {"$schema": PARAM_SCHEMA, "contentVersion": "1.0.0.0",
                     "parameters": {name: {"value": value} for name, value in values.items()}}
            check_parameters(model, values)
            with self.assertRaises(ValueError):
                check_parameters(model, fictional_values(other))
            for field in values:
                changed = deepcopy(model)
                changed["parameters"][field]["value"] = True if field == "provision" else "other"
                with self.assertRaises(ValueError):
                    check_parameters(changed, values)
