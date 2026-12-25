import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from notice_fixture_preview import PIN,TREE,checked_artifact,checked_preview,nonce,scope_paths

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
