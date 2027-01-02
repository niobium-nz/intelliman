"""Invented current protected operator receipts; no actual caller or cloud access."""
import base64
from copy import deepcopy
from dataclasses import replace
import http.client
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import hosted_release
import independent_sender_native_caller as common
import poc_operator_native_caller as caller
import poc_operator_native_inventory as inventory
from onboarding_release_schema import CANONICAL_MARKER, MARKER
from onboarding_vendor_provenance import git_digest
from test_poc_operator_native_inventory import fixture
from test_independent_sender_native_producer import Connection, Response, body

SHA, IMAGE_SOURCE, INSTALL_SOURCE = "a"*40, "b"*40, "c"*40
WORKFLOW = b"fictional independently reviewed future operator workflow\n"
WORKFLOW_SHA = git_digest(WORKFLOW)
GH_TOKEN, ARM_TOKEN = "fictional-gh-token", "fictional-arm-token"
LOGIN_CLIENT = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"


def blob(path,raw):
    return {"type":"file","path":path,"name":path.split("/")[-1],"sha":git_digest(raw),
            "encoding":"base64","content":base64.b64encode(raw).decode(),"size":len(raw)}


def step(name,number=1,status="completed",conclusion="success"):
    return {"name":name,"number":number,"status":status,"conclusion":conclusion}


