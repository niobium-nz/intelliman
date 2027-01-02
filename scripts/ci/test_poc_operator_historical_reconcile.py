"""Invented exact native recovery, tag response and receipt-reopening tests."""
import ast
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import hosted_release
import independent_sender_native_caller as common
import poc_operator_historical_bootstrap as bootstrap
import poc_operator_historical_prior as prior
import poc_operator_historical_reconcile as repair
import poc_operator_historical_reopen as reopen
import poc_operator_native_caller as native
import poc_operator_native_inventory as inventory
from test_poc_operator_historical_prior import PriorFixture, PRIOR_INSTALL, raw_json
from test_poc_operator_historical_bootstrap import NativeFixture
from test_poc_operator_native_caller import SHA, GH_TOKEN, ARM_TOKEN, blob, step
from test_independent_sender_native_producer import Response, Connection


class RecoveryFixture(PriorFixture):
    def __init__(self,home):
        super().__init__(home)
        self.expected=replace(self.expected,workflow_id=self.prior_anchor.install_workflow_id,
                              vendor_sha256=self.scope.expected.vendor_bootstrap_sha256)
        self.live_tags=dict(zip(native.KEYS,(PRIOR_INSTALL,"600/1",self.expected.vendor_sha256)))|{"ordinary":"untouched"}
        self.tags["properties"]["tags"]=dict(self.live_tags)
        self.pub["workflow_id"]=self.prior_anchor.publication_workflow_id
        self.routes["/actions/runs/100"]=deepcopy(self.pub)
        self.writes=[];self.fences=0;self.ambiguous=False;self.drift=False;self.model_drift=False;self.prewrite_drift=False;self.terminal_empty=True
        self.source_bodies={path:("invented source "+path+"\n").encode() for path in reopen._PINS}
        self.pins={p:(native.git_digest(raw),native._sha(raw)) for p,raw in self.source_bodies.items()}
        for path,raw in self.source_bodies.items():self.routes["/contents/"+path+"?ref="+SHA]=blob(path,raw)
        actor={"id":55,"type":"User"}
        run=dict(self.run,id=22,workflow_id=self.expected.workflow_id,head_branch="main",
                 path=native._INSTALL,name=native._RECONCILE_TITLE,display_title=native._RECONCILE_TITLE,
                 head_commit={"id":SHA},actor=actor,triggering_actor=actor,
                 status="completed",conclusion="success")
        job=dict(self.job,name=native._INSTALL_JOB,workflow_name=native._RECONCILE_TITLE,
                 status="completed",conclusion="success",steps=[step(n,i) for i,n in enumerate(native._INSTALL_STEPS,1)])
        self.routes.update({"/actions/runs/22":run,"/actions/runs/22/attempts/1":deepcopy(run),
                            "/actions/runs/22/attempts/1/jobs?per_page=100":{"jobs":[job],"total_count":1}})

    def metadata(self,path,token,deadline,plan,*,original=False):
        assert token==GH_TOKEN and plan._allowed(path)
        self.metadata_calls.append(path)
        if original:return self.metadata_raw[path]
        return deepcopy(self.routes[path])

    def vendor(self,source,fetch):return self.expected.vendor_sha256

    def fence(self):self.fences+=1

    def merge(self,scope,bearer,e,deadline,seen):
        assert e==self.expected and bearer==ARM_TOKEN
        value=dict(zip(native.KEYS,(e.source_commit,str(e.run_id)+"/1",e.vendor_sha256)))
        self.writes.append(value);self.tags["properties"]["tags"].update(value)
        if self.drift:self.tags["properties"]["tags"]["other"]="foreign"
        if self.model_drift:self.older["properties"]["provisioningError"]="invented changed historical row"
        if self.ambiguous:raise OSError("invented uncertain write")
        return dict(self.tags["properties"]["tags"]),frozenset(("7"*64,"8"*64))

    def read(self,scope,request,bearer,client,deadline,maximum):
        if self.prewrite_drift and request.role=="tags-after" and len(self.reads)==12:
            self.tags["properties"]["tags"]["other"]="foreign"
        return super().read(scope,request,bearer,client,deadline,maximum)

    def invoke(self,reset=True):
        if reset:repair._ATTEMPTED.clear()
        with patch.object(native,"_HISTORY",self.anchor),patch.object(prior,"_PREDECESSOR",self.prior_anchor), \
             patch.object(native,"_metadata",side_effect=self.metadata),patch.object(native,"_historical_checkout",return_value=(self.old_raw,self.old_record)), \
             patch.object(prior,"_checkout_prior",return_value=(self.prior_raw,self.prior_record)), \
             patch.object(native,"verified_vendor_sha256",side_effect=self.vendor),patch.object(hosted_release,"verified_vendor_sha256",side_effect=self.vendor), \
             patch.object(native,"_identity",side_effect=self.identity),patch.object(common,"_bounded_command",side_effect=self.command), \
             patch.object(common,"_trusted_executable",side_effect=lambda x:x),patch.object(inventory,"_capture",side_effect=self.capture), \
             patch.object(inventory,"_https_read",side_effect=self.read),patch.object(repair,"_merge_tags",side_effect=self.merge):
            return repair._execute(self.expected,self.raw,GH_TOKEN,10**12,self.fence)

    def reopen(self,stage="TEST"):
        tags=dict(zip(native.KEYS,(SHA,"22/1",self.expected.vendor_sha256)))
        def fetch(path):return deepcopy(self.routes["/"+path])
        with patch.object(native,"_HISTORY",self.anchor),patch.object(prior,"_PREDECESSOR",self.prior_anchor), \
             patch.object(reopen,"_PINS",self.pins),patch.object(native,"verified_vendor_sha256",side_effect=self.vendor), \
             patch.object(hosted_release,"verified_vendor_sha256",side_effect=self.vendor):
            return hosted_release.installed_release_record(tags,stage,fetch)


