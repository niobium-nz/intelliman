from datetime import timedelta
import http.client
import unittest

from edge_control import TTL
from edge_handoff import compact
from native_health_guardian_mailbox import TransitionMailbox, tick, REQUEST
from native_health_transition_guard import make_plan,outcome,guard
from test_native_health_transition_guard import NOW,OLD,NEW,Port,Journal


class Store(TransitionMailbox):
    def __init__(self):
        self.rows={};self.writes=[];self.lost=False
    def get_blob(self,path):
        row=self.rows.get(path);return row
    def put_blob(self,path,body,old_etag):
        old=self.rows.get(path)
        if old is None and old_etag is not None or old is not None and old[1]!=old_etag:
            raise AssertionError("unmatched conditional write")
        self.writes.append(path)
        self.rows[path]=(body,'"'+str(len(self.writes))+'"')
        if self.lost:raise http.client.HTTPException("lost response")


class GuardianMailboxTests(unittest.TestCase):
    def setUp(self):
        self.m=Store();self.plan=make_plan("123",OLD,NEW,NOW);self.clock=lambda:NOW
        self.m.publish(compact(self.plan),NOW)
        self.p=Port();self.j=Journal()
    def controller(self,plan,now,fresh):
        self.assertTrue(fresh())
        return guard(self.j,self.p,plan,now,apply=True)
    def test_enrollment_is_exact_source_bound_and_cannot_be_replaced(self):
        m=Store();m.lost=True
        enrolled=m.attest_enrollment(OLD,NOW)
        self.assertEqual(OLD,enrolled["initialVersion"])
        self.assertEqual(enrolled,m.attest_enrollment(OLD,NOW+timedelta(seconds=1)))
        self.assertEqual(enrolled,m.enrollment(OLD["source"]));self.assertEqual(1,len(m.writes))
        with self.assertRaises(ValueError):m.attest_enrollment({**OLD,"packageSha256":"f"*64},NOW)
        m.publish(compact(self.plan),NOW)
        with self.assertRaises(ValueError):m.attest_enrollment(NEW,NOW)

    def test_lost_response_successor_only_after_exact_verified_terminal_receipt(self):
        self.m.lost=True
        self.assertEqual("candidate-verified",tick(self.m,self.clock,self.controller))
        self.assertEqual("already-verified",tick(self.m,self.clock,self.controller))
        self.assertEqual(["switch"],self.p.actions)
        next_plan=make_plan("124",NEW,OLD,NOW)
        self.assertEqual(next_plan,self.m.publish(compact(next_plan),NOW))
        self.assertEqual(3,len(self.m.writes))
    def test_prior_unknown_expiry_does_not_release_pointer(self):
        self.p.new_status="unconfirmed"
        self.assertEqual("candidate-unconfirmed",tick(self.m,self.clock,self.controller))
        later=NOW+timedelta(seconds=TTL+1)
        next_plan=make_plan("124",NEW,OLD,later)
        with self.assertRaises(ValueError):self.m.publish(compact(next_plan),later)
        self.assertEqual(compact(self.plan),self.m.get_request()[0])
        self.assertEqual(["switch"],self.p.actions)
    def test_expired_never_started_requires_independent_actual_prior(self):
        later=NOW+timedelta(seconds=TTL+1);self.clock=lambda:later
        self.assertEqual("not-started-expired",tick(self.m,self.clock,self.controller))
        self.assertEqual([],self.p.actions);self.assertEqual([],self.j.writes)
        next_plan=make_plan("124",OLD,NEW,later)
        self.assertEqual(next_plan,self.m.publish(compact(next_plan),later))
    def test_explicit_rollback_only_exact_terminal_previous_successful_switch(self):
        tick(self.m,self.clock,self.controller)
        foreign=make_plan("124",NEW,OLD,NOW,rollback_of="g-"+"f"*64)
        with self.assertRaises(ValueError):self.m.publish(compact(foreign),NOW)
        proper=make_plan("124",NEW,OLD,NOW,rollback_of=self.plan["requestId"])
        self.assertEqual(proper,self.m.publish(compact(proper),NOW))
        with self.assertRaises(ValueError):
            self.m.report(proper,outcome(proper,OLD,"candidate-verified"),NOW)
        self.m.report(proper,outcome(proper,OLD,"explicit-rollback-verified"),NOW)
        denied=make_plan("125",OLD,NEW,NOW,rollback_of=proper["requestId"])
        with self.assertRaises(ValueError):self.m.publish(compact(denied),NOW)

    def test_foreign_prior_or_multiple_terminal_receipts_rejected(self):
        tick(self.m,self.clock,self.controller)
        wrong=make_plan("125",OLD,NEW,NOW)
        with self.assertRaises(ValueError):self.m.publish(compact(wrong),NOW)
        with self.assertRaises(ValueError):
            self.m.report(self.plan,outcome(self.plan,OLD,"restored-verified"),NOW)
    def test_readback_after_pointer_replacement_refuses_receipt(self):
        def race(plan,now,fresh):
            self.m.rows[REQUEST]=(compact(make_plan("124",OLD,NEW,NOW)),'"different"')
            return outcome(plan,NEW,"candidate-verified")
        with self.assertRaises(ValueError):tick(self.m,self.clock,race)
        self.assertIsNone(self.m.terminal(self.plan))

if __name__=="__main__":unittest.main()
