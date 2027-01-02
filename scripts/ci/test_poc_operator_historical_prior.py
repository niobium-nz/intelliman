"""Invented fixed historical predecessor receipts only; no external calls."""
from copy import deepcopy
from dataclasses import replace
import json
import tempfile
import unittest
from unittest.mock import patch

import onboarding_vendor_provenance as vendor
import poc_operator_historical_prior as prior
import poc_operator_native_caller as native
from test_poc_operator_historical_native import HistoricalFixture, OLD_INSTALL, OLD_SOURCE
from test_poc_operator_native_caller import SHA, IMAGE_SOURCE, blob, step

PRIOR_SOURCE, PRIOR_INSTALL = "1"*40, "2"*40


def raw_json(value):
    return json.dumps(value,sort_keys=True,separators=(",",":")).encode()


class PriorFixture(HistoricalFixture):
    def __init__(self,home):
        super().__init__(home)
        self.old_record["image_id"]="sha256:"+"5"*64
        self.old_raw=(json.dumps(self.old_record,indent=2,sort_keys=True)+"\n").encode()
        self.anchor=replace(self.anchor,release_sha256=native._sha(self.old_raw),release_blob=native.git_digest(self.old_raw))
        self.routes["/contents/"+native._RELEASE+"?ref="+OLD_INSTALL]=blob(native._RELEASE,self.old_raw)
        self.prior_record=dict(self.old_record,source=PRIOR_SOURCE,run=500,
                               image="docker.io/niobiumnz/intelliman@sha256:"+"6"*64,
                               image_id="sha256:"+"7"*64)
        self.prior_raw=(json.dumps(self.prior_record,indent=2,sort_keys=True)+"\n").encode()
        self.prior_anchor=replace(self.anchor,install_run=600,install_source=PRIOR_INSTALL,
                                  install_job=602,release_blob=native.git_digest(self.prior_raw),
                                  release_sha256=native._sha(self.prior_raw),publication_run=500,
                                  publication_source=PRIOR_SOURCE,publication_jobs=(502,503))
        install=dict(self.old_failed,id=600,head_sha=PRIOR_INSTALL,conclusion="success")
        job=deepcopy(self.routes["/actions/runs/400/attempts/1/jobs?per_page=100"])
        job["jobs"][0].update(id=602,run_id=600,head_sha=PRIOR_INSTALL,conclusion="success")
        job["jobs"][0]["steps"][-1]["conclusion"]="success"
        publication=dict(self.old_pub,id=500,head_sha=PRIOR_SOURCE)
        pubjobs=deepcopy(self.routes["/actions/runs/300/attempts/1/jobs?per_page=100"])
        for item,jid in zip(pubjobs["jobs"],(502,503)):
            item.update(id=jid,run_id=500,head_sha=PRIOR_SOURCE)
        self.routes.update({
            "/actions/runs/600":install,"/actions/runs/600/attempts/1":deepcopy(install),
            "/actions/runs/600/attempts/1/jobs?per_page=100":job,
            "/actions/runs/500":publication,"/actions/runs/500/attempts/1":deepcopy(publication),
            "/actions/runs/500/attempts/1/jobs?per_page=100":pubjobs,
            "/contents/"+native._RELEASE+"?ref="+PRIOR_INSTALL:blob(native._RELEASE,self.prior_raw),
            "/contents/"+native._INSTALL+"?ref="+PRIOR_INSTALL:blob(native._INSTALL,self.old_workflow),
            "/contents/scripts/ci?ref="+PRIOR_SOURCE:deepcopy(self.routes["/contents/scripts/ci?ref="+IMAGE_SOURCE]),
            "/contents/"+native.MARKER+"?ref="+PRIOR_SOURCE:deepcopy(self.routes["/contents/"+native.MARKER+"?ref="+IMAGE_SOURCE]),
            **{"/contents/"+file+"?ref="+PRIOR_INSTALL:blob(file,body) for file,body in self.vendor_files.items()},
        })
        # Invented original vendor bytes; exercise the real reconstruction
        # using only an explicitly invented recipe blob allowlist.
        self.recipe_blobs={native.git_digest(self.vendor_files[native.RECIPE])}
        with patch.object(vendor,"OPERATOR_RECIPE_BLOBS",self.recipe_blobs):
            digest=vendor.verified_vendor_sha256(PRIOR_INSTALL,lambda path:self.routes["/"+path])
        self.expected=replace(self.expected,vendor_sha256=digest)
        self.live_tags=dict(zip(native.KEYS,(PRIOR_INSTALL,"600/1",digest)))|{"ordinary":"untouched"}
        self.metadata_raw={p:raw_json(self.routes[p]) for p in prior._routes(self.prior_anchor)|prior._routes(self.anchor)}
        self.ancestor=True
        self.git_calls=[]

    def qualify(self):
        with patch.object(native,"_HISTORY",self.anchor),patch.object(prior,"_PREDECESSOR",self.prior_anchor), \
             patch.object(vendor,"OPERATOR_RECIPE_BLOBS",self.recipe_blobs):
            return prior._qualify(self.expected,self.raw,self.old_raw,self.prior_raw,self.metadata_raw,self.live_tags)

    def git(self,args,env,deadline):
        self.git_calls.append(args)
        assert args[:2]==("/usr/bin/git","--no-replace-objects")
        assert env["GIT_NO_LAZY_FETCH"]=="1" and env["GIT_ALLOW_PROTOCOL"]==""
        args=args[2:]
        if args[:2]==("cat-file","-t"):return b"commit\n"
        if args[:2]==("merge-base","--is-ancestor"):
            if args[2:]==(PRIOR_INSTALL,OLD_INSTALL) and not self.ancestor:raise ValueError("invented divergent predecessor")
            return b""
        if args[:4]==("diff","--quiet","--no-ext-diff","--no-textconv"):return b""
        if args==("show",PRIOR_INSTALL+":"+native._RELEASE):return self.prior_raw
        if args==("rev-parse",PRIOR_INSTALL+":"+native._INSTALL):return (self.prior_anchor.install_workflow_blob+"\n").encode()
        if args[0]=="rev-parse":return (dict(self.prior_anchor.vendor_blobs)[args[1].split(":",1)[1]]+"\n").encode()
        raise AssertionError("unexpected Git command")

    def checkout(self):
        with patch.object(native,"_HISTORY",self.anchor),patch.object(prior,"_PREDECESSOR",self.prior_anchor), \
             patch.object(native,"_trusted_executable",side_effect=lambda x:x),patch.object(native,"_bounded_command",side_effect=self.git):
            return prior._checkout_prior(self.expected,self.record,self.old_record,100)

    def alter(self,path,change):
        value=json.loads(self.metadata_raw[path]);change(value);self.metadata_raw[path]=raw_json(value)


