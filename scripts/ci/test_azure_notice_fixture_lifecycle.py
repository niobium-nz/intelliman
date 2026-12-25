import http.client
import json
import subprocess
from pathlib import Path
import unittest
from unittest.mock import patch

from azure_notice_fixture_lifecycle import NativeArm, PrivateJournal, API, DEPLOY_API, ProtectedPort, originating, stable_baseline
from test_notice_fixture_lifecycle import fixture, PRINCIPAL, TENANT, RUN, SOURCE
from operations_health import ROLES,QUEUES,COUNT_FIELDS
from edge_handoff import compact


class Response:
    def __init__(self,status,body):
        self.status=status;self.body=compact(body) if isinstance(body,dict) else body
    def read(self,size):return self.body[:size]
    def __enter__(self):return self
    def __exit__(self,*_):pass


class Wire:
    def __init__(self):self.requests=[];self.responses=[]
    def connect(self,host,timeout):
        if host!="management.azure.com" or timeout!=45:raise AssertionError("wrong ARM transport")
        return self
    def request(self,method,path,payload,headers):
        self.requests.append((method,path,payload,headers))
    def getresponse(self):return self.responses.pop(0)
    def close(self):pass


class NativeNoticeArmTests(unittest.TestCase):
    def test_only_exact_model_deployment_job_start_and_four_delete_paths(self):
        spec,resources,_=fixture();wire=Wire();arm=NativeArm(spec,"fictional-token",wire.connect)
        for method,path,version,body in (
            ("DELETE",spec.ids["table"]+"foreign",API["table"],None),
            ("POST",spec.ids["job"]+"/stop",API["job"],None),
            ("DELETE",arm.deployment,DEPLOY_API,None),
            ("PUT",spec.ids["job"],API["job"],{"foreign":True}),
            ("POST",spec.ids["job"]+"/start",API["job"],{"override":True}),
            ("GET",spec.scope+"Microsoft.App/jobs/foreign/executions",API["job"],None)):
            with self.subTest(method=method,path=path),self.assertRaises(ValueError):
                arm.request(method,path,version,body)
        self.assertEqual([],wire.requests)
        wire.responses=[Response(201,{})]
        arm.request("PUT",arm.deployment,DEPLOY_API,{"fictional":"model"})
        wire.responses=[Response(200,{})]
        arm.request("POST",spec.ids["job"]+"/start",API["job"])
        wire.responses=[Response(204,b"")]
        arm.request("DELETE",spec.ids["table"],API["table"])
        self.assertEqual(["PUT","POST","DELETE"],[row[0] for row in wire.requests])
        self.assertIsNone(wire.requests[1][2])

    def test_only_explicit_absence_not_access_refusal_or_unverified_paging(self):
        spec,resources,_=fixture();wire=Wire();arm=NativeArm(spec,"fictional-token",wire.connect)
        wire.responses=[Response(404,{"error":{"code":"ResourceNotFound"}})]
        self.assertIsNone(arm.get("job"))
        for status,body in ((403,{"error":{"code":"AuthorizationFailed"}}),(404,{"error":{"code":"Unknown"}})):
            wire.responses=[Response(status,body)]
            with self.assertRaises(ValueError):arm.get("job")
        wire.responses=[Response(200,{"value":[],"nextLink":"https://foreign"})]
        with self.assertRaises(ValueError):arm.executions()
        wire.responses=[Response(200,{"value":[{},{}]})]
        with self.assertRaises(ValueError):arm.executions()
        wire.responses=[Response(200,{"value":[]})]
        self.assertEqual([],arm.executions())


