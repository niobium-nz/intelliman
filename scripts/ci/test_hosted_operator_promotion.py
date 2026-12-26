from pathlib import Path
from types import SimpleNamespace
import json
import hashlib
import io
import zipfile
import tempfile
import unittest
from unittest.mock import patch

from hosted_operator_promotion import (GitHub,Checkpoint,SEQUENCES,child_spec,checked_run,checked_job,exact_dispatch,
                                      orchestrate,TemporaryRead,REPO,INSTALL,WINDOW,API_VERSION,inspect_original,checkpoint_archive,checked_progress)
from azure_onboarding_window import require_stopped_release

SOURCE="a"*40
RECORD={"source":"b"*40,"run":123,"attempt":1,"image":"docker.io/niobiumnz/intelliman@sha256:"+"c"*64,
        "image_id":"sha256:"+"d"*64}
CI={"source":SOURCE,"run":456,"attempt":1,"artifact_id":789,"artifact_digest":"sha256:"+"e"*64,
    "receipt_sha256":"sha256:"+"f"*64,"event":"push"}

def run(i,key,source=SOURCE,**extra):
    spec=child_spec(key,source)
    return {"id":i,"head_sha":source,"head_branch":"main","path":spec["path"],"event":"workflow_dispatch",
            "run_attempt":1,"display_title":spec["title"],"status":"completed","conclusion":"success",
            "repository":{"id":42,"full_name":REPO},"head_repository":{"id":42,"full_name":REPO},**extra}

def jobs(i,key,source=SOURCE):
    spec=child_spec(key,source)
    return {"total_count":1,"jobs":[{"id":i+100,"name":spec["job"],"run_id":i,"head_sha":source,
                "run_attempt":1,"status":"completed","conclusion":"success",
                "steps":[{"name":name,"conclusion":"success"} for name in spec["steps"]]}]}

class Fake:
    def __init__(self):self.dispatches=[];self.children={};self.source=SOURCE;self.fail=None;self.lost=None;self.drift=None;self.read_once=set()
    def main(self):return self.source
    def dispatch(self,key,source):
        self.dispatches.append(key);i=len(self.dispatches)
        self.children[i]=key
        if self.lost==key:raise RuntimeError("lost POST")
        return i
    def current_run(self,i):return self.run(i)
    def run(self,i):
        key=self.children[i]
        if key=="test-install" and i not in self.read_once:
            self.read_once.add(i);raise TemporaryRead("not yet visible")
        if self.fail==key:return run(i,key,conclusion="failure")
        return run(i,key)
    def jobs(self,i):
        key=self.children[i]
        if self.drift==key:self.source="e"*40
        return jobs(i,key)

