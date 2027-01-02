"""Invented fixed native role/caller sequence; no actual network or credentials."""
from contextlib import ExitStack
from dataclasses import replace
import hashlib
import json
import os
import signal
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import independent_sender_catalog_caller as caller
import independent_sender_catalog_checkout as checkout
import independent_sender_catalog_binding as binding
import independent_sender_catalog_role as role
import independent_sender_catalog_transport as transport
import independent_sender_native_caller as native
import test_independent_sender_native_caller as old
import test_independent_sender_catalog_binding as rows
import test_independent_sender_catalog_role as md


class Fiction:
    def __init__(self,test):
        previous=os.umask(0o022);test.addCleanup(os.umask,previous)
        self.temp=tempfile.TemporaryDirectory();test.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/"_work/intelliman/intelliman";self.root.mkdir(parents=True)
        self.runner=self.root.parents[1]/"_temp";self.runner.mkdir()
        self.event_dir=self.runner/"_github_workflow";self.event_dir.mkdir()
        self.event_path=self.event_dir/"event.json"
        self.home=self.runner/("intelliman-sender-catalog-22-"+"f"*32);self.home.mkdir(mode=0o700)
        self.old=old.Fixture(str(self.home));self.env=dict(self.old.env)
        self.actor={"id":77,"login":"fixture-actor","type":"User"}
        self.event={"ref":"main","workflow":native._WORKFLOW,"repository":{"id":native._REPOSITORY_ID,"full_name":native._REPOSITORY},
                    "sender":self.actor.copy(),"inputs":{"target_environment":"test","operation":caller._OPERATION,"expected_source":old.SHA,"owner_intent_sha256":"9"*64}}
        self.write_event()
        self.expected=caller._ExpectedCatalogInvocation(old.SHA,old.BLOB_SHA,11,22,33,self.old.expected.selection,
               77,"fixture-actor",hashlib.sha256(self.event_path.read_bytes()).hexdigest(),"9"*64,rows._EXPECTED,
               old.TENANT,old.SUB,old.CLIENT,self.old.expected.azure_config_dir,self.old.expected.isolated_home)
        self.env.update({"GITHUB_REF_TYPE":"branch","GITHUB_ACTOR":"fixture-actor","GITHUB_ACTOR_ID":"77","GITHUB_TRIGGERING_ACTOR":"fixture-actor",
          "GITHUB_WORKSPACE":str(self.root),"RUNNER_TEMP":str(self.runner),"GITHUB_EVENT_PATH":str(self.event_path),
          "INTELLIMAN_SENDER_NATIVE_OPERATION":caller._OPERATION,"INTELLIMAN_SENDER_CATALOG_INTENT_SHA256":"9"*64})
        for run in (self.old.run,self.old.latest):run.update({"actor":self.actor.copy(),"triggering_actor":self.actor.copy(),
             "display_title":"Independent TEST sender catalog readback","name":"Independent TEST sender catalog readback","head_commit":{"id":old.SHA}})
        self.old.job["steps"][-1]["name"]=caller._STEPS[-1]
        for step in self.old.job["steps"]:step["number"]+=1
        self.old.job["steps"].insert(0,{"name":"Run actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803","number":1,"status":"completed","conclusion":"success"})
        self.old.job["workflow_name"]="Independent TEST sender catalog readback"
        self.old.routes.update({"/actions/runs/22/approvals":[],"/environments/test":{"name":"test","id":44,
            "deployment_branch_policy":{"protected_branches":False,"custom_branch_policies":True},"protection_rules":[{"type":"branch_policy"}]},
            "/environments/test/deployment-branch-policies":{"total_count":1,"branch_policies":[{"type":"branch","name":"main"}]}})
        self.history_body=md._BODY.replace(md._ACCOUNT,rows._ACCOUNT).replace(md._ALIAS,rows._GROUP)
        self.history=md._comment(self.history_body);self.permission=replace(md._arm(),path=role.permission_path(old.SUB))
        self.final_history=self.history;self.final_permission=self.permission
        self.capture=transport._CatalogCapture(binding.derive_candidate(rows._EXPECTED,rows._package(True)),rows._package(True))
        self.calls=[];self.history_count=0;self.permission_count=0;self.after_capture=lambda:None;self.after_permission=lambda:None;self.after_storage=lambda:None
        self.state=old.SELECTION.source_commit

    def write_event(self):self.event_path.write_bytes(json.dumps(self.event,sort_keys=True).encode())

    def local(self,source,workflow,raw,home,deadline):
        self.calls.append("checkout")
        if (source,workflow,raw,home)!=(old.SHA,old.BLOB_SHA,old.RECORD,str(self.home)):raise AssertionError("wrong local scope")
        return self.state

    def meta(self,path,token,deadline):
        self.calls.append("native");return self.old.metadata(path,token,deadline)

    def write_cli(self,args,env,deadline):
        if args[1:4]==("account","get-access-token","--resource") and args[4]=="https://storage.azure.com/":
            assert args==("/usr/bin/az","account","get-access-token","--resource","https://storage.azure.com/","--subscription",old.SUB,"--query","accessToken","--only-show-errors","--output","json")
            assert env==native._basic_env(str(self.home)) | {"AZURE_CONFIG_DIR":self.old.expected.azure_config_dir,"AZURE_EXTENSION_USE_DYNAMIC_INSTALL":"no","AZURE_CORE_COLLECT_TELEMETRY":"no","AZURE_CORE_ONLY_SHOW_ERRORS":"yes"}
            self.calls.append("storage");self.after_storage();return b'"invented.storage.bearer"'
        if args[1:4]==("account","get-access-token","--resource"):self.calls.append("arm")
        else:self.calls.append("account")
        return self.old.command(args,env,deadline)

    def historical(self,token,deadline):
        assert token=="invented-gh-token";self.calls.append("history");self.history_count+=1
        return self.history if self.history_count==1 else self.final_history

    def permissions(self,subscription,token,deadline):
        assert subscription==old.SUB and token=="invented.arm.bearer";self.calls.append("permission");self.permission_count+=1
        if self.permission_count==1:self.after_permission();return self.permission
        return self.final_permission

    def collect(self,expected,token,deadline):
        assert expected==rows._EXPECTED and token=="invented.storage.bearer";self.calls.append("table");self.after_capture();return self.capture

    def open(self,stack):
        for obj,key,value in ((native,"_ROOT",self.root),(checkout,"_verify_checkout",self.local),
                (transport,"_native_metadata",self.meta),(native,"_bounded_command",self.write_cli),
                (native,"_trusted_executable",lambda v:v),(transport,"_historical",self.historical),
                (transport,"_permission",self.permissions),(transport,"_collect",self.collect),
                (role,"_HISTORICAL_BYTES",len(self.history_body.encode())),(role,"_HISTORICAL_SHA256",hashlib.sha256(self.history_body.encode()).hexdigest()),
                (caller,"_attempted",set())):stack.enter_context(patch.object(obj,key,value))
        return lambda:caller._call(self.expected,old.RECORD,self.env)


