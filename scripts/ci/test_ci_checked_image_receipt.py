import copy
import hashlib
import io
import json
import os
import sys
import unittest
import zipfile
from unittest.mock import patch

from ci_checked_image_receipt import JOBS,REPOSITORY,VERIFY,create,selected,extract,qualify,main


class CheckedImageCiTests(unittest.TestCase):
    def setUp(self):
        self.source="a"*40; self.run_id=123; self.event="push"
        self.args=dict(repository=REPOSITORY,ref="refs/heads/main",source=self.source,event=self.event,
            run=str(self.run_id),attempt="1",ordinary="sha256:"+"b"*64,ordinary_archive="c"*64,
            optional="sha256:"+"d"*64,optional_archive="e"*64)
        self.record=create(**self.args)
        repo={"full_name":REPOSITORY,"id":12}
        self.run=dict(repository=repo,head_repository=dict(repo),id=self.run_id,head_sha=self.source,
            head_branch="main",event=self.event,path=VERIFY,run_attempt=1,status="completed",conclusion="success")
        self.jobs={"total_count":len(JOBS),"jobs":[dict(name=name,head_sha=self.source,run_id=self.run_id,
            run_attempt=1,status="completed",conclusion="success",steps=[dict(name=n,conclusion="success") for n in steps])
            for name,steps in JOBS.items()]}
        self.body=self.zip(self.record); self.custody={"artifact_id":91,
            "artifact_digest":"sha256:"+hashlib.sha256(self.body).hexdigest(),"size":len(self.body)}
        self.artifacts={"total_count":1,"artifacts":[dict(name=f"checked-image-ci-receipt-{self.source}-1",id=91,
             size_in_bytes=len(self.body),digest=self.custody["artifact_digest"],expired=False,
             workflow_run=dict(id=self.run_id,head_sha=self.source,head_branch="main",repository_id=12,head_repository_id=12))]}

    def zip(self,value,name="checked-image-ci-receipt.json",extra=False):
        b=io.BytesIO()
        with zipfile.ZipFile(b,"w") as z:
            z.writestr(name,json.dumps(value))
            if extra:z.writestr("extra","x")
        return b.getvalue()

    def select(self,run=None,jobs=None,artifacts=None):
        return selected(self.run if run is None else run,self.jobs if jobs is None else jobs,
            self.artifacts if artifacts is None else artifacts,source=self.source,run=self.run_id,event=self.event)

    def test_exact_first_attempt_checks_and_custody(self):
        self.assertEqual(self.custody,self.select())
        r=extract(self.body,self.custody,source=self.source,run=self.run_id,event=self.event)
        self.assertEqual(set(r),{"source","run","attempt","artifact_id","artifact_digest","receipt_sha256","event"})
        self.assertEqual(r["run"],123); self.assertEqual(r["attempt"],1)

    def test_other_ref_event_or_replayed_attempt_cannot_emit(self):
        for k,v in (("ref","refs/heads/feature/x"),("event","pull_request"),("attempt","2"),
                    ("source","x"),("ordinary","bad"),("optional_archive","bad")):
            with self.subTest(k=k),self.assertRaises(ValueError): create(**dict(self.args,**{k:v}))
        self.assertEqual(create(**dict(self.args,event="repository_dispatch"))["event"],"repository_dispatch")

    def test_current_cli_refuses_retired_emission_and_unprotected_publication_exception(self):
        base=dict(GITHUB_REPOSITORY=REPOSITORY,GITHUB_REF="refs/heads/main",GITHUB_RUN_ATTEMPT="1",
                  GITHUB_SHA=self.source,GITHUB_EVENT_NAME="repository_dispatch")
        with patch.dict(os.environ,base,clear=True),patch.object(sys,"argv",["tool","emit"]),self.assertRaises(ValueError):
            main()
        old_exception=dict(base,GITHUB_EVENT_NAME="workflow_dispatch",GITHUB_REF_PROTECTED="false",
                           TEST_CANDIDATE_SHA=self.source,GITHUB_ACTOR="niobium-nz",GITHUB_REPOSITORY_OWNER="niobium-nz")
        with patch.dict(os.environ,old_exception,clear=True),patch.object(sys,"argv",["tool","qualify"]),self.assertRaises(ValueError):
            main()
        # Old receipt bytes remain supported for historical verification.
        self.assertEqual("repository_dispatch",create(**dict(self.args,event="repository_dispatch"))["event"])

    def test_stale_failed_fork_or_rerun_rejected(self):
        for k,v in (("head_sha","f"*40),("head_branch","feature/x"),("run_attempt",2),
                    ("event","pull_request"),("conclusion","failure"),("path",".github/workflows/other.yml"),
                    ("head_repository",{"full_name":REPOSITORY,"id":13})):
            with self.subTest(k=k),self.assertRaises(ValueError):self.select(run=dict(self.run,**{k:v}))
        for k,v in (("conclusion","skipped"),("run_attempt",2),("steps",[]),("head_sha","f"*40)):
            jobs=copy.deepcopy(self.jobs);jobs["jobs"][0][k]=v
            with self.subTest(k=k),self.assertRaises(ValueError):self.select(jobs=jobs)

    def test_expired_duplicate_and_wrong_custody_rejected(self):
        for k,v in (("expired",True),("name","other"),("size_in_bytes",200000),("digest","invalid"),
                    ("workflow_run",dict(id=999))):
            a=copy.deepcopy(self.artifacts);a["artifacts"][0][k]=v
            with self.subTest(k=k),self.assertRaises(ValueError):self.select(artifacts=a)
        a=copy.deepcopy(self.artifacts);a["artifacts"].append(a["artifacts"][0]);a["total_count"]=2
        with self.assertRaises(ValueError):self.select(artifacts=a)

    def test_archive_rejects_profile_flags_cross_source_extra_and_path(self):
        for value,name,extra in ((dict(self.record,publication=True),"checked-image-ci-receipt.json",False),
            (dict(self.record,source="f"*40),"checked-image-ci-receipt.json",False),
            (self.record,"../checked-image-ci-receipt.json",False),
            (self.record,"checked-image-ci-receipt.json",True)):
            body=self.zip(value,name,extra)
            custody=dict(self.custody,size=len(body),artifact_digest="sha256:"+hashlib.sha256(body).hexdigest())
            with self.assertRaises(ValueError):extract(body,custody,source=self.source,run=self.run_id,event=self.event)

    def test_discovery_never_substitutes_another_source_or_run(self):
        owner=self
        class Native:
            def __init__(self,rows):self.rows=rows
            def current_head(self):return owner.source
            def api(self,path,raw=False):
                if path.startswith("actions/workflows/verify.yml/runs?"):return {"total_count":len(self.rows),"workflow_runs":self.rows}
                if path.endswith("/attempts/1"):return owner.run
                if path.endswith("/attempts/1/jobs?per_page=100"):return owner.jobs
                if path.endswith("/artifacts?per_page=100"):return owner.artifacts
                if path=="actions/artifacts/91/zip" and raw:return owner.body
                raise AssertionError(path)
        self.assertEqual(qualify(Native([self.run]),self.source)["artifact_id"],91)
        for rows in ([],[dict(self.run,run_attempt=2)],[dict(self.run,head_sha="f"*40)],[self.run,dict(self.run,id=456)]):
            with self.subTest(rows=len(rows)),self.assertRaises(ValueError):qualify(Native(rows),self.source)
