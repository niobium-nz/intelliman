from datetime import datetime,timezone,timedelta
import base64
import subprocess
import unittest
from unittest.mock import patch

from azure_native_health_transition import current_source,active_fingerprint,inspect_pointer,await_transition,cloud_standby,fresh_native,exact_rollback_candidate
from edge_control import make_receipt
from edge_handoff import compact
from native_health_transition_guard import make_plan,outcome
from operations_health import ROLES,QUEUES,COUNT_FIELDS
from package_native_health import checked_files,digest,MANIFEST
from test_package_native_health import package,SOURCE
from test_native_health_guardian_mailbox import Store
from test_native_health_guardian_local import HEALTH

NOW=datetime(2026,12,25,tzinfo=timezone.utc)
BODY=package();SHA=digest(BODY);FILES=checked_files(BODY,SOURCE,SHA)
ACTIVE={"source":SOURCE,"packageSha256":SHA,"manifestSha256":digest(FILES[MANIFEST])}
NEXT={"source":"b"*40,"packageSha256":"b"*64,"manifestSha256":"c"*64}
CUSTODY={"source":SOURCE,"manifestSha256":ACTIVE["manifestSha256"],"sourceVerified":True,"filesVerified":len(FILES)}

class Reader:
    def get(self,source,sha):return BODY if source==SOURCE and sha==SHA else None

def api(path):
    name,source=path.removeprefix("contents/").split("?ref=")
    if source!=SOURCE or name not in FILES:raise AssertionError("foreign source")
    body=FILES[name]
    return {"type":"file","encoding":"base64","size":len(body),"content":base64.b64encode(body).decode()}

