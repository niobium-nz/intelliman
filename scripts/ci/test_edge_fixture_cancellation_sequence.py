"""Fictional-only fourth receipt sequence. No native acquisition or cancellation."""
import copy
from datetime import timedelta
import unittest

from azure_edge_fixture import Observation
from edge_fixture import fixture_body
from edge_fixture_sequence import (CANCEL, CANCEL_STEPS, CANCEL_WRITER_STEP, CANCEL_READY_STEP,
    CANCEL_ARTIFACT_STEP, CANCEL_WINDOW_STEP, WAIT_ALL_STEP, SOURCE_STEP, LOGIN_STEP, OBSERVE_STEP,
    PRESERVE_STEP, CHECKOUT_STEP, NATIVE_CANCEL_JOB_STEPS, NATIVE_CANCELLATION_SEQUENCE, verify_bytes)
from edge_handoff import compact
from native_edge_fixture_cancel import cancel_marker
from native_edge_fixture_loss import loss_marker
from test_edge_fixture_sequence import fixture, bind_receipt, START, CHECKED, SOURCE, format_time


def stamp(seconds):
    return format_time(START + timedelta(seconds=seconds))


def step(name, begin, end, conclusion):
    return dict(name=name, status="completed", conclusion=conclusion,
                started_at=stamp(begin), completed_at=stamp(end))


def fictional_cancellation():
    value = fixture("normal")
    value["sequence"] = NATIVE_CANCELLATION_SEQUENCE
    origin, inspection = value["observations"]
    run, job = origin["run"], origin["jobs"]["jobs"][0]
    run.update(display_title=f"TEST fixture (edge-handoff-storage / {CANCEL})",
               conclusion="cancelled", updated_at=stamp(106))
    job.update(conclusion="cancelled", completed_at=stamp(105))
    job["steps"] = [
        step("Set up job", 1, 2, "success"), step(CHECKOUT_STEP, 2, 3, "success"),
        step(SOURCE_STEP, 3, 3, "success"), step(LOGIN_STEP, 3, 5, "success"), step(OBSERVE_STEP, 5, 5, "skipped"),
        step(PRESERVE_STEP, 5, 5, "skipped"), step(CANCEL_WRITER_STEP, 5, 101, "cancelled"),
        step(CANCEL_READY_STEP, 5, 20, "success"), step(CANCEL_ARTIFACT_STEP, 20, 22, "success"),
        step(CANCEL_WINDOW_STEP, 22, 100, "cancelled"), step(WAIT_ALL_STEP, 100, 101, "cancelled"),
        step("Post " + LOGIN_STEP, 101, 102, "success"), step("Post " + CHECKOUT_STEP, 102, 103, "success"),
        step("Complete job", 103, 104, "success"),
    ]
    for item, (number,name) in zip(job["steps"],NATIVE_CANCEL_JOB_STEPS):
        if item["name"] != name:
            raise ValueError("Unexpected fictional native step")
        item["number"]=number
    artifact = origin["artifacts"]["artifacts"][0]
    artifact.update(created_at=stamp(21), updated_at=stamp(21))
    run_id = str(run["id"])
    observer=Observation(CANCEL,run_id,SOURCE,run_id,SOURCE)
    marker=cancel_marker(loss_marker(run_id,SOURCE,fixture_body(run_id,SOURCE)),stamp(20))
    bind_receipt(origin, compact({**observer.header(), **marker}))
    origin["exit86Count"] = 0
    inspector_steps = []
    # Fictional native ordinary job: preserve completes at artifact creation,
    # background writer is skipped with no start timestamp.
    times=[(121,122),(122,123),(123,123),(123,125),(125,139),(139,140),
           (None,140),(140,140),(140,140),(140,140),(140,140),(140,141),(141,142),(142,142)]
    for (number,name),(begin,end) in zip(NATIVE_CANCEL_JOB_STEPS,times):
        inspector_steps.append({"name":name,"number":number,"status":"completed",
            "conclusion":"skipped" if name in CANCEL_STEPS else "success",
            "started_at":stamp(begin) if begin is not None else None,"completed_at":stamp(end)})
    inspection["jobs"]["jobs"][0]["steps"] = inspector_steps

    # Same exact artifact and identity; only execution states advance.
    live = {k:copy.deepcopy(origin[k]) for k in ("run","jobs","artifacts")}
    live["remainingSecondsFloor"] = 150
    live["run"].update(status="in_progress", conclusion=None, updated_at=stamp(5))
    live_job=live["jobs"]["jobs"][0]
    live_job.update(status="in_progress", conclusion=None, completed_at=None)
    live_job["steps"].pop()  # completion-only native synthetic row appears later
    for item in live_job["steps"]:
        if item["name"] in (CANCEL_WRITER_STEP,CANCEL_WINDOW_STEP):
            item.update(status="in_progress",conclusion=None,completed_at=None)
        elif item["name"] in (WAIT_ALL_STEP,"Post " + LOGIN_STEP,"Post " + CHECKOUT_STEP):
            item.update(status="pending",conclusion=None,started_at=None,completed_at=None)
    value["nativeCancellation"] = {
        "live":live,
        "request":{"run":run["id"],"job":job["id"],"artifact":artifact["id"],"source":SOURCE,
                   "repositoryId":run["repository"]["id"],"actorId":run["actor"]["id"],
                   "workflowId":run["workflow_id"],"runAttempt":run["run_attempt"],
                   "httpStatus":202,"accepted":True,"force":False,"requestCount":1,
                   "startedUtc":stamp(100.123),"completedUtc":stamp(101.123),"remainingSecondsFloor":99}}
    return value


