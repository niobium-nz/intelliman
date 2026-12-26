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
                                      orchestrate,TemporaryRead,ChildEvidenceError,REPO,INSTALL,WINDOW,API_VERSION,inspect_original,checkpoint_archive)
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

    def test_report_exact_child_mismatch_without_redispatch_or_provider_values(self):
        with tempfile.TemporaryDirectory() as t:
            check,api=self.fixture(t,"promote-stopped-prod")
            api.run=lambda i:run(i,"test-preview",display_title="fictional-private-title")
            reports=[]
            with self.assertRaises(ChildEvidenceError):
                orchestrate(api,check,now=lambda:0,sleep=lambda _:None,report=reports.append)
            self.assertEqual(["test-preview"],api.dispatches)
            self.assertEqual({"stage":"test-preview","status":"submitted","run":1},check.data["stages"][0])
            self.assertEqual({"stage":"test-preview","status":"child-evidence-unconfirmed","run":1,
                              "phase":"child-run-evidence","reason":"run-title"},reports[-1])
            self.assertNotIn("fictional-private-title",repr(reports))
            self.assertEqual("unclassified",ChildEvidenceError("fictional-private-title").public_reason)

    def test_report_terminal_preview_failure_without_later_install_or_prod(self):
        with tempfile.TemporaryDirectory() as t:
            check,api=self.fixture(t,"promote-stopped-prod")
            api.fail="test-preview";reports=[]
            with self.assertRaises(ChildEvidenceError):
                orchestrate(api,check,now=lambda:0,sleep=lambda _:None,report=reports.append)
            self.assertEqual(["test-preview"],api.dispatches)
            self.assertEqual({"stage":"test-preview","status":"child-terminal-not-success","run":1,
                              "conclusion":"failure"},reports[-2])
            self.assertEqual("run-not-success",reports[-1]["reason"])
            self.assertEqual("submitted",check.data["stages"][0]["status"])

    def test_read_transport_uncertainty_retries_only_exact_child_get_then_stops_on_mismatch(self):
        with tempfile.TemporaryDirectory() as t:
            check,api=self.fixture(t,"promote-stopped-prod")
            called=[]
            def observed(i):
                called.append(i)
                if len(called)==1:raise TemporaryRead("fictional-private-response")
                return run(i,"test-preview",run_attempt=2)
            api.run=observed;reports=[]
            with self.assertRaises(ChildEvidenceError):
                orchestrate(api,check,now=lambda:0,sleep=lambda _:None,report=reports.append)
            self.assertEqual([1,1],called)
            self.assertEqual(["test-preview"],api.dispatches)
            self.assertEqual("run-attempt",reports[-1]["reason"])
            self.assertNotIn("fictional-private-response",repr(reports))

    def test_pending_exact_child_title_is_read_only_polled_until_verified(self):
        with tempfile.TemporaryDirectory() as t:
            check,api=self.fixture(t,"preview-test")
            calls=[];reports=[];clock=[0]
            def wait(seconds):clock[0]+=seconds
            def observed(i):
                calls.append(i)
                if len(calls)==1:
                    return run(i,"test-preview",status="queued",conclusion=None,display_title="fictional-pending-title")
                if len(calls)==2:
                    return run(i,"test-preview",status="in_progress",conclusion=None)
                return run(i,"test-preview")
            api.run=observed
            result=orchestrate(api,check,now=lambda:clock[0],sleep=wait,report=reports.append)
            self.assertEqual([1,1,1],calls)
            self.assertEqual(["test-preview"],api.dispatches)
            self.assertEqual("verified",result["stages"][0]["status"])
            self.assertIn({"stage":"test-preview","status":"child-title-unconfirmed-polling","run":1},reports)
            self.assertNotIn("fictional-pending-title",repr(reports))

    def test_title_deadline_or_wrong_identity_never_admits_or_dispatches_a_later_stage(self):
        for identity_wrong in (False,True):
            with tempfile.TemporaryDirectory() as t:
                check,api=self.fixture(t,"promote-stopped-prod")
                calls=[];reports=[];clock=[0]
                def wait(seconds):clock[0]+=seconds
                def observed(i):
                    calls.append(i)
                    return run(i,"test-preview",source="e"*40 if identity_wrong else SOURCE,
                               status="queued",conclusion=None,display_title="fictional-pending-title")
                api.run=observed
                with self.assertRaises(ChildEvidenceError):
                    orchestrate(api,check,now=lambda:clock[0],sleep=wait,report=reports.append)
                self.assertEqual(["test-preview"],api.dispatches)
                self.assertEqual("submitted",check.data["stages"][0]["status"])
                self.assertEqual(1 if identity_wrong else 5,len(calls))
                self.assertEqual(0 if identity_wrong else 120,clock[0])
                self.assertEqual("run-id-source-branch" if identity_wrong else "run-title",reports[-1]["reason"])
                self.assertNotIn("fictional-pending-title",repr(reports))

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
            self.assertEqual("not-established",result["priorTestBoundary"])
            self.assertEqual("success",result["observations"][0]["conclusion"])
            self.assertEqual("unconfirmed-no-returned-run-id",result["observations"][1]["status"])
            with self.assertRaises(ValueError):checkpoint_archive(raw,{**artifact,"digest":"sha256:"+"f"*64},999,SOURCE,"test-install-and-verify")

    def test_inspect_origin_unknown_terminal_conclusion_is_not_disclosed(self):
        with tempfile.TemporaryDirectory() as t:
            check,api=self.fixture(t,"preview-test")
            check.intent("test-preview");check.dispatched("test-preview",1)
            stream=io.BytesIO()
            with zipfile.ZipFile(stream,"w") as z:z.writestr("operator-promotion-checkpoint.json",check.path.read_bytes())
            raw=stream.getvalue()
            artifact={"id":789,"name":"hosted-operator-promotion-999-1","expired":False,
                      "size_in_bytes":len(raw),"digest":"sha256:"+hashlib.sha256(raw).hexdigest()}
            old=run(999,"test-preview",path=".github/workflows/promote-stopped-hosted-operator.yml",
                    display_title="Hosted operator promotion (preview-test)",conclusion="failure")
            class ReadApi:
                def run(self,i):return old if i==999 else run(i,"test-preview",conclusion="fictional-private-conclusion")
                def jobs(self,i):raise AssertionError("unknown conclusion is not success")
                def call(self,method,path):
                    assert method=="GET" and path==f"/repos/{REPO}/actions/runs/999/artifacts?per_page=10"
                    return {"total_count":1,"artifacts":[artifact]}
                def dispatch(self,*_):raise AssertionError("read-only inspection")
            result=inspect_original(ReadApi(),999,lambda aid:raw if aid==789 else b"")
            self.assertEqual("unrecognized",result["observations"][0]["conclusion"])
            self.assertEqual("not-established",result["priorTestBoundary"])
            self.assertNotIn("fictional-private-conclusion",repr(result))
            self.assertFalse(result["newDispatch"])

    def test_read_only_reopened_test_boundary_does_not_authorize_continuation(self):
        with tempfile.TemporaryDirectory() as t:
            check,api=self.fixture(t,"promote-stopped-prod");api.fail="prod-preview"
            with self.assertRaises(ValueError):orchestrate(api,check,now=lambda:0,sleep=lambda _:None)
            stream=io.BytesIO()
            with zipfile.ZipFile(stream,"w") as z:z.writestr("operator-promotion-checkpoint.json",check.path.read_bytes())
            raw=stream.getvalue()
            artifact={"id":789,"name":"hosted-operator-promotion-999-1","expired":False,
                      "size_in_bytes":len(raw),"digest":"sha256:"+hashlib.sha256(raw).hexdigest()}
            old=run(999,"test-preview",path=".github/workflows/promote-stopped-hosted-operator.yml",
                    display_title="Hosted operator promotion (promote-stopped-prod)",conclusion="failure")
            class ReadApi:
                disposition="failure"
                def run(self,i):
                    if i==999:return old
                    child=api.children[i]
                    if child=="prod-preview":
                        return run(i,child,conclusion=self.disposition)
                    return run(i,child)
                def jobs(self,i):return jobs(i,api.children[i])
                def call(self,method,path):
                    assert method=="GET" and path==f"/repos/{REPO}/actions/runs/999/artifacts?per_page=10"
                    return {"total_count":1,"artifacts":[artifact]}
                def dispatch(self,*_):raise AssertionError("read-only inspection must never dispatch")
            reader=ReadApi()
            for disposition in ("failure","cancelled","success"):
                reader.disposition=disposition
                result=inspect_original(reader,999,lambda i:raw if i==789 else b"")
                self.assertEqual("test-verified-prod-preview-failed-no-parent-install-intent" if disposition=="failure" else "not-established",
                                 result["priorTestBoundary"])
                self.assertFalse(result["newDispatch"] or result["activation"] or result["publicationRequested"])
            reader.disposition="failure"
            old["conclusion"]="cancelled"
            result=inspect_original(reader,999,lambda i:raw if i==789 else b"")
            self.assertEqual("not-established",result["priorTestBoundary"])
            self.assertNotIn("prod-install",api.dispatches)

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
            model=SimpleNamespace(stage="TEST",server_image=RECORD["image"],vendor_bootstrap_sha256="a"*64)
            result=SimpleNamespace(power="Stopped",replicas=0,native_verified=True,tags={"intelliman-hosted-release-record":SOURCE})
            installed=lambda *_:SimpleNamespace(image=RECORD["image"],vendor="a"*64,image_source=RECORD["source"],
                         image_id=RECORD["image_id"],install_kind="install")
            self.assertTrue(require_stopped_release(model,result,None,record_path=path,parent_source=SOURCE,read_installed=installed))
            def repaired(*args):
                value=installed(*args);value.install_kind="reconcile-stopped";return value
            with self.assertRaises(ValueError):
                require_stopped_release(model,result,None,record_path=path,parent_source=SOURCE,read_installed=repaired)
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
    def test_real_read_classifier_uses_only_bounded_status_and_never_response_body(self):
        class Response(WireResponse):
            def __init__(self,status,raw):self.status,self.raw=status,raw
            def read(self,n):return self.raw[:n]
        class ReadWire(Wire):
            def __init__(self,status,raw,error=None):
                super().__init__();self.status,self.raw,self.error=status,raw,error
            def request(self,method,path,payload,headers):
                self.calls.append((method,path))
                if self.error:raise self.error
            def getresponse(self):return Response(self.status,self.raw)
        for status in (404,429,502,503,504):
            w=ReadWire(status,b"fictional-private-response")
            with self.assertRaises(TemporaryRead):
                GitHub("fictional",connect=w.connect).run(321)
            self.assertEqual(1,len(w.calls))
        for status in (401,403,500):
            w=ReadWire(status,b"fictional-private-response")
            with self.assertRaises(ChildEvidenceError) as e:
                GitHub("fictional",connect=w.connect).run(321)
            self.assertEqual("read-http-"+str(status),e.exception.public_reason)
            self.assertNotIn("fictional-private-response",str(e.exception))
            self.assertEqual(1,len(w.calls))
        for raw in (b"",b"x"*(4*1024*1024+1)):
            w=ReadWire(200,raw)
            with self.assertRaises(ChildEvidenceError) as e:
                GitHub("fictional",connect=w.connect).run(321)
            self.assertEqual("read-body-size",e.exception.public_reason)
        w=ReadWire(200,b"fictional-private-response")
        with self.assertRaises(ValueError):
            GitHub("fictional",connect=w.connect).run(321)
        w=ReadWire(200,b"",error=OSError("fictional-private-transport"))
        with self.assertRaises(TemporaryRead):
            GitHub("fictional",connect=w.connect).run(321)
        self.assertEqual(1,len(w.calls))
        for w in (ReadWire(503,b"fictional-private-response"),ReadWire(200,b"",error=OSError("fictional-private-transport"))):
            with self.assertRaises((ValueError,RuntimeError)):
                GitHub("fictional",connect=w.connect).dispatch("test-preview",SOURCE)
            self.assertEqual([("POST",f"/repos/{REPO}/actions/workflows/{INSTALL}/dispatches")],w.calls)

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
