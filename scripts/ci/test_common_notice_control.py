"""IM-111 (#185). Bind the offline model to the normal role matrix and table IDs."""
from copy import deepcopy
from unittest import TestCase

from check_common_hosting_foundation import PARAM_SCHEMA, check_parameters, check_template, read
from check_common_notice_control import CONTRACT, HISTORICAL, check_preparation, fictional_values
from notice_access_inventory import WRITERS, access


class NoticeControlStateTests(TestCase):
    def test_only_the_three_expected_table_writers_are_declared(self):
        model = read(CONTRACT)
        self.assertEqual(model["variables"]["writer"],
                         f"[subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '{access.TABLE_WRITER}')]")
        self.assertEqual(WRITERS, {"SessionRecoveryNotices": ("storage", "dispatcher"),
                                   "RecoveryControl": ("dispatcher",)})
        tables, grants = [], []
        identity = {"storage": "edgeStorageIdentityName", "dispatcher": "dispatcherIdentityName"}
        for name, owners in WRITERS.items():
            switch = "noticesEnabled" if name == "SessionRecoveryNotices" else "controlEnabled"
            condition = f"[variables('{switch}')]"
            path = f"parameters('storageAccountName'), 'default', '{name}'"
            tables.append((condition, "[format('{0}/{1}/{2}', " + path + ")]"))
            scope = f"[resourceId('Microsoft.Storage/storageAccounts/tableServices/tables', {path})]"
            for owner in owners:
                principal = ("[reference(resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', "
                             f"parameters('{identity[owner]}')), '2024-11-30').principalId]")
                grants.append((condition, scope, principal, "[variables('writer')]"))
        resources = model["resources"]
        self.assertEqual(5, len(resources))
        self.assertCountEqual(tables, [(r["condition"], r["name"]) for r in resources
                                      if r["type"] == "Microsoft.Storage/storageAccounts/tableServices/tables"])
        self.assertCountEqual(grants, [(r["condition"], r["scope"], r["properties"]["principalId"],
                                       r["properties"]["roleDefinitionId"]) for r in resources
                                      if r["type"] == "Microsoft.Authorization/roleAssignments"])

    def test_each_preparation_requires_its_own_opt_in_and_the_same_ownership_checks(self):
        model = read(CONTRACT)
        self.assertEqual(model["variables"]["admitted"],
                         "[and(and(equals(resourceGroup().id, parameters('owningResourceGroupId')), "
                         "equals(resourceGroup().location, parameters('owningResourceGroupLocation'))), "
                         "not(equals(toLower(parameters('edgeStorageIdentityName')), "
                         "toLower(parameters('dispatcherIdentityName')))))]")
        for switch, condition in (("provisionNotices", "noticesEnabled"), ("provisionControl", "controlEnabled")):
            self.assertEqual(model["parameters"][switch]["type"], "bool")
            self.assertIs(model["parameters"][switch]["defaultValue"], False)
            self.assertEqual(model["variables"][condition], f"[and(parameters('{switch}'), variables('admitted'))]")

    def test_both_profiles_supply_distinct_inert_bindings(self):
        with self.assertRaises(ValueError):
            fictional_values("LOCAL")
        for stage, other in (("TEST", "PROD"), ("PROD", "TEST")):
            values = fictional_values(stage)
            self.assertIs(values["provisionNotices"], False)
            self.assertIs(values["provisionControl"], False)
            self.assertNotEqual(values["edgeStorageIdentityName"].lower(), values["dispatcherIdentityName"].lower())
            fixture = {"$schema": PARAM_SCHEMA, "contentVersion": "1.0.0.0",
                       "parameters": {name: {"value": value} for name, value in values.items()}}
            check_parameters(fixture, values)
            for key in ("owningResourceGroupId", "storageAccountName", "edgeStorageIdentityName", "dispatcherIdentityName"):
                mixed = deepcopy(fixture)
                mixed["parameters"][key]["value"] = fictional_values(other)[key]
                with self.subTest(stage=stage, key=key), self.assertRaises(ValueError):
                    check_parameters(mixed, values)

    def test_compiled_drift_and_unrecognized_historical_preparations_are_rejected(self):
        model = read(CONTRACT)
        model["metadata"]["_generator"]["templateHash"] = "1"
        check_template(model, contract=CONTRACT)
        for source in HISTORICAL:
            with self.assertRaises(ValueError):
                check_preparation(model, source, b"{}")
        for mutate in (
            lambda m: m["metadata"]["_generator"].update(version="other"),
            lambda m: m["parameters"]["provisionControl"].update(defaultValue=True),
            lambda m: m["parameters"]["provisionNotices"].update(defaultValue=True),
            lambda m: m["variables"].update(admitted=True),
            lambda m: m["variables"].update(controlEnabled=m["variables"]["noticesEnabled"]),
            lambda m: m["resources"][0].update(condition=True),
            lambda m: m["resources"][1].update(scope="[resourceGroup().id]"),
            lambda m: m["resources"][2].update(name="foreign", dependsOn=[]),
            lambda m: m["resources"][4]["properties"].update(principalId=m["resources"][1]["properties"]["principalId"]),
            lambda m: m["resources"][4]["properties"].update(roleDefinitionId="other"),
            lambda m: m["resources"].append(m["resources"][1]),
            lambda m: m.update(outputs={"extra": {"type": "string", "value": "other"}}),
        ):
            changed = deepcopy(model)
            mutate(changed)
            with self.assertRaises(ValueError):
                check_template(changed, contract=CONTRACT)
