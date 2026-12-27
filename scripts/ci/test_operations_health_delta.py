import copy
from datetime import datetime, timezone
import hashlib
import io
import json
import unittest
import zipfile

from operations_health import COUNT_FIELDS, QUEUES, ROLES
from operations_health_delta import (WORKFLOW, REPOSITORY, Unconfirmed, compare, previous_report,
                                     read_archive, select_artifact, validated_report)

SOURCE = "a" * 40
QUEUE = "dispatchpostcommand"
TITLE = "Operational inventory (test)"
ATTENTION = f"queue.{QUEUE}.dead-letter"


def report(codes=(), *, stage="TEST", standby=False, dead=0, image="a"):
    codes = sorted(codes)
    value = {
        "environment": stage, "expectedStandby": standby, "otherAppCount": 0,
        "queues": {queue: {"status": "Active", "messageCount": 0,
                            "countDetails": {field: 0 for field in COUNT_FIELDS}} for queue in QUEUES},
        "apps": {role: {"state": "not-installed"} for role in ROLES},
        "status": "attention" if codes else "observed", "findings": codes,
        "findingSignature": hashlib.sha256("\n".join(codes).encode()).hexdigest(),
    }
    value["queues"][QUEUE]["countDetails"]["deadLetterMessageCount"] = dead
    value["apps"]["sender"] = {
        "power": "Stopped", "provisioning": "Succeeded", "activeRevisions": 1, "replicas": 0, "maximumReplicas": 1,
        "observedPublicImageDigests": ["sha256:" + image * 64],
    }
    return value


def run(run_id=10, *, stage="TEST", minute=0, current=False, event="workflow_dispatch", attempt=1):
    repo = {"full_name": REPOSITORY, "id": 77}
    return {
        "id": run_id, "run_attempt": attempt, "head_sha": SOURCE, "head_branch": "main",
        "path": WORKFLOW, "event": event, "display_title": f"Operational inventory ({stage.lower()})",
        "status": "in_progress" if current else "completed", "conclusion": None if current else "success",
        "repository": repo, "head_repository": repo, "created_at": f"2026-12-25T06:{minute:02}:00Z",
    }


def archive(value, name="operations-health.json", *, extra=False):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as bundle:
        bundle.writestr(name, json.dumps(value))
        if extra:
            bundle.writestr("other.json", "{}")
    content = out.getvalue()
    return content, "sha256:" + hashlib.sha256(content).hexdigest()


def custody(record, *, size, digest):
    r = record["id"]
    attempt = record["run_attempt"]
    jobs = {"total_count": 1, "jobs": [{
        "name": "Read exact environment queue and app metadata", "run_id": r, "run_attempt": attempt,
        "head_sha": SOURCE, "status": "completed", "conclusion": "success",
        "steps": [{"name": step, "conclusion": "success"} for step in
                  ("Collect management metadata only", "Retain the bounded aggregate observation")],
    }]}
    artifacts = {"total_count": 1, "artifacts": [{
        "name": f"operational-metadata-{r}-{attempt}", "id": 777, "size_in_bytes": size, "digest": digest, "expired": False,
        "workflow_run": {"id": r, "head_sha": SOURCE, "head_branch": "main", "repository_id": 77, "head_repository_id": 77},
    }]}
    return jobs, artifacts


