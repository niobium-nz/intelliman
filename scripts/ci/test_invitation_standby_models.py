"""Synthetic mutation checks for the local snapshot verifier (not compiler proof)."""
import copy
import unittest

import check_invitation_standby_models as check


def state(profile, provision):
    resources = []
    if provision:
        base = f"/subscriptions/{profile['subscription']}/resourceGroups/{profile['rg']}/providers/"
        q = f"{profile['namespace']}/{check.QUEUE}"
        t = f"{profile['storage']}/default/{check.AUDIT}"
        resources = [
            {"id": base + f"Microsoft.ServiceBus/namespaces/{profile['namespace']}/queues/{check.QUEUE}",
             "name": q, "type": check.QUEUE_TYPE, "apiVersion": "2024-01-01",
             "properties": copy.deepcopy(check.QUEUE_PROPERTIES)},
            {"id": base + f"Microsoft.Storage/storageAccounts/{profile['storage']}/tableServices/default/tables/{check.AUDIT}",
             "name": t, "type": check.AUDIT_TYPE, "apiVersion": "2024-01-01", "properties": {}},
        ]
    return {"predictedResources": resources, "diagnostics": [], "outputs": {}}


def projection(profile):
    return {"predictedResources": [], "diagnostics": [], "outputs": {"worker": {
        **copy.deepcopy(check.WORKER), "environment": profile["scope"], "owningAppName": profile["app"],
    }}}


class InvitationStandbySnapshotChecks(unittest.TestCase):
    def test_compiled_contract_guards_allow_only_explicit_inputs_inert_resources_and_exact_outputs(self):
        state_template = {"parameters": {
            "applicationStateStorageName": {"type": "string", "minLength": 3, "maxLength": 24},
            "messagingNamespaceName": {"type": "string", "minLength": 6, "maxLength": 50},
            "provision": {"type": "bool", "defaultValue": False},
        }, "resources": [
            {"type": check.QUEUE_TYPE, "condition": "[parameters('provision')]"},
            {"type": check.AUDIT_TYPE, "condition": "[parameters('provision')]"},
        ]}
        role_template = {"parameters": {
            "owningScope": {"type": "string", "allowedValues": ["TEST", "PROD"]},
            "owningAppName": {"type": "string", "minLength": 2, "maxLength": 32},
        }, "resources": [], "outputs": {"worker": {"type": "object", "value": {
            **copy.deepcopy(check.WORKER), "environment": "[parameters('owningScope')]",
            "owningAppName": "[parameters('owningAppName')]",
        }}}}
        check.check_templates(state_template, role_template)
        state_mutators = (
            lambda x: x["parameters"]["provision"].update(defaultValue=True),
            lambda x: x["parameters"]["applicationStateStorageName"].update(defaultValue="fiction"),
            lambda x: x["resources"][0].pop("condition"),
            lambda x: x["resources"].append({"type": "Microsoft.Authorization/roleAssignments"}),
        )
        role_mutators = (
            lambda x: x["parameters"]["owningScope"].update(defaultValue="TEST"),
            lambda x: x["parameters"]["owningAppName"].update(defaultValue="fiction"),
            lambda x: x["outputs"]["worker"]["value"].update(environment="TEST"),
            lambda x: x["outputs"]["worker"]["value"].update(owningAppName="fictional-hardcoded"),
            lambda x: x["outputs"].update(extra={"type": "string", "value": "fiction"}),
            lambda x: x["resources"].append({"type": "Microsoft.App/containerApps"}),
        )
        for mutation in state_mutators:
            altered = copy.deepcopy(state_template)
            mutation(altered)
            with self.assertRaises(ValueError):
                check.check_templates(altered, role_template)
        for mutation in role_mutators:
            altered = copy.deepcopy(role_template)
            mutation(altered)
            with self.assertRaises(ValueError):
                check.check_templates(state_template, altered)

    def test_normalized_fictional_models_equal_and_default_off(self):
        qa, prod = check.PROFILES
        self.assertEqual(check.check_state(state(qa, True), qa, True),
                         check.check_state(state(prod, True), prod, True))
        self.assertEqual(check.check_projection(projection(qa), qa),
                         check.check_projection(projection(prod), prod))
        for profile in check.PROFILES:
            self.assertEqual([], check.check_state(state(profile, False), profile, False))

    def test_wrong_scope_even_with_equivalent_properties_refused(self):
        for current, other in (check.PROFILES, check.PROFILES[::-1]):
            with self.assertRaises(ValueError):
                check.check_state(state(other, True), current, True)
            with self.assertRaises(ValueError):
                check.check_projection(projection(other), current)

    def test_refuse_active_queue_changed_retry_added_role_unconfirmed_snapshot(self):
        for profile in check.PROFILES:
            for change in (
                lambda x: x["predictedResources"][0]["properties"].update(status="Active"),
                lambda x: x["predictedResources"][0]["properties"].update(maxDeliveryCount=100),
                lambda x: x["predictedResources"].append({"type": "Microsoft.Authorization/roleAssignments"}),
                lambda x: x["predictedResources"].pop(),
                lambda x: x["diagnostics"].append({"message": "fictional uncertain output"}),
                lambda x: x["outputs"].update(secret="fiction"),
            ):
                x = state(profile, True)
                change(x)
                with self.assertRaises(ValueError):
                    check.check_state(x, profile, True)
            with self.assertRaises(ValueError):
                check.check_state(state(profile, True), profile, False)

    def test_refuse_autowake_or_privileged_role_or_projected_resource(self):
        for profile in check.PROFILES:
            for change in (
                lambda x: x["outputs"]["worker"].update(invitationEnabled=True),
                lambda x: x["outputs"]["worker"].update(ordinaryRelayEnabled=True),
                lambda x: x["outputs"]["worker"]["scale"].update(minReplicas=1),
                lambda x: x["outputs"]["worker"]["scale"].update(rules=[{"name": "fiction"}]),
                lambda x: x["predictedResources"].append({"type": "Microsoft.App/containerApps"}),
                lambda x: x["outputs"].update(extra="fictional output"),
            ):
                x = projection(profile)
                change(x)
                with self.assertRaises(ValueError):
                    check.check_projection(x, profile)


if __name__ == "__main__":
    unittest.main()
