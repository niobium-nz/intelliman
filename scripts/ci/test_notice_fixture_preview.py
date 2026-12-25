import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from notice_fixture_preview import (PIN,TREE,checked_artifact,checked_preview,nonce,scope_paths,
                                    check_environment,provider_preview,PreviewRefusal,preview_phase,
                                    structured_validation_diagnostic,error_shape)

SCOPE="/subscriptions/12345678-0000-0000-0000-123456789abc/resourceGroups/rg-intelliman-test/providers/"
SOURCE="a"*40
NONCE=nonce("1234",SOURCE)


class NoticePreviewTests(unittest.TestCase):
    def preview(self):
        expected,grant=scope_paths(SCOPE,NONCE)
        return {"status":"Succeeded","changes":[{"resourceId":i,"changeType":"Create"} for i in sorted(expected)]+[
            {"resourceId":grant+"12345678-0000-0000-0000-123456789abc","changeType":"Create"},
            {"resourceId":SCOPE+"Microsoft.App/containerApps/intelliman-sender-test","changeType":"Ignore"}]}

    def test_exact_four_create_one_scoped_grant_and_no_actual_action(self):
        result=checked_preview(self.preview(),SCOPE,NONCE)
        self.assertEqual(1,result["tableScopedGrantCreates"]);self.assertEqual(1,result["unmodifiedResources"])
        self.assertFalse(result["deploymentSubmitted"] or result["runtimeStarted"] or result["providerCall"])

    def test_refuses_partial_duplicate_unexpected_write_cross_group_or_broad_grant(self):
        for adjust in (lambda x:x["changes"].pop(0),lambda x:x["changes"].append(x["changes"][0]),
                       lambda x:x["changes"][-1].update(changeType="Modify"),
                       lambda x:x["changes"][-2].update(resourceId=SCOPE+"Microsoft.Authorization/roleAssignments/12345678-0000-0000-0000-123456789abc"),
                       lambda x:x["changes"][-1].update(resourceId=x["changes"][-1]["resourceId"].replace("-test","-prod")),
                       lambda x:x.update(status="Failed")):
            value=self.preview();adjust(value)
            with self.assertRaises(ValueError):checked_preview(value,SCOPE,NONCE)

    def test_exact_create_refusal_has_only_bounded_shape_not_private_resource_names(self):
        result=self.preview()
        result["changes"].append({"resourceId":SCOPE+"Microsoft.App/jobs/private-fictional-id","changeType":"Create"})
        with self.assertRaises(PreviewRefusal) as caught:checked_preview(result,SCOPE,NONCE)
        receipt=caught.exception.public()
        self.assertEqual("exact-four-create",receipt["phase"])
        self.assertEqual(3,receipt["expectedCreates"])
        self.assertEqual(1,receipt["scopedGrantCreates"])
        self.assertEqual(1,receipt["unexpectedRows"])
        self.assertFalse(receipt["deploymentSubmitted"] or receipt["runtimeStarted"])
        self.assertNotIn("private-fictional-id",json.dumps(receipt))
        self.assertNotIn(SCOPE,json.dumps(receipt))

    def test_environment_read_remains_fail_closed_without_consumption_profile(self):
        good={"properties":{"provisioningState":"Succeeded","workloadProfiles":[{"workloadProfileType":"Consumption","name":"fixture"}]}}
        self.assertTrue(check_environment(good)["consumptionProfilePresent"])
        for value in (None,{"properties":{"provisioningState":"Succeeded"}},
                      {"properties":{"provisioningState":"Succeeded","workloadProfiles":[{"workloadProfileType":"Dedicated-private"}]}},
                      {"properties":{"provisioningState":"Succeeded","workloadProfiles":[{"workloadProfileType":"Consumption"},None]}}):
            with self.assertRaises(PreviewRefusal) as caught:check_environment(value)
            self.assertEqual("environment-profile",caught.exception.phase)
            self.assertNotIn("Dedicated-private",json.dumps(caught.exception.public()))

    def test_provider_validation_and_whatif_distinguish_sanitized_failure_without_write(self):
        with tempfile.TemporaryDirectory() as folder:
            arm=Path(folder)/"compiled-arm.json";arm.write_bytes(b"fictional")
            digest=hashlib.sha256(arm.read_bytes()).hexdigest()
            args=("--template-file",str(arm))
            with patch("notice_fixture_preview.azure.az",side_effect=RuntimeError(
                    "Azure CLI failed during deployment (AuthorizationFailed). Private fiction.")) as call:
                with self.assertRaises(PreviewRefusal) as caught:provider_preview(arm,digest,args)
                self.assertEqual("provider-validation",caught.exception.phase)
                self.assertEqual(["AuthorizationFailed"],caught.exception.public()["azureCodes"])
                self.assertNotIn("Private fiction",json.dumps(caught.exception.public()))
                self.assertEqual(("deployment","group","validate"),call.call_args.args[:3])
                self.assertEqual(1,call.call_count)
            valid={"properties":{"provisioningState":"Succeeded"}}
            invalid={"properties":{"provisioningState":"Failed","error":{"code":"InvalidTemplate","message":"private-fictional"}}}
            with patch("notice_fixture_preview.azure.az",return_value=invalid) as call:
                with self.assertRaises(PreviewRefusal) as caught:provider_preview(arm,digest,args)
                self.assertEqual("provider-validation",caught.exception.phase)
                self.assertTrue(caught.exception.public()["nestedErrorPresent"])
                self.assertEqual(["InvalidTemplate"],caught.exception.public()["azureCodes"])
                self.assertNotIn("private-fictional",json.dumps(caught.exception.public()))
                self.assertEqual(1,call.call_count)
            with patch("notice_fixture_preview.azure.az",side_effect=[valid,RuntimeError("fictional private raw resource")]) as call:
                with self.assertRaises(PreviewRefusal) as caught:provider_preview(arm,digest,args)
                self.assertEqual("provider-what-if",caught.exception.phase)
                self.assertEqual([],caught.exception.public()["azureCodes"])
                self.assertNotIn("fictional private raw resource",json.dumps(caught.exception.public()))
                self.assertEqual([("deployment","group","validate"),("deployment","group","what-if")],
                                 [x.args[:3] for x in call.call_args_list])
            with patch("notice_fixture_preview.azure.az",side_effect=[valid,self.preview()]):
                self.assertEqual(self.preview(),provider_preview(arm,digest,args))

    def test_direct_validate_diagnostic_exact_scope_and_never_admits_failed_cli(self):
        class Response:
            status=400
            def __enter__(self):return self
            def __exit__(self,*_):pass
            def read(self,limit):
                return json.dumps({"error":{"code":"InvalidTemplateDeployment","message":"private-fictional",
                    "details":[{"code":"ContainerAppJobInvalidConfiguration","target":"private/path/environmentId",
                                "message":"Container App environment does not exist. private-fictional"},
                               {"code":"SecretPrivateName","message":"irrelevant private name"}]}}).encode()
        class Connection:
            def __init__(self):self.calls=[];self.closed=False
            def request(self,*args):self.calls.append(args)
            def getresponse(self):return Response()
            def close(self):self.closed=True
        conn=Connection()
        def connect(host,timeout):
            self.assertEqual(("management.azure.com",25),(host,timeout));return conn
        with tempfile.TemporaryDirectory() as folder:
            arm=Path(folder)/"compiled-arm.json";arm.write_text(json.dumps({"resources":[]}))
            digest=hashlib.sha256(arm.read_bytes()).hexdigest()
            with patch("notice_fixture_preview.azure.az",return_value="fictional-token"):
                data=structured_validation_diagnostic(SCOPE,NONCE,arm,digest,connect=connect)
            self.assertEqual(400,data["httpStatus"])
            self.assertEqual(["ContainerAppJobInvalidConfiguration","InvalidTemplateDeployment"],data["codes"])
            self.assertEqual(1,data["unknownCodes"])
            self.assertEqual(["container-app-environment","missing-resource"],data["messageCategories"])
            self.assertEqual(["environmentId"],data["targetFields"])
            self.assertNotIn("private-fi",json.dumps(data))
            self.assertNotIn("SecretPrivateName",json.dumps(data))
            self.assertTrue(conn.closed)
            self.assertEqual(1,len(conn.calls))
            method,path,payload,headers=conn.calls[0]
            self.assertEqual("POST",method)
            self.assertEqual(SCOPE+"Microsoft.Resources/deployments/im124h-"+NONCE+"/validate?api-version=2025-04-01",path)
            self.assertEqual({"properties":{"mode":"Incremental","validationLevel":"Provider","template":{"resources":[]},
                                           "parameters":{"nonce":{"value":NONCE}}}},json.loads(payload))
            with patch("notice_fixture_preview.azure.az",side_effect=RuntimeError("Azure CLI failed during deployment (InvalidTemplateDeployment).")) as cli:
                with patch("notice_fixture_preview.structured_validation_diagnostic",return_value={"status":"diagnostic-only","httpStatus":200}):
                    with self.assertRaises(PreviewRefusal) as stopped:
                        provider_preview(arm,digest,(),scope=SCOPE,trial=NONCE)
                self.assertEqual(200,stopped.exception.public()["structuredValidation"]["httpStatus"])
                self.assertEqual(1,cli.call_count)
                self.assertFalse(stopped.exception.public()["deploymentSubmitted"])
            with patch("notice_fixture_preview.azure.az") as cli:
                with self.assertRaises(ValueError):structured_validation_diagnostic(SCOPE.replace("-test","-prod"),NONCE,arm,digest)
                with self.assertRaises(ValueError):structured_validation_diagnostic(SCOPE,NONCE,arm,"a"*64)
                cli.assert_not_called()

    def test_nonce_cannot_be_supplied_as_free_form_or_omit_project_scope(self):
        self.assertNotEqual(nonce("1235",SOURCE),NONCE)
        for run,source in (("001",SOURCE),("x",SOURCE),("1234","../a")):
            with self.assertRaises(ValueError):nonce(run,source)
        with self.assertRaises(ValueError):scope_paths(SCOPE.replace("-test","-prod"),NONCE)
        with self.assertRaises(ValueError):scope_paths(SCOPE,"../root")

    def test_artifact_requires_exact_same_source_receipt_no_extra_or_tampered_model(self):
        with tempfile.TemporaryDirectory() as temporary:
            path=Path(temporary);arm=path/"compiled-arm.json";arm.write_bytes(b"fictional model")
            proof=path/"fixture-proof.json"
            receipt={"scenario":"notice-hosted","pinnedSource":PIN,"pinnedSourceTree":TREE,"workflowSource":SOURCE,
                     "compiledArmSha256":hashlib.sha256(arm.read_bytes()).hexdigest(),"verifiedPublicPackages":34,"offlineHostedLoop":True,
                     "realClockOffline":False,"modelFourCreateOnly":True,"nativeAzureExecution":False,"providerCalls":False}
            proof.write_text(json.dumps(receipt))
            self.assertEqual(arm,checked_artifact(path,SOURCE,False)[0])
            with self.assertRaises(ValueError):checked_artifact(path,"b"*40,False)
            with self.assertRaises(ValueError):checked_artifact(path,SOURCE,True)
            arm.write_bytes(b"changed model")
            with self.assertRaises(ValueError):checked_artifact(path,SOURCE,False)
            arm.write_bytes(b"fictional model")
            (path/"unexpected").write_bytes(b"private")
            with self.assertRaises(ValueError):checked_artifact(path,SOURCE,False)


if __name__=="__main__":unittest.main()