class Fixture:
    def __init__(self,home):
        self.scope,self.app,self.auth,self.tags,self.active,self.older,self.link = fixture()
        model = self.scope.expected
        self.record = {"source":IMAGE_SOURCE,"run":100,"attempt":1,"image":model.server_image,"image_id":"sha256:"+"e"*64}
        self.raw = (json.dumps(self.record,indent=2,sort_keys=True)+"\n").encode()
        config = Path(home)/"azure"
        config.mkdir(mode=0o700)
        self.expected = caller._ExpectedInvocation(SHA,WORKFLOW_SHA,11,22,33,caller._sha(self.raw),
                        model.vendor_bootstrap_sha256,"8"*64,model.tenant,model.scope.split("/")[2],LOGIN_CLIENT,
                        model.application_client,model.operator_principals,str(config),home)
        e = self.expected
        self.env = {"GITHUB_ACTIONS":"true","GITHUB_REPOSITORY":caller._REPO,"GITHUB_REPOSITORY_ID":str(caller._REPO_ID),
          "GITHUB_REF":"refs/heads/main","GITHUB_REF_PROTECTED":"true","GITHUB_SHA":SHA,"GITHUB_WORKFLOW_SHA":SHA,
          "GITHUB_WORKFLOW_REF":caller._REPO+"/"+caller._WORKFLOW+"@refs/heads/main","GITHUB_RUN_ID":"22",
          "GITHUB_RUN_ATTEMPT":"1","GITHUB_EVENT_NAME":"workflow_dispatch","GITHUB_JOB":"window","GITHUB_SERVER_URL":"https://github.com",
          "GITHUB_API_URL":"https://api.github.com","STAGE":"TEST","RESOURCE_GROUP":caller._GROUP,"LOCATION":"westus2",
          "AZURE_RESOURCE_PREFIX":"intelliman","EXPECTED_TENANT":e.tenant,"EXPECTED_SUBSCRIPTION":e.subscription,
          "EXPECTED_CLIENT":e.client,"AZURE_CONFIG_DIR":e.azure_config_dir,"HOME":e.isolated_home,"GH_TOKEN":GH_TOKEN,
          "OPERATION":"inspect-native-inventory","WINDOW_MINUTES":"30","EXPECTED_PARENT_SOURCE":SHA,"ORIGINATING_RUN_ID":"",
          "SELECTED_ENVIRONMENT":"test","ONBOARDING_STABLE_HOSTNAME":caller._STABLE,"ONBOARDING_ENTRA_CLIENT_ID":e.application_client,
          "ONBOARDING_OPERATOR_OBJECT_IDS":",".join(e.operator_principals),"HTTPS_PROXY":"fictional-proxy","PYTHONPATH":"fictional",
          "GITHUB_TOKEN":"other-fiction"}
        repo = {"id":caller._REPO_ID,"full_name":caller._REPO}
        self.branch = {"name":"main","protected":True,"commit":{"sha":SHA}}
        self.run = {"id":22,"workflow_id":11,"path":caller._WORKFLOW,"head_branch":"main","head_sha":SHA,
              "event":"workflow_dispatch","display_title":caller._TITLE,"run_attempt":1,"status":"in_progress",
              "conclusion":None,"repository":repo,"head_repository":repo}
        self.latest = deepcopy(self.run)
        self.job = {"id":33,"run_id":22,"run_attempt":1,"head_sha":SHA,"head_branch":"main","name":caller._JOB,
              "status":"in_progress","conclusion":None,"steps":[step(name,n,"completed" if n<4 else "in_progress",
              "success" if n<4 else None) for n,name in enumerate(caller._STEPS,1)]}
        self.pub = {"id":100,"run_attempt":1,"head_sha":IMAGE_SOURCE,"head_branch":"main","event":"workflow_dispatch",
                    "path":caller._PUBLICATION,"status":"completed","conclusion":"success","repository":repo,"head_repository":repo}
        def completed(name,run,source,jid,names):
            return {"id":jid,"name":name,"run_id":run,"run_attempt":1,"head_sha":source,"status":"completed","conclusion":"success",
                    "steps":[step(n,i) for i,n in enumerate(names,1)]}
        build = completed("Build and check all three roles",100,IMAGE_SOURCE,101,("Build the release archive and check the exact image",))
        publisher = completed("Publish the tested image to Docker Hub",100,IMAGE_SOURCE,102,
                              ("Pull anonymously by digest and compare with the checked image",))
        self.installer = {"id":200,"run_attempt":1,"head_sha":INSTALL_SOURCE,"head_branch":"main","event":"workflow_dispatch",
                    "display_title":"Hosted operator installation (test / install)","path":caller._INSTALL,"status":"completed",
                    "conclusion":"success","repository":repo,"head_repository":repo}
        install_job = completed("Install or verify exact stopped hosted operator",200,INSTALL_SOURCE,201,
                       ("Verify existing checked public image and one-time identity configuration","Apply only exact stopped operator upgrade"))
        marker = blob(MARKER,CANONICAL_MARKER)
        directory = [{k:v for k,v in marker.items() if k!="content"},
                     {"name":"check_image.sh","path":"scripts/ci/check_image.sh","type":"file","sha":"1"*40}]
        self.routes = {"":repo|{"default_branch":"main"},"/branches/main":self.branch,
          "/contents/"+caller._WORKFLOW+"?ref="+SHA:blob(caller._WORKFLOW,WORKFLOW),
          "/contents/"+caller._RELEASE+"?ref="+SHA:blob(caller._RELEASE,self.raw),
          "/actions/workflows/onboarding-operator-window.yml":{"id":11,"name":caller._WORKFLOW_NAME,"path":caller._WORKFLOW,"state":"active"},
          "/actions/runs/22":self.latest,"/actions/runs/22/attempts/1":self.run,
          "/actions/runs/22/attempts/1/jobs?per_page=100":{"total_count":1,"jobs":[self.job]},
          "/actions/runs/100/attempts/1":self.pub,"/actions/runs/100/attempts/1/jobs?per_page=100":{"total_count":2,"jobs":[build,publisher]},
          "/contents/scripts/ci?ref="+IMAGE_SOURCE:directory,"/contents/"+MARKER+"?ref="+IMAGE_SOURCE:marker,
          "/contents/"+caller._RELEASE+"?ref="+INSTALL_SOURCE:blob(caller._RELEASE,self.raw),
          "/actions/runs/200/attempts/1":self.installer,"/actions/runs/200/attempts/1/jobs?per_page=100":{"total_count":1,"jobs":[install_job]}}
        self.commands,self.metadata_calls,self.captures,self.reads,self.identities = [],[],[],[],[]
        self.git_head,self.git_blob,self.git_record,self.git_shallow,self.git_dirty = SHA,WORKFLOW_SHA,self.raw,False,b""
        self.git_ancestor,self.git_changed = True,False
        self.account = {"environmentName":"AzureCloud","state":"Enabled","id":e.subscription,"tenantId":e.tenant,
                        "user":{"type":"servicePrincipal","name":e.client}}
        self.group = {"id":"/subscriptions/"+e.subscription+"/resourceGroups/"+caller._GROUP,"name":caller._GROUP,"location":"westus2"}
        self.bearer=ARM_TOKEN; self.capture_mutation=lambda:None; self.receipt_mutation=lambda r:r
        self.identity_client=model.managed_client; self.end_identity_client=model.managed_client; self.terminal_empty=False

    def command(self,argv,env,deadline):
        self.commands.append((argv,dict(env)))
        assert deadline>0 and "GH_TOKEN" not in env and "HTTPS_PROXY" not in env and "PYTHONPATH" not in env
        if argv[0]=="/usr/bin/git":
            assert env["GIT_NO_LAZY_FETCH"]=="1" and env["GIT_ALLOW_PROTOCOL"]==""
            args=argv[2:]
            if args==("rev-parse","HEAD"): return (self.git_head+"\n").encode()
            if args==("rev-parse","--is-shallow-repository"): return b"true\n" if self.git_shallow else b"false\n"
            if args==("rev-parse","HEAD:"+caller._WORKFLOW): return (self.git_blob+"\n").encode()
            if args==("show","HEAD:"+caller._RELEASE): return self.git_record
            if args[:2]==("cat-file","-t"): return b"commit\n"
            if args[:2]==("merge-base","--is-ancestor"):
                if not self.git_ancestor: raise ValueError("fictional private source failure")
                return b""
            if args[:4]==("diff","--quiet","--no-ext-diff","--no-textconv"):
                assert args[7:]==caller.INPUTS
                if self.git_changed: raise ValueError("fictional build changed")
                return b""
            if args==("config","--local","--no-includes","--null","--name-only","--list"):return b"core.filemode\0"
            if args==("config","--local","--no-includes","--get-all","core.filemode"):return b"true\n"
            if args==("ls-files","-v","-z"):return b"H scripts/ci/fictional.py\0"
            if args[:3]==("-c","core.fsmonitor=false","status"): return self.git_dirty
            raise AssertionError("Unexpected Git command")
        assert argv[0]=="/usr/bin/az"
        assert env["AZURE_CONFIG_DIR"]==self.expected.azure_config_dir
        assert env["HOME"]==self.expected.isolated_home
        if argv[1:3]==("account","show"): return body(self.account)
        if argv[1:3]==("group","show"): return body(self.group)
        if argv[1:3]==("account","get-access-token"): return body(self.bearer)
        raise AssertionError("Unreviewed command")

    def metadata(self,path,token,deadline,plan):
        assert token==GH_TOKEN and deadline>0 and plan._allowed(path)
        self.metadata_calls.append(path)
        assert path in self.routes, "unexpected metadata route "+path
        return deepcopy(self.routes[path])

    def vendor(self,source,fetch):
        assert source in (SHA,INSTALL_SOURCE)
        return self.expected.vendor_sha256

    def identity(self,e,bearer,deadline):
        assert e==self.expected and bearer==ARM_TOKEN
        self.identities.append(e.run_id)
        n=len(self.identities)
        return (self.identity_client if n==1 else self.end_identity_client,"9"*64,str(n)*64,str(n+2)*64)

    def read(self,scope,request,bearer,client,deadline,maximum):
        assert bearer==ARM_TOKEN and scope.expected==self.scope.expected
        self.reads.append((request.role,request.ordinal))
        if request.role.startswith("desired"): value=self.app
        elif request.role.startswith("auth"): value=self.auth
        elif request.role.startswith("tags"): value=self.tags
        elif request.role=="revision-page":
            if self.terminal_empty:
                value=({ "value":[self.older],"nextLink":self.link} if request.ordinal==1 else
                       {"value":[self.active],"nextLink":self.link+"2"} if request.ordinal==2 else {"value":[]})
            else: value={"value":[self.older,self.active]}
        elif request.role=="selected-point": value=self.active
        elif request.role=="replica-collection": value={"value":[]}
        else: raise AssertionError("unexpected ARM operation")
        return body(value),"invented-native-"+str(len(self.reads))

    def capture(self,scope,bearer):
        self.captures.append(scope)
        with patch.object(inventory,"_https_read",side_effect=self.read):
            result=inventory._collect(scope,bearer)
        self.capture_mutation()
        return self.receipt_mutation(result)

    def installed(self,kind="install"):
        self.tags["properties"]["tags"].update(dict(zip(caller.KEYS,(INSTALL_SOURCE,"200/1",self.expected.vendor_sha256))))
        self.installer["display_title"]="Hosted operator installation (test / "+kind+")"

    def call(self,expected=None,raw=None):
        with patch.object(caller,"_metadata",side_effect=self.metadata),patch.object(caller,"_identity",side_effect=self.identity), \
             patch.object(caller,"_bounded_command",side_effect=self.command),patch.object(common,"_bounded_command",side_effect=self.command), \
             patch.object(caller,"_trusted_executable",side_effect=lambda x:x),patch.object(common,"_trusted_executable",side_effect=lambda x:x), \
             patch.object(caller,"verified_vendor_sha256",side_effect=self.vendor),patch.object(hosted_release,"verified_vendor_sha256",side_effect=self.vendor), \
             patch.object(inventory,"_capture",side_effect=self.capture):
            return caller._call(self.expected if expected is None else expected,self.raw if raw is None else raw,self.env)

    def tokens(self):
        return [argv for argv,_ in self.commands if argv[1:3]==("account","get-access-token")]