class RecoveryTests(unittest.TestCase):
    def fixture(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
        self.addCleanup(repair._ATTEMPTED.clear)
        return RecoveryFixture(d.name)

    def refuse(self,f,**kw):
        with self.assertRaisesRegex(ValueError,"^Fixed historical TEST stopped reconciliation is unconfirmed[.]$") as e:
            f.invoke(**kw)
        self.assertIsNone(e.exception.__context__)
        self.assertIsNone(e.exception.__cause__)

    def test_exact_prior_single_write_and_complete_old_pre_post(self):
        f=self.fixture();result=f.invoke()
        self.assertEqual(result.status,"reconciled-stopped-only")
        self.assertTrue(result.recovery_receipt_written)
        self.assertFalse(any((result.install_qualified,result.promotion_qualified,result.operator_start_requested,
                             result.actual_continuity_verified,result.actual_binding_verified,result.authority_verified)))
        self.assertEqual((len(f.writes),len(f.captures),len(f.tokens()),len(f.identities)),(1,2,1,2))
        self.assertEqual(f.writes[0],dict(zip(native.KEYS,(SHA,"22/1",f.expected.vendor_sha256))))
        self.assertEqual(f.tags["properties"]["tags"]["ordinary"],"untouched")
        self.assertTrue(all(s.expected.server_image==f.old_record["image"]!=f.record["image"] for s in f.captures))
        self.assertNotEqual(f.captures[0].observation_identity_sha256,f.captures[1].observation_identity_sha256)
        self.assertEqual(len(f.reads),25)
        self.assertEqual(f.fences,5)
        self.refuse(f,reset=False);self.assertEqual(len(f.writes),1)

    def test_missing_wrong_or_aliased_live_prior_and_native_failure_never_write(self):
        for mutate in (lambda f:f.tags["properties"]["tags"].pop(native.KEYS[0]),
                       lambda f:f.tags["properties"]["tags"].update({native.KEYS[0]:native._HISTORY.install_source}),
                       lambda f:f.tags["properties"]["tags"].update({native.KEYS[0].upper():PRIOR_INSTALL}),
                       lambda f:f.metadata_raw.update({"/actions/runs/600":b"{}"}),
                       lambda f:setattr(f,"prewrite_drift",True)):
            f=self.fixture();mutate(f);self.refuse(f);self.assertEqual(f.writes,[])

    def test_ambiguous_or_foreign_postread_never_positive_or_repeat(self):
        for field in ("ambiguous","drift","model_drift"):
            f=self.fixture();setattr(f,field,True);self.refuse(f)
            self.assertEqual(len(f.writes),1);self.assertEqual(len(f.captures),2)
            self.refuse(f,reset=False);self.assertEqual(len(f.writes),1)

    def test_current_protected_fence_disagreement_refuses_before_write(self):
        f=self.fixture()
        def fence():
            f.fences+=1
            if f.fences==3:raise ValueError("invented native drift")
        f.fence=fence;self.refuse(f);self.assertEqual(f.writes,[])

    def test_exact_tag_request_transport_no_other_tags_or_routes(self):
        f=self.fixture();wanted=dict(f.live_tags)|dict(zip(native.KEYS,(SHA,"22/1",f.expected.vendor_sha256)))
        response=Response({"id":f.scope.expected.app_id+"/providers/Microsoft.Resources/tags/default","properties":{"tags":wanted}},"invented-provider")
        calls=[]
        class Capture(Connection):
            def request(self,method,target,payload,headers):
                assert self.debug==0
                calls.append((method,target,json.loads(payload),dict(headers)))
        conn=Capture(response,[])
        with patch.object(prior,"_PREDECESSOR",f.prior_anchor),patch.object(repair.http.client,"HTTPSConnection",return_value=conn) as connect, \
             patch.object(repair.os,"environ",{}):
            tags,ids=repair._merge_tags(f.scope,ARM_TOKEN,f.expected,10**12,frozenset())
        self.assertEqual(tags,wanted);self.assertEqual(len(ids),2);self.assertEqual(len(calls),1)
        method,target,payload,headers=calls[0]
        self.assertEqual(method,"PATCH")
        self.assertEqual(target,f.scope.expected.app_id+"/providers/Microsoft.Resources/tags/default?api-version=2021-04-01")
        self.assertEqual(payload,{"operation":"Merge","properties":{"tags":dict(zip(native.KEYS,(SHA,"22/1",f.expected.vendor_sha256)))}})
        self.assertEqual(headers["Authorization"],"Bearer "+ARM_TOKEN);self.assertTrue(conn.closed)
        with patch.object(prior,"_PREDECESSOR",f.prior_anchor),patch.object(repair.os,"environ",{"SSL_CERT_FILE":""}), \
             patch.object(repair.http.client,"HTTPSConnection") as connect:
            with self.assertRaises(ValueError):repair._merge_tags(f.scope,ARM_TOKEN,f.expected,10**12,frozenset())
            connect.assert_not_called()

    def test_ambiguous_native_transport_is_one_request_never_retried(self):
        f=self.fixture()
        wanted=dict(f.live_tags)|dict(zip(native.KEYS,(SHA,"22/1",f.expected.vendor_sha256)))
        body={"id":f.scope.expected.app_id+"/providers/Microsoft.Resources/tags/default","properties":{"tags":wanted}}
        for invalid in (Response(body,"invented-provider",status=202),
                        Response(body,"invented-provider",headers=[("content-length","2")]),
                        Response(body,"invented-provider",short=True),
                        Response(body,"invented-provider",raw=b'{"id":1,"id":2}')):
            calls=[]
            class Capture(Connection):
                def request(self,method,target,payload,headers):
                    calls.append(method)
            conn=Capture(invalid,[])
            with patch.object(prior,"_PREDECESSOR",f.prior_anchor),patch.object(repair.http.client,"HTTPSConnection",return_value=conn), \
                 patch.object(repair.os,"environ",{}):
                with self.assertRaises(ValueError):repair._merge_tags(f.scope,ARM_TOKEN,f.expected,10**12,frozenset())
            self.assertEqual(calls,["PATCH"]);self.assertTrue(conn.closed)

    def test_successful_distinguished_receipt_only_reopens_fixed_old_model(self):
        f=self.fixture();r=f.reopen()
        self.assertEqual((r.image,r.image_source,r.image_id,r.install_kind),
                         (f.old_record["image"],f.old_record["source"],f.old_record["image_id"],"reconcile-stopped"))
        self.assertNotEqual(r.image,f.record["image"])
        with self.assertRaises(ValueError):f.reopen("PROD")

    def test_reopen_requires_exact_successful_run_and_source_closure(self):
        for mutate in (lambda f:f.routes["/actions/runs/22"].update(run_attempt=2),
                       lambda f:f.routes["/actions/runs/22/attempts/1"].update(conclusion="failure"),
                       lambda f:f.routes["/actions/runs/22/attempts/1/jobs?per_page=100"]["jobs"][0]["steps"][-1].update(conclusion="failure"),
                       lambda f:f.routes["/contents/"+native._INSTALL+"?ref="+SHA].update(sha="9"*40),
                       lambda f:f.routes.update({"/contents/scripts/ci/independent_sender_singleton_receipts.py?ref="+SHA:
                                blob("scripts/ci/independent_sender_singleton_receipts.py",b"invented altered indirect source")}),
                       lambda f:f.routes["/actions/runs/600"].update(conclusion="failure")):
            f=self.fixture();mutate(f)
            with self.assertRaises(ValueError):f.reopen()

    def test_reopen_accepts_large_exact_original_source_content_only(self):
        path="scripts/ci/azure_activation.py"
        route="/contents/"+path+"?ref="+SHA
        # Native recovery closure contains real source blobs above the
        # generic ARM metadata string bound; use invented source here.
        body=b"# invented large original source\n"+b"x"*30000
        f=self.fixture();f.pins[path]=(native.git_digest(body),native._sha(body))
        value=blob(path,body);content=value["content"]
        value["content"]="\n".join(content[i:i+60] for i in range(0,len(content),60))+"\n"
        f.routes[route]=value
        self.assertEqual(f.reopen().install_kind,"reconcile-stopped")
        with self.assertRaises(ValueError):native._strict_json(raw_json(value))
        for mutate in (lambda v:v.update(Content=v["content"]),
                       lambda v:v.update(unrelated="x"*30000),
                       lambda v:v.update(path="scripts/ci/other.py"),
                       lambda v:v.update(size=256*1024+1),
                       lambda v:v.update(size=v["size"]+1),
                       lambda v:v.update(content="!"+v["content"][1:]),
                       lambda v:v.update(**blob(path,body[:-1]+b"z"))):
            wrong=deepcopy(value);mutate(wrong);f.routes[route]=wrong
            with self.assertRaises(ValueError):f.reopen()
        f.routes[route]=value
        f.routes["/actions/runs/22"]["content"]="x"*30000
        with self.assertRaises(ValueError):f.reopen()

    def test_exact_source_pin_inventory_is_closed_over_conservative_repository_imports(self):
        root=Path(__file__).resolve().parents[2]
        modules={f.stem:f for f in (root/"scripts/ci").glob("*.py")}
        pending=["poc_operator_historical_entry","poc_operator_historical_bootstrap","poc_operator_historical_reconcile"]
        seen=set();self_imports=[]
        while pending:
            name=pending.pop()
            if name in seen:continue
            seen.add(name);tree=ast.parse(modules[name].read_bytes())
            for node in ast.walk(tree):
                if isinstance(node,ast.Import):names=[a.name.split(".")[0] for a in node.names]
                elif isinstance(node,ast.ImportFrom):names=[(node.module or "").split(".")[0]]
                else:names=[]
                for imported in names:
                    if imported=="poc_operator_historical_reopen":
                        self_imports.append((name,node.lineno));continue
                    if imported in modules and imported not in seen:pending.append(imported)
                if isinstance(node,ast.Call):
                    self.assertFalse(isinstance(node.func,ast.Name) and node.func.id=="__import__")
                    self.assertFalse(isinstance(node.func,ast.Attribute) and node.func.attr=="import_module")
        self.assertEqual(len(self_imports),1);self.assertEqual(self_imports[0][0],"hosted_release")
        # The only self import is in the ordinary installed receipt reader,
        # never called by the fixed repair writer's failed-install anchor.
        tree=ast.parse(modules["hosted_release"].read_bytes())
        installed=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="installed_release_metadata")
        self.assertTrue(any(isinstance(n,ast.ImportFrom) and n.module=="poc_operator_historical_reopen" for n in ast.walk(installed)))
        expected={str(modules[name].relative_to(root)) for name in seen}|{native._INSTALL,"scripts/ci/check_release.sh"}
        self.assertEqual(set(reopen._PINS),expected)

    def test_real_source_pin_inventory_matches_local_exact_files(self):
        root=Path(__file__).resolve().parents[2]
        self.assertIn(native._INSTALL,reopen._PINS)
        self.assertIn("scripts/ci/poc_operator_historical_reconcile.py",reopen._PINS)
        for path,(blob_sha,digest) in reopen._PINS.items():
            raw=(root/path).read_bytes()
            self.assertEqual((native.git_digest(raw),native._sha(raw)),(blob_sha,digest),path)


