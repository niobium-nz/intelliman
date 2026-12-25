import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from checked_publication_pin_handoff import (REPOSITORY,WORKFLOW,NAME,HANDOFF_JOB,Dispatch,dispatch_once,
    record,verify_bound_origin,reopen,exact_dispatch)

SOURCE="a"*40
PARENT=100
CHILD=200
PROFILE="optional"

class WireResponse:
    status=200
    def read(self,n):return json.dumps({"workflow_run_id":CHILD,
        "run_url":f"https://api.github.com/repos/{REPOSITORY}/actions/runs/{CHILD}",
        "html_url":f"https://github.com/{REPOSITORY}/actions/runs/{CHILD}"}).encode()
    def __enter__(self):return self
    def __exit__(self,*_):pass

class Wire:
    def __init__(self):self.calls=[]
    def connect(self,host,timeout):assert host=="api.github.com";return self
    def request(self,method,path,payload,headers):self.calls.append((method,path,json.loads(payload),headers))
    def getresponse(self):return WireResponse()
    def close(self):pass

class Native:
    def __init__(self,raw=None):
        self.raw=raw if raw is not None else self.archive(record(PARENT,SOURCE,PROFILE,CHILD))
        self.source=SOURCE;self.failed=False;self.pending=1;self.reads=0
        repo={"full_name":REPOSITORY,"id":12}
        self.run={"repository":repo,"head_repository":dict(repo),"id":PARENT,"head_sha":SOURCE,
            "head_branch":"main","event":"workflow_dispatch","path":WORKFLOW,"run_attempt":1}
        self.artifact={"id":93,"name":f"checked-publication-pin-handoff-{PARENT}-1",
            "size_in_bytes":len(self.raw),"digest":"sha256:"+hashlib.sha256(self.raw).hexdigest(),"expired":False,
            "workflow_run":{"id":PARENT,"head_sha":SOURCE,"head_branch":"main","repository_id":12,"head_repository_id":12}}
        self.job={"name":HANDOFF_JOB,"head_sha":SOURCE,"run_id":PARENT,"run_attempt":1,"status":"completed","conclusion":"success",
            "steps":[{"name":step,"conclusion":"success"} for step in ("Submit the exact fixed pin workflow once",
                "Retain the originating pin handoff checkpoint")]}
    @staticmethod
    def archive(value):
        b=io.BytesIO()
        with zipfile.ZipFile(b,"w") as z:z.writestr(NAME,json.dumps(value))
        return b.getvalue()
    def current_head(self):return self.source
    def api(self,path,raw=False):
        if path==f"actions/runs/{PARENT}/attempts/1":
            self.reads+=1
            if self.reads<=self.pending:return dict(self.run,status="in_progress")
            return dict(self.run,status="completed",conclusion="failure" if self.failed else "success")
        if path==f"actions/runs/{PARENT}/attempts/1/jobs?per_page=100":return {"total_count":1,"jobs":[self.job]}
        if path==f"actions/runs/{PARENT}/artifacts?per_page=100":return {"total_count":1,"artifacts":[self.artifact]}
        if path=="actions/artifacts/93/zip" and raw:return self.raw
        raise AssertionError(path)