class PromotionTests(unittest.TestCase):
    def fixture(self,temp,operation):
        return Checkpoint(Path(temp)/"checkpoint.json",999,SOURCE,operation,RECORD,CI),Fake()
    def test_full_one_operation_exact_test_link_proof_before_prod_native_dispatch(self):
        with tempfile.TemporaryDirectory() as t:
            check,api=self.fixture(t,"promote-stopped-prod")
            result=orchestrate(api,check,now=lambda:0,sleep=lambda _:None)
            self.assertEqual(list(SEQUENCES["promote-stopped-prod"]),api.dispatches)
            self.assertEqual(len(api.dispatches),len(result["stages"]))
            self.assertTrue(all(stage["status"]=="verified" for stage in result["stages"]))
            self.assertFalse(result["activation"] or result["publicationRequested"])
            self.assertEqual(result["checkedCi"],CI)
            self.assertEqual(result,json.loads(check.path.read_bytes()))
            with self.assertRaises(ValueError):orchestrate(api,check,now=lambda:0,sleep=lambda _:None)

    def test_failed_group_only_never_attempts_pause_or_prod(self):
        with tempfile.TemporaryDirectory() as t:
            check,api=self.fixture(t,"promote-stopped-prod");api.fail="test-groups"
            with self.assertRaises(ValueError):orchestrate(api,check,now=lambda:0,sleep=lambda _:None)
            self.assertEqual(["test-preview","test-install","test-groups","test-groups-stopped"],api.dispatches)
            self.assertEqual("terminal-failed",check.data["stages"][-2]["status"])
            self.assertEqual("verified",check.data["stages"][-1]["status"])
            with self.assertRaises(ValueError):check.intent("test-linked")

    def test_failed_full_only_inspects_stopped_and_never_promotes(self):
        with tempfile.TemporaryDirectory() as t:
            check,api=self.fixture(t,"promote-stopped-prod");api.fail="test-linked"
            with self.assertRaisesRegex(ValueError,"independent stopped verification succeeded"):
                orchestrate(api,check,now=lambda:0,sleep=lambda _:None)
            self.assertEqual(list(SEQUENCES["test-install-and-verify"]),api.dispatches)
            self.assertEqual("terminal-failed",check.data["stages"][-2]["status"])
            self.assertEqual("verified",check.data["stages"][-1]["status"])
            with self.assertRaises(ValueError):check.intent("prod-preview")

    def test_failed_independent_group_stop_refuses_full_and_prod(self):
        with tempfile.TemporaryDirectory() as t:
            check,api=self.fixture(t,"promote-stopped-prod");api.fail="test-groups-stopped"
            with self.assertRaises(ValueError):orchestrate(api,check,now=lambda:0,sleep=lambda _:None)
            self.assertEqual(["test-preview","test-install","test-groups","test-groups-stopped"],api.dispatches)
            self.assertEqual("submitted",check.data["stages"][-1]["status"])

    def test_abandoned_group_dispatch_stays_unconfirmed_not_stop_or_repeat(self):
        with tempfile.TemporaryDirectory() as t:
            check,api=self.fixture(t,"promote-stopped-prod");api.lost="test-groups"
            with self.assertRaises(RuntimeError):orchestrate(api,check,now=lambda:0,sleep=lambda _:None)
            self.assertEqual(["test-preview","test-install","test-groups"],api.dispatches)
            self.assertEqual("dispatch-intent",check.data["stages"][-1]["status"])

    def test_lost_post_preserves_intent_and_never_guesses_or_repeats(self):
        with tempfile.TemporaryDirectory() as t:
            check,api=self.fixture(t,"test-install-and-verify");api.lost="test-install"
            with self.assertRaises(RuntimeError):orchestrate(api,check,now=lambda:0,sleep=lambda _:None)
            self.assertEqual(["test-preview","test-install"],api.dispatches)
            self.assertEqual({"stage":"test-install","status":"dispatch-intent","run":None},check.data["stages"][-1])
            with self.assertRaises(ValueError):orchestrate(api,check,now=lambda:0,sleep=lambda _:None)
            self.assertEqual(["test-preview","test-install"],api.dispatches)

    def test_main_drift_stops_before_next_child(self):
        with tempfile.TemporaryDirectory() as t:
            check,api=self.fixture(t,"promote-stopped-prod");api.drift="test-preview"
            with self.assertRaises(ValueError):orchestrate(api,check,now=lambda:0,sleep=lambda _:None)
            self.assertEqual(["test-preview"],api.dispatches)

    def test_newly_returned_run_current_poll_then_terminal_exact_attempt(self):
        class Startup(Fake):
            def __init__(self):super().__init__();self.progress=set();self.exact=[]
            def current_run(self,i):
                key=self.children[i]
                if i not in self.progress:
                    self.progress.add(i)
                    return {"id":i,"head_sha":SOURCE,"status":"queued"}
                return run(i,key)
            def run(self,i):
                assert i in self.progress
                self.exact.append(i)
                return run(i,self.children[i])
        with tempfile.TemporaryDirectory() as t:
            check,_=self.fixture(t,"preview-test");api=Startup()
            result=orchestrate(api,check,now=lambda:0,sleep=lambda _:None)
            self.assertEqual(["test-preview"],api.dispatches)
            self.assertEqual([1],api.exact)
            self.assertEqual("verified",result["stages"][0]["status"])

    def test_partial_current_run_with_conflicting_source_or_repository_refuses(self):
        spec=child_spec("test-preview",SOURCE)
        for bad in ({"id":1,"head_sha":"f"*40,"status":"queued"},
                    {"id":1,"head_sha":SOURCE,"status":"queued","repository":{"full_name":"foreign/repo","id":42}},
                    {"id":1,"head_sha":SOURCE,"status":"queued","run_attempt":2},
                    {"id":1,"head_sha":SOURCE,"status":"completed"}):
            with self.assertRaises(ValueError):checked_progress(bad,1,SOURCE,spec)
        with self.assertRaises(TemporaryRead):checked_progress({"id":1,"status":"queued"},1,SOURCE,spec)
        checked_progress(run(1,"test-preview"),1,SOURCE,spec)

    def test_terminal_current_and_exact_attempt_disagreement_refuses_before_next(self):
        class Drift(Fake):
            def current_run(self,i):return run(i,self.children[i])
            def run(self,i):return run(i,self.children[i],conclusion="failure")
        with tempfile.TemporaryDirectory() as t:
            check,_=self.fixture(t,"promote-stopped-prod");api=Drift()
            with self.assertRaises(ValueError):orchestrate(api,check,now=lambda:0,sleep=lambda _:None)
            self.assertEqual(["test-preview"],api.dispatches)
            self.assertEqual("submitted",check.data["stages"][-1]["status"])

    def test_child_wrong_source_title_repo_attempt_or_skipped_step_refused(self):
        spec=child_spec("prod-install",SOURCE)
        checked_run(run(1,"prod-install"),1,SOURCE,spec)
        checked_job(jobs(1,"prod-install"),1,SOURCE,spec)
        for change in ({"head_sha":"e"*40},{"run_attempt":2},{"display_title":"Hosted operator installation (test / install)"},
                       {"path":".github/workflows/server-image.yml"},{"head_repository":{"id":43,"full_name":REPO}}):
            with self.assertRaises(ValueError):checked_run(run(1,"prod-install",**change),1,SOURCE,spec)
        bad=jobs(1,"prod-install");bad["jobs"][0]["steps"][0]["conclusion"]="skipped"
        with self.assertRaises(ValueError):checked_job(bad,1,SOURCE,spec)

    def test_read_only_original_checkpoint_reopens_exact_child_and_preserves_lost_dispatch_uncertainty(self):
        with tempfile.TemporaryDirectory() as t:
            check,api=self.fixture(t,"test-install-and-verify")
            api.lost="test-install"
            with self.assertRaises(RuntimeError):orchestrate(api,check,now=lambda:0,sleep=lambda _:None)
            stream=io.BytesIO()
            with zipfile.ZipFile(stream,"w") as z:z.writestr("operator-promotion-checkpoint.json",check.path.read_bytes())
            raw=stream.getvalue()
            artifact={"id":789,"name":"hosted-operator-promotion-999-1","expired":False,
                      "size_in_bytes":len(raw),"digest":"sha256:"+hashlib.sha256(raw).hexdigest()}
            old=run(999,"test-preview",path=".github/workflows/promote-stopped-hosted-operator.yml",
                    display_title="Hosted operator promotion (test-install-and-verify)",conclusion="failure")
            class ReadApi:
                def run(self,i):return old if i==999 else run(i,"test-preview")
                def jobs(self,i):return jobs(i,"test-preview")
                def call(self,method,path):
                    assert method=="GET" and path==f"/repos/{REPO}/actions/runs/999/artifacts?per_page=10"
                    return {"total_count":1,"artifacts":[artifact]}
                def dispatch(self,*_):raise AssertionError("inspection must not dispatch")
            result=inspect_original(ReadApi(),999,lambda aid:raw if aid==789 else b"")
            self.assertFalse(result["newDispatch"])
            self.assertEqual("success",result["observations"][0]["conclusion"])
            self.assertEqual("unconfirmed-no-returned-run-id",result["observations"][1]["status"])
            with self.assertRaises(ValueError):checkpoint_archive(raw,{**artifact,"digest":"sha256:"+"f"*64},999,SOURCE,"test-install-and-verify")

    def test_checkpoint_failure_shape_and_legacy_exact_readback(self):
        def reopen(value):
            stream=io.BytesIO()
            with zipfile.ZipFile(stream,"w") as z:
                z.writestr("operator-promotion-checkpoint.json",json.dumps(value))
            raw=stream.getvalue()
            artifact={"size_in_bytes":len(raw),"digest":"sha256:"+hashlib.sha256(raw).hexdigest()}
            return checkpoint_archive(raw,artifact,999,SOURCE,"promote-stopped-prod")
        with tempfile.TemporaryDirectory() as t:
            check,api=self.fixture(t,"promote-stopped-prod");api.fail="test-groups"
            with self.assertRaises(ValueError):orchestrate(api,check,now=lambda:0,sleep=lambda _:None)
            self.assertEqual(check.data,reopen(check.data))
            corrupt=json.loads(json.dumps(check.data))
            corrupt["stages"].append({"stage":"test-linked","status":"verified","run":32,"job":33})
            with self.assertRaises(ValueError):reopen(corrupt)
            corrupt=json.loads(json.dumps(check.data))
            corrupt["stages"][-2]["conclusion"]="success"
            with self.assertRaises(ValueError):reopen(corrupt)
            # Older receipt keeps original no-intermediate-stop sequence.
            old=json.loads(json.dumps(check.data));old["schema"]=1
            old["stages"]=old["stages"][:2]+[
                {"stage":"test-groups","status":"verified","run":3,"job":103},
                {"stage":"test-linked","status":"verified","run":4,"job":104},
                {"stage":"test-stopped","status":"verified","run":5,"job":105}]
            self.assertEqual(old,reopen(old))

    def test_strict_stopped_readback_requires_same_install_source_no_lease_and_native_auth(self):
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/"catalog-release.json";path.write_text(json.dumps(RECORD))
            model=SimpleNamespace(stage="TEST",server_image=RECORD["image"])
            result=SimpleNamespace(power="Stopped",replicas=0,native_verified=True,tags={"intelliman-hosted-release-record":SOURCE})
            installed=lambda *_:(RECORD["image"],"a"*64)
            self.assertTrue(require_stopped_release(model,result,None,record_path=path,parent_source=SOURCE,read_installed=installed))
            with self.assertRaises(ValueError):require_stopped_release(model,result,object(),record_path=path,parent_source=SOURCE,read_installed=installed)
            result.power="Running"
            with self.assertRaises(ValueError):require_stopped_release(model,result,None,record_path=path,parent_source=SOURCE,read_installed=installed)
            result.power="Stopped";result.native_verified=False
            with self.assertRaises(ValueError):require_stopped_release(model,result,None,record_path=path,parent_source=SOURCE,read_installed=installed)

