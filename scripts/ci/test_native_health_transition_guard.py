from copy import deepcopy
from datetime import datetime,timezone,timedelta
import unittest

from native_health_transition_guard import guard,make_plan,verify_terminal_custody
from edge_control import TTL

NOW=datetime(2026,12,25,tzinfo=timezone.utc)
OLD={"source":"a"*40,"packageSha256":"a"*64,"manifestSha256":"b"*64}
NEW={"source":"b"*40,"packageSha256":"c"*64,"manifestSha256":"d"*64}
SWITCH="t-"+"1"*64
ROLLBACK="t-"+"2"*64

class Journal:
    def __init__(self):self.rows={};self.writes=[]
    def get(self,k):return deepcopy(self.rows.get(k))
    def create(self,k,v):
        if k in self.rows:raise AssertionError("overwrite")
        self.rows[k]=deepcopy(v);self.writes.append(k)

class Port:
    def __init__(self):
        self.current=OLD;self.health={"environment":"TEST","engineVerified":True,"graphFreeBytes":13_000_000_000,
             "memoryFreeBytes":2_000_000_000,"observedOwnPods":2,"observedRunningPods":0,
             "unconfirmedOwnPods":0,"additionalPodCount":0,"readOnly":True,"allOwnedPodsStopped":True,
             "providerContact":False,"mutations":0}
        self.versions=[OLD,NEW];self.actions=[];self.proofs=[]
        self.new_status="passed";self.old_status="passed";self.switched=False;self.restored=False
        self.fail_switch=False;self.uncertain_switch=False;self.uncertain_restore=False;self.fail_restore=False
        self.lock=True;self.guardian=True
    def observe(self):return {"current":self.current,"health":self.health,"guardianVerified":self.guardian,"ownedLifecycleLock":self.lock}
    def verified_version(self,v):return v if v in self.versions else None
    def switch_once(self,p):
        self.actions.append("switch")
        if self.fail_switch:raise OSError("unconfirmed no link")
        self.current=NEW;self.switched=True
        if self.uncertain_switch:raise OSError("lost response")
    def switch_evidence(self,p):
        return {"transitionId":SWITCH,"operation":"switch","current":NEW,"previous":OLD,"rollbackOf":None,
                "unitChanged":False,"runtimeActivated":False} if self.switched else None
    def prove(self,p,v):
        self.proofs.append(v["source"])
        status=self.new_status if v==NEW else self.old_status
        return {"requestId":p["requestId"],"version":v,"status":status,"processExited":status!="unconfirmed",
                "sourceVerified":True,"readOnly":True,"providerContact":False,"mutations":0}
    def rollback_once(self,p,r):
        if r!=SWITCH:raise AssertionError("foreign rollback")
        self.actions.append("rollback")
        if self.fail_restore:raise OSError("unconfirmed no link")
        self.current=OLD;self.restored=True
        if self.uncertain_restore:raise OSError("lost response")
    def rollback_evidence(self,p,r):
        return {"transitionId":ROLLBACK,"operation":"rollback","current":OLD,"previous":NEW,"rollbackOf":SWITCH,
                "unitChanged":False,"runtimeActivated":False} if self.restored and r==SWITCH else None

