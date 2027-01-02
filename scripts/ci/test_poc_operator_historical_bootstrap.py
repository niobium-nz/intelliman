"""Fictional protected event/source/gate and intercepted historical call only."""
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import poc_operator_historical_bootstrap as bootstrap
import poc_operator_native_caller as caller
from onboarding_vendor_provenance import git_digest, RECIPE, MODULES, verified_vendor_sha256
from test_poc_operator_native_caller import Fixture, SHA, IMAGE_SOURCE, GH_TOKEN, WORKFLOW, blob, step


class NativeFixture(Fixture):
    def __init__(self,folder):
        self.root=Path(folder)/"intelliman"/"intelliman"
        self.root.mkdir(parents=True,mode=0o700)
        self.gitdir=self.root/".git";self.gitdir.mkdir(mode=0o700)
        for path in ("objects","objects/info","objects/pack"):self.gitdir.joinpath(path).mkdir(mode=0o700)
        self.gitdir.joinpath("config").touch(mode=0o600)
        self.temp=Path(folder)/"_temp";self.temp.mkdir(mode=0o700)
        events=self.temp/"_github_workflow";events.mkdir(mode=0o700)
        home=self.temp/("intelliman-operator-historical-22-"+"e"*32);home.mkdir(mode=0o700)
        super().__init__(str(home))
        self.event_path=events/"event.json"
        self.env.update(OPERATION=caller._HISTORICAL_OPERATION,GITHUB_REF_TYPE="branch",
                        GITHUB_ACTOR_ID="55",GITHUB_WORKSPACE=str(self.root),RUNNER_TEMP=str(self.temp),
                        GITHUB_EVENT_PATH=str(self.event_path))
        actor={"id":55,"type":"User"}
        for v in (self.run,self.latest):
            v.update(name=caller._HISTORICAL_TITLE,display_title=caller._HISTORICAL_TITLE,
                     head_commit={"id":SHA},actor=deepcopy(actor),triggering_actor=deepcopy(actor))
        self.job["workflow_name"]=caller._HISTORICAL_TITLE
        self.event={"ref":"main","workflow":caller._WORKFLOW,"repository":deepcopy(self.run["repository"]),
            "sender":actor,"inputs":{"target_environment":"test","operation":caller._HISTORICAL_OPERATION,
            "window_minutes":"30","expected_source":SHA,"originating_run_id":""}}
        self.write_event()
        self.target={"name":"test","id":88,"protection_rules":[{"type":"branch_policy"}],
                     "deployment_branch_policy":{"protected_branches":False,"custom_branch_policies":True}}
        self.branches={"total_count":1,"branch_policies":[{"name":"main","type":"branch"}]}
        self.reviews=[]
        self.routes.update({"/environments/test":self.target,"/environments/test/deployment-branch-policies":self.branches,
                            "/actions/runs/22/approvals":self.reviews})
        source=Path(__file__).resolve().parents[2]
        self.files={p:(source/p).read_bytes() for p in (RECIPE,*(path for _,path in MODULES))}
        self.files.update({caller._WORKFLOW:WORKFLOW,caller._RELEASE:self.raw})
        for p,raw in self.files.items():self.routes["/contents/"+p+"?ref="+SHA]=blob(p,raw)
        self.vendor_sha=verified_vendor_sha256(SHA,lambda path:self.routes["/"+path])
        self.config_names=b"core.repositoryformatversion\0core.filemode\0"
        self.sparse=b"false\n";self.filemode=b"true\n";self.replaced=b"";self.index=b"H scripts/ci/fictional.py\0"
        self.calls=[];self.mutate=lambda:None

    def write_event(self):
        self.event_path.write_text(json.dumps(self.event),encoding="utf-8");self.event_path.chmod(0o600)

    def preparing(self):
        self.job["steps"]=[step(name,n,"completed" if n==1 else "in_progress" if n==2 else "queued",
                              "success" if n==1 else None) for n,name in enumerate(caller._STEPS,1)]

    def approved(self):
        self.target["protection_rules"].append({"type":"required_reviewers","prevent_self_review":True,
                                               "reviewers":[{"type":"User","reviewer":{"type":"User","id":77}}]})
        self.target["can_admins_bypass"]=False
        self.reviews.append({"state":"approved","user":{"type":"User","id":77},"environments":[{"name":"test","id":88}]})

    def command(self,argv,env,deadline):
        self.commands.append(argv)
        assert argv[:2]==("/usr/bin/git","--no-replace-objects") and deadline>0
        assert env["GIT_NO_LAZY_FETCH"]=="1" and env["GIT_ALLOW_PROTOCOL"]=="" and env["GIT_CONFIG_GLOBAL"]=="/dev/null"
        assert not set(env)&{"GH_TOKEN","GITHUB_TOKEN","PYTHONPATH","HTTPS_PROXY"}
        a=argv[2:]
        if a==("rev-parse","--show-toplevel"):return (str(self.root)+"\n").encode()
        if a==("rev-parse","--absolute-git-dir"):return (str(self.gitdir)+"\n").encode()
        if a==("rev-parse","HEAD"):return (self.git_head+"\n").encode()
        if a==("rev-parse","--is-shallow-repository"):return b"true\n" if self.git_shallow else b"false\n"
        if a[:2]==("config","--local"):
            if a[2:]==("--no-includes","--null","--name-only","--list"):return self.config_names
            if a[2:]==("--get-all","core.sparsecheckout"):return self.sparse
            if a[2:]==("--no-includes","--get-all","core.filemode"):return self.filemode
        if a[0]=="for-each-ref":return self.replaced
        if a==("ls-files","-v","-z"):return self.index
        if a[:3]==("-c","core.fsmonitor=false","status"):return self.git_dirty
        if a[0] in ("show","rev-parse") and a[1].startswith(SHA+":"):
            raw=self.files[a[1].split(":",1)[1]]
            return raw if a[0]=="show" else (git_digest(raw)+"\n").encode()
        if a[:2]==("cat-file","-t"):return b"commit\n"
        if a[:2]==("merge-base","--is-ancestor"):
            if not self.git_ancestor:raise ValueError("fictional missing commit")
            return b""
        if a[:4]==("diff","--quiet","--no-ext-diff","--no-textconv"):
            if self.git_changed:raise ValueError("fictional stale source")
            return b""
        raise AssertionError("Unexpected command")

    def collect(self,expected,raw,env):
        self.calls.append(expected)
        assert raw==self.raw and expected.release_record_sha256==caller._sha(raw)
        assert expected.tenant==self.expected.tenant and expected.subscription==self.expected.subscription
        assert expected.application_client==self.expected.application_client and expected.operator_principals==self.expected.operator_principals
        assert expected.workflow_blob_sha==git_digest(WORKFLOW) and expected.vendor_sha256==self.vendor_sha
        assert (expected.workflow_id,expected.run_id,expected.job_id)==(11,22,33)
        assert expected.azure_config_dir==self.env["AZURE_CONFIG_DIR"] and env["GH_TOKEN"]==GH_TOKEN
        self.mutate()
        return caller._UnqualifiedHistoricalObservation(SHA,22,caller._HISTORY.install_source,caller._HISTORY.install_run,
             "terminal-empty-after-full",20,0,29,"not-confirmed")

    def invoke(self,preflight=False):
        with patch.object(bootstrap,"_ROOT",self.root),patch.object(bootstrap,"_trusted_executable",side_effect=lambda x:x), \
             patch.object(bootstrap,"_bounded_command",side_effect=self.command),patch.object(caller,"_metadata",side_effect=self.metadata), \
             patch.object(caller,"_call_historical",side_effect=self.collect),patch.object(caller,"_call",side_effect=AssertionError("no fallback")):
            return (bootstrap._preflight if preflight else bootstrap._run)(self.env)