class HealthDeltaTests(unittest.TestCase):
    def test_new_persistent_resolved_and_no_baseline(self):
        before = report([ATTENTION], dead=1)
        same = compare(before, before, 9)
        self.assertEqual([ATTENTION], same["persistentFindings"])
        self.assertEqual([], same["newFindings"])
        self.assertFalse(same["newAttention"])
        first = compare(before)
        self.assertEqual("no-verified-comparable-predecessor", first["comparison"])
        self.assertTrue(first["newAttention"])
        self.assertEqual([ATTENTION], first["newFindings"])
        self.assertEqual([ATTENTION], compare(report(), before, 9)["resolvedFindings"])
        self.assertFalse(compare(report())["newAttention"])
        changed = compare(report([ATTENTION, "app.sender.provisioning-failed"], dead=1), before, 9)
        self.assertEqual(["app.sender.provisioning-failed"], changed["newFindings"])
        self.assertTrue(changed["newAttention"])

    def test_existing_dead_letter_increase_does_not_get_suppressed_and_image_change_is_observation(self):
        before = report([ATTENTION], dead=1)
        after = report([ATTENTION], dead=3, image="b")
        result = compare(after, before, 9)
        self.assertEqual([], result["newFindings"])
        self.assertEqual([ATTENTION], result["persistentFindings"])
        self.assertTrue(result["newAttention"])
        self.assertEqual([{"queue": QUEUE, "count": "deadLetterMessageCount", "before": 1, "after": 3}],
                         result["increasingDeadLetters"])
        self.assertEqual(["sender"], result["observedImageChanges"])
        self.assertFalse(compare(report(image="b"), report(), 9)["newAttention"])
        unknown = report([ATTENTION], dead=None)
        self.assertTrue(compare(after, unknown, 9)["newAttention"])
        self.assertIsNone(compare(after, unknown, 9)["increasingDeadLetters"][0]["before"])

    def test_real_collector_lost_queue_or_replica_visibility_is_not_recovery(self):
        # This invokes the actual inventory collector with its fixture management transport,
        # then crosses the exact raw report -> validated delta boundary used by the workflow.
        from test_operations_health import OperationalHealthTests
        for stage in ("TEST", "PROD"):
            with self.subTest(stage=stage):
                fixture = OperationalHealthTests()
                fixture.setUp()
                fixture.stage = stage
                suffix = stage.lower()
                fixture.scope = f"/subscriptions/fixture-subscription/resourceGroups/rg-intelliman-{suffix}/providers/"
                fixture.apps = [fixture.app("sender", suffix), fixture.app("onboarding", suffix)]
                fixture.versions = {role: [fixture.revision(role, suffix, replicas=2 if role == "sender" else 0)]
                                    for role in ("sender", "onboarding")}
                props = fixture.queues["dispatchpostcommand"]["properties"]
                props["messageCount"] = props["countDetails"]["deadLetterMessageCount"] = 3
                broken = fixture.report(True)
                del props["countDetails"]["deadLetterMessageCount"]
                props["messageCount"] = 0
                fixture.versions["sender"] = None
                partial = compare(fixture.report(True), broken, 9)
                relevant = {ATTENTION, "queue.dispatchpostcommand.standby-not-empty",
                            "app.sender.stopped-with-replicas", "app.sender.replicas-over-limit",
                            "app.sender.standby-unconfirmed"}
                self.assertTrue(relevant.issubset(partial["unconfirmedPriorFindings"]))
                self.assertTrue(relevant.isdisjoint(partial["resolvedFindings"]))
                props["countDetails"]["deadLetterMessageCount"] = 0
                fixture.versions["sender"] = [fixture.revision("sender", suffix)]
                recovered = compare(fixture.report(True), broken, 9)
                self.assertTrue(relevant.issubset(recovered["resolvedFindings"]))
                self.assertEqual([], recovered["unconfirmedPriorFindings"])

    def test_each_missing_dead_letter_count_keeps_the_prior_finding_unconfirmed(self):
        old = report([ATTENTION], dead=3)
        for field in ("deadLetterMessageCount", "transferDeadLetterMessageCount"):
            now = report([f"queue.{QUEUE}.metadata-unconfirmed"])
            now["queues"][QUEUE]["countDetails"][field] = None
            delta = compare(now, old, 9)
            self.assertEqual([ATTENTION], delta["unconfirmedPriorFindings"])
            self.assertEqual([], delta["resolvedFindings"])
        # An authenticated historical predecessor with no presence extension is supported.
        now = report()
        self.assertEqual([ATTENTION], compare(now, old, 9)["resolvedFindings"])

    def test_partial_app_progress_and_disappearance_are_not_repairs(self):
        old = report(["app.sender.provisioning-failed"])
        for replacement in ({"state": "unknown"}, {"state": "not-installed"},
                            {**report()["apps"]["sender"], "provisioning": "Updating"}):
            now = report()
            now["apps"]["sender"] = replacement
            delta = compare(now, old, 9)
            self.assertEqual(["app.sender.provisioning-failed"], delta["unconfirmedPriorFindings"])
            self.assertEqual([], delta["resolvedFindings"])
        self.assertEqual(["app.sender.provisioning-failed"], compare(report(), old, 9)["resolvedFindings"])

    def test_same_scope_and_strict_redacted_schema_required(self):
        for other in (report(stage="PROD"), report(standby=True)):
            with self.assertRaises(Unconfirmed):
                compare(report(), other, 8)
        for changed in ({"findings": ["private address"]}, {"otherAppCount": True},
                        {"findingSignature": "f" * 64}, {"status": "private details"}):
            with self.assertRaises(Unconfirmed):
                validated_report({**report(), **changed})
        with self.assertRaises(Unconfirmed):
            validated_report({**report(), "private": "forbidden"})

    def test_exact_native_artifact_current_and_prior(self):
        content, digest = archive(report())
        for current in (True, False):
            item = run(current=current, attempt=2)
            jobs, artifacts = custody(item, size=len(content), digest=digest)
            self.assertEqual((777, digest), select_artifact(item, jobs, artifacts, stage="TEST", current=current,
                             expected_run=10, expected_attempt=2, expected_sha=SOURCE))
            self.assertEqual(report(), read_archive(content, digest))
            for key, value in (("expired", True), ("name", "operational-metadata-10-1"), ("digest", "sha256:bad")):
                altered = copy.deepcopy(artifacts)
                altered["artifacts"][0][key] = value
                with self.assertRaises(Unconfirmed):
                    select_artifact(item, jobs, altered, stage="TEST", current=current)
            altered = copy.deepcopy(jobs)
            altered["jobs"][0]["steps"][0]["conclusion"] = "skipped"
            with self.assertRaises(Unconfirmed):
                select_artifact(item, altered, artifacts, stage="TEST", current=current)
            with self.assertRaises(Unconfirmed):
                select_artifact({**item, "head_branch": "feature"}, jobs, artifacts, stage="TEST", current=current)
        for bad, d in (archive(report(), name="../operations-health.json"), archive(report(), extra=True)):
            with self.assertRaises(Unconfirmed):
                read_archive(bad, d)
        with self.assertRaises(Unconfirmed):
            read_archive(content, "sha256:" + "0" * 64)

    def test_most_recent_exact_same_scope_and_mode_only_and_bad_custody_does_not_fall_back(self):
        current = run(11, minute=10, current=True)
        old = run(6, minute=1)
        newer = run(8, minute=5)
        mode_difference = run(9, minute=6)
        future = run(12, minute=11)
        wrong_env = run(10, stage="PROD", minute=7)
        listed = {"workflow_runs": [old, wrong_env, future, mode_difference, newer, current]}
        calls = []
        def reopen(record):
            calls.append(record["id"])
            return report(standby=(record["id"] == 9))
        prior, prior_id = previous_report(current, report(), listing=listed, reopen=reopen)
        self.assertEqual(8, prior_id)
        self.assertEqual([9, 8], calls)
        self.assertEqual(report(), prior)
        calls.clear()
        def unavailable(record):
            calls.append(record["id"])
            raise Unconfirmed("Expired.")
        with self.assertRaises(Unconfirmed):
            previous_report(current, report(), listing=listed, reopen=unavailable)
        self.assertEqual([9], calls)
        self.assertEqual((None, None), previous_report(current, report(), listing={"workflow_runs": [future, wrong_env]},
                                                       reopen=unavailable))

    def test_failed_run_and_unexpected_source_or_environment_never_used(self):
        current = run(11, minute=10, current=True)
        older = run(9, minute=7)
        bad = {**older, "conclusion": "failure"}
        self.assertEqual((None, None), previous_report(current, report(), listing={"workflow_runs": [bad]},
                                                       reopen=lambda _: self.fail("Failed run reopened.")))
        with self.assertRaises(Unconfirmed):
            previous_report(current, report(), listing={"workflow_runs": [{**older, "path": "unexpected"}]},
                            reopen=lambda _: self.fail("Mismatched run reopened."))
        with self.assertRaises(Unconfirmed):
            previous_report(current, report(), listing={"workflow_runs": [older, older]},
                            reopen=lambda _: self.fail("Ambiguous run reopened."))


