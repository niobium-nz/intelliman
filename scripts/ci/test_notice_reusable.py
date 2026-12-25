import copy
import json
from types import SimpleNamespace
from datetime import datetime,timedelta,timezone
from pathlib import Path
import unittest
from unittest.mock import patch,Mock

import notice_reusable_model as model
import notice_reusable_lifecycle as lc
import azure_notice_reusable as native

SCOPE="/subscriptions/11111111-1111-1111-1111-111111111111/resourceGroups/rg-intelliman-test/providers/"
SPEC=lc.Spec(SCOPE,"123456","a"*40,"b"*64)
ID={"client":"22222222-2222-2222-2222-222222222222","principal":"33333333-3333-3333-3333-333333333333"}
NOW=datetime(2026,12,25,12,0,tzinfo=timezone.utc)
BASE="c"*64


def template():
    return {"containers":[{"name":"proof","image":model.SDK,"command":["/bin/bash","-c"],
        "args":[model.startup(),"im124r-fixture",model.PIN,model.ACCOUNT,SPEC.trial,ID["client"]],
        "resources":{"cpu":1.0,"memory":"2Gi"}}]}


def job():
    return {"id":SPEC.ids["job"],"tags":SPEC.tags,"location":"westus2",
        "identity":{"type":"UserAssigned","userAssignedIdentities":{SPEC.identity:{"principalId":ID["principal"],"clientId":ID["client"]}}},
        "properties":{"provisioningState":"Succeeded","workloadProfileName":"Consumption","environmentId":SPEC.environment,
          "configuration":{"triggerType":"Manual","replicaTimeout":600,"replicaRetryLimit":0,
              "manualTriggerConfig":{"parallelism":1,"replicaCompletionCount":1},
              "identitySettings":[{"identity":SPEC.identity,"lifecycle":"Main"}]},"template":template()}}


def table():
    return {"id":SPEC.ids["table"],"type":"Microsoft.Storage/storageAccounts/tableServices/tables","properties":{}}


def execution(seconds=61):
    return {"name":SPEC.name+"-once","properties":{"status":"Succeeded","template":template(),
        "startTime":NOW.isoformat(),"endTime":(NOW+timedelta(seconds=seconds)).isoformat()}}


class Journal:
    def __init__(self):self.events={}
    def get(self,key):return copy.deepcopy(self.events.get(key))
    def create(self,key,value):
        if key in self.events:raise AssertionError("duplicate")
        self.events[key]=copy.deepcopy(value)


class Port:
    def __init__(self):
        self.rows={"job":None,"table":None}
        self.created=False;self.started=False;self.calls=[]
        self.identity=ID.copy();self.base=BASE;self.actual=execution()
    def foundation(self):return self.identity.copy()
    def resources(self):return copy.deepcopy(self.rows)
    def deployment_absent(self):return not self.created
    def baseline_digest(self):return self.base
    def deploy_once(self,identity):
        if identity!=self.identity:raise ValueError("wrong foundation")
        self.calls.append("deploy");self.created=True
        self.rows={"job":job(),"table":table()}
    def await_exact_deployment(self,ids):
        if not self.created or ids!=SPEC.ids:raise ValueError("not deployed")
    def executions(self):return [self.actual] if self.started and self.rows["job"] else []
    def execution(self,name):return self.actual
    def start_once(self,identity):
        if identity!=ID:raise ValueError("wrong foundation")
        self.calls.append("start");self.started=True
    def await_terminal(self,attempted,identity):
        if not self.started:raise ValueError("unconfirmed launch")
        return [self.actual],self.actual
    def delete_once(self,name,identity):
        if identity!=self.identity:raise ValueError("wrong foundation")
        self.calls.append("delete-"+name);self.rows[name]=None
    def await_absent(self,name):
        if self.rows[name] is not None:raise ValueError("not absent")


