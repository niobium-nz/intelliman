"""Fictional history-reduction checks: no native lookup or transport."""
import copy
import unittest

from operations_health_delta import MAX_PREDECESSORS, Unconfirmed, compare
from operations_health_history import compare_history
from test_operations_health_delta import ATTENTION, report

OPTIONAL = "queue.preprocesspostcommand.dead-letter"


def stamp(minute):
    return f"2026-12-25T06:{minute:02d}:00Z"


def row(run, minute, value=None, *, state="verified", attempt=1):
    return {"run": run, "attempt": attempt, "startedAt": stamp(minute),
            "state": state, "report": value}


def reduce(now, previous, *, current=100, minute=50):
    return compare_history(now, current_run=current, current_started_at=stamp(minute), previous=previous)


class BoundedHealthHistoryTests(unittest.TestCase):
    def test_active_image_drift_requires_observed_match_to_clear(self):
        from test_operations_health import OperationalHealthTests
        fixture = OperationalHealthTests()
        fixture.setUp()
        _, server = fixture.ready_sender()
        matched = fixture.report()
        server["image"] = "docker.io/niobiumnz/intelliman@sha256:" + "b"*64
        different = fixture.report()
        fixture.versions["sender"] = None
        unreadable = fixture.report()
        drift = "app.sender.revision-image-drift"
        first = reduce(different, [row(80, 40, matched)])
        self.assertEqual([drift], first["newFindings"])
        self.assertTrue(first["newAttention"])
        self.assertEqual([], first["observedImageChanges"])
        legacy = copy.deepcopy(matched)
        legacy["apps"]["sender"].pop("activeRevisionImageDigest")
        prior = [row(82, 42, unreadable), row(81, 41, different)]
        self.assertIn(drift, reduce(legacy, prior)["unconfirmedPriorFindings"])
        prior.insert(0, row(83, 43, legacy))
        repeated = reduce(different, prior)
        self.assertEqual([drift], repeated["persistentFindings"])
        self.assertFalse(repeated["newAttention"])
        self.assertIn(drift, reduce(matched, prior)["resolvedFindings"])
        for state in ("unknown", "not-installed"):
            missing = copy.deepcopy(matched)
            missing["apps"]["sender"] = {"state": state}
            self.assertIn(drift, reduce(missing, prior)["unconfirmedPriorFindings"])

    def test_actual_collector_optional_absence_carries_until_positive_zero(self):
        from test_operations_health import OperationalHealthTests
        for stage in ("TEST","PROD"):
            fixture=OperationalHealthTests();fixture.setUp();fixture.stage=stage
            suffix=stage.lower()
            fixture.scope=f"/subscriptions/fixture-subscription/resourceGroups/rg-intelliman-{suffix}/providers/"
            fixture.apps=[fixture.app("sender",suffix),fixture.app("onboarding",suffix)]
            fixture.versions={role:[fixture.revision(role,suffix)] for role in ("sender","onboarding")}
            props=fixture.queues["preprocesspostcommand"]["properties"]
            props["messageCount"]=props["countDetails"]["deadLetterMessageCount"]=3
            positive=fixture.report(False)
            self.assertIn(OPTIONAL,positive["findings"])
            fixture.queues.pop("preprocesspostcommand")
            absent1=fixture.report(False);absent2=fixture.report(False)
            self.assertEqual("VerifiedAbsent",absent1["queues"]["preprocesspostcommand"]["presence"])
            self.assertNotIn(OPTIONAL,compare(absent2,absent1,82)["unconfirmedPriorFindings"])
            with self.subTest(stage=stage):
                bounded=reduce(absent2,[row(82,42,absent1),row(81,41,positive)])
                self.assertIn(OPTIONAL,bounded["unconfirmedPriorFindings"])
                self.assertNotIn(OPTIONAL,bounded["resolvedFindings"])
                self.assertEqual(2,bounded["historyDepth"])
                fixture.queues["preprocesspostcommand"]=fixture.queue()
                known=fixture.report(False)
                cleared=reduce(known,[row(83,43,absent2),row(82,42,absent1),row(81,41,positive)])
                self.assertIn(OPTIONAL,cleared["resolvedFindings"])
                self.assertNotIn(OPTIONAL,cleared["unconfirmedPriorFindings"])

    def test_unknown_numeric_gap_carries_identity_but_does_not_suppress_new_positive_count(self):
        prior=report([ATTENTION],dead=3)
        unknown=report(["queue.dispatchpostcommand.metadata-unconfirmed"],dead=None)
        same=report([ATTENTION],dead=3)
        delta=reduce(same,[row(82,42,unknown),row(81,41,prior)])
        self.assertEqual([ATTENTION],delta["persistentFindings"])
        self.assertEqual([],delta["newFindings"])
        self.assertTrue(delta["newAttention"])
        self.assertIsNone(delta["increasingDeadLetters"][0]["before"])

    def test_positive_resolution_in_prior_history_prevents_old_suppression(self):
        prior=report([ATTENTION],dead=3)
        zero=report()
        now=report([ATTENTION],dead=1)
        delta=reduce(now,[row(82,42,zero),row(81,41,prior)])
        self.assertEqual([ATTENTION],delta["newFindings"])
        self.assertEqual([],delta["persistentFindings"])

    def test_each_nonverified_boundary_prevents_older_suppression(self):
        previous=report([ATTENTION],dead=3)
        for state in ("unavailable","terminal-failed","cancelled","active","skipped","incomparable","ambiguous"):
            with self.subTest(state=state):
                delta=reduce(previous,[row(82,42,state=state),row(81,41,previous)])
                self.assertEqual([ATTENTION],delta["newFindings"])
                self.assertEqual(0,delta["historyDepth"])
                self.assertEqual(state,delta["historyBoundary"])
                self.assertTrue(delta["newAttention"])

    def test_recent_verified_suffix_does_not_cross_nonverified_boundary(self):
        prior=report([ATTENTION],dead=3);recent=report(["queue.dispatchpostcommand.metadata-unconfirmed"],dead=None)
        delta=reduce(recent,[row(83,43,recent),row(82,42,state="terminal-failed"),row(81,41,prior)])
        self.assertEqual(1,delta["historyDepth"])
        self.assertEqual("terminal-failed",delta["historyBoundary"])
        self.assertNotIn(ATTENTION,delta["unconfirmedPriorFindings"])

    def test_same_timestamp_never_uses_one_of_ambiguous_rows(self):
        prior=report([ATTENTION],dead=3)
        delta=reduce(prior,[row(82,42,prior),row(81,42,prior)])
        self.assertEqual(0,delta["historyDepth"]);self.assertEqual("ambiguous-time",delta["historyBoundary"])
        self.assertEqual([ATTENTION],delta["newFindings"])
        delta=reduce(prior,[row(83,43,prior),row(82,42,prior),row(81,42,prior)])
        self.assertEqual(1,delta["historyDepth"]);self.assertEqual("ambiguous-time",delta["historyBoundary"])
        delta=reduce(prior,[row(83,50,prior),row(82,42,prior)])
        self.assertEqual(0,delta["historyDepth"]);self.assertEqual("ambiguous-time",delta["historyBoundary"])

    def test_environment_or_expected_mode_boundary_does_not_cross(self):
        prior=report([ATTENTION],dead=3)
        for other in (report(stage="PROD"),report(standby=True)):
            delta=reduce(prior,[row(82,42,other),row(81,41,prior)])
            self.assertEqual("incomparable",delta["historyBoundary"])
            self.assertEqual([ATTENTION],delta["newFindings"])

    def test_exact_order_identity_bound_and_schema_refused(self):
        good=report()
        bads=([row(81,41,good),row(82,42,good)],
              [row(81,42,good),row(81,41,good)],
              [row(100,41,good)], [row(81,51,good)],
              [row(81,41,good,state="active")],
              [row(81,41,good,attempt=True)], [row(81,41,good,attempt=2)],
              [row(81,41,{**good,"private":"not allowed"})],
              [row(80+i,40-i,good) for i in range(MAX_PREDECESSORS+1)])
        for rows in bads:
            with self.subTest(rows=len(rows)),self.assertRaises(Unconfirmed):reduce(good,rows)

    def test_bounded_history_does_not_claim_complete_incident_ledger(self):
        rows=[row(80+i,40-i,report()) for i in range(MAX_PREDECESSORS)]
        delta=reduce(report(),rows)
        self.assertEqual(MAX_PREDECESSORS,delta["historyDepth"])
        self.assertEqual("bound-reached",delta["historyBoundary"])
        self.assertEqual("bounded-supplied-observation-suffix",delta["historyScope"])
        self.assertEqual([{"run":80+i,"attempt":1} for i in range(MAX_PREDECESSORS)],delta["historyOrigins"])
        self.assertNotIn("historyComplete",delta)

    def test_input_immutable(self):
        prior=report([ATTENTION],dead=1);rows=[row(81,41,prior)];snapshot=copy.deepcopy((prior,rows))
        reduce(prior,rows)
        self.assertEqual(snapshot,(prior,rows))


if __name__=="__main__":unittest.main()