class OperatorCallerTests(unittest.TestCase):
    def fixture(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        return Fixture(d.name)

    def refuse(self,f,**kw):
        with self.assertRaisesRegex(ValueError,"^"+caller._FAILURE.replace(".","[.]")+"$") as error:
            f.call(**kw)
        self.assertIsNone(error.exception.__context__)
        self.assertIsNone(error.exception.__cause__)

    def test_same_protected_scope_one_original_collector_categorical_only(self):
        f=self.fixture(); f.installed(); f.terminal_empty=True
        got=f.call()
        self.assertEqual(got.installed_receipt_category,"matching-successful-install-candidate")
        self.assertEqual(got.terminal_category,"terminal-empty-after-full")
        self.assertEqual((got.revision_count,got.observed_replica_count,got.response_count),(2,0,12))
        self.assertEqual(len(f.captures),1);self.assertEqual(len(f.tokens()),1);self.assertEqual(len(f.identities),2)
        self.assertTrue(got.stopped_model_candidate)
        self.assertFalse(any((got.actual_provenance_verified,got.actual_currentness_verified,got.actual_completeness_verified,
                              got.actual_stopped_release_verified,got.actual_binding_verified,got.authority_verified)))
        for forbidden in (f.expected.subscription,f.expected.tenant,f.expected.operator_principals[0],GH_TOKEN,ARM_TOKEN,
                          f.active["name"],f.expected.azure_config_dir,f.expected.vendor_sha256,"raw="):
            self.assertNotIn(forbidden,repr(got))
        self.assertFalse(hasattr(got,"receipts"));self.assertFalse(hasattr(got,"native"))

    def test_current_sample_distinct_missing_reconciled_stale_failed_install(self):
        for variant,expected in (("missing","not-confirmed"),("reconcile-stopped","reconciled-stopped-only"),
                                 ("failed","not-confirmed"),("stale","not-confirmed"),("foreign","not-confirmed")):
            f=self.fixture()
            if variant!="missing": f.installed("reconcile-stopped" if variant=="reconcile-stopped" else "install")
            if variant=="failed": f.installer.update(conclusion="failure")
            if variant=="stale":
                different=dict(f.record,image_id="sha256:"+"1"*64)
                f.routes["/contents/"+caller._RELEASE+"?ref="+INSTALL_SOURCE]=blob(caller._RELEASE,body(different))
            if variant=="foreign":
                f.installer["repository"]=dict(f.installer["repository"],id=1)
                f.installer["head_repository"]=dict(f.installer["head_repository"],id=1)
            got=f.call()
            self.assertTrue(got.stopped_model_candidate)
            self.assertEqual(got.installed_receipt_category,expected)
            self.assertEqual(len(f.captures),1);self.assertEqual(len(f.tokens()),1)
            self.assertFalse(got.actual_stopped_release_verified)

    def test_current_manual_only_exact_protected_context(self):
        for key,bad in (("STAGE","PROD"),("OPERATION","verify-linked-test-groups"),("OPERATION","inspect-stopped"),
                        ("ORIGINATING_RUN_ID","200"),("EXPECTED_PARENT_SOURCE",""),("WINDOW_MINUTES","10"),
                        ("GITHUB_EVENT_NAME","schedule"),("GITHUB_RUN_ATTEMPT","2"),("GITHUB_JOB","other"),
                        ("GITHUB_REF_PROTECTED","false"),("GITHUB_WORKFLOW_SHA","2"*40),
                        ("ONBOARDING_OPERATOR_OBJECT_IDS","00000000-0000-0000-0000-000000000000"),
                        ("ONBOARDING_STABLE_HOSTNAME","foreign.example"),("GH_TOKEN","bad\n")):
            f=self.fixture();f.env[key]=bad;self.refuse(f);self.assertFalse(f.commands);self.assertFalse(f.metadata_calls)
        for update in (lambda f:f.latest.update(run_attempt=2),lambda f:f.latest.update(display_title="Onboarding operator (test / inspect)"),
                       lambda f:f.branch.update(protected=False),lambda f:f.run.update(event="schedule"),
                       lambda f:f.job["steps"][0].update(conclusion="failure"),lambda f:f.job["steps"][2].update(conclusion="skipped"),
                       lambda f:f.job["steps"][3].update(status="completed"),lambda f:f.job.update(id=34),
                       lambda f:f.pub.update(head_sha="9"*40),lambda f:f.pub.update(conclusion="failure")):
            f=self.fixture();update(f);self.refuse(f);self.assertFalse(f.tokens());self.assertFalse(f.captures)

    def test_full_exact_history_publication_and_record_before_azure(self):
        for key,bad in (("git_shallow",True),("git_ancestor",False),("git_changed",True),("git_head","9"*40),
                        ("git_blob","9"*40),("git_record",b"{}"),("git_dirty",b"M fixture")):
            f=self.fixture();setattr(f,key,bad);self.refuse(f);self.assertFalse(f.tokens());self.assertFalse(f.captures)
        f=self.fixture();self.refuse(f,raw=f.raw+b" ");self.assertFalse(f.commands)
        f=self.fixture();f.routes["/contents/"+MARKER+"?ref="+IMAGE_SOURCE]["sha"]="9"*40
        self.refuse(f);self.assertFalse(f.tokens())
        f=self.fixture();f.routes["/actions/runs/100/attempts/1/jobs?per_page=100"]["jobs"][1]["steps"][0]["conclusion"]="skipped"
        self.refuse(f);self.assertFalse(f.tokens())

    def test_wrong_account_identity_native_post_drift_or_receipt_refuses_no_retry(self):
        for mutate in (lambda f:f.account.update(state="Disabled"),lambda f:f.group.update(name="foreign"),
                       lambda f:f.account["user"].update(type="user")):
            f=self.fixture();mutate(f);self.refuse(f);self.assertFalse(f.tokens());self.assertFalse(f.captures)
        for mutate in (lambda f:f.env.update(OPERATION="open"),lambda f:f.latest.update(run_attempt=2),
                       lambda f:f.account.update(state="Disabled"),lambda f:setattr(f,"end_identity_client",LOGIN_CLIENT),
                       lambda f:setattr(f,"git_dirty",b"M fixture"),lambda f:f.pub.update(conclusion="failure")):
            f=self.fixture();f.capture_mutation=lambda:mutate(f);self.refuse(f);self.assertEqual(len(f.captures),1);self.assertEqual(len(f.tokens()),1)
        for mutation in (lambda r:replace(r,receipts=r.receipts[:-1]),
                         lambda r:replace(r,terminal_category="terminal-empty-after-full"),
                         lambda r:replace(r,receipts=(replace(r.receipts[0],raw=b"{}"),*r.receipts[1:])),
                         lambda r:replace(r,receipts=(r.receipts[1],r.receipts[0],*r.receipts[2:])),
                         lambda r:replace(r,observation_candidate_sha256="9"*64)):
            f=self.fixture();f.receipt_mutation=mutation;self.refuse(f);self.assertEqual(len(f.captures),1);self.assertEqual(len(f.tokens()),1)

    def test_fully_repinned_original_list_point_contradiction_refuses(self):
        f=self.fixture()
        def repin(result):
            receipts=list(result.receipts)
            for i,r in enumerate(receipts):
                if r.role not in ("revision-page","selected-point"):
                    continue
                value=json.loads(r.raw)
                row=(next(x for x in value["value"] if x["properties"]["active"])
                     if r.role=="revision-page" else value)
                row["properties"]["template"]["containers"][0]["resources"]["ephemeralStorage"]=(
                    "1Gi" if r.role=="revision-page" else "2Gi")
                raw=body(value);digest=caller._sha(raw)
                ref=inventory._digest("response",[result.observation_scope_sha256,r.role,r.ordinal,
                    r.parent_sha256,r.predecessor_sha256,r.route_sha256,r.client_request_sha256,
                    r.native_request_sha256,200,len(raw),digest])
                receipts[i]=replace(r,raw=raw,length=len(raw),sha256=digest,response_reference_sha256=ref)
            candidate=inventory._digest("inventory",[result.observation_scope_sha256,result.terminal_category,
                        result.revision_count,result.selected_revision_sha256,[r.response_reference_sha256 for r in receipts]])
            return replace(result,receipts=tuple(receipts),observation_candidate_sha256=candidate)
        f.receipt_mutation=repin
        self.refuse(f);self.assertEqual(len(f.captures),1);self.assertEqual(len(f.tokens()),1)
        # A second fully repinned contradiction has both selected templates
        # valid independently but an incompatible writable replica setting.
        g=self.fixture()
        def wrong_min(result):
            receipts=list(result.receipts)
            i=next(i for i,r in enumerate(receipts) if r.role=="selected-point");r=receipts[i]
            value=json.loads(r.raw);value["properties"]["template"]["scale"]["minReplicas"]=1
            raw=body(value);h=caller._sha(raw)
            ref=inventory._digest("response",[result.observation_scope_sha256,r.role,r.ordinal,r.parent_sha256,
                    r.predecessor_sha256,r.route_sha256,r.client_request_sha256,r.native_request_sha256,200,len(raw),h])
            receipts[i]=replace(r,raw=raw,length=len(raw),sha256=h,response_reference_sha256=ref)
            candidate=inventory._digest("inventory",[result.observation_scope_sha256,result.terminal_category,
                        result.revision_count,result.selected_revision_sha256,[r.response_reference_sha256 for r in receipts]])
            return replace(result,receipts=tuple(receipts),observation_candidate_sha256=candidate)
        g.receipt_mutation=wrong_min
        self.refuse(g);self.assertEqual(len(g.captures),1)

    def test_fixed_metadata_plan_and_strict_json(self):
        f=self.fixture();plan=caller._Metadata(f.expected,f.record,GH_TOKEN,99)
        for path in ("/actions/runs/999/attempts/1","/contents/README.md?ref="+SHA,
                     "/branches/feature","/contents/"+caller._RELEASE+"?ref=main",
                     "https://api.github.com/repos/other","/contents/"+caller._RELEASE+"?ref="+INSTALL_SOURCE):
            self.assertFalse(plan._allowed(path))
            with self.assertRaises(ValueError): plan.get(path)
        self.assertEqual(plan.count,0)
        for raw in (b'{"id":1,"id":2}',b'{"id":1,"Id":2}',b'{"a":{"truncated":true}}',b'{"error":"failure"}',b'{"x":NaN}'):
            with self.assertRaises(ValueError): caller._strict_json(raw)

    def test_identity_exact_role_native_response_transport(self):
        f=self.fixture();e=f.expected
        resource=f.scope.expected.identity_id
        identity={"id":resource,"name":"intelliman-dispatcher-test-identity","type":"Microsoft.ManagedIdentity/userAssignedIdentities",
                  "location":"westus2","properties":{"clientId":f.identity_client,"tenantId":e.tenant}}
        calls=[]
        def check(value,provider="fictional-id",**kw):
            response=Response(value,provider,**kw)
            conn=Connection(response,calls)
            with patch.object(caller.os,"environ",{}),patch.object(caller.http.client,"HTTPSConnection",return_value=conn) as connect:
                out=caller._identity(e,ARM_TOKEN,caller.time.monotonic()+5)
                self.assertTrue(conn.closed)
                self.assertEqual(connect.call_args.args,("management.azure.com",))
                return out
        result=check(identity)
        self.assertEqual(result[0],f.identity_client)
        self.assertEqual(calls[0][:2],("GET",resource+"?api-version=2024-11-30"))
        for bad in (dict(identity,id=resource.replace("-test-","-prod-")),
                    dict(identity,properties={"clientId":f.identity_client,"tenantId":LOGIN_CLIENT}),dict(identity,location="westus")):
            with self.assertRaises(ValueError): check(bad)
        with self.assertRaises(ValueError): check(identity,short=True)
        with patch.object(caller.os,"environ",{"SSL_CERT_FILE":""}),patch.object(caller.http.client,"HTTPSConnection") as connect:
            with self.assertRaises(ValueError): caller._identity(e,ARM_TOKEN,caller.time.monotonic()+5)
            connect.assert_not_called()

    def test_exact_metadata_framing_and_route_no_real_network(self):
        f=self.fixture();p=caller._Metadata(f.expected,f.record,GH_TOKEN,caller.time.monotonic()+5)
        # Built-in response parser with invented bytes only. Reuse fixed
        # original framing path for both length and no-trailer chunks.
        raw=b'{"id":1}'
        for wire,valid in ((b"HTTP/1.1 200 OK\r\nContent-Length: 8\r\n\r\n"+raw,True),
                           (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n8\r\n"+raw+b"\r\n0\r\n\r\n",True),
                           (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n8\r\n"+raw+b"\r\n0\r\n",False),
                           (b"HTTP/1.1 200 OK\r\nContent-Length: 9\r\n\r\n"+raw,False)):
            class Fake:
                def makefile(self,*args,**kwargs):return io.BytesIO(wire)
            response=http.client.HTTPResponse(Fake());response.begin()
            calls=[];conn=Connection(response,calls)
            with patch.object(caller.os,"environ",{}),patch.object(caller.http.client,"HTTPSConnection",return_value=conn):
                if valid: self.assertEqual(caller._metadata("",GH_TOKEN,p.deadline,p),{"id":1})
                else:
                    with self.assertRaises((ValueError,http.client.IncompleteRead)):caller._metadata("",GH_TOKEN,p.deadline,p)
            self.assertTrue(conn.closed)
            self.assertEqual(calls[0][:2],("GET","/repos/niobium-nz/intelliman"))


if __name__=="__main__":
    unittest.main()
