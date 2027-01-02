"""Invented separate historical-attempt diagnostic; no native execution."""
from copy import deepcopy
from dataclasses import replace
import tempfile
import unittest
from unittest.mock import patch

import hosted_release
import independent_sender_native_caller as common
import poc_operator_native_caller as caller
import poc_operator_native_inventory as inventory
from onboarding_release_schema import MARKER
from onboarding_vendor_provenance import git_digest
from test_poc_operator_native_caller import (
    Fixture, SHA, IMAGE_SOURCE, INSTALL_SOURCE, GH_TOKEN, ARM_TOKEN, blob, step,
)

OLD_SOURCE, OLD_INSTALL = "d"*40, "f"*40


class HistoricalFixture(Fixture):
    def __init__(self,home):
        super().__init__(home)
        self.old_record = dict(self.record,source=OLD_SOURCE,run=300)
        self.old_raw = (caller.json.dumps(self.old_record,indent=2,sort_keys=True)+"\n").encode()
        self.record = dict(self.record,image="docker.io/niobiumnz/intelliman@sha256:"+"4"*64,
                           image_id="sha256:"+"3"*64)
        self.raw = (caller.json.dumps(self.record,indent=2,sort_keys=True)+"\n").encode()
        self.expected = replace(self.expected,release_record_sha256=caller._sha(self.raw))
        self.git_record = self.raw
        self.routes["/contents/"+caller._RELEASE+"?ref="+SHA] = blob(caller._RELEASE,self.raw)
        self.env["OPERATION"] = caller._HISTORICAL_OPERATION
        self.run["display_title"] = self.latest["display_title"] = caller._HISTORICAL_TITLE
        old_workflow = b"fictional fixed original failed installer workflow\n"
        self.vendor_files = {file:("fictional exact immutable "+file+"\n").encode()
                             for file in (caller.RECIPE,*(path for _,path in caller.MODULES))}
        self.anchor = caller._HistoricalAnchor(
            400,OLD_INSTALL,401,402,git_digest(old_workflow),git_digest(self.old_raw),caller._sha(self.old_raw),
            300,OLD_SOURCE,301,(302,303),
            tuple((file,git_digest(raw)) for file,raw in self.vendor_files.items()))
        self.old_workflow = old_workflow
        self.git_old_raw, self.git_old_blob = self.old_raw, self.anchor.install_workflow_blob
        self.git_old_vendor = dict(self.anchor.vendor_blobs)
        self.git_old_ancestor, self.git_old_compatible = True,True
        self.old_failed = dict(self.installer,id=400,workflow_id=401,head_sha=OLD_INSTALL,conclusion="failure")
        self.old_attempt=deepcopy(self.old_failed)
        old_steps=(caller._STEPS[0],"Verify existing checked public image and one-time identity configuration",
                   caller._STEPS[2],"Apply only exact stopped operator upgrade")
        old_job={"id":402,"name":"Install or verify exact stopped hosted operator","run_id":400,"run_attempt":1,
                 "head_sha":OLD_INSTALL,"head_branch":"main","status":"completed","conclusion":"failure",
                 "steps":[step(name,i,conclusion="failure" if i==4 else "success")
                          for i,name in enumerate(old_steps,1)]}
        prior_pub = dict(self.pub,id=300,head_sha=OLD_SOURCE,workflow_id=301)
        self.old_pub, self.old_pub_attempt = prior_pub,deepcopy(prior_pub)
        old_jobs=deepcopy(self.routes["/actions/runs/100/attempts/1/jobs?per_page=100"])
        for j,i in zip(old_jobs["jobs"],(302,303)):
            j.update(id=i,run_id=300,head_sha=OLD_SOURCE)
        self.routes.update({
            "/actions/runs/400":self.old_failed,"/actions/runs/400/attempts/1":self.old_attempt,
            "/actions/runs/400/attempts/1/jobs?per_page=100":{"total_count":1,"jobs":[old_job]},
            "/contents/"+caller._RELEASE+"?ref="+OLD_INSTALL:blob(caller._RELEASE,self.old_raw),
            "/contents/"+caller._INSTALL+"?ref="+OLD_INSTALL:blob(caller._INSTALL,old_workflow),
            "/actions/runs/300":self.old_pub,"/actions/runs/300/attempts/1":self.old_pub_attempt,
            "/actions/runs/300/attempts/1/jobs?per_page=100":old_jobs,
            "/contents/scripts/ci?ref="+OLD_SOURCE:deepcopy(self.routes["/contents/scripts/ci?ref="+IMAGE_SOURCE]),
            "/contents/"+MARKER+"?ref="+OLD_SOURCE:deepcopy(self.routes["/contents/"+MARKER+"?ref="+IMAGE_SOURCE]),
            **{"/contents/"+file+"?ref="+OLD_INSTALL:blob(file,raw) for file,raw in self.vendor_files.items()},
        })

    def command(self,argv,env,deadline):
        if argv[0]=="/usr/bin/git":
            args=argv[2:]
            special = (args==("show",OLD_INSTALL+":"+caller._RELEASE)
                       or args==("rev-parse",OLD_INSTALL+":"+caller._INSTALL)
                       or args[:2]==("merge-base","--is-ancestor") and args[2] in (OLD_INSTALL,OLD_SOURCE)
                       or args[:4]==("diff","--quiet","--no-ext-diff","--no-textconv") and args[4]==OLD_SOURCE
                       or args[0]=="rev-parse" and ":" in args[1] and
                       args[1].split(":",1)[1] in self.git_old_vendor)
            if special:
                self.commands.append((argv,dict(env)))
                assert argv[1]=="--no-replace-objects" and env["GIT_NO_LAZY_FETCH"]=="1" and env["GIT_ALLOW_PROTOCOL"]==""
                if args==("show",OLD_INSTALL+":"+caller._RELEASE):return self.git_old_raw
                if args==("rev-parse",OLD_INSTALL+":"+caller._INSTALL):return (self.git_old_blob+"\n").encode()
                if args[:2]==("merge-base","--is-ancestor"):
                    if not self.git_old_ancestor:raise ValueError("fictional divergent historical source")
                    return b""
                if args[0]=="diff":
                    assert args[4:7]==(OLD_SOURCE,OLD_INSTALL,"--") and args[7:]==caller.INPUTS
                    if not self.git_old_compatible:raise ValueError("fictional historical Server mismatch")
                    return b""
                return (self.git_old_vendor[args[1].split(":",1)[1]]+"\n").encode()
        return super().command(argv,env,deadline)

    def vendor(self,source,fetch):
        assert source in (SHA,INSTALL_SOURCE,OLD_INSTALL)
        return self.expected.vendor_sha256

    def call(self,entry=None):
        with patch.object(caller,"_HISTORY",self.anchor),patch.object(caller,"_metadata",side_effect=self.metadata), \
             patch.object(caller,"_identity",side_effect=self.identity),patch.object(caller,"_bounded_command",side_effect=self.command), \
             patch.object(common,"_bounded_command",side_effect=self.command),patch.object(caller,"_trusted_executable",side_effect=lambda x:x), \
             patch.object(common,"_trusted_executable",side_effect=lambda x:x),patch.object(caller,"verified_vendor_sha256",side_effect=self.vendor), \
             patch.object(hosted_release,"verified_vendor_sha256",side_effect=self.vendor),patch.object(inventory,"_capture",side_effect=self.capture):
            return (entry or caller._call_historical)(self.expected,self.raw,self.env)