class ProtectedPortTests(unittest.TestCase):
    def test_exact_deployment_payload_and_fresh_no_override_start(self):
        spec,resources,roles=fixture()
        wire=Wire();model={"fictional":"verified model"}
        p=ProtectedPort(spec,model,TENANT,"fictional-token",wire.connect)
        wire.responses=[Response(201,{})]
        p.deploy_once()
        self.assertEqual(("PUT",p.arm.deployment+"?api-version="+DEPLOY_API),
                         wire.requests[0][:2])
        self.assertEqual({"properties":{"mode":"Incremental","template":model,
             "parameters":{"nonce":{"value":spec.trial}}}},json.loads(wire.requests[0][2]))
        wire.responses=[Response(202,{})]
        with patch("azure_notice_fixture_lifecycle.time.sleep") as wait, \
             patch.object(p,"resources",return_value=resources) as read, \
             patch.object(p,"roles_for_new_identity",return_value=roles), \
             patch.object(p,"executions",return_value=[]) as executions:
            p.start_once()
            wait.assert_called_once_with(45)
            read.assert_called_once();executions.assert_called_once()
            self.assertEqual(("POST",spec.ids["job"]+"/start?api-version="+API["job"],None),
                             wire.requests[1][:3])
            executions.return_value=[{"name":"already exists"}]
            with self.assertRaises(ValueError):p.start_once()
            self.assertEqual(2,len(wire.requests))

    def test_exact_origin_and_compatible_source_required(self):
        data={"repository":{"id":42,"full_name":"niobium-nz/intelliman"},
              "head_repository":{"id":42,"full_name":"niobium-nz/intelliman"},
              "id":int(RUN),"head_sha":SOURCE,"run_attempt":1,"head_branch":"main",
              "event":"workflow_dispatch","path":".github/workflows/isolated-fixture-proof.yml",
              "status":"completed","conclusion":"cancelled","display_title":"Notice fixture (run)"}
        response=lambda value:subprocess.CompletedProcess([],0,stdout=compact(value))
        ok=subprocess.CompletedProcess([],0,stdout=b"")
        bad=subprocess.CompletedProcess([],1,stdout=b"")
        with patch("azure_notice_fixture_lifecycle.subprocess.run",side_effect=[response(data),ok,ok]) as call:
            self.assertEqual(SOURCE,originating(RUN))
            self.assertEqual(["git","merge-base","--is-ancestor",SOURCE,"HEAD"],call.call_args_list[1][0][0])
        for change in ({"head_branch":"feature/foreign"},{"run_attempt":2},{"status":"in_progress"},
                       {"display_title":"Notice fixture (preview)"},{"event":"push"},
                       {"head_repository":{"id":43,"full_name":"niobium-nz/intelliman"}}):
            with patch("azure_notice_fixture_lifecycle.subprocess.run",return_value=response({**data,**change})), self.assertRaises(ValueError):
                originating(RUN)
        with patch("azure_notice_fixture_lifecycle.subprocess.run",side_effect=[response(data),ok,bad]), self.assertRaises(ValueError):
            originating(RUN)


class JournalWire:
    def __init__(self):self.rows={};self.writes=[]
    def get_blob(self,path):
        return (self.rows[path],'"fixture"') if path in self.rows else None
    def put_blob(self,path,body,etag):
        if path in self.rows or etag is not None:raise AssertionError("overwrite")
        self.rows[path]=body;self.writes.append(path)


class NativeNoticeJournalTests(unittest.TestCase):
    def test_private_run_scoped_fixed_immutable_event(self):
        j=PrivateJournal("fictional-key","12345")
        j.store=JournalWire()
        self.assertIsNone(j.get("plan"))
        j.create("plan",{"fictional":True})
        self.assertEqual({"fictional":True},j.get("plan"))
        self.assertEqual(["/routing-edge-handoffs/test-fixtures/notice-hosted/12345-1/plan.json"],j.store.writes)
        with self.assertRaises(ValueError):j.create("plan",{"changed":True})
        with self.assertRaises(ValueError):j.get("../other")
        with self.assertRaises(ValueError):PrivateJournal("key","../../other")
        with patch.object(j.store,"put_blob",side_effect=http.client.HTTPException("lost")):
            with self.assertRaises(RuntimeError):j.create("created",{"fictional":True})
        self.assertIsNone(j.get("created"))


class NativeNoticeBaselineTests(unittest.TestCase):
    def test_original_standby_digest_excludes_only_exact_fixture_and_reports_drift(self):
        spec,resources,roles=fixture()
        health={"status":"observed","findings":[],"otherAppCount":0,
                "apps":{r:{"power":"Stopped","replicas":0,"provisioning":"Succeeded"} for r in ROLES},
                "queues":{q:{"status":"Active","messageCount":0,"countDetails":{k:0 for k in COUNT_FIELDS}} for q in QUEUES}}
        original=spec.scope.lower()+"microsoft.storage/storageaccounts/intellimanstdtest"
        environment={"location":"westus2","properties":{"provisioningState":"Succeeded",
            "workloadProfiles":[{"name":"Consumption","workloadProfileType":"Consumption"}]}}
        with patch("azure_notice_fixture_lifecycle.collect",return_value=health), \
             patch("azure_notice_fixture_lifecycle.azure.inventory",return_value={original}) as inventory, \
             patch("azure_notice_fixture_lifecycle.azure.az",return_value=[]) as az, \
             patch("azure_notice_fixture_lifecycle.azure.verify",return_value={"allowSharedKeyAccess":False}), \
             patch("azure_notice_fixture_lifecycle.azure.read_resource",return_value=environment):
            before=stable_baseline(spec.scope,spec)
            inventory.return_value={original}|{i.lower() for i in spec.ids.values()}
            az.return_value=roles
            self.assertEqual(before,stable_baseline(spec.scope,spec))
            inventory.return_value|={original+"foreign"}
            self.assertNotEqual(before,stable_baseline(spec.scope,spec))
            health["apps"]["sender"]["power"]="Running"
            with self.assertRaises(ValueError):stable_baseline(spec.scope,spec)


if __name__=="__main__":unittest.main()