class BootstrapTests(unittest.TestCase):
    def fixture(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
        return NativeFixture(d.name)

    def refuse(self,f,preflight=False,called=False):
        with self.assertRaisesRegex(ValueError,"^"+bootstrap._FAILURE.replace(".","[.]")+"$") as exc:
            f.invoke(preflight)
        self.assertIsNone(exc.exception.__context__);self.assertIsNone(exc.exception.__cause__)
        self.assertEqual(len(f.calls),int(called))

    def test_fixed_refusal_category_without_private_exception_text(self):
        for mutate,stage in ((lambda f:f.env.update(STAGE="PROD"),"bootstrap-context"),
                             (lambda f:f.event.update(ref="other"),"bootstrap-event"),
                             (lambda f:setattr(f,"git_dirty",b"?? fictional-private\0"),"bootstrap-checkout-status"),
                             (lambda f:f.target.update(name="prod"),"bootstrap-native")):
            f=self.fixture();f.preparing();mutate(f);f.write_event()
            with self.assertRaises(bootstrap._StageFailure) as exc:f.invoke(True)
            self.assertEqual(exc.exception.stage,stage);self.assertEqual(str(exc.exception),bootstrap._FAILURE)
            self.assertIsNone(exc.exception.__cause__);self.assertIsNone(exc.exception.__context__);self.assertEqual(f.calls,[])

    def test_private_preflight_active_confirmation_before_login_only(self):
        f=self.fixture();f.preparing();self.assertIs(f.invoke(True),True);self.assertEqual(f.calls,[])
        f.event["inputs"].pop("originating_run_id");f.write_event();self.assertIs(f.invoke(True),True)
        f.job["steps"][2].update(status="completed",conclusion="success");self.refuse(f,True)

    def test_private_actual_job_binds_one_historical_call_and_closed_output(self):
        f=self.fixture();f.approved();result=f.invoke();self.assertEqual(len(f.calls),1)
        self.assertEqual(result["sample_category"],"historical-attempt-model-stopped-candidate")
        self.assertEqual(result["attempted_run_id"],caller._HISTORY.install_run)
        self.assertEqual((result["revision_count"],result["observed_replica_count"],result["response_count"]),(20,0,29))
        self.assertEqual(len(result),19)
        self.assertTrue(all(v is False for k,v in result.items() if k.startswith("actual_") or k in ("authority_verified","current_selected_model_candidate")))
        self.assertNotIn(f.expected.tenant,json.dumps(result));self.assertNotIn(str(f.temp),json.dumps(result))
        self.assertNotIn(GH_TOKEN,json.dumps(result));self.assertNotIn(f.vendor_sha,json.dumps(result))
        self.assertEqual(f.metadata_calls.count("/actions/runs/22/approvals"),3)
        self.assertEqual(f.metadata_calls.count("/actions/runs/22/attempts/1/jobs?per_page=100"),3)

    def test_wrong_native_inputs_or_private_role_refuse_before_collection(self):
        for key,bad in (("STAGE","PROD"),("GITHUB_RUN_ATTEMPT","2"),("GITHUB_EVENT_NAME","schedule"),
            ("GITHUB_REF_TYPE","tag"),("OPERATION","inspect-native-inventory"),("EXPECTED_PARENT_SOURCE",""),
            ("ORIGINATING_RUN_ID","44"),("WINDOW_MINUTES","20"),("GITHUB_ACTOR_ID","56"),
            ("ONBOARDING_ENTRA_CLIENT_ID","bad"),("HOME","/tmp"),("AZURE_CONFIG_DIR","/tmp"),
            ("GITHUB_EVENT_PATH","/tmp/event.json")):
            with self.subTest(key=key):
                f=self.fixture();f.env[key]=bad;self.refuse(f)
        f=self.fixture();Path(f.env["HOME"]).chmod(0o755);self.refuse(f)

    def test_original_event_and_exact_input_set(self):
        for key,bad in (("ref","refs/tags/main"),("workflow",".github/workflows/other.yml"),("sender",{"type":"Bot","id":55}),
                        ("repository",{"id":1,"full_name":caller._REPO})):
            f=self.fixture();f.event[key]=bad;f.write_event();self.refuse(f)
        for key,bad in (("expected_source",""),("target_environment","prod"),("window_minutes",30),("originating_run_id","123"),("other","secret")):
            f=self.fixture();f.event["inputs"][key]=bad;f.write_event();self.refuse(f)
        f=self.fixture();f.event_path.write_text('{"ref":"main","ref":"main"}');self.refuse(f)
        f=self.fixture();f.event_path.chmod(0o666);self.refuse(f)
        f=self.fixture();p=f.event_path;p.rename(p.with_name("other.json"));p.symlink_to(p.with_name("other.json"));self.refuse(f)
        f=self.fixture();p=f.event_path;p.with_name("other.json").hardlink_to(p);self.refuse(f)

    def test_complete_local_git_not_partial_sparse_replaced_or_detached_pin(self):
        for attr,bad in (("git_shallow",True),("filemode",b"false\n"),("git_dirty",b"?? fictional\n"),("git_ancestor",False),("git_changed",True),
                         ("config_names",b"remote.origin.promisor\0"),("config_names",b"extensions.partialclone\0"),
                         ("config_names",b"filter.foo.clean\0"),("replaced",b"refs/replace/fictional\n"),
                         ("index",b"S hidden\0"),("index",b"h hidden\0")):
            f=self.fixture();setattr(f,attr,bad);self.refuse(f)
        f=self.fixture();f.config_names=b"core.sparsecheckout\0";f.sparse=b"true\n";self.refuse(f)
        f=self.fixture();f.config_names=b"core.sparsecheckout\0";self.assertEqual(f.invoke()["run_id"],22)
        f=self.fixture();f.files[caller._RELEASE]=f.raw+b"\n";self.refuse(f)
        f=self.fixture();f.files[RECIPE]=b"fictional unknown recipe";self.refuse(f)
        f=self.fixture();f.gitdir.joinpath("objects/pack/fictional.promisor").touch();self.refuse(f)
        f=self.fixture();folder=f.gitdir/"objects";folder.rename(f.gitdir/"alternate");folder.symlink_to(f.gitdir/"alternate");self.refuse(f)

    def test_native_current_actor_attempt_job_and_policy_refusal(self):
        for mutate in (lambda f:f.latest.update(run_attempt=2),lambda f:f.run.update(head_commit={"id":"f"*40}),
            lambda f:f.run.update(triggering_actor={"id":56,"type":"User"}),lambda f:f.job.update(workflow_name="foreign"),
            lambda f:f.job["steps"][0].update(conclusion="failure"),lambda f:f.job["steps"][2].update(status="in_progress"),
            lambda f:f.branches.update(total_count=2),lambda f:f.target.update(name="prod"),
            lambda f:f.target.update(protection_rules=[{"type":"wait_timer"}]),lambda f:f.routes.pop("/actions/runs/22/approvals")):
            f=self.fixture();mutate(f);self.refuse(f)
        f=self.fixture();f.approved();f.reviews.clear();self.refuse(f)
        f=self.fixture();f.approved();f.reviews[0]["user"]["id"]=55;self.refuse(f)

    def test_post_collection_disagreement_never_reports_positive_or_retries(self):
        for mutate in (lambda f:f.latest.update(run_attempt=2),lambda f:f.target.update(id=99),
            lambda f:f.env.update(GITHUB_ACTOR_ID="56"),lambda f:f.event_path.write_text("{}"),
            lambda f:setattr(f,"git_shallow",True)):
            f=self.fixture();f.mutate=lambda:mutate(f);self.refuse(f,called=True)

    def test_bootstrap_metadata_separate_fixed_route_budget_and_old_role_unchanged(self):
        plan=caller._BootstrapMetadata(SHA,22,GH_TOKEN,100)
        for path in ("/environments/test","/environments/test/deployment-branch-policies","/actions/runs/22/approvals"):
            self.assertTrue(plan._allowed(path))
        for path in ("/environments/prod","/actions/runs/23/approvals","/actions/runs/22/attempts/2","/user","/contents/README.md?ref="+SHA):
            with patch.object(caller.ssl,"SSLContext") as tls:
                with self.assertRaises(ValueError):caller._metadata(path,GH_TOKEN,100,plan)
                tls.assert_not_called()
        f=self.fixture();old=caller._Metadata(f.expected,f.record,GH_TOKEN,100)
        self.assertFalse(old._allowed("/environments/test"));self.assertFalse(old._allowed("/actions/runs/22/approvals"))
        plan.count=60
        with self.assertRaises(ValueError):plan.get("")

    def test_categorical_refuses_wrong_shape_or_counts(self):
        f=self.fixture();f.invoke();expected=f.calls[0]
        value=caller._UnqualifiedHistoricalObservation(SHA,22,caller._HISTORY.install_source,caller._HISTORY.install_run,
                                                  "nonempty-final",20,0,28,"not-confirmed")
        for bad in (replace(value,response_count=27),replace(value,observed_replica_count=1),
                    replace(value,attempted_run_id=22),replace(value,historical_receipt_category="actual"),{"run_id":22}):
            with self.assertRaises(ValueError):bootstrap._categorical(bad,expected)


if __name__=="__main__":unittest.main()