class ReconciliationBootstrapTests(unittest.TestCase):
    def test_exact_installer_current_job_separate_from_old_diagnostic(self):
        with tempfile.TemporaryDirectory() as folder:
            f=NativeFixture(folder)
            f.env.update(OPERATION=native._RECONCILE_OPERATION,GITHUB_JOB="install",
                         GITHUB_WORKFLOW_REF=native._REPO+"/"+native._INSTALL+"@refs/heads/main",
                         RECONCILE_FAILED_INSTALL_RUN="")
            f.event.update(workflow=native._INSTALL,inputs={"target_environment":"test","operation":native._RECONCILE_OPERATION,
                                                           "expected_source":SHA,"failed_install_run":""})
            f.write_event()
            for run in (f.run,f.latest):
                run.update(workflow_id=native._HISTORY.install_workflow_id,path=native._INSTALL,
                           name=native._RECONCILE_TITLE,display_title=native._RECONCILE_TITLE)
            f.job.update(name=native._INSTALL_JOB,workflow_name=native._RECONCILE_TITLE,steps=[
                step(name,n,"completed" if n<4 else "in_progress","success" if n<4 else None)
                for n,name in enumerate(native._INSTALL_STEPS,1)])
            f.files[native._INSTALL]=b"invented reviewed recovery workflow\n"
            f.routes["/contents/"+native._INSTALL+"?ref="+SHA]=blob(native._INSTALL,f.files[native._INSTALL])
            f.routes["/actions/workflows/install-hosted-operator.yml"]={"id":native._HISTORY.install_workflow_id,
                "name":native._INSTALL_WORKFLOW_NAME,"path":native._INSTALL,"state":"active"}
            def execute(e,raw,token,deadline,fence):
                self.assertEqual((e.workflow_id,e.run_id,e.job_id),(native._HISTORY.install_workflow_id,22,33))
                fence()
                return repair._RecoveryResult(SHA,22,20)
            with patch.object(bootstrap,"_ROOT",f.root),patch.object(bootstrap,"_trusted_executable",side_effect=lambda x:x), \
                 patch.object(bootstrap,"_bounded_command",side_effect=f.command),patch.object(native,"_metadata",side_effect=f.metadata), \
                 patch.object(repair,"_execute",side_effect=execute) as write,patch.object(native,"_call_historical",side_effect=AssertionError("no diagnostic fallback")):
                f.job["steps"]=[step(name,n,"completed" if n==1 else "in_progress" if n==2 else "queued",
                                     "success" if n==1 else None) for n,name in enumerate(native._INSTALL_STEPS,1)]
                self.assertIs(bootstrap._preflight(f.env,True),True);write.assert_not_called()
                f.job["steps"]=[step(name,n,"completed" if n<4 else "in_progress","success" if n<4 else None)
                                     for n,name in enumerate(native._INSTALL_STEPS,1)]
                out=bootstrap._run(f.env,True)
                self.assertEqual(out["status"],"reconciled-stopped-only");write.assert_called_once()
                f.event["inputs"]["failed_install_run"]="123";f.write_event()
                with self.assertRaises(ValueError):bootstrap._run(f.env,True)
                self.assertEqual(write.call_count,1)
                with self.assertRaises(ValueError):bootstrap._run(f.env)
                self.assertEqual(write.call_count,1)


if __name__=="__main__":
    unittest.main()
