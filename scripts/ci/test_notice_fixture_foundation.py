import os
import unittest
from unittest.mock import patch

import notice_fixture_foundation as f

SUB="11111111-1111-1111-1111-111111111111"
PRINCIPAL="22222222-2222-2222-2222-222222222222"
SCOPE="/subscriptions/"+SUB+"/resourceGroups/rg-intelliman-test/providers/"
ACCOUNT=f.paths(SCOPE)["storage"]
ROLE="/subscriptions/"+SUB+"/providers/Microsoft.Authorization/roleDefinitions/"+f.ROLE
GRANT={"id":ACCOUNT+"/providers/Microsoft.Authorization/roleAssignments/33333333-3333-3333-3333-333333333333",
       "scope":ACCOUNT,"principalId":PRINCIPAL,"roleDefinitionId":ROLE,"principalType":"ServicePrincipal"}


class FoundationTests(unittest.TestCase):
    def test_model_exact(self):
        f.model(f.MODEL)
        from unittest.mock import Mock
        bad=Mock()
        bad.is_symlink.return_value=False
        bad.read_text.return_value=f.MODEL.read_text().replace("Standard_LRS","Standard_GRS")
        with self.assertRaises(ValueError): f.model(bad)

    def test_scope_rejects_prod(self):
        with self.assertRaises(ValueError): f.paths(SCOPE.replace("-test","-prod"))

    def test_inventory_partial_refusal(self):
        with patch.object(f.azure,"inventory",return_value={ACCOUNT.lower()}):
            with self.assertRaises(ValueError): f.inventory(SCOPE)

    def test_preview_exact(self):
        rows=[{"resourceId":v,"changeType":"Create"} for v in f.paths(SCOPE).values()]
        f.check_preview(SCOPE,{"status":"Succeeded","changes":rows})
        for wrong in (rows[:1], rows+rows[:1],
                      rows+[{"resourceId":ACCOUNT+"/wrong","changeType":"Create"}],
                      rows+[{"resourceId":ACCOUNT+"/wrong","changeType":"Modify"}]):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                f.check_preview(SCOPE,{"status":"Succeeded","changes":wrong})

    def test_name_unavailable(self):
        with patch.object(f.azure,"az",return_value={"nameAvailable":False}):
            with self.assertRaises(ValueError): f.available()

    def test_grant_exact(self):
        with patch.object(f.azure,"az",side_effect=[[GRANT],[GRANT],[GRANT]]):
            self.assertEqual(1,f.check_grants(SCOPE,PRINCIPAL,True))

    def test_grant_absent(self):
        with patch.object(f.azure,"az",side_effect=[[],[],[]]):
            self.assertEqual(0,f.check_grants(SCOPE,PRINCIPAL,False))
        with patch.object(f.azure,"az",side_effect=[[],[],[]]):
            with self.assertRaises(ValueError): f.check_grants(SCOPE,PRINCIPAL,True)

    def test_grant_extra_or_mismatch(self):
        for rows in ([{**GRANT,"scope":"/subscriptions/"+SUB}],[{**GRANT,"condition":"test"}],
                     [{**GRANT,"principalId":SUB}],[GRANT,GRANT],[{**GRANT,"roleDefinitionId":ROLE+"x"}]):
            with self.subTest(rows=rows), patch.object(f.azure,"az",side_effect=[rows,rows,rows]):
                with self.assertRaises(ValueError): f.check_grants(SCOPE,PRINCIPAL,True)
        with patch.object(f.azure,"az",side_effect=[[GRANT],[GRANT],[]]):
            with self.assertRaises(ValueError): f.check_grants(SCOPE,PRINCIPAL,True)

    def test_role_inventory_uses_supported_scoped_and_all_queries(self):
        with patch.object(f.azure,"az",side_effect=[[GRANT],[GRANT],[GRANT]]) as calls:
            self.assertEqual(1,f.check_grants(SCOPE,PRINCIPAL,True))
        account,group,own=[call.args for call in calls.call_args_list]
        self.assertIn("--scope",account);self.assertIn("--include-inherited",account);self.assertNotIn("--all",account)
        self.assertIn("--resource-group",group);self.assertIn("--all",group);self.assertNotIn("--scope",group)
        self.assertIn("--assignee-object-id",own);self.assertIn("--all",own);self.assertNotIn("--scope",own)
        # Account-only reads can omit grants at a child table. The separate
        # group-wide read detects that forbidden extra direct assignment.
        child=ACCOUNT+"/tableServices/default/tables/im124h0123456789abcdef"
        foreign={**GRANT,"id":child+"/providers/Microsoft.Authorization/roleAssignments/44444444-4444-4444-4444-444444444444",
                 "scope":child,"principalId":SUB}
        with patch.object(f.azure,"az",side_effect=[[GRANT],[GRANT,foreign],[GRANT]]):
            with self.assertRaises(ValueError):f.check_grants(SCOPE,PRINCIPAL,True)
        # A known assignee with a grant elsewhere is not accepted even when
        # both account and resource-group selections show just the fixture.
        elsewhere={**GRANT,"scope":"/subscriptions/"+SUB}
        with patch.object(f.azure,"az",side_effect=[[GRANT],[GRANT],[GRANT,elsewhere]]):
            with self.assertRaises(ValueError):f.check_grants(SCOPE,PRINCIPAL,True)

    def test_preview_never_creates(self):
        rows=[{"resourceId":v,"changeType":"Create"} for v in f.paths(SCOPE).values()]
        calls=[]
        def az(*args):
            calls.append(args)
            if args[:3]==("deployment","group","validate"): return {"properties":{}}
            if args[:3]==("deployment","group","what-if"): return {"status":"Succeeded","changes":rows}
            raise AssertionError(args)
        with patch.dict(os.environ,{"GITHUB_RUN_ATTEMPT":"1"}),patch.object(f,"require_scope",return_value=SCOPE), \
             patch.object(f,"baseline",return_value="same"),patch.object(f,"inventory",return_value=False), \
             patch.object(f,"available"),patch.object(f.azure,"az",side_effect=az):
            f.run("preview")
        self.assertEqual(2,len(calls))

    def test_install_submits_once_and_refuses_rerun(self):
        rows=[{"resourceId":v,"changeType":"Create"} for v in f.paths(SCOPE).values()]
        result=[{"properties":{}},{"status":"Succeeded","changes":rows},[],{"properties":{"provisioningState":"Succeeded"}}]
        with patch.dict(os.environ,{"GITHUB_RUN_ATTEMPT":"1"}),patch.object(f,"require_scope",return_value=SCOPE), \
             patch.object(f,"baseline",return_value="same"),patch.object(f,"inventory",side_effect=[False,False,False,True]), \
             patch.object(f,"available"),patch.object(f,"readback",return_value=PRINCIPAL), \
             patch.object(f,"check_grants",return_value=0),patch.object(f,"child_inventory",return_value=0),patch.object(f.azure,"az",side_effect=result) as azure:
            f.run("install")
            self.assertEqual(1,sum(c.args[:3]==("deployment","group","create") for c in azure.call_args_list))
        with patch.dict(os.environ,{"GITHUB_RUN_ATTEMPT":"2"}),patch.object(f.azure,"az") as azure:
            with self.assertRaises(ValueError): f.run("install")
            azure.assert_not_called()

    def test_install_history_and_baseline_refusals(self):
        rows=[{"resourceId":v,"changeType":"Create"} for v in f.paths(SCOPE).values()]
        prefix=[{"properties":{}},{"status":"Succeeded","changes":rows}]
        with patch.dict(os.environ,{"GITHUB_RUN_ATTEMPT":"1"}),patch.object(f,"require_scope",return_value=SCOPE), \
             patch.object(f,"baseline",return_value="same"),patch.object(f,"inventory",return_value=False), \
             patch.object(f,"available"),patch.object(f.azure,"az",side_effect=prefix+[[f.NAME]]) as azure:
            with self.assertRaises(ValueError): f.run("install")
            self.assertFalse(any(c.args[:3]==("deployment","group","create") for c in azure.call_args_list))
        with patch.dict(os.environ,{"GITHUB_RUN_ATTEMPT":"1"}),patch.object(f,"require_scope",return_value=SCOPE), \
             patch.object(f,"baseline",side_effect=["before","after"]),patch.object(f,"inventory",return_value=False), \
             patch.object(f,"available"),patch.object(f.azure,"az",side_effect=prefix) as azure:
            with self.assertRaises(ValueError): f.run("install")
            self.assertFalse(any(c.args[:3]==("deployment","group","create") for c in azure.call_args_list))

    def test_child_inventory_requires_empty_or_exact_owned_table(self):
        table=ACCOUNT+"/tableServices/default/tables/im124h0123456789abcdef"
        row={"id":table,"name":"im124h0123456789abcdef","type":"Microsoft.Storage/storageAccounts/tableServices/tables"}
        with patch.object(f.azure,"get_list",side_effect=[[],[],[],[]]) as read:
            self.assertEqual(0,f.child_inventory(SCOPE))
            self.assertEqual(4,read.call_count)
        with patch.object(f.azure,"get_list",side_effect=[[row],[],[],[]]):
            self.assertEqual(1,f.child_inventory(SCOPE,table))
        with patch.object(f.azure,"get_list",return_value=[row]):
            with self.assertRaises(ValueError): f.child_inventory(SCOPE)
        with patch.object(f.azure,"get_list",side_effect=[[{**row,"id":table+"x"}],[],[],[]]):
            with self.assertRaises(ValueError): f.child_inventory(SCOPE,table)
        with patch.object(f.azure,"get_list",side_effect=[[],[{}]]):
            with self.assertRaises(ValueError): f.child_inventory(SCOPE)

    def test_readback_rejects_insecure_or_federated_identity(self):
        storage={"id":ACCOUNT,"kind":"StorageV2","sku":{"name":"Standard_LRS"},"location":"westus2",
                 "tags":{"purpose":f.PURPOSE},"properties":{**f.SETTINGS,"provisioningState":"Succeeded"}}
        identity={"id":f.paths(SCOPE)["identity"],"location":"westus2","tags":{"purpose":f.PURPOSE},
                  "properties":{"tenantId":SUB,"principalId":PRINCIPAL,"clientId":SUB}}
        with patch.dict(os.environ,{"EXPECTED_TENANT":SUB}),patch.object(f.azure,"read_resource",side_effect=[storage,identity]), \
             patch.object(f.azure,"get_list",return_value=[]):
            self.assertEqual(PRINCIPAL,f.readback(SCOPE))
        for candidate,federated in (({**storage,"properties":{**storage["properties"],"allowSharedKeyAccess":True}},[]),(storage,[{}])):
            with patch.dict(os.environ,{"EXPECTED_TENANT":SUB}),patch.object(f.azure,"read_resource",side_effect=[candidate,identity]), \
                 patch.object(f.azure,"get_list",return_value=federated):
                with self.assertRaises(ValueError): f.readback(SCOPE)

    def test_fixed_preview_diagnostic_does_not_expose_raw_error_or_submit_write(self):
        with patch.dict(os.environ,{"GITHUB_RUN_ATTEMPT":"1"}),patch.object(f,"model"), \
             patch.object(f,"require_scope",return_value=SCOPE),patch.object(f,"baseline",return_value="same"), \
             patch.object(f,"inventory",return_value=False),patch.object(f,"available"), \
             patch.object(f.azure,"az",side_effect=RuntimeError("Azure CLI failed during deployment (InvalidTemplateDeployment). PrivateKey-Fictional")) as az:
            with self.assertRaises(f.FoundationRefusal) as exc:f.run("preview")
        facts=exc.exception.public()
        self.assertEqual("provider-validation",facts["phase"])
        self.assertEqual(["InvalidTemplateDeployment"],facts["azureCodes"])
        self.assertFalse(facts["writeMayHaveBeenSubmitted"])
        self.assertNotIn("PrivateKey-Fictional",str(facts))
        self.assertEqual(1,len(az.call_args_list))

    def test_admission_baseline_and_uncertain_submit_have_distinct_fixed_phases(self):
        with patch.dict(os.environ,{"GITHUB_RUN_ATTEMPT":"1"}),patch.object(f,"model"), \
             patch.object(f,"require_scope",return_value=SCOPE),patch.object(f,"baseline",side_effect=ValueError("private")), \
             patch.object(f.azure,"az") as az:
            with self.assertRaises(f.FoundationRefusal) as exc:f.run("preview")
        self.assertEqual("stopped-baseline",exc.exception.public()["phase"])
        self.assertFalse(exc.exception.public()["writeMayHaveBeenSubmitted"]);az.assert_not_called()
        with self.assertRaises(f.FoundationRefusal) as exc:
            with f.phase("install-submit-readback","install"):
                raise RuntimeError("uncertain result; private")
        self.assertTrue(exc.exception.public()["writeMayHaveBeenSubmitted"])
        self.assertNotIn("private",str(exc.exception.public()))

    def test_existing_never_creates(self):
        with patch.dict(os.environ,{"GITHUB_RUN_ATTEMPT":"1"}),patch.object(f,"require_scope",return_value=SCOPE), \
             patch.object(f,"baseline",return_value="same"),patch.object(f,"inventory",return_value=True), \
             patch.object(f,"readback",return_value=PRINCIPAL),patch.object(f,"check_grants",return_value=1),patch.object(f,"child_inventory",return_value=0), \
             patch.object(f.azure,"az") as azure:
            f.run("verify-grant")
            azure.assert_not_called()

if __name__=="__main__": unittest.main()
