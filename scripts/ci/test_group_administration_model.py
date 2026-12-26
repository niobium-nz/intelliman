"""Negative checks of the compiler-contract validator; not Bicep output proof."""
import copy
from contextlib import redirect_stdout
import io
import unittest

import check_group_administration_model as check


def fixture():
    p = {key: {"type": "string"} for key in check.REQUIRED}
    p["owningScope"]["allowedValues"] = ["TEST", "PROD"]
    p["mode"].update(defaultValue="standby", allowedValues=["standby", "operator"])
    p["guardKey"]["type"] = p["operatorKey"]["type"] = "securestring"
    p["binding"]["type"] = p["administration"]["type"] = "secureObject"
    id_ref = "resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', format('{0}-identity', variables('senderName')))"
    table_ref = "resourceId('Microsoft.Storage/storageAccounts/tableServices/tables', parameters('applicationStateStorageName'), 'default', 'GroupAdminAudits')"
    admin_env = "[concat(createArray(createObject('name','Intelliman__Environment','value',parameters('owningScope')),createObject('name','Intelliman__GroupAdministration__Enabled','value',variables('enabled')),createObject('name','Intelliman__GroupAdministration__OwningAppName','value',variables('senderName')),createObject('name','Intelliman__Storage__ApplicationState','value',reference(parameters('applicationStateStorageName')).primaryEndpoints.table)))]"
    return {"parameters": p, "variables": {
        "senderName": "[parameters('owningAppName')]", "enabled": "[equals(parameters('mode'), 'operator')]",
        "tableContributor":"[subscriptionResourceId('Microsoft.Authorization/roleDefinitions','0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3')]",
        "vendor": "docker.io/devlikeapro/waha@sha256:" + "f"*64},
        "resources": [
            {"type": check.IDENTITY, "name": "[format('{0}-identity', variables('senderName'))]",
             "location": "[parameters('location')]"},
            {"type": check.TABLE, "name": "[format('{0}/default/GroupAdminAudits', parameters('applicationStateStorageName'))]"},
            {"type": check.GRANT, "scope": table_ref, "properties": {"principalType":"ServicePrincipal",
             "principalId": f"[reference({id_ref}).principalId]", "roleDefinitionId":"[variables('tableContributor')]"}},
            {"type": check.APP, "name": "[variables('senderName')]", "location": "[parameters('location')]",
             "identity": {"type":"UserAssigned", "userAssignedIdentities": {id_ref:{}}},
             "properties": {"environmentId":"[resourceId('Microsoft.App/managedEnvironments', parameters('managedEnvironmentName'))]",
             "workloadProfileName":"Consumption",
             "configuration": {"activeRevisionsMode":"Single","ingress":None,"dapr":None},
             "template": {"scale":{"minReplicas":"[if(variables('enabled'), 1, 0)]","maxReplicas":1,"rules":[]},
               "volumes":[{"name":"sender","storageType":"AzureFile","storageName":"[parameters('senderMountName')]"}],
               "containers":[{"name":"admin","image":"[format('docker.io/niobiumnz/intelliman@sha256:{0}', parameters('serverDigest'))]",
               "env":admin_env},{"name":"supervisor","image":"[variables('vendor')]",
               "env":[{"name":"INTELLIMAN_SENDER_MODE","value":"[if(variables('enabled'), 'administration', 'standby')]"}],
               "volumeMounts":[{"volumeName":"sender","mountPath":"/mnt/sender"}]}]}}}]}


class GroupAdministrationModelTests(unittest.TestCase):
    def test_compiler_receipt_requires_exact_bundled_source_and_omits_body(self):
        compiled = fixture()
        body = "fictional bundled supervisor"
        compiled["variables"]["script"] = body
        actual = check.compiled_contract(compiled, body)
        self.assertNotIn("script", actual["variables"])
        self.assertNotIn(body, check.encoded(actual))
        self.assertEqual(64, len(actual["checkedSupervisorBundleSha256"]))
        with self.assertRaises(ValueError):
            check.compiled_contract(compiled, "different code")

    def test_reference_fixture_and_unsafe_mutations(self):
        def validate(value):
            with redirect_stdout(io.StringIO()):
                check.check(value)
        validate(fixture())
        def app(x): return x["resources"][3]["properties"]
        for change in (
            lambda x:x["parameters"]["owningScope"].update(defaultValue="TEST"),
            lambda x:x["parameters"]["mode"].update(defaultValue="operator"),
            lambda x:x["parameters"]["binding"].update(type="object"),
            lambda x:x["variables"].update(senderName="intelliman-group-admin-test"),
            lambda x:x["variables"].update(enabled="[equals(parameters('owningScope'), 'TEST')]"),
            lambda x:x["resources"].append({"type":"Microsoft.Authorization/roleAssignments"}),
            lambda x:x["resources"][2].update(scope="/subscriptions/fictional"),
            lambda x:x["resources"][2]["properties"].update(principalId="wrong"),
            lambda x:app(x)["configuration"].update(ingress={"external":True}),
            lambda x:app(x)["template"]["scale"].update(minReplicas=1),
            lambda x:app(x)["template"]["volumes"][0].update(storageName="onboarding-sender-prod"),
            lambda x:app(x)["template"]["containers"][0].update(env="Intelliman__GroupAdministration__TableEndpoint"),
            lambda x:x.update(outputs={"unapproved":{"value":"fictional"}}),
        ):
            changed = copy.deepcopy(fixture())
            change(changed)
            with self.assertRaises(ValueError):
                validate(changed)


if __name__ == "__main__":
    unittest.main()