class HandoffTests(unittest.TestCase):
    def test_exact_single_pin_dispatch_has_no_publication_or_activation_instruction(self):
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/NAME;wire=Wire()
            result=dispatch_once(Dispatch("fixture",wire.connect),Native(),path,PARENT,SOURCE,PROFILE)
            self.assertEqual(result,record(PARENT,SOURCE,PROFILE,CHILD))
            self.assertEqual(json.loads(path.read_bytes()),result)
            self.assertEqual(len(wire.calls),1)
            method,endpoint,body,_=wire.calls[0]
            self.assertEqual(method,"POST")
            self.assertEqual(endpoint,f"/repos/{REPOSITORY}/actions/workflows/pin-checked-server-release.yml/dispatches")
            self.assertEqual(body,{"ref":"main","inputs":{"profile":PROFILE,"operation":"pin",
                "origin_run":str(PARENT),"origin_source":SOURCE}})
            with self.assertRaises(ValueError):dispatch_once(Dispatch("fixture",wire.connect),Native(),path,PARENT,SOURCE,PROFILE)
            self.assertEqual(len(wire.calls),1)

    def test_lost_response_holds_intent_and_never_retries(self):
        class Lost:
            count=0
            def pin(self,*_):self.count+=1;raise RuntimeError("lost")
        with tempfile.TemporaryDirectory() as t:
            path=Path(t)/NAME;api=Lost()
            with self.assertRaises(RuntimeError):dispatch_once(api,Native(),path,PARENT,SOURCE,PROFILE)
            self.assertEqual(json.loads(path.read_bytes()),record(PARENT,SOURCE,PROFILE))
            with self.assertRaises(ValueError):dispatch_once(api,Native(),path,PARENT,SOURCE,PROFILE)
            self.assertEqual(api.count,1)

    def test_child_waits_for_exact_terminal_success_then_checks_origin_custody(self):
        native=Native()
        found=verify_bound_origin(native,PARENT,SOURCE,PROFILE,CHILD,now=lambda:0,sleep=lambda _:None)
        self.assertEqual(found,record(PARENT,SOURCE,PROFILE,CHILD));self.assertEqual(native.reads,2)
        bad=Native();bad.failed=True;bad.pending=0
        with self.assertRaises(ValueError):verify_bound_origin(bad,PARENT,SOURCE,PROFILE,CHILD,now=lambda:0,sleep=lambda _:None)
        for key,value in (("head_sha","f"*40),("run_attempt",2),("path",".github/workflows/other.yml")):
            bad=Native();bad.run[key]=value
            with self.assertRaises(ValueError):verify_bound_origin(bad,PARENT,SOURCE,PROFILE,CHILD,now=lambda:0,sleep=lambda _:None)

    def test_no_child_substitution_expired_artifact_or_wrong_origin(self):
        for value in (record(PARENT,SOURCE,PROFILE,None),record(PARENT,SOURCE,PROFILE,CHILD+1),
                      record(PARENT,"f"*40,PROFILE,CHILD),record(PARENT,SOURCE,"ordinary",CHILD)):
            bad=Native(Native.archive(value))
            with self.assertRaises(ValueError):verify_bound_origin(bad,PARENT,SOURCE,PROFILE,CHILD,now=lambda:0,sleep=lambda _:None)
        for key,value in (("expired",True),("digest","sha256:"+"f"*64),("workflow_run",{"id":999})):
            bad=Native();bad.artifact[key]=value
            with self.assertRaises(ValueError):verify_bound_origin(bad,PARENT,SOURCE,PROFILE,CHILD,now=lambda:0,sleep=lambda _:None)
        bad=Native();bad.job["steps"][0]["conclusion"]="failure"
        with self.assertRaises(ValueError):verify_bound_origin(bad,PARENT,SOURCE,PROFILE,CHILD,now=lambda:0,sleep=lambda _:None)
        bad=Native();bad.source="f"*40
        with self.assertRaises(ValueError):verify_bound_origin(bad,PARENT,SOURCE,PROFILE,CHILD,now=lambda:0,sleep=lambda _:None)

    def test_timeout_and_wrong_dispatch_response_do_not_authorize_a_pin(self):
        bad=Native();ticks=iter((0,301))
        with self.assertRaises(ValueError):verify_bound_origin(bad,PARENT,SOURCE,PROFILE,CHILD,now=lambda:next(ticks),sleep=lambda _:None)
        with self.assertRaises(ValueError):exact_dispatch({"workflow_run_id":CHILD,"run_url":"https://foreign",
            "html_url":f"https://github.com/{REPOSITORY}/actions/runs/{CHILD}"})
