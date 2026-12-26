import copy
import hashlib
import io
import json
import os
import sys
import unittest
import zipfile
from unittest.mock import patch
from pathlib import Path

from ci_checked_image_receipt import (JOBS,REPOSITORY,VERIFY,WORKFLOW,IMAGE,create,selected,extract,
                                      qualify,admit_publication,main)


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

    def publication_fixture(self):
        owner=self;release_run=789;transfer="sha256:"+"9"*64
        qualified=extract(self.body,self.custody,source=self.source,run=self.run_id,event=self.event)
        env=dict(GITHUB_REPOSITORY=REPOSITORY,GITHUB_REF="refs/heads/main",GITHUB_REF_PROTECTED="true",
                 GITHUB_EVENT_NAME="workflow_dispatch",GITHUB_SHA=self.source,GITHUB_RUN_ID=str(release_run),
                 GITHUB_RUN_ATTEMPT="1",REF=f"{IMAGE}:poc-{self.source}-{release_run}-1",ADAPTER_PROFILE="optional",
                 ARCHIVE_ID="92",ARCHIVE_ARTIFACT_DIGEST=transfer,ARCHIVE_SHA256="8"*64,CHECKED_ID="sha256:"+"7"*64,
                 QUALIFYING_CI=json.dumps(qualified))
        repo=self.run["repository"]
        class Native:
            def __init__(self):
                self.calls=[];self.head=owner.source
                self.record=dict(repository=dict(repo),head_repository=dict(repo),id=release_run,
                    run_attempt=1,head_sha=owner.source,head_branch="main",event="workflow_dispatch",
                    path=WORKFLOW,status="in_progress")
                self.jobs={"total_count":1,"jobs":[dict(name="Build and check all three roles",head_sha=owner.source,
                    run_id=release_run,run_attempt=1,status="completed",conclusion="success",
                    steps=[dict(name=n,conclusion="success") for n in (
                        "Verify exact successful first-attempt main CI before publication",
                        "Build the release archive and check the exact image",
                        "Hash the exact tested archive before transfer",
                        "Transfer the tested archive only for a public release")])]}
                self.artifacts={"total_count":1,"artifacts":[dict(name="server-1",id=92,expired=False,
                    size_in_bytes=100000001,digest=transfer,workflow_run=dict(id=release_run,head_sha=owner.source,
                        head_branch="main",repository_id=repo["id"],head_repository_id=repo["id"]))]}
                self.branch={"name":"main","protected":True,"commit":{"sha":owner.source}}
            def current_head(self):
                self.calls.append("head");return self.head
            def api(self,path,raw=False):
                self.calls.append(path)
                if path==f"actions/runs/{release_run}/attempts/1":return self.record
                if path==f"actions/runs/{release_run}/attempts/1/jobs?per_page=100":return self.jobs
                if path==f"actions/runs/{release_run}/artifacts?per_page=100":return self.artifacts
                if path.startswith("actions/workflows/verify.yml/runs?"):return {"total_count":1,"workflow_runs":[owner.run]}
                if path==f"actions/runs/{owner.run_id}/attempts/1":return owner.run
                if path==f"actions/runs/{owner.run_id}/attempts/1/jobs?per_page=100":return owner.jobs
                if path==f"actions/runs/{owner.run_id}/artifacts?per_page=100":return owner.artifacts
                if path=="actions/artifacts/91/zip" and raw:return owner.body
                if path=="branches/main":return self.branch
                raise AssertionError("Unexpected non-qualification native request")
        return env,Native

    def test_registry_admission_refuses_subset_rerun_and_reused_tag_before_native_reads(self):
        env,Native=self.publication_fixture()
        for k,v in (("GITHUB_RUN_ATTEMPT","2"),("GITHUB_RUN_ATTEMPT","3"),("GITHUB_REF_PROTECTED","false"),
                    ("GITHUB_EVENT_NAME","push"),("GITHUB_REF","refs/heads/feature/x"),("REF",env["REF"][:-1]+"2"),
                    ("REF",env["REF"].replace("-789-","-456-")),("ADAPTER_PROFILE","other"),
                    ("ARCHIVE_SHA256","bad"),("CHECKED_ID","bad")):
            native=Native()
            with self.subTest(k=k,v=v),self.assertRaises(ValueError):
                admit_publication(native,dict(env,**{k:v}))
            self.assertEqual([],native.calls)
        native=Native();admit_publication(native,env)
        self.assertEqual("branches/main",native.calls[-1])
        self.assertIn("actions/runs/789/attempts/1/jobs?per_page=100",native.calls)
        self.assertIn("actions/artifacts/91/zip",native.calls)

    def test_registry_admission_refuses_stale_or_inexact_native_build_archive_scope(self):
        env,Native=self.publication_fixture()
        for mutation in (
            lambda n:setattr(n,"head","f"*40),
            lambda n:n.record.update(run_attempt=2),lambda n:n.record.update(head_sha="f"*40),
            lambda n:n.record.update(status="completed"),lambda n:n.record.update(path=VERIFY),
            lambda n:n.record.update(head_repository={"full_name":REPOSITORY,"id":99}),
            lambda n:n.jobs["jobs"][0].update(run_attempt=2),
            lambda n:n.jobs["jobs"][0].update(conclusion="failure"),
            lambda n:n.jobs["jobs"][0]["steps"][0].update(conclusion="skipped"),
            lambda n:n.artifacts["artifacts"][0].update(expired=True),
            lambda n:n.artifacts["artifacts"][0].update(digest="sha256:"+"0"*64),
            lambda n:n.artifacts["artifacts"][0]["workflow_run"].update(id=456),
            lambda n:n.branch.update(protected=False),
            lambda n:n.branch["commit"].update(sha="f"*40),
        ):
            native=Native();mutation(native)
            with self.assertRaises(ValueError):admit_publication(native,env)
        wrong_ci=json.loads(env["QUALIFYING_CI"]);wrong_ci["receipt_sha256"]="sha256:"+"1"*64
        with self.assertRaises(ValueError):
            admit_publication(Native(),dict(env,QUALIFYING_CI=json.dumps(wrong_ci)))

    def test_publish_job_and_last_write_guard_wired_before_registry_login(self):
        workflow=(Path(__file__).resolve().parents[2]/".github/workflows/server-image.yml").read_text()
        publish=workflow.split("\n  publish:\n",1)[1]
        self.assertIn("github.run_attempt == 1",publish.split("runs-on:",1)[0])
        write=publish.split("- name: Push one PoC tag",1)[1].split("- name: Pull anonymously",1)[0]
        guard=write.index("env -u DOCKERHUB_TOKEN python3 -B -E -s scripts/ci/ci_checked_image_receipt.py admit-publication")
        self.assertLess(guard,write.index("unset GH_TOKEN QUALIFYING_CI"))
        self.assertLess(guard,write.index("docker login"))
        self.assertLess(guard,write.index("docker push"))