class NativeCancellationSequenceTests(unittest.TestCase):
    def verify(self, value):
        return verify_bytes(compact(value), checked_at=CHECKED)

    def refuse(self, value):
        with self.assertRaisesRegex(ValueError, "^Fixture sequence evidence unconfirmed[.]$"):
            self.verify(value)

    def edit(self, path, replacement):
        doc = fictional_cancellation()
        element = doc
        for key in path[:-1]:
            element = element[key]
        element[path[-1]] = replacement
        self.refuse(doc)

    def test_complete_supplied_native_cancel_and_separate_absence_only(self):
        result=self.verify(fictional_cancellation())
        self.assertIs(result["suppliedNativeReceiptChainVerified"],True)
        self.assertIs(result["receiptShowsNativeRunnerCancellation"],True)
        self.assertIs(result["receiptShowsSeparateFinalAbsence"],True)
        self.assertIs(result["nativeCancellationEvidence"]["suppliedNormalCancellationRequestAccepted"],True)
        self.assertEqual(150,result["nativeCancellationEvidence"]["suppliedLiveRemainingSecondsFloor"])
        self.assertEqual(99,result["nativeCancellationEvidence"]["suppliedRequestRemainingSecondsFloor"])
        self.assertEqual(["cancelled","success"],[x["conclusion"] for x in result["observations"]])
        # Native second-resolution hold completion can share the request second.
        # This is not a claim of exact subsecond ordering or accepted deletion.
        for key in ("receiptShowsControlledOwnProcessLoss","receiptShowsPlannedInterruption",
                    "separateRetainedBodyObservation","receiptShowsConditionalCurrentVersionDeleteAccepted",
                    "nativeAcquisitionIndependentlyVerified","currentStorageStateVerified","trueRunnerCancellationVerified",
                    "originalVersionContinuityVerified","deployedQABaselineVerified","unrelatedResourceBaselineVerified",
                    "providerOrApplicationRuntimeAcceptance","overallIssueAccepted"):
            self.assertIs(result[key],False,key)
        for private in ("archiveBase64","nativeLogReceipt","expectedActorId","live"):
            self.assertNotIn('"' + private + '"',compact(result).decode())

    def test_terminal_native_states_and_required_steps(self):
        for key in ("run","jobs"):
            path=("observations",0,key,"conclusion") if key=="run" else ("observations",0,key,"jobs",0,"conclusion")
            for outcome in ("success","failure","timed_out"):
                with self.subTest(key=key,outcome=outcome):self.edit(path,outcome)
        for name,outcome in ((CANCEL_WRITER_STEP,"failure"),(CANCEL_WINDOW_STEP,"success"),
                             (WAIT_ALL_STEP,"success"),(CANCEL_READY_STEP,"failure"),
                             (CANCEL_ARTIFACT_STEP,"skipped"),(OBSERVE_STEP,"success")):
            doc=fictional_cancellation()
            step=next(x for x in doc["observations"][0]["jobs"]["jobs"][0]["steps"] if x["name"]==name)
            step["conclusion"]=outcome
            self.refuse(doc)
        for name in (*CANCEL_STEPS,WAIT_ALL_STEP):
            doc=fictional_cancellation()
            steps=doc["observations"][0]["jobs"]["jobs"][0]["steps"]
            steps[:]=[s for s in steps if s["name"]!=name]
            self.refuse(doc)
        self.edit(("observations",0,"exit86Count"),1)

    def test_demonstrated_native_step_envelope_has_no_extra_or_aliased_rows(self):
        for index in (0,1):
            for variant in ("extra","wrong-number","bool-number","missing","alias"):
                doc=fictional_cancellation();steps=doc["observations"][index]["jobs"]["jobs"][0]["steps"]
                if variant=="extra":steps.append(dict(steps[-1],name="unexpected successful action",number=24))
                elif variant=="wrong-number":steps[0]["number"]=2
                elif variant=="bool-number":steps[0]["number"]=True
                elif variant=="missing":steps.pop(0)
                else:steps[0]["Number"]=1
                self.refuse(doc)
        self.edit(("nativeCancellation","live","jobs","jobs",0,"steps",0,"number"),2)

    def test_live_exact_run_job_identity_and_actor(self):
        prefix=("nativeCancellation","live")
        for path,wrong in ((("run","status"),"completed"),(("run","conclusion"),"success"),
                           (("run","id"),999), (("run","run_attempt"),2), (("run","head_sha"),"c"*40),
                           (("run","actor","id"),999), (("run","triggering_actor","id"),999),
                           (("run","repository","id"),999), (("run","updated_at"),stamp(80)),
                           (("jobs","total_count"),2),(("jobs","jobs",0,"id"),999),
                           (("jobs","jobs",0,"name"),"other"),(("jobs","jobs",0,"run_attempt"),True),
                           (("jobs","jobs",0,"status"),"completed"),(("jobs","jobs",0,"completed_at"),stamp(45))):
            with self.subTest(path=path):self.edit(prefix+path,wrong)

    def test_live_steps_both_running_complete_upload_and_pending_posts(self):
        for name,key,wrong in ((CANCEL_WRITER_STEP,"status","completed"),(CANCEL_WINDOW_STEP,"status","pending"),
                               (CANCEL_WRITER_STEP,"completed_at",stamp(40)),
                               (CANCEL_WINDOW_STEP,"started_at",stamp(23)),
                               (CANCEL_READY_STEP,"conclusion","skipped"),
                               (CANCEL_ARTIFACT_STEP,"status","in_progress"),
                               (CANCEL_ARTIFACT_STEP,"completed_at",stamp(23)),
                               (WAIT_ALL_STEP,"status","in_progress"),
                               ("Post " + LOGIN_STEP,"started_at",stamp(30))):
            doc=fictional_cancellation()
            steps=doc["nativeCancellation"]["live"]["jobs"]["jobs"][0]["steps"]
            next(x for x in steps if x["name"]==name)[key]=wrong
            with self.subTest(name=name,key=key):self.refuse(doc)
        for variant in ("missing","duplicate","reorder","extra"):
            doc=fictional_cancellation();steps=doc["nativeCancellation"]["live"]["jobs"]["jobs"][0]["steps"]
            if variant=="missing":steps.pop(1)
            elif variant=="duplicate":steps.append(copy.deepcopy(steps[-1]))
            elif variant=="reorder":steps[1],steps[2]=steps[2],steps[1]
            else:steps.append(dict(steps[-1],name="unrecognized active step",status="in_progress"))
            self.refuse(doc)

    def test_live_artifact_must_be_the_same_immutable_exact_native_archive(self):
        path=("nativeCancellation","live","artifacts")
        self.edit(path+("total_count",),2)
        for field,wrong in (("id",999),("name","other"),("size_in_bytes",999),
                            ("digest","sha256:"+"0"*64),("expired",True),
                            ("created_at",stamp(20)),("updated_at",stamp(22)),("expires_at",stamp(2000))):
            self.edit(path+("artifacts",0,field),wrong)
        for key in ("id","repository_id","head_repository_id"):
            self.edit(path+("artifacts",0,"workflow_run",key),999)
        self.edit(path+("artifacts",0,"workflow_run","head_sha"),"c"*40)

    def test_one_normal_request_exact_native_identity_and_typed_status(self):
        path=("nativeCancellation","request")
        for key,wrong in (("run",999),("job",999),("artifact",999),("source","c"*40),
                          ("repositoryId",999),("actorId",999),("workflowId",999),("runAttempt",2),
                          ("httpStatus",204),("httpStatus","202"),("accepted",False),("accepted",1),
                          ("force",True),("force",0),("requestCount",2),("requestCount",True)):
            with self.subTest(key=key):self.edit(path+(key,),wrong)

    def test_bounded_live_request_chronology_and_terminal_expiry(self):
        live=("nativeCancellation","live","remainingSecondsFloor")
        for floor in (59,181,True,"150"):
            self.edit(live,floor)
        # A claimed floor of 179 would place the completed upload/hold in the future.
        self.edit(live,179)
        request=("nativeCancellation","request")
        for key,wrong in (("startedUtc",stamp(49)),("startedUtc",stamp(150)),
                          ("completedUtc",stamp(99)),("completedUtc",stamp(106)),
                          ("remainingSecondsFloor",98),("remainingSecondsFloor",101),
                          ("remainingSecondsFloor",True)):
            self.edit(request+(key,),wrong)
        self.edit(("observations",0,"run","updated_at"),stamp(200))
        doc=fictional_cancellation()
        hold=next(x for x in doc["observations"][0]["jobs"]["jobs"][0]["steps"] if x["name"]==CANCEL_WINDOW_STEP)
        hold["completed_at"]=stamp(99)
        self.refuse(doc)
        # The next read must start after the preceding native terminal update.
        self.edit(("observations",0,"run","updated_at"),stamp(121))

    def test_later_guard_cannot_gain_remaining_time_at_same_second_boundary(self):
        doc=fictional_cancellation()
        detail=doc["nativeCancellation"]
        detail["live"]["remainingSecondsFloor"]=100
        detail["request"]["startedUtc"]=stamp(100)
        detail["request"]["remainingSecondsFloor"]=100
        self.assertTrue(self.verify(doc)["receiptShowsNativeRunnerCancellation"])
        detail["request"]["remainingSecondsFloor"]=101
        self.refuse(doc)

    def test_native_step_chronology_and_inspection_upload_custody(self):
        for index,name,key,wrong in (
            (0,LOGIN_STEP,"completed_at",stamp(7)),
            (0,CANCEL_READY_STEP,"started_at",stamp(4)),
            (0,"Post " + LOGIN_STEP,"started_at",stamp(99)),
            (1,OBSERVE_STEP,"started_at",stamp(122)),
            (1,CANCEL_WRITER_STEP,"started_at",stamp(140)),
            (1,PRESERVE_STEP,"completed_at",stamp(139)),
            (1,"Complete job","completed_at",stamp(151))):
            doc=fictional_cancellation()
            steps=doc["observations"][index]["jobs"]["jobs"][0]["steps"]
            next(s for s in steps if s["name"]==name)[key]=wrong
            with self.subTest(index=index,name=name,key=key):self.refuse(doc)
        self.edit(("observations",1,"artifacts","artifacts",0,"updated_at"),stamp(141))

    def test_no_unverified_cleanup_or_other_inspection_shape(self):
        for extra in ({"terminalResult":True},{"cleanupRequested":True},{"nativeCancellationPending":False},
                      {"boundaryExpiresUtc":stamp(201)},{"conditionalDelete":"Accepted"},{"etag":"fictional"}):
            doc=fictional_cancellation()
            import json
            row=doc["observations"][0];marker=json.loads(row["nativeLogReceipt"]);marker.update(extra)
            bind_receipt(row,compact(marker));self.refuse(doc)
        for change in ({"retainedFixtureVerified":True,"finalAbsent":False},
                       {"conditionalDelete":"Accepted","reconciled":True},
                       {"reconciled":True},{"finalAbsent":False}):
            doc=fictional_cancellation()
            import json
            row=doc["observations"][1];marker=json.loads(row["nativeLogReceipt"]);marker.update(change)
            bind_receipt(row,compact(marker));self.refuse(doc)
        for variant in ("missing","executed"):
            doc=fictional_cancellation();steps=doc["observations"][1]["jobs"]["jobs"][0]["steps"]
            if variant=="missing":steps[:]=[x for x in steps if x["name"] not in CANCEL_STEPS]
            else:next(x for x in steps if x["name"]==CANCEL_WRITER_STEP)["conclusion"]="success"
            self.refuse(doc)

    def test_closed_new_fields_and_case_aliases(self):
        for path,key in (((),"nativeCancellation"),(("nativeCancellation",),"live"),
                         (("nativeCancellation",),"request"),
                         (("nativeCancellation","request"),"requestCount")):
            value=fictional_cancellation();element=value
            for label in path:element=element[label]
            del element[key];self.refuse(value)
        for path,key,value in ((("nativeCancellation","request"),"unrequested","fictional"),
                               (("nativeCancellation","live"),"other",1),
                               (("nativeCancellation","live","run"),"Id",1001),
                               (("nativeCancellation","live","jobs","jobs",0),"Status","completed"),
                               (("nativeCancellation","live","artifacts","artifacts",0),"Digest","fictional")):
            doc=fictional_cancellation();element=doc
            for label in path:element=element[label]
            element[key]=value;self.refuse(doc)

    def test_old_mode_does_not_accept_native_cancellation_fields(self):
        value=fixture("normal")
        value["nativeCancellation"]=fictional_cancellation()["nativeCancellation"]
        self.refuse(value)


if __name__=="__main__":
    unittest.main()