class ReusableTests(unittest.TestCase):
    def test_model_two_only(self):
        value=model.exact_model()
        self.assertEqual(["Microsoft.Storage/storageAccounts/tableServices/tables","Microsoft.App/jobs"],
                         [r["type"] for r in value["resources"]])
        self.assertEqual({"job","table"},set(value["outputs"]["cleanupIds"]["value"]))
        self.assertEqual({"nonce"},set(value["parameters"]))
        self.assertNotIn("roleAssignments",model.compact(value).decode())
        args=value["resources"][1]["properties"]["template"]["containers"][0]["args"]
        self.assertEqual("[reference(resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', 'intelliman-notice-fixture-test'), '2024-11-30').clientId]", args[-1])
        self.assertNotIn(ID["client"],model.compact(value).decode())
        self.assertEqual(model.PRE,model.proof(SPEC.source,model.compact(value))["overlayBeforeSha256"])
        self.assertEqual(model.POST,model.proof(SPEC.source,model.compact(value))["overlayAfterSha256"])
        self.assertTrue(model.proof(SPEC.source,model.compact(value))["realClockOffline"])

    def test_nonces_are_separate(self):
        from notice_fixture_preview import nonce
        self.assertNotEqual(SPEC.trial,nonce(SPEC.run,SPEC.source))
        self.assertIn("/intellimanfixturetest/",SPEC.ids["table"])
        self.assertEqual({"job","table"},set(SPEC.ids))

    def test_exact_preview(self):
        rows=[{"resourceId":v,"changeType":"Create"} for v in SPEC.ids.values()]
        lc.preview_shape({"status":"Succeeded","changes":rows},SPEC)
        for bad in (rows[:1],rows+rows[:1],rows+[{"resourceId":SPEC.identity,"changeType":"Create"}],
                    rows+[{"resourceId":SPEC.identity,"changeType":"Modify"}]):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                lc.preview_shape({"status":"Succeeded","changes":bad},SPEC)

    def test_native_port_cannot_touch_foundation(self):
        arm=native.Arm(SPEC,"fictional")
        for method in ("DELETE","PUT","POST"):
            for path in (SPEC.identity,SCOPE+"Microsoft.Storage/storageAccounts/intellimanfixturetest"):
                self.assertFalse(arm.allowed(method,path,"2024-11-30"))
        self.assertTrue(arm.allowed("DELETE",SPEC.ids["job"],native.API["job"]))
        self.assertTrue(arm.allowed("DELETE",SPEC.ids["table"],native.API["table"]))
        self.assertFalse(arm.allowed("DELETE",SPEC.ids["table"]+"x",native.API["table"]))

    def test_full_and_idempotent_reconciliation(self):
        j=Journal();p=Port()
        r=lc.run_fixture(j,p,SPEC,lambda:NOW)
        self.assertTrue(r["physicalAssertionsPassed"] and r["finalAbsent"] and r["baselineUnchanged"])
        self.assertEqual(["deploy","start","delete-job","delete-table"],p.calls)
        self.assertTrue(lc.reconcile(j,p,SPEC,apply=True)["finalAbsent"])
        self.assertEqual(4,len(p.calls))

    def test_interrupt_never_starts(self):
        j=Journal();p=Port()
        r=lc.run_fixture(j,p,SPEC,lambda:NOW,interrupt_after_readback=True)
        self.assertFalse(r["oneExecution"])
        self.assertTrue(r["finalAbsent"])
        self.assertEqual(["deploy","delete-job","delete-table"],p.calls)

    def test_fast_green_is_not_acceptance(self):
        j=Journal();p=Port();p.actual=execution(59)
        with self.assertRaises(ValueError):lc.run_fixture(j,p,SPEC,lambda:NOW)
        self.assertEqual(["deploy","start","delete-job","delete-table"],p.calls)
        self.assertFalse(j.get("cleanup")["physicalAssertionsPassed"])

    def test_wrong_job_identity_blocks_cleanup(self):
        j=Journal();p=Port()
        def wrong(identity):
            p.rows={"job":job(),"table":table()};p.created=True
            p.rows["job"]["identity"]["userAssignedIdentities"]={}
        p.deploy_once=wrong
        with self.assertRaises(ValueError):lc.run_fixture(j,p,SPEC,lambda:NOW)
        self.assertEqual([],p.calls)

    def test_unconfirmed_start_no_retry_or_delete(self):
        j=Journal();p=Port()
        def lost(identity):
            p.calls.append("start-lost")
            raise OSError("lost")
        p.start_once=lost
        with self.assertRaises(ValueError):lc.run_fixture(j,p,SPEC,lambda:NOW)
        self.assertEqual(["deploy","start-lost"],p.calls)
        self.assertIsNotNone(j.get("start-intent"))
        with self.assertRaises(ValueError):lc.reconcile(j,p,SPEC,apply=True)
        self.assertEqual(["deploy","start-lost"],p.calls)

    def test_unconfirmed_delete_no_retry(self):
        j=Journal();p=Port()
        def lost(name,identity):
            p.calls.append("delete-lost-"+name)
            raise OSError("lost")
        p.delete_once=lost
        with self.assertRaises(ValueError):lc.run_fixture(j,p,SPEC,lambda:NOW)
        self.assertEqual(["deploy","start","delete-lost-job"],p.calls)
        with self.assertRaises(ValueError):lc.reconcile(j,p,SPEC,apply=True)
        self.assertEqual(["deploy","start","delete-lost-job"],p.calls)

    def test_drift_foundation_before_start(self):
        j=Journal();p=Port()
        def drift(ids):
            p.identity={**ID,"principal":"44444444-4444-4444-4444-444444444444"}
        p.await_exact_deployment=drift
        with self.assertRaises(ValueError):lc.run_fixture(j,p,SPEC,lambda:NOW)
        self.assertEqual(["deploy"],p.calls)

    def test_preview_foundation_drift_refuses_create(self):
        j=Journal();p=Port()
        with self.assertRaises(ValueError):
            lc.run_fixture(j,p,SPEC,lambda:NOW,expected_foundation={**ID,"principal":"44444444-4444-4444-4444-444444444444"})
        self.assertEqual([],p.calls)

    def test_artifact_model_tamper_refused(self):
        raw=model.compact(model.exact_model())
        from unittest.mock import Mock
        good=Mock();good.is_file.return_value=True;good.is_symlink.return_value=False
        good.stat.return_value.st_size=len(raw);good.read_bytes.return_value=raw
        receipt=Mock();receipt.is_file.return_value=True;receipt.is_symlink.return_value=False
        receipt_bytes=model.compact(model.proof(SPEC.source,raw))
        receipt.stat.return_value.st_size=len(receipt_bytes);receipt.read_bytes.return_value=receipt_bytes
        from unittest.mock import MagicMock
        folder=MagicMock();folder.iterdir.return_value=[good,receipt]
        good.name="compiled-arm.json";receipt.name="fixture-proof.json"
        folder.__truediv__.side_effect=lambda name:good if name=="compiled-arm.json" else receipt
        _,_,accepted=model.artifact(folder,SPEC.source)
        self.assertEqual(model.exact_model(),accepted)
        receipt.read_bytes.return_value=receipt_bytes.replace(model.PRE.encode(),("d"*64).encode())
        with self.assertRaises(ValueError):model.artifact(folder,SPEC.source)

    def test_origin_scope_and_current_source_compatibility(self):
        repo={"full_name":"niobium-nz/intelliman","id":123}
        value={"repository":repo,"head_repository":repo,"id":int(SPEC.run),"run_attempt":1,
               "head_branch":"main","event":"workflow_dispatch","path":native.WORKFLOW,
               "status":"completed","conclusion":"cancelled","display_title":"Reusable notice fixture (run)",
               "head_sha":SPEC.source}
        ok=SimpleNamespace(returncode=0,stdout=b"")
        origin=lambda v:SimpleNamespace(returncode=0,stdout=json.dumps(v).encode())
        with patch.object(native.subprocess,"run",side_effect=[origin(value),ok,ok]) as calls:
            self.assertEqual(SPEC.source,native.originating(SPEC.run))
            self.assertEqual(3,calls.call_count)
            diff=calls.call_args_list[-1].args[0]
            self.assertIn("scripts/ci/hosted_operator_policy.py",diff)
            self.assertIn("scripts/direct/notice-hosted-reusable/overlay.sh",diff)
            self.assertNotIn("scripts/direct/notice-hosted-reusable/README.md",diff)
        for wrong in ({**value,"path":".github/workflows/isolated-fixture-proof.yml"},
                      {**value,"display_title":"Notice fixture (run)"},
                      {**value,"run_attempt":2},{**value,"status":"in_progress"}):
            with patch.object(native.subprocess,"run",return_value=origin(wrong)) as calls:
                with self.assertRaises(ValueError):native.originating(SPEC.run)
                self.assertEqual(1,calls.call_count)
        with patch.object(native.subprocess,"run",side_effect=[origin(value),ok,SimpleNamespace(returncode=1)]):
            with self.assertRaises(ValueError):native.originating(SPEC.run)

    def test_foreign_template(self):
        for index,value in ((3,"intellimanstdtest"),(5,"44444444-4444-4444-4444-444444444444")):
            item=job();item["properties"]["template"]["containers"][0]["args"][index]=value
            with self.assertRaises(ValueError):lc.checked_job(item,SPEC,ID)

if __name__=="__main__":unittest.main()
