"""IM-111 (#185). Check recovery opt-ins and all six historical preparations against the inventory."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

import azure_direct_access as access
from check_common_hosting_foundation import PARAM_SCHEMA, check_parameters, check_template, read
from check_common_notice_control import CONTRACT as NOTICE_CONTROL
from check_common_reliability_state import CONTRACT, HISTORICAL, fictional_values, historical_resources


class RecoveryStateTests(TestCase):
    def test_common_models_match_every_prepared_grant_exactly_once(self):
        # Reuse the read-only inventory's scope and role definitions without
        # performing any Azure call. Use a fictional subscription throughout.
        subscription = "00000000-0000-0000-0000-000000000000"
        prefix = f"/subscriptions/{subscription}/resourceGroups/{access.host.GROUP}/providers/"
        with patch.dict("os.environ", EXPECTED_SUBSCRIPTION=subscription):
            grants = access.prepared_state_grants(prefix)
        self.assertEqual(12, len(grants))
        identities = {"storage": "edgeStorageIdentityName", "dispatcher": "dispatcherIdentityName"}
        expected = []
        for grant in grants:
            if grant.path == prefix + "Microsoft.ServiceBus/namespaces/intelliman-sb-test/queues/dispatchpostcommand":
                scope = ("[resourceId('Microsoft.ServiceBus/namespaces/queues', "
                         "parameters('serviceBusNamespaceName'), 'dispatchpostcommand')]")
            else:
                tables = prefix + "Microsoft.Storage/storageAccounts/intellimanstdtest/tableServices/default/tables/"
                self.assertTrue(grant.path.startswith(tables))
                scope = ("[resourceId('Microsoft.Storage/storageAccounts/tableServices/tables', "
                         f"parameters('storageAccountName'), 'default', '{grant.path.removeprefix(tables)}')]")
            principal = ("[reference(resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', "
                         f"parameters('{identities[grant.purpose]}')), '2024-11-30').principalId]")
            role = f"[subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '{grant.role}')]"
            expected.append((scope, principal, role))
        actual = []
        for contract, count in ((NOTICE_CONTROL, 3), (CONTRACT, 9)):
            model = read(contract)
            variables = {f"[variables('{key}')]": value for key, value in model["variables"].items()}
            assignments = [r for r in model["resources"] if r["type"] == "Microsoft.Authorization/roleAssignments"]
            self.assertEqual(count, len(assignments))
            for assignment in assignments:
                properties = assignment["properties"]
                self.assertEqual("ServicePrincipal", properties["principalType"])
                actual.append((assignment["scope"], properties["principalId"], variables[properties["roleDefinitionId"]]))
        self.assertEqual(12, len(set(actual)))
        self.assertCountEqual(expected, actual)

    def test_each_capability_requires_ownership_and_an_independent_opt_in(self):
        model = read(CONTRACT)
        self.assertEqual(model["variables"]["admitted"],
                         "[and(and(equals(resourceGroup().id, parameters('owningResourceGroupId')), "
                         "equals(resourceGroup().location, parameters('owningResourceGroupLocation'))), "
                         "not(equals(toLower(parameters('edgeStorageIdentityName')), "
                         "toLower(parameters('dispatcherIdentityName')))))]")
        self.assertEqual(14, len(model["resources"]))
        for name, tables, grants in (("publication", ("PublicationIntents", "TargetDeliveries"), 4),
                                     ("replay", ("OperatorReplayExecutions",), 1),
                                     ("history", ("SourceHistoryCoverage", "SourceHistoryWatermarks"), 2),
                                     ("dashboard", (), 2)):
            flag = "provision" + name.title()
            condition = name + "Enabled"
            self.assertEqual("bool", model["parameters"][flag]["type"])
            self.assertIs(model["parameters"][flag]["defaultValue"], False)
            self.assertEqual(model["variables"][condition], f"[and(parameters('{flag}'), variables('admitted'))]")
            resources = [r for r in model["resources"] if r["condition"] == f"[variables('{condition}')]"]
            self.assertEqual(len(tables) + grants, len(resources))
            self.assertCountEqual(
                ["[format('{0}/{1}/{2}', parameters('storageAccountName'), 'default', '" + table + "')]" for table in tables],
                [r["name"] for r in resources if r["type"] == "Microsoft.Storage/storageAccounts/tableServices/tables"])

    def test_fictional_bindings_are_inert_and_environment_specific(self):
        with self.assertRaises(ValueError):
            fictional_values("LOCAL")
        for stage, other in (("TEST", "PROD"), ("PROD", "TEST")):
            values = fictional_values(stage)
            self.assertEqual(values.keys(), read(CONTRACT)["parameters"].keys())
            self.assertNotEqual(values["edgeStorageIdentityName"].lower(), values["dispatcherIdentityName"].lower())
            fixture = {"$schema": PARAM_SCHEMA, "contentVersion": "1.0.0.0",
                       "parameters": {name: {"value": value} for name, value in values.items()}}
            check_parameters(fixture, values)
            for key, value in values.items():
                if key == "owningResourceGroupLocation":
                    continue
                if key.startswith("provision"):
                    self.assertIs(value, False)
                mixed = deepcopy(fixture)
                mixed["parameters"][key]["value"] = True if value is False else fictional_values(other)[key]
                with self.subTest(stage=stage, key=key), self.assertRaises(ValueError):
                    check_parameters(mixed, values)

    def test_compiler_role_and_historical_receipt_drift_are_rejected(self):
        model = read(CONTRACT)
        model["metadata"]["_generator"]["templateHash"] = "1"
        check_template(model, contract=CONTRACT)
        for source in HISTORICAL:
            with self.subTest(source=source), self.assertRaises(ValueError):
                historical_resources(model, source, b"{}")
        for mutate in (
            lambda m: m["metadata"]["_generator"].update(version="other"),
            lambda m: m["parameters"]["provisionPublication"].update(defaultValue=True),
            lambda m: m["variables"].update(admitted=True),
            lambda m: m["variables"].update(replayEnabled=m["variables"]["historyEnabled"]),
            lambda m: m["variables"].update(reader=m["variables"]["tableWriter"]),
            lambda m: m["resources"][0].update(condition=True),
            lambda m: m["resources"][2].update(name="foreign", dependsOn=[]),
            lambda m: m["resources"][5].update(scope="[resourceGroup().id]"),
            lambda m: m["resources"][-1]["properties"].update(principalId="other"),
            lambda m: m["resources"].append(m["resources"][5]),
            lambda m: m.update(outputs={"unexpected": {"type": "string", "value": "other"}}),
        ):
            changed = deepcopy(model)
            mutate(changed)
            with self.assertRaises(ValueError):
                check_template(changed, contract=CONTRACT)
