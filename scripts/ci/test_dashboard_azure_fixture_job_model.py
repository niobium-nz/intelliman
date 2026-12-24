import copy
import unittest
import tempfile
import json
from pathlib import Path
from dashboard_azure_fixture_job_model import expected_job,check_job_what_if,check_provisioned_job,SDK_IMAGE

SUB="12345678-1234-1234-1234-123456789abc"
NONCE="0123456789abcdef"

class DashboardJobWhatIfTests(unittest.TestCase):
    def setUp(self):
        self.plan=expected_job(SUB,"rg-imdashfx-"+NONCE,NONCE)
        self.change={"changeType":"Create","resourceId":self.plan["job"],
                     "after":{"identity":{"type":"UserAssigned","userAssignedIdentities":{self.plan["identity"]:{}}},
                              "properties":{"environmentId":self.plan["environment"]}}}
    def test_exact_one_create(self):
        self.assertEqual(check_job_what_if({"changes":[self.change]},self.plan),
                         {"newJobResources":1,"totalCreatesWithStorage":19})
    def test_no_existing_product_mutations_or_extra_resource(self):
        for change in [dict(self.change,changeType="Modify"),dict(self.change,resourceId=self.plan["environment"])]:
            with self.assertRaises(ValueError):check_job_what_if({"changes":[change]},self.plan)
        with self.assertRaises(ValueError):check_job_what_if({"changes":[self.change,self.change]},self.plan)
    def test_foreign_identity_or_environment_denied(self):
        wrong=copy.deepcopy(self.change);wrong["after"]["identity"]["userAssignedIdentities"]={"/unrelated":{}}
        with self.assertRaises(ValueError):check_job_what_if({"changes":[wrong]},self.plan)
        wrong=copy.deepcopy(self.change);wrong["after"]["properties"]["environmentId"]="/unrelated"
        with self.assertRaises(ValueError):check_job_what_if({"changes":[wrong]},self.plan)
    def test_product_resource_group_refused(self):
        with self.assertRaises(ValueError):expected_job(SUB,"rg-intelliman-test",NONCE)
    def test_actual_readback_only_exact_manual_job_and_no_prior_execution(self):
        client="12345678-1234-1234-1234-123456789abd"
        revision,tree="a"*40,"b"*40
        with tempfile.TemporaryDirectory() as directory:
            fixture=Path(directory)
            receipt={"packagesSha256":"c"*64,"locksSha256":"d"*64,"restoreBuildSha256":"e"*64,"downloaderSha256":"f"*64}
            (fixture/"runner-receipt.json").write_text(json.dumps(receipt))
            (fixture/"job-start.sh").write_text("synthetic reviewed start")
            readback={"id":self.plan["job"],"location":"westus2",
                "identity":{"type":"UserAssigned","userAssignedIdentities":{self.plan["identity"]:{"clientId":client}}},
                "properties":{"provisioningState":"Succeeded","environmentId":self.plan["environment"],"workloadProfileName":"Consumption",
                    "configuration":{"triggerType":"Manual","replicaTimeout":900,"replicaRetryLimit":0,"manualTriggerConfig":{"parallelism":1,"replicaCompletionCount":1},
                        "identitySettings":[{"identity":self.plan["identity"],"lifecycle":"Main"}]},
                    "template":{"containers":[{"name":"dashboard-proof","image":SDK_IMAGE,"command":["/bin/bash","-c"],
                        "args":["synthetic reviewed start","imdashfx",revision,tree,receipt["packagesSha256"],receipt["locksSha256"],
                                receipt["restoreBuildSha256"],receipt["downloaderSha256"],"imdashfx"+NONCE,NONCE,client],
                        "resources":{"cpu":1,"memory":"2Gi"}}]}}}
            validate=lambda job, executions: check_provisioned_job(job,executions,self.plan,fixture,revision,tree,client,NONCE)
            self.assertEqual(validate(readback,[])["priorExecutions"],0)
            with self.assertRaises(ValueError):validate(readback,[{"name":"unexpected prior"}])
            changed=copy.deepcopy(readback);changed["properties"]["configuration"]["replicaRetryLimit"]=1
            with self.assertRaises(ValueError):validate(changed,[])
            changed=copy.deepcopy(readback);changed["properties"]["template"]["containers"][0]["args"][-1]="different"
            with self.assertRaises(ValueError):validate(changed,[])
if __name__=="__main__":unittest.main()