class WireResponse:
    status=200
    def read(self,n):return json.dumps({"workflow_run_id":321,"run_url":f"https://api.github.com/repos/{REPO}/actions/runs/321",
                                        "html_url":f"https://github.com/{REPO}/actions/runs/321"}).encode()
    def __enter__(self):return self
    def __exit__(self,*_):pass

class Wire:
    def __init__(self):self.calls=[]
    def connect(self,host,timeout):
        if host!="api.github.com":raise AssertionError("foreign host")
        return self
    def request(self,method,path,payload,headers):self.calls.append((method,path,json.loads(payload),headers))
    def getresponse(self):return WireResponse()
    def close(self):pass

class ApiTests(unittest.TestCase):
    def test_new_dispatch_response_exact_identity_and_fixed_operation(self):
        w=Wire();api=GitHub("fictional",connect=w.connect)
        self.assertEqual(321,api.dispatch("test-linked",SOURCE));self.assertEqual(1,len(w.calls))
        method,path,body,headers=w.calls[0]
        self.assertEqual("POST",method);self.assertEqual(f"/repos/{REPO}/actions/workflows/{WINDOW}/dispatches",path)
        self.assertEqual({"ref":"main","inputs":{"target_environment":"test","operation":"verify-linked-test",
                                                 "expected_source":SOURCE,"window_minutes":"30"}},body)
        self.assertEqual(API_VERSION,headers["X-GitHub-Api-Version"])
        with self.assertRaises(ValueError):api.call("POST",path,{"ref":"main","inputs":{**body["inputs"],"operation":"open"}})
        with self.assertRaises(ValueError):api.dispatch("publish",SOURCE)
        with self.assertRaises(ValueError):exact_dispatch({"workflow_run_id":321,"run_url":"https://foreign","html_url":"https://foreign"})
        self.assertEqual(1,len(w.calls))

if __name__=="__main__":unittest.main()