class GuardTests(unittest.TestCase):
    def setUp(self):
        self.p=Port();self.j=Journal();self.plan=make_plan("123",OLD,NEW,NOW);self.clock=lambda:NOW
    def verify(self,apply=True):return guard(self.j,self.p,self.plan,self.clock,apply=apply)
    def test_candidate_verified_one_switch_and_exact_replay_no_writes(self):
        self.p.uncertain_switch=True
        result=self.verify();self.assertEqual("candidate-verified",result["status"])
        writes=self.j.writes[:];self.assertEqual(result,self.verify());self.assertEqual(result,self.verify(False))
        self.assertEqual(["switch"],self.p.actions);self.assertEqual(writes,self.j.writes)
        self.assertEqual([NEW["source"]],self.p.proofs)
    def test_known_failure_exact_rollback_and_independent_prior_readback(self):
        self.p.new_status="failed";self.p.uncertain_restore=True
        result=self.verify();self.assertEqual("restored-verified",result["status"])
        self.assertEqual(OLD,result["current"]);self.assertEqual(["switch","rollback"],self.p.actions)
        self.assertEqual([NEW["source"],OLD["source"]],self.p.proofs)
        self.assertEqual(result,self.verify(False));self.assertEqual(result,self.verify())
        self.assertEqual(["switch","rollback"],self.p.actions)
    def test_unknown_probe_never_rolls_back(self):
        self.p.new_status="unconfirmed"
        self.assertEqual("candidate-unconfirmed",self.verify()["status"])
        self.assertEqual("switched-unverified",self.verify(False)["status"])
        self.assertEqual(["switch"],self.p.actions)
        self.p.new_status="failed"
        self.assertEqual("restored-verified",self.verify()["status"])
    def test_lost_switch_with_unchanged_active_never_repeats(self):
        self.p.fail_switch=True
        self.assertEqual("switch-unconfirmed",self.verify()["status"])
        self.p.fail_switch=False
        self.assertEqual("switch-unconfirmed",self.verify()["status"])
        self.assertEqual(["switch"],self.p.actions)
    def test_lost_rollback_without_restored_link_never_repeats(self):
        self.p.fail_restore=True;self.p.new_status="failed"
        self.assertEqual("rollback-unconfirmed",self.verify()["status"])
        self.p.fail_restore=False
        self.assertEqual("rollback-unconfirmed",self.verify()["status"])
        self.assertEqual(["switch","rollback"],self.p.actions)
    def test_expired_candidate_failure_held_and_read_only_inspection_never_mutates(self):
        self.assertEqual("not-started",self.verify(False)["status"]);self.assertEqual([],self.j.writes)
        self.p.new_status="unconfirmed";self.verify()
        self.p.new_status="failed";self.clock=lambda:NOW+timedelta(seconds=TTL+1)
        self.assertEqual("candidate-failed-held",self.verify()["status"])
        self.assertEqual(["switch"],self.p.actions);self.assertNotIn("rollback-intent",self.j.rows)
    def test_refuses_active_pod_foreign_candidate_wrong_guardian_insufficient_disk(self):
        for change in (lambda p:p.health.update(observedRunningPods=1,allOwnedPodsStopped=False),
                       lambda p:p.health.update(graphFreeBytes=1),
                       lambda p:p.health.update(additionalPodCount=1),
                       lambda p:setattr(p,"versions",[OLD]),
                       lambda p:setattr(p,"lock",False),
                       lambda p:setattr(p,"guardian",False)):
            self.p=Port();change(self.p)
            with self.assertRaises(ValueError):self.verify()
            self.assertEqual([],self.p.actions)
    def test_foreign_incomplete_or_mutated_transition_evidence_refused(self):
        self.p.new_status="unconfirmed";self.verify()
        self.j.rows["switch"]["transitionId"]=ROLLBACK
        with self.assertRaises(ValueError):self.verify()
        self.assertEqual(["switch"],self.p.actions)
    def test_terminal_receipt_allows_ordinary_read_only_health_when_running_or_low_capacity(self):
        result=self.verify();writes=self.j.writes[:]
        self.p.health.update(observedRunningPods=1,allOwnedPodsStopped=False,graphFreeBytes=1)
        self.assertEqual(result,verify_terminal_custody(self.j,self.p,self.plan,result))
        self.assertEqual(writes,self.j.writes);self.assertEqual(["switch"],self.p.actions)
        self.j.rows.pop("candidate-proof")
        with self.assertRaises(ValueError):verify_terminal_custody(self.j,self.p,self.plan,result)

    def test_completed_marker_does_not_replace_exact_candidate_or_prior_proof(self):
        self.verify()
        self.j.rows.pop("candidate-proof")
        with self.assertRaises(ValueError):self.verify(False)
        self.p=Port();self.j=Journal();self.p.new_status="failed"
        self.verify()
        self.j.rows.pop("prior-proof")
        with self.assertRaises(ValueError):self.verify(False)
        self.assertEqual(["switch","rollback"],self.p.actions)

    def test_prior_health_failure_is_not_success_or_new_switch(self):
        self.p.new_status="failed";self.p.old_status="failed"
        self.assertEqual("restore-check-failed-held",self.verify()["status"])
        self.assertEqual("restore-check-failed-held",self.verify()["status"])
        self.assertEqual(["switch","rollback"],self.p.actions)
        self.assertNotIn("complete",self.j.rows)

if __name__=="__main__":unittest.main()