class HostedTransitionTests(unittest.TestCase):
    def test_context_never_admits_feature_scheduled_or_rerun(self):
        env={"GITHUB_REPOSITORY":"niobium-nz/intelliman","GITHUB_REF":"refs/heads/main","GITHUB_REF_PROTECTED":"true",
             "GITHUB_RUN_ATTEMPT":"1","GITHUB_EVENT_NAME":"workflow_dispatch","RUNNER_KIND":"github-hosted",
             "OPERATION":"update","GITHUB_SHA":SOURCE}
        with patch("azure_native_health_transition.subprocess.run",return_value=subprocess.CompletedProcess([],0,stdout=(SOURCE+"\n").encode())):
            self.assertEqual(SOURCE,current_source(env,lambda _:{"object":{"sha":SOURCE}}))
            for change in ({"GITHUB_REF":"refs/heads/feature/q"},{"GITHUB_RUN_ATTEMPT":"2"},
                           {"GITHUB_EVENT_NAME":"schedule"},{"RUNNER_KIND":"self-hosted"},{"OPERATION":"shell"}):
                with self.assertRaises(ValueError):current_source({**env,**change},lambda _:{"object":{"sha":SOURCE}})
            with self.assertRaises(ValueError):current_source(env,lambda _:{"object":{"sha":"b"*40}})

    def test_exact_installed_initial_fingerprint_archive_and_actual_health(self):
        s=Store()
        with self.assertRaises(ValueError):active_fingerprint(s,Reader(),CUSTODY,NEXT["source"],api,lambda *_:True)
        s.attest_enrollment(ACTIVE,NOW)
        self.assertEqual(ACTIVE,active_fingerprint(s,Reader(),CUSTODY,NEXT["source"],api,lambda *_:True))
        for custody in ({**CUSTODY,"manifestSha256":"f"*64},{**CUSTODY,"source":"f"*40}):
            with self.assertRaises(ValueError):active_fingerprint(s,Reader(),custody,NEXT["source"],api,lambda *_:True)
        with self.assertRaises(ValueError):active_fingerprint(s,Reader(),CUSTODY,NEXT["source"],api,lambda *_:False)

    def test_bootstrap_initial_public_archive_preview_never_writes_and_update_repairs_exact_copy(self):
        s=Store();s.attest_enrollment(ACTIVE,NOW)
        class InitiallyMissing:
            def __init__(self):self.body=None;self.writes=0
            def get(self,source,digest):return self.body if source==SOURCE and digest==SHA else None
            def stage(self,body,receipt):
                self.writes+=1;self.body=body
                return {**receipt,"privatePackageVerified":True}
        packages=InitiallyMissing()
        def initial(source,read_api):
            self.assertEqual(SOURCE,source);self.assertIs(api,read_api)
            return BODY,{"source":SOURCE,"packageSha256":SHA},ACTIVE
        def read(**kwargs):
            return active_fingerprint(s,packages,CUSTODY,NEXT["source"],api,lambda *_:True,
                                      initial_reader=initial,**kwargs)
        with self.assertRaises(ValueError):read()
        details={}
        self.assertEqual(ACTIVE,read(allow_initial_public=True,details=details))
        self.assertEqual("public-initial-verified-not-staged",details["priorPackageState"])
        self.assertEqual(0,packages.writes)
        details={}
        self.assertEqual(ACTIVE,read(allow_initial_public=True,reconcile_initial=True,details=details))
        self.assertEqual("initial-private-reconciled",details["priorPackageState"])
        self.assertEqual(1,packages.writes)
        self.assertEqual(ACTIVE,read())
        self.assertEqual(1,packages.writes)
        self.assertIsNone(s.get_request())

    def test_initial_archive_reconciliation_never_uses_foreign_or_post_transition_evidence(self):
        s=Store();s.attest_enrollment(ACTIVE,NOW)
        class Missing:
            def get(self,*_):return None
            def stage(self,*_):raise AssertionError("foreign or post-transition archive write")
        good=lambda *_,**kw:(BODY,{"source":SOURCE,"packageSha256":SHA},ACTIVE)
        wrong=lambda *_,**kw:(BODY,{"source":SOURCE,"packageSha256":SHA},NEXT)
        with self.assertRaises(ValueError):active_fingerprint(s,Missing(),CUSTODY,NEXT["source"],api,lambda *_:True,
                  allow_initial_public=True,reconcile_initial=True,initial_reader=wrong)
        plan=make_plan("123",ACTIVE,NEXT,NOW);s.publish(compact(plan),NOW)
        s.report(plan,outcome(plan,ACTIVE,"restored-verified"),NOW)
        with self.assertRaises(ValueError):active_fingerprint(s,Missing(),CUSTODY,NEXT["source"],api,lambda *_:True,
                  allow_initial_public=True,reconcile_initial=True,initial_reader=good)

    def test_held_prior_pointer_cannot_admit_new_release_even_if_prior_health_matches(self):
        s=Store();s.attest_enrollment(ACTIVE,NOW)
        plan=make_plan("123",ACTIVE,NEXT,NOW);s.publish(compact(plan),NOW)
        s.report(plan,outcome(plan,ACTIVE,"switch-unconfirmed"),NOW)
        self.assertEqual("unconfirmed",inspect_pointer(s)["transition"])
        with self.assertRaises(ValueError):active_fingerprint(s,Reader(),CUSTODY,NEXT["source"],api,lambda *_:True)

    def test_verified_restoration_is_read_only_evidence_then_exact_active_prior(self):
        s=Store();plan=make_plan("123",ACTIVE,NEXT,NOW);s.publish(compact(plan),NOW)
        wanted=outcome(plan,ACTIVE,"restored-verified");s.report(plan,wanted,NOW)
        self.assertEqual(wanted,await_transition(s,plan,lambda:NOW))
        self.assertEqual(wanted,inspect_pointer(s)["result"])
        self.assertEqual(ACTIVE,active_fingerprint(s,Reader(),CUSTODY,NEXT["source"],api,lambda *_:True))
        self.assertEqual(2,len(s.writes))

    def test_explicit_rollback_selects_only_exact_previous_verified_archive(self):
        s=Store();plan=make_plan("123",ACTIVE,NEXT,NOW);s.publish(compact(plan),NOW)
        with self.assertRaises(ValueError):exact_rollback_candidate(s,Reader(),NEXT,NEXT["source"],api,lambda *_:True)
        s.report(plan,outcome(plan,NEXT,"candidate-verified"),NOW)
        self.assertEqual((ACTIVE,plan["requestId"]),exact_rollback_candidate(s,Reader(),NEXT,NEXT["source"],api,lambda *_:True))
        with self.assertRaises(ValueError):exact_rollback_candidate(s,Reader(),ACTIVE,NEXT["source"],api,lambda *_:True)
        with self.assertRaises(ValueError):exact_rollback_candidate(s,Reader(),NEXT,NEXT["source"],api,lambda *_:False)

    def test_cloud_standby_requires_exact_fleet_and_empty_counts(self):
        health={"status":"observed","findings":[],"otherAppCount":0,
                "apps":{k:{"power":"Stopped","replicas":0,"provisioning":"Succeeded"} for k in ROLES},
                "queues":{k:{"status":"Active","messageCount":0,"countDetails":{f:0 for f in COUNT_FIELDS}} for k in QUEUES}}
        with patch("azure_native_health_transition.collect",return_value=health):
            self.assertEqual(health,cloud_standby("fictional"))
            health["queues"][QUEUES[0]]["countDetails"]["deadLetterMessageCount"]=1
            with self.assertRaises(ValueError):cloud_standby("fictional")

    def test_fresh_native_readback_refuses_stale_unverified_or_not_stopped(self):
        class Box:
            def __init__(self,stage,token):self.req=None
            def publish(self,body,now):
                import json
                self.req=json.loads(body);return self.req
            def get_receipt(self,request):
                v={k:CUSTODY[k] for k in ("source","manifestSha256","filesVerified")}
                return make_receipt(request,HEALTH,NOW,v)
        def check(reply,source,ancestor,read):return CUSTODY
        self.assertEqual(CUSTODY,fresh_native("fictional","123",NEXT["source"],lambda:NOW,mailbox=Box,check=check))
        with self.assertRaises(ValueError):
            fresh_native("fictional","123",NEXT["source"],lambda:NOW,mailbox=Box,check=lambda *_:{**CUSTODY,"sourceVerified":False})
        class RunningBox(Box):
            def get_receipt(self,req):
                h={**HEALTH,"observedRunningPods":1,"allOwnedPodsStopped":False}
                return make_receipt(req,h,NOW,{k:CUSTODY[k] for k in ("source","manifestSha256","filesVerified")})
        with self.assertRaises(ValueError):
            fresh_native("fictional","123",NEXT["source"],lambda:NOW,mailbox=RunningBox,check=check)

if __name__=="__main__":unittest.main()