if __name__ == "__main__":
    unittest.main()


class OptionalPresenceReceiptTests(unittest.TestCase):
    def current_absent(self, installed=False):
        issue="queue.preprocesspostcommand.missing-for-installed-preprocessor"
        value=report([issue] if installed else [])
        for queue in QUEUES:value["queues"][queue]["presence"]="Present"
        value["queues"]["preprocesspostcommand"]={"presence":"VerifiedAbsent","status":None,"messageCount":None,
            "countDetails":{k:None for k in COUNT_FIELDS}}
        if installed:
            value["apps"]["preprocessor"]=copy.deepcopy(value["apps"]["sender"])
        return value

    def test_new_and_historical_receipts_compare_without_fabricated_zero(self):
        old=report(["queue.preprocesspostcommand.metadata-unconfirmed"])
        current=self.current_absent()
        self.assertEqual(current,validated_report(current))
        result=compare(current,old,9)
        self.assertEqual(["queue.preprocesspostcommand.metadata-unconfirmed"],result["resolvedFindings"])
        self.assertEqual([],result["newFindings"])
        self.assertEqual([],result["increasingDeadLetters"])
        self.assertFalse(result["newAttention"])

    def test_verified_optional_absence_cannot_prove_dead_letters_were_cleared(self):
        code = "queue.preprocesspostcommand.dead-letter"
        before = report([code])
        before["queues"]["preprocesspostcommand"]["countDetails"]["deadLetterMessageCount"] = 2
        result = compare(self.current_absent(), before, 9)
        self.assertEqual([code], result["unconfirmedPriorFindings"])
        self.assertEqual([], result["resolvedFindings"])

    def test_absence_cannot_mask_unknown_or_missing_required_installed_queue(self):
        self.assertEqual(self.current_absent(True),validated_report(self.current_absent(True)))
        for mutation in (
            lambda v:v["queues"]["preprocesspostcommand"].update(messageCount=0),
            lambda v:v["queues"]["dispatchpostcommand"].update(presence="VerifiedAbsent"),
            lambda v:v["queues"]["preprocesspostcommand"].pop("presence"),
            lambda v:v["apps"].update(preprocessor={"state":"unknown"}),
            lambda v:v["apps"].update(preprocessor=copy.deepcopy(v["apps"]["sender"])),
            lambda v:v["queues"]["preprocesspostcommand"].update(presence="Unknown"),
        ):
            value=self.current_absent()
            mutation(value)
            with self.assertRaises(Unconfirmed):validated_report(value)

    def test_impossible_absent_predecessor_cannot_suppress_new_finding(self):
        for change in (
            lambda v:v["queues"]["dispatchpostcommand"].update(presence="Unknown",status=None,messageCount=None,
                countDetails={k:None for k in COUNT_FIELDS}),
            lambda v:v["queues"]["dispatchpostcommand"]["countDetails"].update(activeMessageCount=None),
            lambda v:v.update(otherAppCount=None),
            lambda v:v["apps"].update(onboarding={"state":"unknown"}),
        ):
            prior=self.current_absent()
            change(prior)
            with self.assertRaises(Unconfirmed):compare(self.current_absent(),prior,9)
        for code in ("queue.dispatchpostcommand.metadata-unconfirmed","app.inventory.metadata-unconfirmed",
                     "queue.preprocesspostcommand.not-active","queue.preprocesspostcommand.dead-letter",
                     "queue.preprocesspostcommand.standby-not-empty"):
            prior=self.current_absent()
            prior["findings"]=[code]
            prior["status"]="attention"
            prior["findingSignature"]=hashlib.sha256(code.encode()).hexdigest()
            with self.assertRaises(Unconfirmed):validated_report(prior)