class PriorQualificationTests(unittest.TestCase):
    def fixture(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
        return PriorFixture(d.name)

    def refuse(self,f):
        with self.assertRaisesRegex(ValueError,"^Fixed historical TEST stopped predecessor is unconfirmed[.]$") as error:
            f.qualify()
        self.assertIsNone(error.exception.__context__)
        self.assertIsNone(error.exception.__cause__)

    def test_exact_two_anchors_and_three_distinct_targets(self):
        f=self.fixture();result=f.qualify()
        self.assertEqual(result.predecessor,prior._record_tuple(f.prior_record))
        self.assertEqual(result.historical,prior._record_tuple(f.old_record))
        self.assertEqual(result.current,prior._record_tuple(f.record))
        self.assertEqual(result.predecessor_evidence[0][-1],"success")
        self.assertEqual(result.historical_evidence[0][-1],"failure")
        self.assertFalse(any((result.actual_prior_tags_verified,result.actual_currentness_verified,
                              result.actual_stopped_release_verified,result.authority_verified)))
        for text in (PRIOR_INSTALL,OLD_INSTALL,f.expected.vendor_sha256,f.prior_record["image"],"ordinary"):
            self.assertNotIn(text,repr(result))

    def test_prior_trio_is_not_an_image_or_source_selector(self):
        for mutate in (lambda t:t.clear(),lambda t:t.pop(native.KEYS[1]),lambda t:t.update({native.KEYS[0]:OLD_INSTALL}),
                       lambda t:t.update({native.KEYS[1]:"400/1"}),lambda t:t.update({native.KEYS[1]:"600/2"}),
                       lambda t:t.update({native.KEYS[2]:"9"*64}),lambda t:t.update({native.KEYS[0].upper():PRIOR_INSTALL}),
                       lambda t:t.update({"intelliman-hosted-other":"foreign"}),lambda t:t.update({native.KEYS[0]:True}),
                       lambda t:t.update({native.KEYS[0]:"9"*40})):
            f=self.fixture();mutate(f.live_tags);self.refuse(f)

    def test_distinct_current_and_original_bytes(self):
        for attr in ("old_raw","prior_raw","raw"):
            f=self.fixture();setattr(f,attr,getattr(f,attr)+b" ");self.refuse(f)
        f=self.fixture();f.raw=f.prior_raw;f.expected=replace(f.expected,release_record_sha256=native._sha(f.raw));self.refuse(f)
        f=self.fixture();f.record["image"]=f.prior_record["image"];f.raw=raw_json(f.record)
        f.expected=replace(f.expected,release_record_sha256=native._sha(f.raw));self.refuse(f)

    def test_native_predecessor_and_failed_anchors_are_independent(self):
        for path,change in (
            ("/actions/runs/600",lambda v:v.update(run_attempt=2)),
            ("/actions/runs/600/attempts/1",lambda v:v.update(conclusion="failure")),
            ("/actions/runs/600/attempts/1",lambda v:v.update(display_title="Hosted operator installation (test / reconcile-stopped)")),
            ("/actions/runs/600/attempts/1/jobs?per_page=100",lambda v:v["jobs"][0].update(id=999)),
            ("/actions/runs/600/attempts/1/jobs?per_page=100",lambda v:v["jobs"][0]["steps"][-1].update(conclusion="failure")),
            ("/actions/runs/500",lambda v:v.update(workflow_id=999)),
            ("/actions/runs/500/attempts/1/jobs?per_page=100",lambda v:v["jobs"][1].update(id=999)),
            ("/contents/"+native._RELEASE+"?ref="+PRIOR_INSTALL,lambda v:v.update(sha="9"*40)),
            ("/contents/"+native._INSTALL+"?ref="+PRIOR_INSTALL,lambda v:v.update(sha="9"*40)),
            ("/contents/"+native.RECIPE+"?ref="+PRIOR_INSTALL,lambda v:v.update(sha="9"*40)),
            ("/actions/runs/400",lambda v:v.update(conclusion="success")),
            ("/actions/runs/300/attempts/1",lambda v:v.update(head_sha=PRIOR_SOURCE)),
        ):
            f=self.fixture();f.alter(path,change);self.refuse(f)

    def test_metadata_is_exact_bounded_and_original(self):
        f=self.fixture();f.metadata_raw["/actions/runs/999"]=b"{}";self.refuse(f)
        f=self.fixture();f.metadata_raw.pop("/actions/runs/600");self.refuse(f)
        f=self.fixture();value=f.metadata_raw["/actions/runs/600"];f.metadata_raw["/actions/runs/600"]=value[:-1]+b',"id":600}';self.refuse(f)
        f=self.fixture();value=f.metadata_raw["/actions/runs/600"];f.metadata_raw["/actions/runs/600"]=value[:-1]+b',"ID":600}';self.refuse(f)
        f=self.fixture();f.metadata_raw["/actions/runs/600"]=b"x"*(native._MAX_METADATA+1);self.refuse(f)
        f=self.fixture()
        with patch.object(prior,"_MAX_TOTAL",1):self.refuse(f)
        with patch.object(prior,"_MAX_NODES",1):self.refuse(f)

    def test_current_ordinary_read_plan_has_no_predecessor_routes(self):
        f=self.fixture()
        with patch.object(native,"_HISTORY",f.anchor),patch.object(prior,"_PREDECESSOR",f.prior_anchor):
            plan=native._Metadata(f.expected,f.record,"invented",100,True)
            self.assertTrue(all(not plan._allowed(path) for path in prior._routes(f.prior_anchor)))

    def test_immutable_checkout_requires_failed_descendant(self):
        f=self.fixture();self.assertEqual(f.checkout(),(f.prior_raw,f.prior_record))
        self.assertIn(("/usr/bin/git","--no-replace-objects","merge-base","--is-ancestor",PRIOR_INSTALL,OLD_INSTALL),f.git_calls)
        f=self.fixture();f.ancestor=False
        with self.assertRaises(ValueError):f.checkout()


if __name__=="__main__":
    unittest.main()
