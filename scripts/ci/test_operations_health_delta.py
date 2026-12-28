import copy
from collections import Counter
from contextlib import redirect_stdout
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

from operations_health import COUNT_FIELDS, QUEUES, ROLES
from operations_health_delta import (WORKFLOW, WORKFLOW_ID, REPOSITORY, HISTORY_PAGE_SIZE, MAX_HISTORY_RUNS,
                                     Unconfirmed, compare, native_comparison, native_history_rows, read_history_listing,
                                     queue_age_summary, reopen_prior, read_archive, select_artifact, validated_report)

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
        "path": WORKFLOW, "workflow_id": WORKFLOW_ID, "event": event, "display_title": f"Operational inventory ({stage.lower()})",
        "status": "in_progress" if current else "completed", "conclusion": None if current else "success",
        "repository": repo, "head_repository": repo, "created_at": f"2026-12-25T06:{minute:02}:00Z",
        "run_started_at": f"2026-12-25T06:{minute:02d}:00Z", "updated_at": f"2026-12-25T06:{minute:02d}:01Z",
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
        "name": "Read exact environment queue and app metadata", "id": 909, "run_id": r, "run_attempt": attempt,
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
    def test_queue_age_uses_only_complete_current_counts(self):
        from test_operations_health import OperationalHealthTests
        for stage in ("TEST", "PROD"):
            fixture = OperationalHealthTests()
            fixture.setUp()
            fixture.ready_sender(stage)
            props = fixture.queues[QUEUE]["properties"]
            props["lastUpdatedAt"] = props["oldestMessage"] = "private-marker"
            for field in ("messageCount", *COUNT_FIELDS):
                target = props if field == "messageCount" else props["countDetails"]
                for value, expected in ((0, "No messages observed"),
                                        (3, "Unavailable (nonzero count, no enqueue times)"),
                                        (False, "Unavailable (incomplete metadata)"),
                                        (None, "Unavailable (incomplete metadata)")):
                    with self.subTest(stage=stage, field=field, value=value):
                        target[field] = value
                        receipt = validated_report(fixture.report())
                        summary = queue_age_summary(receipt)
                        self.assertIn(f"## Oldest queued message ({stage})", summary)
                        self.assertIn(f"| `{QUEUE}` | {expected} |", summary)
                        self.assertIn("| `preprocesspostcommand` | No messages observed |", summary)
                        self.assertNotIn("private-marker", summary)
                target[field] = 0
            del props["status"]
            self.assertIn(f"| `{QUEUE}` | Unavailable (incomplete metadata) |",
                          queue_age_summary(validated_report(fixture.report())))

    def test_queue_age_distinguishes_optional_absence_from_unknown_and_legacy_receipts(self):
        from test_operations_health import OperationalHealthTests
        fixture = OperationalHealthTests()
        fixture.setUp()
        fixture.queues["preprocesspostcommand"] = None
        absent = queue_age_summary(validated_report(fixture.report()))
        self.assertIn("| `preprocesspostcommand` | Not applicable (optional queue absent) |", absent)
        fixture.collection_failed = True
        unknown = queue_age_summary(validated_report(fixture.report()))
        self.assertIn("| `preprocesspostcommand` | Unavailable (queue presence unconfirmed) |", unknown)
        legacy = queue_age_summary(validated_report(report()))
        self.assertEqual(2, legacy.count("Unavailable (queue presence unconfirmed)"))

    def test_zero_counts_with_a_nonempty_finding_cannot_claim_an_empty_queue(self):
        for code in (ATTENTION, f"queue.{QUEUE}.standby-not-empty"):
            value = report([code], standby=True)
            for queue in value["queues"].values():
                queue["presence"] = "Present"
            self.assertIn(f"| `{QUEUE}` | Unavailable (counts conflict with findings) |",
                          queue_age_summary(validated_report(value)))

    def test_app_interpreted_aliases_cannot_clear_prior_conditions_or_manufacture_image_comparison(self):
        from test_operations_health import OperationalHealthTests

        for stage in ("TEST", "PROD"):
            with self.subTest(stage=stage):
                fixture = OperationalHealthTests()
                fixture.setUp()
                props, active = fixture.ready_sender(stage)
                revision = fixture.versions["sender"][0]["properties"]
                active["image"] = "docker.io/niobiumnz/intelliman@sha256:" + "b"*64
                revision["replicas"] = 2
                before = fixture.report(True)
                drift = "app.sender.revision-image-drift"
                stopped = "app.sender.stopped-with-replicas"
                standby = "app.sender.standby-unconfirmed"
                limit = "app.sender.replicas-over-limit"
                self.assertTrue({drift, stopped, standby, limit}.issubset(before["findings"]))
                active["image"] = "docker.io/niobiumnz/intelliman@sha256:" + "a"*64
                revision["replicas"] = 0
                props["RunningStatus"] = "Running"
                unknown = compare(fixture.report(True), before, 9)
                self.assertTrue({drift, stopped, standby}.issubset(unknown["unconfirmedPriorFindings"]))
                self.assertIn(limit, unknown["resolvedFindings"])  # independently known 0 <= 1
                del props["RunningStatus"]
                props["template"]["scale"]["MaxReplicas"] = 9
                unknown = compare(fixture.report(True), before, 9)
                self.assertIn(limit, unknown["unconfirmedPriorFindings"])
                self.assertTrue({stopped, standby, drift}.issubset(unknown["resolvedFindings"]))
                del props["template"]["scale"]["MaxReplicas"]
                props["template"]["containers"][0]["Image"] = "private-alias"
                unknown = compare(fixture.report(True), before, 9)
                self.assertIn(drift, unknown["unconfirmedPriorFindings"])
                self.assertNotIn(drift, unknown["resolvedFindings"])
                self.assertEqual([], unknown["observedImageChanges"])
                del props["template"]["containers"][0]["Image"]
                revision["replicas"] = 2
                props["configuration"]["ActiveRevisionsMode"] = "Multiple"
                unknown = compare(fixture.report(True), before, 9)
                self.assertIn(limit, unknown["unconfirmedPriorFindings"])
                self.assertTrue({stopped, standby}.issubset(unknown["persistentFindings"]))
                del props["configuration"]["ActiveRevisionsMode"]
                props["provisioningState"] = "Failed"
                failed = fixture.report(True)
                provision = "app.sender.provisioning-failed"
                self.assertIn(provision, failed["findings"])
                props["provisioningState"] = "Succeeded"
                props["ProvisioningState"] = "Failed"
                unknown = compare(fixture.report(True), failed, 9)
                self.assertIn(provision, unknown["unconfirmedPriorFindings"])
                self.assertNotIn(provision, unknown["resolvedFindings"])

    def test_revision_digest_and_finding_must_agree_in_all_receipt_formats(self):
        drift = "app.sender.revision-image-drift"
        original = report([drift])
        for queue in original["queues"].values():
            queue["presence"] = "Present"
        field = "activeRevisionImageDigest"
        original["apps"]["sender"][field] = "sha256:" + "b"*64
        self.assertEqual(original, read_archive(*archive(original)))
        changes = [{field: v} for v in (None, False, "private.example", "sha256:" + "A"*64, "sha256:" + "a"*64)]
        changes.extend([{"activeRevisions": 2}, {"replicas": None}, {"power": "Progressing"},
                        {"provisioning": "Failed"}, {"observedPublicImageDigests": []}])
        for change in changes:
            invalid = copy.deepcopy(original)
            invalid["apps"]["sender"].update(change)
            with self.subTest(change=change), self.assertRaises(Unconfirmed):
                read_archive(*archive(invalid))
        mixed = copy.deepcopy(original)
        mixed["apps"]["onboarding"] = report()["apps"]["sender"]
        absent = copy.deepcopy(original)
        absent["apps"]["sender"] = {"state": "not-installed"}
        unreported = report()
        unreported["queues"] = original["queues"]
        unreported["apps"] = original["apps"]
        for invalid in (report([drift]), mixed, absent, unreported):
            with self.assertRaises(Unconfirmed):
                validated_report(invalid)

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
                relevant = {ATTENTION, "queue.dispatchpostcommand.standby-not-empty",
                            "app.sender.stopped-with-replicas", "app.sender.replicas-over-limit",
                            "app.sender.standby-unconfirmed"}
                for missing in (None, []):
                    with self.subTest(unavailable=missing is None):
                        fixture.versions["sender"] = missing
                        partial = compare(fixture.report(True), broken, 9)
                        self.assertTrue(relevant.issubset(partial["unconfirmedPriorFindings"]))
                        self.assertTrue(relevant.isdisjoint(partial["resolvedFindings"]))
                props["countDetails"]["deadLetterMessageCount"] = 0
                fixture.versions["sender"] = [fixture.revision("sender", suffix)]
                app_warnings = {code for code in relevant if code.startswith("app.")}
                for key, value in (("type", "Microsoft.App/managedEnvironments"),
                                   ("Type", "Microsoft.App/managedEnvironments"),
                                   ("Error", {"code": "private-alias"}),
                                   ("Id", "private-alias"), ("Name", "private-alias"),
                                   ("Properties", {"runningStatus": "Running"})):
                    with self.subTest(stage=stage, conflicting_key=key):
                        fixture.apps[0][key] = value
                        conflict = compare(fixture.report(True), broken, 9)
                        self.assertTrue(app_warnings.issubset(conflict["unconfirmedPriorFindings"]))
                        self.assertTrue(app_warnings.isdisjoint(conflict["resolvedFindings"]))
                        del fixture.apps[0][key]
                fixture.apps[0]["type"] = "Microsoft.App/containerApps"
                recovered = compare(fixture.report(True), broken, 9)
                self.assertTrue(relevant.issubset(recovered["resolvedFindings"]))
                self.assertEqual([], recovered["unconfirmedPriorFindings"])
                for extra in ({"Type": "Microsoft.App/containerApps"}, {"Error": {"code": "private-alias"}},
                              {"Properties": {"replicas": 9}}):
                    row = fixture.versions["sender"][0]
                    row.update(extra)
                    conflict = compare(fixture.report(True), broken, 9)
                    self.assertTrue(app_warnings.issubset(conflict["unconfirmedPriorFindings"]))
                    self.assertTrue(app_warnings.isdisjoint(conflict["resolvedFindings"]))
                    for key in extra:
                        del row[key]
                for alias, value in (("Active", False), ("Replicas", 9)):
                    props = fixture.versions["sender"][0]["properties"]
                    props[alias] = value
                    conflict = compare(fixture.report(True), broken, 9)
                    self.assertTrue(app_warnings.issubset(conflict["unconfirmedPriorFindings"]))
                    self.assertTrue(app_warnings.isdisjoint(conflict["resolvedFindings"]))
                    del props[alias]
                queue_warnings = relevant - app_warnings
                for extra in ({"Type": "Microsoft.App/containerApps"}, {"Error": {"code": "private-alias"}},
                              {"Properties": {"messageCount": 9}}):
                    row = fixture.queues["dispatchpostcommand"]
                    row.update(extra)
                    conflict = compare(fixture.report(True), broken, 9)
                    self.assertTrue(queue_warnings.issubset(conflict["unconfirmedPriorFindings"]))
                    self.assertTrue(queue_warnings.isdisjoint(conflict["resolvedFindings"]))
                    for key in extra:
                        del row[key]
                counts = fixture.queues["dispatchpostcommand"]["properties"]["countDetails"]
                counts["DeadLetterMessageCount"] = 9
                conflict = compare(fixture.report(True), broken, 9)
                self.assertTrue(queue_warnings.issubset(conflict["unconfirmedPriorFindings"]))
                self.assertTrue(queue_warnings.isdisjoint(conflict["resolvedFindings"]))
                del counts["DeadLetterMessageCount"]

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
            self.assertEqual((777, digest, len(content)), select_artifact(item, jobs, artifacts, stage="TEST", current=current,
                             expected_run=10, expected_attempt=2, expected_sha=SOURCE))
            self.assertEqual(report(), read_archive(content, digest, len(content)))
            with self.assertRaises(Unconfirmed):read_archive(content, digest, len(content)+1)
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

    def test_exact_typed_job_and_artifact_origin_and_duplicate_metadata(self):
        from operations_health_delta import read_json
        item=run(current=True); content,digest=archive(report())
        jobs,artifacts=custody(item,size=len(content),digest=digest)
        for field,value in (("id",True),("run_id",10.0),("run_attempt",True)):
            altered=copy.deepcopy(jobs);altered["jobs"][0][field]=value
            with self.assertRaises(Unconfirmed):select_artifact(item,altered,artifacts,stage="TEST",current=True)
        for field,value in (("id",10.0),("repository_id",77.0),("head_repository_id",77.0)):
            altered=copy.deepcopy(artifacts);altered["artifacts"][0]["workflow_run"][field]=value
            with self.assertRaises(Unconfirmed):select_artifact(item,jobs,altered,stage="TEST",current=True)
        for malformed in (b'{"id":10,"id":11}',b'{"nested":{"id":10,"id":11}}'):
            with patch("operations_health_delta.github",return_value=malformed),self.assertRaises(Unconfirmed):
                read_json("fixed-fixture")

    def test_native_history_listing_exact_complete_two_pass_pages_or_no_history(self):
        rows=[run(100,minute=50,current=True)] + [run(200+i,stage="PROD",minute=49-i) for i in range(34)]
        calls=[]
        def page(number, values=rows, total=None):
            calls.append(number);index=(number-1)*HISTORY_PAGE_SIZE
            return {"total_count":len(values) if total is None else total,
                    "workflow_runs":values[index:index+HISTORY_PAGE_SIZE]}
        listing=read_history_listing(page)
        self.assertEqual(rows,listing["workflow_runs"]);self.assertEqual([1,2,1,2],calls)
        # The count exceeds the whole inventory bound. No second-page/past
        # receipt read, even though a visible same-stage candidate looks good.
        calls.clear();bound=read_history_listing(lambda number:page(number,total=MAX_HISTORY_RUNS+1))
        self.assertEqual([1],calls);self.assertEqual(MAX_HISTORY_RUNS+1,bound["total_count"])
        # Missing/duplicated page, count churn, or same-ID changed relevant
        # metadata between complete passes cannot qualify a partial listing.
        for bad in (rows[:30]+[rows[0]]+rows[31:],rows[:30]+rows[31:],
                    rows[:32]+[{**rows[32],"head_sha":"b"*40}]+rows[33:],
                    rows[:32]+[{**rows[32],"conclusion":"failure"}]+rows[33:]):
            calls.clear()
            def drift(number):
                second=len(calls)>=2
                return page(number,bad if second else rows)
            with self.assertRaises(Unconfirmed):read_history_listing(drift)
        calls.clear()
        with self.assertRaises(Unconfirmed):read_history_listing(lambda number:page(number,total=36 if number==2 else None))
        self.assertEqual([1,2],calls)
        for ticks,expected in (([0,60],[]),([0,1,60],[1])):
            calls.clear();times=iter(ticks)
            with self.assertRaises(Unconfirmed):read_history_listing(page,now=lambda:next(times))
            self.assertEqual(expected,calls)

    def test_malformed_history_json_and_matching_corrupt_zip_keep_current_attention(self):
        from operations_health_delta import read_json
        import hashlib
        current=run(11,minute=10,current=True); prior=run(9,minute=8)
        listing={"total_count":2,"workflow_runs":[current,prior]}
        def delta(reopen):
            value=native_comparison(current,report([ATTENTION],dead=3),listing=listing,reopen=reopen)
            self.assertEqual("unavailable",value["historyBoundary"])
            self.assertEqual([ATTENTION],value["newFindings"]);self.assertTrue(value["newAttention"])
        malformed=(b'['*10000+b'0'+b']'*10000,b'{"value":'+b'1'*10000+b'}',
                   b'{"value":NaN}',b'{"value":1e999}',b'\xff')
        for raw in malformed:
            with patch("operations_health_delta.github",return_value=raw):
                with self.assertRaises(Unconfirmed):read_json("fixture-only")
                delta(lambda _:read_json("fixture-only"))
            out=io.BytesIO()
            with zipfile.ZipFile(out,"w") as bundle:bundle.writestr("operations-health.json",raw)
            content=out.getvalue();digest="sha256:"+hashlib.sha256(content).hexdigest()
            with self.assertRaises(Unconfirmed):read_archive(content,digest,len(content))
            delta(lambda _:read_archive(content,digest,len(content)))
        compressed=io.BytesIO()
        with zipfile.ZipFile(compressed,"w",compression=zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr("operations-health.json",json.dumps(report()))
        content=bytearray(compressed.getvalue())
        with zipfile.ZipFile(io.BytesIO(content)) as bundle:
            info=bundle.infolist()[0];name,extra=struct.unpack_from("<HH",content,info.header_offset+26)
            start=info.header_offset+30+name+extra
            content[start:start+info.compress_size]=b"\xff"*info.compress_size
        content=bytes(content);digest="sha256:"+hashlib.sha256(content).hexdigest()
        with self.assertRaises(Unconfirmed):read_archive(content,digest,len(content))
        delta(lambda _:read_archive(content,digest,len(content)))

    def test_native_authentic_suffix_separate_environment_and_mode_barrier(self):
        current = run(11, minute=10, current=True)
        old = run(6, minute=1); newer = run(8, minute=5); mode = run(9, minute=6)
        future = {**run(12, minute=11),"status":"queued","conclusion":None}; wrong_env = run(10, stage="PROD", minute=7)
        def listed(*rows, total=None):
            return {"workflow_runs": list(rows), "total_count": len(rows) if total is None else total}
        calls = []
        def reopen(item):
            calls.append(item["id"])
            return report(standby=(item["id"] == 9))
        delta = native_comparison(current, report([ATTENTION],dead=1),
                                  listing=listed(old,wrong_env,future,mode,newer,current),reopen=reopen)
        self.assertEqual([9],calls)
        self.assertEqual("incomparable",delta["historyBoundary"])
        self.assertEqual(0,delta["historyDepth"])
        self.assertEqual([ATTENTION],delta["newFindings"])
        calls.clear()
        delta = native_comparison(current, report(), listing=listed(old,wrong_env,future,newer,current), reopen=reopen)
        self.assertEqual([8,6],calls)
        self.assertEqual([{"run":8,"attempt":1},{"run":6,"attempt":1}],delta["historyOrigins"])
        self.assertEqual(8,delta["previousRun"])
        self.assertEqual("bounded-authenticated-native-observation-suffix",delta["historyScope"])
        self.assertEqual(MAX_HISTORY_RUNS,delta["historyListingBound"])

    def test_native_unverified_relevant_run_is_barrier_not_older_fallback(self):
        current = run(11, minute=10, current=True)
        recent = run(9, minute=8); older = run(8, minute=7)
        cases = (
            ({**recent,"conclusion":"failure"},"terminal-failed"),
            ({**recent,"conclusion":"cancelled"},"cancelled"),
            ({**recent,"conclusion":"skipped"},"skipped"),
            ({**recent,"status":"in_progress","conclusion":None},"active"),
            ({**recent,"status":"queued","conclusion":None},"active"),
            ({**recent,"status":"other"},"ambiguous"),
            ({**recent,"run_attempt":2},"ambiguous"),
        )
        for item, state in cases:
            with self.subTest(state=state):
                delta=native_comparison(current,report([ATTENTION],dead=1),
                    listing={"total_count":3,"workflow_runs":[older,item,current]},
                    reopen=lambda _:self.fail("Incomparable run or older history reopened."))
                self.assertEqual(state, delta["historyBoundary"])
                self.assertEqual([ATTENTION],delta["newFindings"])
                self.assertEqual(0,delta["historyDepth"])
        calls=[]
        def unavailable(item):
            calls.append(item["id"]);raise Unconfirmed("Expired.")
        delta=native_comparison(current,report([ATTENTION],dead=1),
            listing={"total_count":3,"workflow_runs":[older,recent,current]},reopen=unavailable)
        self.assertEqual([9],calls)
        self.assertEqual("unavailable",delta["historyBoundary"])
        self.assertEqual([ATTENTION],delta["newFindings"])

    def test_native_listing_custody_current_inclusion_and_typed_identity(self):
        current=run(11,minute=10,current=True); old=run(9,minute=7)
        malformed=(
            None, {"workflow_runs":[current,old]}, {"workflow_runs":[current,old],"total_count":3},
            {"workflow_runs":[old,old,current],"total_count":3},
            {"workflow_runs":[old],"total_count":1},
            {"workflow_runs":[current,{**old,"path":"unexpected"}],"total_count":2},
            {"workflow_runs":[current,{**old,"id":True}],"total_count":2},
            {"workflow_runs":[current,{**old,"display_title":"unknown"}],"total_count":2},
            {"workflow_runs":[{**current,"run_attempt":2},old],"total_count":2},
            {"workflow_runs":[{**current,"status":"completed","conclusion":"failure"},old],"total_count":2},
            {"workflow_runs":[{**current,"workflow_id":WORKFLOW_ID+1},old],"total_count":2},
            {"workflow_runs":[current,{**old,"head_repository":{"full_name":REPOSITORY,"id":78}}],"total_count":2},
        )
        for page in malformed:
            delta=native_comparison(current,report([ATTENTION],dead=1),listing=page,
                                    reopen=lambda _:self.fail("Malformed list reopened."))
            self.assertEqual("listing-unconfirmed",delta["historyBoundary"])
            self.assertEqual([ATTENTION],delta["newFindings"])
        # Actual native attempt two is a new observation with old creation
        # time; it cannot select predecessors and silently suppress findings.
        rerun={**current,"run_attempt":2}
        delta=native_comparison(rerun,report([ATTENTION],dead=1),listing=None,
                                reopen=lambda _:self.fail("Current rerun reopened prior."))
        self.assertEqual("current-rerun",delta["historyBoundary"])
        self.assertEqual([ATTENTION],delta["newFindings"])

    def test_native_tied_time_bounded_page_and_budget_are_not_suppression_proof(self):
        current=run(100,minute=50,current=True)
        calls=[]
        def reopen(item):calls.append(item["id"]);return report()
        rows=[run(200+i,minute=49-i) for i in range(11)]
        # Both records at the twelfth position must be treated as ambiguous,
        # even when one would fall outside the twelve-row reopening bound.
        rows.extend([run(90,minute=38),run(91,minute=38)])
        delta=native_comparison(current,report(),listing={"total_count":len(rows)+1,"workflow_runs":[current,*rows]},reopen=reopen)
        self.assertEqual("ambiguous-time",delta["historyBoundary"])
        self.assertEqual(11,delta["historyDepth"])
        self.assertEqual(11,len(calls))
        self.assertNotIn(90,calls);self.assertNotIn(91,calls)
        calls.clear()
        # A partial creation-ordered page can hide a later-started run.
        # Even an apparent compatible visible predecessor cannot suppress.
        other_rows=[run(300+i,stage="PROD",minute=i) for i in range(28)]
        listed=[current,rows[0],*other_rows]
        for total,boundary in ((70,"listing-unconfirmed"),(MAX_HISTORY_RUNS+1,"listing-bound-reached")):
            delta=native_comparison(current,report([ATTENTION],dead=1),
                listing={"total_count":total,"workflow_runs":listed},reopen=reopen)
            self.assertEqual(boundary,delta["historyBoundary"]);self.assertEqual([],calls)
            self.assertEqual([ATTENTION],delta["newFindings"]);self.assertTrue(delta["newAttention"])
        # Budget exhaustion before or after one successful retrieval cannot
        # promote that potentially late observation to suppression evidence.
        for clock_values,expected_calls in (([0,120],0),([0,1,120],1)):
            calls.clear();ticks=iter(clock_values)
            delta=native_comparison(current,report([ATTENTION],dead=1),
                listing={"total_count":2,"workflow_runs":[current,rows[0]]},reopen=reopen,now=lambda:next(ticks))
            self.assertEqual("budget-exhausted",delta["historyBoundary"])
            self.assertEqual([ATTENTION],delta["newFindings"]);self.assertEqual(expected_calls,len(calls))

    def test_native_uses_started_interval_not_creation_order(self):
        current=run(11,minute=10,current=True)
        earlier=run(9,minute=7); later=run(8,minute=8)
        # Earlier requested run actually started after the later-requested run.
        earlier["created_at"]="2026-12-25T06:01:00Z"
        earlier["run_started_at"]="2026-12-25T06:09:00Z"
        earlier["updated_at"]="2026-12-25T06:09:01Z"
        calls=[]
        def reopen(item):calls.append(item["id"]);return report()
        def check(*items):
            return native_comparison(current,report([ATTENTION],dead=1),
                listing={"total_count":len(items)+1,"workflow_runs":[current,*items]},reopen=reopen)
        result=check(later,earlier)
        self.assertEqual([9,8],calls);self.assertEqual(9,result["previousRun"])
        calls.clear()
        for bad in ({**earlier,"updated_at":"2026-12-25T06:10:00Z"},
                    {**earlier,"run_started_at":None},
                    {**earlier,"run_started_at":"2026-12-25T06:11:00Z"}):
            result=check(later,bad)
            self.assertEqual("ambiguous-time",result["historyBoundary"])
            self.assertEqual([],calls);self.assertEqual([ATTENTION],result["newFindings"])
        # Overlapping earlier-started observation invalidates the potentially
        # later observation too, rather than suppressing through uncertain order.
        overlapping={**later,"updated_at":"2026-12-25T06:09:01Z"}
        result=check(earlier,overlapping)
        self.assertEqual("ambiguous-time",result["historyBoundary"])
        self.assertEqual([],calls);self.assertEqual(0,result["historyDepth"])
        # A completed same-environment run allegedly created during the active
        # current run is not a safely ignorable future completed observation.
        result=check(earlier,run(12,minute=11))
        self.assertEqual("ambiguous-time",result["historyBoundary"]);self.assertEqual([],calls)
        # A contradictory schedule receipt cannot establish a mode barrier or
        # suppress an observation as if the schedule accepted manual inputs.
        result=native_comparison(current,report([ATTENTION],dead=1),
            listing={"total_count":2,"workflow_runs":[current,{**later,"event":"schedule"}]},
            reopen=lambda _:report(standby=True))
        self.assertEqual("unavailable",result["historyBoundary"])

    def test_reopened_prior_must_match_exact_listed_run_identity(self):
        prior=run(9,minute=7)
        for changed in ({**prior,"run_attempt":2},{**prior,"event":"schedule"},
                        {**prior,"head_sha":"b"*40},{**prior,"created_at":"2026-12-25T06:08:00Z"},
                        {**prior,"conclusion":"failure"},
                        {**prior,"run_started_at":"2026-12-25T06:07:01Z"},
                        {**prior,"updated_at":"2026-12-25T06:07:02Z"}):
            with patch("operations_health_delta.read_json",return_value=changed), \
                 patch("operations_health_delta.receipt",side_effect=AssertionError("Unbound receipt read")), \
                 self.assertRaises(Unconfirmed):
                reopen_prior(prior,stage="TEST")
        with patch("operations_health_delta.read_json",return_value=prior) as point, \
             patch("operations_health_delta.receipt",return_value=report()) as read:
            self.assertEqual(report(),reopen_prior(prior,stage="TEST"))
            read.assert_called_once_with(prior,stage="TEST",expected_run=9,expected_attempt=1,expected_sha=SOURCE)
            self.assertEqual(2,point.call_count)
        with patch("operations_health_delta.read_json",side_effect=[prior,{**prior,"run_attempt":2}]), \
             patch("operations_health_delta.receipt",return_value=report()),self.assertRaises(Unconfirmed):
            reopen_prior(prior,stage="TEST")

    def test_native_main_reads_current_and_bounded_prior_aggregate_only(self):
        from operations_health_delta import main
        current=run(11,minute=10,current=True); recent=run(9,minute=8); older=run(8,minute=7)
        current_report=report([ATTENTION],dead=3)
        for queue in current_report["queues"].values():
            queue["presence"] = "Present"
        previous_reports={11:current_report,9:report([ATTENTION],dead=3),8:report()}
        base=f"/repos/{REPOSITORY}/actions"
        response={}
        for item in (current,recent,older):
            rid=item["id"];content,digest=archive(previous_reports[rid])
            jobs,artifacts=custody(item,size=len(content),digest=digest)
            artifacts["artifacts"][0]["id"]=rid+1000
            response[f"{base}/runs/{rid}"]=json.dumps(item).encode()
            response[f"{base}/runs/{rid}/attempts/1/jobs?per_page=100"]=json.dumps(jobs).encode()
            response[f"{base}/runs/{rid}/artifacts?per_page=100"]=json.dumps(artifacts).encode()
            response[f"{base}/artifacts/{rid+1000}/zip"]=content
        listing_path=f"{base}/workflows/operations-health.yml/runs?branch=main&per_page=30&page=1"
        response[listing_path]=json.dumps(
            {"total_count":3,"workflow_runs":[current,recent,older]}).encode()
        calls=[]
        def github(path,limit=512*1024):
            calls.append(path);self.assertIn(path,response);self.assertLessEqual(len(response[path]),limit);return response[path]
        env={"GITHUB_REPOSITORY":REPOSITORY,"GITHUB_REF":"refs/heads/main","GITHUB_RUN_ID":"11",
             "GITHUB_RUN_ATTEMPT":"1","GITHUB_SHA":SOURCE,"STAGE":"TEST","EXPECT_STANDBY":"false"}
        summary = Path(self.enterContext(TemporaryDirectory())) / "summary.md"
        summary.write_text("Earlier step output\n", encoding="utf-8")
        env["GITHUB_STEP_SUMMARY"] = str(summary)
        out=io.StringIO()
        with patch.dict(os.environ,env,clear=True),patch("operations_health_delta.github",side_effect=github),redirect_stdout(out):
            main()
        text = summary.read_text(encoding="utf-8")
        self.assertEqual("Earlier step output\n" + queue_age_summary(current_report), text)
        self.assertIn(f"| `{QUEUE}` | Unavailable (nonzero count, no enqueue times) |", text)
        delta=json.loads(out.getvalue())
        self.assertEqual(3,delta["schema"]);self.assertEqual(2,delta["historyDepth"])
        self.assertEqual([ATTENTION],delta["persistentFindings"]);self.assertFalse(delta["newAttention"])
        expected=Counter({path:1 for path in response});expected[listing_path]=2
        expected[f"{base}/runs/9"]=expected[f"{base}/runs/8"]=2
        self.assertEqual(expected,Counter(calls))
        # The deployed entry point must retain the verified current warning
        # when the native history listing itself cannot even be decoded.
        calls.clear();response[listing_path]=b'['*10000+b'0'+b']'*10000;out=io.StringIO()
        with patch.dict(os.environ,env,clear=True),patch("operations_health_delta.github",side_effect=github),redirect_stdout(out):
            main()
        fallback=json.loads(out.getvalue())
        self.assertEqual("listing-unconfirmed",fallback["historyBoundary"])
        self.assertEqual([ATTENTION],fallback["newFindings"]);self.assertTrue(fallback["newAttention"])
        self.assertNotIn(f"{base}/runs/9",calls);self.assertNotIn(f"{base}/runs/8",calls)
        self.assertEqual(text + queue_age_summary(current_report), summary.read_text(encoding="utf-8"))
        # Current receipt custody is not optional: malformed current bytes
        # cannot produce a fabricated observed/new or healthy comparison.
        calls.clear();response[f"{base}/artifacts/1011/zip"]=b"invalid";out=io.StringIO()
        with patch.dict(os.environ,env,clear=True),patch("operations_health_delta.github",side_effect=github),redirect_stdout(out),self.assertRaises(Unconfirmed):
            main()
        self.assertEqual("",out.getvalue());self.assertNotIn(listing_path,calls)
        self.assertEqual(text + queue_age_summary(current_report), summary.read_text(encoding="utf-8"))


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


if __name__ == "__main__":
    unittest.main()