class CallerTests(unittest.TestCase):
    def reject(self,run):
        with self.assertRaisesRegex(ValueError,"^Independent protected TEST sender catalog caller is unconfirmed[.]$") as err:run()
        self.assertIsNone(err.exception.__cause__);self.assertIsNone(err.exception.__context__)

    def test_exact_private_call_once_and_all_actual_facts_false(self):
        f=Fiction(self)
        with ExitStack() as stack:
            run=f.open(stack);result=run();self.assertEqual(result.private_binding(),f.capture.binding.private_binding())
            self.assertEqual(f.calls.count("table"),1);self.assertEqual(f.calls.count("storage"),1);self.assertEqual(f.calls.count("arm"),1)
            self.assertEqual(f.calls.count("history"),2);self.assertEqual(f.calls.count("permission"),2)
            self.assertEqual(f.calls.count("checkout"),3)  # initial, pre-Table, final only
            self.assertLess(f.calls.index("history"),f.calls.index("arm"));self.assertLess(f.calls.index("permission"),f.calls.index("storage"));self.assertLess(f.calls.index("storage"),f.calls.index("table"))
            for key in ("actual_provenance_verified","actual_completeness_verified","actual_currentness_verified","actual_continuity_verified","actual_permission_verified","actual_approval_verified","actual_custody_verified","actual_provider_membership_verified","authority_verified"):
                self.assertIs(getattr(result,key),False)
            for raw in (rows._ACCOUNT,rows._GROUP,rows._IDENTITY,rows._ADDRESS,old.SUB,"invented.storage.bearer"):
                self.assertNotIn(raw,repr(result))
            before=f.calls.copy();self.reject(run);self.assertEqual(f.calls,before)

    def test_catalog_native_scope_never_uses_historical_management_entry(self):
        f=Fiction(self)
        with ExitStack() as stack:
            run=f.open(stack)
            old_entry=stack.enter_context(patch.object(native,"_native",side_effect=AssertionError("historical management entry")))
            old_metadata=stack.enter_context(patch.object(native,"_metadata",side_effect=AssertionError("historical management transport")))
            result=run();old_entry.assert_not_called();old_metadata.assert_not_called()
            self.assertEqual(result.private_binding(),f.capture.binding.private_binding());self.assertEqual(f.calls.count("table"),1)

    def test_prepermission_wrong_historical_body_or_actor_never_storage(self):
        for ch in (md._comment("invented wrong body"),md._comment(md._BODY,author_association="MEMBER")):
            f=Fiction(self);f.history=ch
            with ExitStack() as stack:self.reject(f.open(stack))
            self.assertEqual(f.calls.count("history"),1);self.assertNotIn("arm",f.calls);self.assertNotIn("storage",f.calls);self.assertNotIn("table",f.calls)

    def test_permission_denial_broad_or_management_only_no_storage(self):
        for value in (replace(md._arm(),status=403),md._arm({"value":[md._MANAGEMENT]}),md._arm({"value":[{**md._DATA,"dataActions":["*"]}]})):
            f=Fiction(self);f.permission=replace(value,path=role.permission_path(old.SUB))
            with ExitStack() as stack:
                run=f.open(stack);self.reject(run);before=f.calls.copy();self.reject(run);self.assertEqual(f.calls,before)
            self.assertIn("arm",f.calls);self.assertEqual(f.calls.count("permission"),1);self.assertNotIn("storage",f.calls);self.assertNotIn("table",f.calls)

    def test_late_native_or_source_after_permission_or_storage_refuses_before_data(self):
        f=Fiction(self);f.after_permission=lambda:f.old.latest["actor"].update(id=78)
        with ExitStack() as stack:self.reject(f.open(stack))
        self.assertNotIn("storage",f.calls);self.assertNotIn("table",f.calls)
        f=Fiction(self);f.after_storage=lambda:setattr(f,"state","0"*40)
        with ExitStack() as stack:self.reject(f.open(stack))
        self.assertIn("storage",f.calls);self.assertNotIn("table",f.calls)

    def test_late_historical_permission_or_current_native_drift_returns_no_result(self):
        for change in (lambda f:setattr(f,"final_permission",replace(md._arm({"value":[md._DATA]}),path=role.permission_path(old.SUB))),
                       lambda f:setattr(f,"final_history",md._comment("wrong final original")),
                       lambda f:setattr(f,"after_capture",lambda:f.old.latest.update(run_attempt=2))):
            f=Fiction(self);change(f)
            with ExitStack() as stack:self.reject(f.open(stack))
            self.assertEqual(f.calls.count("table"),1)

    def test_event_actor_scope_and_old_management_step_refuse_before_read(self):
        for change in (lambda f:f.env.update(GITHUB_ACTOR_ID="78"),lambda f:f.env.update(INTELLIMAN_SENDER_CATALOG_INTENT_SHA256="8"*64),
                       lambda f:f.env.update(INTELLIMAN_SENDER_NATIVE_OPERATION="other"),lambda f:f.event_path.write_bytes(b"{}"),
                       lambda f:f.env.update(GITHUB_WORKSPACE="/invented/other")):
            f=Fiction(self);change(f)
            with ExitStack() as stack:self.reject(f.open(stack))
            self.assertEqual(f.calls,[])
        f=Fiction(self);f.old.job["steps"][-1]["name"]=native._STEPS[-1]
        with ExitStack() as stack:self.reject(f.open(stack))
        self.assertNotIn("account",f.calls);self.assertNotIn("history",f.calls)

    def test_repin_wrong_event_body_still_refuses_and_original_replay_required(self):
        f=Fiction(self);f.event["inputs"]["operation"]="other";f.write_event();f.expected=replace(f.expected,event_sha256=hashlib.sha256(f.event_path.read_bytes()).hexdigest())
        with ExitStack() as stack:self.reject(f.open(stack))
        self.assertEqual(f.calls,[])
        f=Fiction(self);f.capture=replace(f.capture,original_responses=tuple())
        with ExitStack() as stack:self.reject(f.open(stack))
        self.assertEqual(f.calls.count("table"),1)

    def test_ambient_reaper_and_native_task_ambiguity_refuse_before_any_command(self):
        for guard in (patch.object(caller.signal,"getsignal",return_value=signal.SIG_IGN),
                      patch.object(caller.os,"listdir",return_value=[str(os.getpid()),"foreign-native-thread"])):
            f=Fiction(self)
            with ExitStack() as stack:
                run=f.open(stack);stack.enter_context(guard);self.reject(run)
            self.assertEqual(f.calls,[])

    def test_independently_repinned_native_event_intent_reference_mismatch_refuses(self):
        for inputs in ({"owner_intent_sha256":"8"*64},{"owner_intent_sha256":None},{"unexpected":"invented"}):
            f=Fiction(self);f.event["inputs"].update(inputs);f.write_event()
            f.expected=replace(f.expected,event_sha256=hashlib.sha256(f.event_path.read_bytes()).hexdigest())
            with ExitStack() as stack:self.reject(f.open(stack))
            self.assertEqual(f.calls,[])

    def test_native_policy_run_workflow_names_and_late_exact_environment_drift_refuse(self):
        # Actual native same-repository run-name semantics (historical
        # workflow 467768722/run 53304685627): workflow definition name is
        # distinct from run.name/display_title and job.workflow_name, which
        # report the exact selected dynamic run-name. Keep both identities.
        for change in (lambda f:f.old.routes["/actions/workflows/independent-sender-native-readback.yml"].update(name="Independent TEST sender catalog readback"),
                       lambda f:f.old.latest.update(name=native._WORKFLOW_NAME),lambda f:f.old.latest.update(head_commit={"id":"0"*40}),
                       lambda f:f.old.job.update(workflow_name=native._WORKFLOW_NAME),lambda f:f.old.routes["/environments/test/deployment-branch-policies"]["branch_policies"][0].update(name="other"),
                       lambda f:f.old.routes["/actions/runs/22/approvals"].append({"state":"approved"})):
            f=Fiction(self);change(f)
            with ExitStack() as stack:self.reject(f.open(stack))
            self.assertNotIn("account",f.calls);self.assertNotIn("table",f.calls)
        f=Fiction(self);f.after_permission=lambda:f.old.routes["/environments/test"].update(id=45)
        with ExitStack() as stack:self.reject(f.open(stack))
        self.assertNotIn("storage",f.calls);self.assertNotIn("table",f.calls)
        f=Fiction(self);f.after_capture=lambda:f.old.routes["/environments/test"].update(id=45)
        with ExitStack() as stack:self.reject(f.open(stack))
        self.assertEqual(f.calls.count("table"),1)

    def test_hard_native_same_fixed_get_route_only(self):
        for path in ("", "/branches/main","/actions/workflows/independent-sender-native-readback.yml",
                     "/contents/.github/workflows/independent-sender-native-readback.yml?ref="+old.SHA,
                     "/actions/runs/22","/actions/runs/22/attempts/1","/actions/runs/22/attempts/1/jobs?per_page=100","/actions/runs/22/approvals",
                     "/environments/test","/environments/test/deployment-branch-policies"):
            self.assertEqual(transport._request("native",native_path=path),("api.github.com","/repos/niobium-nz/intelliman"+path))
        for path in ("https://other.invalid/", "/branches/other","/contents/other?ref="+old.SHA,"/actions/runs/22/attempts/2","/actions/runs/22/attempts/1/jobs?per_page=100&page=2","/actions/runs/22/artifacts","/environments/prod","/environments/test/secrets"):
            with self.assertRaises(ValueError):transport._request("native",native_path=path)
        with patch.object(transport,"_read_wire",return_value=transport._Wire(200,(("Content-Type","application/json"),),b'{"invented":true}')) as read:
            self.assertEqual(transport._native_metadata("/branches/main","fictional",999),{"invented":True});read.assert_called_once_with("native","fictional",999,native_path="/branches/main")


if __name__=="__main__":unittest.main()
