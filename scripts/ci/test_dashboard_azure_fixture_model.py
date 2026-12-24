import copy
import unittest
from uuid import UUID
from dashboard_azure_fixture_model import expected, check_what_if

NONCE = "0123456789abcdef"
SUB = "12345678-1234-1234-1234-123456789abc"

class FixtureModelTests(unittest.TestCase):
    def setUp(self):
        self.plan = expected(SUB, "rg-imdashfx-"+NONCE, NONCE)
        self.changes = [{"changeType":"Create","resourceId":item} for item in self.plan["creates"]]
        for n,(scope,role) in enumerate(self.plan["roleScopes"].items(),1):
            self.changes.append({"changeType":"Create","resourceId":scope+"/providers/Microsoft.Authorization/roleAssignments/"+str(UUID(int=n)),
                                "after":{"properties":{"roleDefinitionId":"/subscriptions/"+SUB+"/providers/Microsoft.Authorization/roleDefinitions/"+role}}})

    def test_dedicated_group_exact_create_only(self):
        self.assertEqual(check_what_if({"changes":self.changes}, self.plan),{"resources":11,"scopeLimitedRoles":7})

    def test_bad_nonce_or_product_group_denied(self):
        for group,nonce in [("rg-intelliman-test",NONCE),("rg-intelliman-prod",NONCE),("rg-imdashfx-"+NONCE,"x"*16),("rg-imdashfx-"+NONCE,"1234")]:
            with self.assertRaises(ValueError): expected(SUB,group,nonce)

    def test_missing_or_non_create_denied(self):
        for change_type in ("Modify","Delete","NoChange","Ignore","Unsupported"):
            rows=copy.deepcopy(self.changes);rows[0]["changeType"]=change_type
            with self.assertRaises(ValueError):check_what_if({"changes":rows},self.plan)
        with self.assertRaises(ValueError):check_what_if({"changes":self.changes[:-1]},self.plan)

    def test_scope_and_role_widening_denied(self):
        rows=copy.deepcopy(self.changes)
        rows[-1]["resourceId"]=self.plan["creates"][0]+"/providers/Microsoft.Authorization/roleAssignments/"+str(UUID(int=7))
        with self.assertRaises(ValueError):check_what_if({"changes":rows},self.plan)
        rows=copy.deepcopy(self.changes);rows[-1]["after"]["properties"]["roleDefinitionId"]=rows[-2]["after"]["properties"]["roleDefinitionId"]
        with self.assertRaises(ValueError):check_what_if({"changes":rows},self.plan)

    def test_duplicate_denied(self):
        with self.assertRaises(ValueError):check_what_if({"changes":self.changes+[self.changes[0]]},self.plan)

if __name__ == "__main__":unittest.main()