class HistoricalCallerTests(unittest.TestCase):
    def fixture(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        return HistoricalFixture(d.name)

    def refuse(self,f,entry=None):
        with self.assertRaisesRegex(ValueError,"^"+caller._FAILURE.replace(".","[.]")+"$") as error:
            f.call(entry)
        self.assertIsNone(error.exception.__context__)
        self.assertIsNone(error.exception.__cause__)

    def test_distinct_two_record_observation_one_read_and_no_actual_proof(self):
        f=self.fixture()
        f.tags["properties"]["tags"].update(dict(zip(caller.KEYS,(OLD_INSTALL,"400/1",f.expected.vendor_sha256))))
        f.terminal_empty=True
        got=f.call()
        self.assertEqual(got.sample_category,"historical-attempt-model-stopped-candidate")
        self.assertEqual((got.attempted_source_commit,got.attempted_run_id),(OLD_INSTALL,400))
        self.assertEqual((got.terminal_category,got.revision_count,got.observed_replica_count,got.response_count),
                         ("terminal-empty-after-full",2,0,12))
        self.assertEqual(got.historical_receipt_category,"not-confirmed")
        self.assertFalse(any((got.current_selected_model_candidate,got.actual_installed_receipt_verified,
                              got.actual_continuity_verified,got.actual_provenance_verified,
                              got.actual_completeness_verified,got.actual_currentness_verified,
                              got.actual_stopped_release_verified,got.actual_binding_verified,got.authority_verified)))
        self.assertEqual((len(f.captures),len(f.tokens()),len(f.identities)),(1,1,2))
        scope=f.captures[0]
        self.assertEqual(scope.expected.server_image,f.old_record["image"])
        self.assertNotEqual(scope.expected.server_image,f.record["image"])
        self.assertNotIn(scope.release_record_sha256,(f.expected.release_record_sha256,caller._sha(f.old_raw)))
        self.assertNotEqual(scope.observation_identity_sha256,f.expected.observation_identity_sha256)
        self.assertLess(len(f.metadata_calls),caller._MAX_CALLS)
        self.assertGreaterEqual(f.metadata_calls.count("/actions/runs/400"),5)
        self.assertEqual(f.metadata_calls.count("/actions/runs/400/attempts/1"),2)
        for forbidden in (f.expected.subscription,f.expected.tenant,f.expected.operator_principals[0],
                          GH_TOKEN,ARM_TOKEN,f.active["name"],f.expected.azure_config_dir,f.expected.vendor_sha256,
                          scope.release_record_sha256,f.old_record["image"]):
            self.assertNotIn(forbidden,repr(got))
        self.assertFalse(hasattr(got,"receipts"))

    def test_existing_successful_or_reconciled_old_receipt_remains_separate(self):
        for kind,category in (("install","matching-successful-install-candidate"),("reconcile-stopped","reconciled-stopped-only")):
            f=self.fixture();f.installed(kind)
            f.routes["/contents/"+caller._RELEASE+"?ref="+INSTALL_SOURCE]=blob(caller._RELEASE,f.old_raw)
            got=f.call()
            self.assertEqual(got.historical_receipt_category,category)
            self.assertFalse(got.actual_installed_receipt_verified or got.current_selected_model_candidate)
            self.assertEqual(len(f.captures),1)

    def test_mode_and_origin_cannot_switch_or_fall_back(self):
        f=self.fixture();self.refuse(f,caller._call);self.assertFalse(f.commands)
        for key,bad in (("ORIGINATING_RUN_ID","400"),("OPERATION","inspect-native-inventory"),
                        ("STAGE","PROD"),("GITHUB_RUN_ATTEMPT","2")):
            f=self.fixture();f.env[key]=bad;self.refuse(f);self.assertFalse(f.commands)
        f=self.fixture();f.env["OPERATION"]="inspect-native-inventory"
        f.run["display_title"]=f.latest["display_title"]=caller._TITLE
        # Current-selected caller cannot choose a historical image if
        # current live configuration would not match its own pin.
        f.scope=replace(f.scope,expected=replace(f.scope.expected,server_image=f.record["image"]))
        self.refuse(f,caller._call);self.assertEqual(len(f.captures),1)
        self.assertFalse(any("/actions/runs/400" in path for path in f.metadata_calls))

    def test_historical_target_mismatch_refuses_without_current_fallback(self):
        f=self.fixture()
        for model in (f.app,f.active):
            model["properties"]["template"]["containers"][0]["image"]=f.record["image"]
        self.refuse(f);self.assertEqual((len(f.captures),len(f.tokens())),(1,1))
        self.assertEqual(f.captures[0].expected.server_image,f.old_record["image"])

    def test_current_freshness_and_historical_exact_source_precede_bearer(self):
        for key,bad in (("git_changed",True),("git_old_compatible",False),("git_old_ancestor",False),
                        ("git_old_raw",b"{}"),("git_old_blob","9"*40),("git_old_vendor",{caller.RECIPE:"9"*40})):
            f=self.fixture();setattr(f,key,bad);self.refuse(f)
            self.assertFalse(f.tokens());self.assertFalse(f.captures)

    def test_exact_failed_run_publication_and_source_blobs_precede_bearer(self):
        for mutate in (lambda f:f.old_failed.update(run_attempt=2),lambda f:f.old_attempt.update(conclusion="success"),
                       lambda f:f.old_failed.update(workflow_id=99),
                       lambda f:f.old_attempt.update(head_sha="9"*40),
                       lambda f:f.old_attempt["repository"].update(id=1),
                       lambda f:f.routes["/actions/runs/400/attempts/1/jobs?per_page=100"]["jobs"][0]["steps"][-1].update(conclusion="success"),
                       lambda f:f.routes["/contents/"+caller._RELEASE+"?ref="+OLD_INSTALL].update(sha="9"*40),
                       lambda f:f.routes["/contents/"+caller._INSTALL+"?ref="+OLD_INSTALL].update(sha="9"*40),
                       lambda f:f.routes["/contents/"+caller.RECIPE+"?ref="+OLD_INSTALL].update(sha="9"*40),
                       lambda f:f.old_pub.update(run_attempt=2),lambda f:f.old_pub_attempt.update(conclusion="failure"),
                       lambda f:f.routes["/actions/runs/300/attempts/1/jobs?per_page=100"]["jobs"][0].update(id=999)):
            f=self.fixture();mutate(f);self.refuse(f);self.assertFalse(f.tokens());self.assertFalse(f.captures)

    def test_reopen_exact_old_anchor_and_original_receipt_once_no_retry(self):
        for mutate in (lambda f:f.old_failed.update(run_attempt=2),lambda f:f.old_pub.update(conclusion="failure"),
                       lambda f:setattr(f,"git_old_raw",f.old_raw+b" "),lambda f:f.latest.update(run_attempt=2)):
            f=self.fixture();f.capture_mutation=lambda:mutate(f);self.refuse(f)
            self.assertEqual((len(f.captures),len(f.tokens())),(1,1))
        f=self.fixture();f.receipt_mutation=lambda r:replace(r,receipts=r.receipts[:-1])
        self.refuse(f);self.assertEqual((len(f.captures),len(f.tokens())),(1,1))

    def test_fixed_historical_metadata_is_not_an_arbitrary_origin_selector(self):
        f=self.fixture()
        with patch.object(caller,"_HISTORY",f.anchor):
            current=caller._Metadata(f.expected,f.record,GH_TOKEN,99)
            history=caller._Metadata(f.expected,f.record,GH_TOKEN,99,True)
            for path in ("/actions/runs/400","/actions/runs/400/attempts/1",
                         "/contents/"+caller._INSTALL+"?ref="+OLD_INSTALL):
                self.assertFalse(current._allowed(path));self.assertTrue(history._allowed(path))
            for path in ("/actions/runs/999/attempts/1","/actions/runs/400/attempts/2",
                         "/contents/"+caller._INSTALL+"?ref="+OLD_SOURCE,
                         "/contents/"+caller._WORKFLOW+"?ref="+OLD_INSTALL):
                self.assertFalse(history._allowed(path))
                with self.assertRaises(ValueError):history.get(path)
            self.assertEqual(history.count,0)


if __name__=="__main__":
    unittest.main()
