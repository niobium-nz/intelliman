import http.client
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import azure_edge_fixture as hosted
from edge_fixture import FixtureStore, fixture_body, fixture_path, run_fixture, reconcile_fixture, validate

SOURCE="a"*40
RUN="12345"


def wire(status, body=b"", *, extra="", length=None, close_error=None, response_error=None):
    size = len(body) if length is None else length
    headers = f"HTTP/1.1 {status} test\r\nContent-Length: {size}\r\n{extra}\r\n".encode()

    def getresponse():
        # Unused scripted requests must not leave an open response behind.
        stream = Mock()
        stream.makefile.return_value = io.BytesIO(headers + body)
        response = http.client.HTTPResponse(stream)
        response.begin()
        if response_error:
            def fail_close():
                del response.close
                response.close()
                raise response_error
            response.close = fail_close
        return response

    connection = Mock()
    connection.getresponse.side_effect = getresponse
    connection.close.side_effect = close_error
    return connection


def scripted(*connections):
    return FixtureStore("fictional", Mock(side_effect=connections))


ABSENT = "x-ms-error-code: BlobNotFound\r\n"
VERSION = 'ETag: "version"\r\n'


class Store:
    def __init__(self, lost=False, foreign=False, lost_delete=False, status=202):
        self.data=None
        self.puts=0
        self.deletes=[]
        self.lost=lost
        self.foreign=foreign
        self.lost_delete=lost_delete
        self.status=status

    def read_fixture(self, run):
        self.path=fixture_path(run,"1")
        return self.data

    def create_fixture(self,run,data):
        self.puts+=1
        self.data=(b"foreign" if self.foreign else data,'"fixtureetag"')
        if self.lost:raise OSError("simulated lost create reply")
        return 201,self.data[1]

    def delete_fixture(self,run,etag):
        self.deletes.append((run,etag))
        if etag!=self.data[1]:raise ValueError("wrong etag")
        self.data=None
        if self.lost_delete:raise OSError("simulated lost delete reply")
        return self.status


class NativeFixtureTests(unittest.TestCase):
    def test_unique_fixture_prefix_and_actual_shape(self):
        self.assertEqual("/routing-edge-handoffs/test-fixtures/12345-1.json",fixture_path(RUN,"1"))
        body=fixture_body(RUN,SOURCE)
        self.assertNotIn(b"100@g.us",body)
        self.assertEqual(2,validate(body,RUN,SOURCE)["profiles"])
        for run,attempt in (("../data","1"),("123","2")):
            with self.assertRaises(ValueError):
                fixture_path(run,attempt)
        with self.assertRaises(ValueError):
            validate(body,"999",SOURCE)

    def test_conditional_cleanup_and_no_repeated_action_on_lost_reply(self):
        for lost,lost_delete in ((False,False),(True,False),(False,True)):
            store=Store(lost=lost,lost_delete=lost_delete)
            out=run_fixture(store,RUN,SOURCE)
            self.assertTrue(out["finalAbsent"])
            self.assertTrue(out["exactFixtureReadback"])
            self.assertEqual("Unconfirmed" if lost else "Accepted",out["conditionalCreate"])
            self.assertEqual("Unconfirmed" if lost_delete else "Accepted", out["conditionalDelete"])
            self.assertNotIn("createdReopenedAndDeleted",out)
            self.assertFalse(out["providerCall"])
            self.assertFalse(out["runtimeStarted"])
            self.assertEqual(1,store.puts)
            self.assertEqual([(RUN,'"fixtureetag"')],store.deletes)
            self.assertIsNone(store.data)

    def test_planned_interruption_uses_actual_cleanup_and_refuses_uncertain_absence(self):
        store=Store(lost_delete=True)
        out=run_fixture(store,RUN,SOURCE,interrupt_after_readback=True)
        self.assertTrue(out["plannedInterruptionAfterReadback"])
        self.assertEqual("Unconfirmed",out["conditionalDelete"])
        self.assertTrue(out["finalAbsent"])
        self.assertEqual(1,store.puts)
        self.assertEqual([(RUN,'"fixtureetag"')],store.deletes)
        self.assertIsNone(store.data)
        class RefusedDelete(Store):
            def delete_fixture(self,run,etag):
                self.deletes.append((run,etag)) # deletion did not occur
                return 202
        retained=RefusedDelete()
        with self.assertRaises(ValueError):
            run_fixture(retained,RUN,SOURCE,interrupt_after_readback=True)
        self.assertEqual(1,len(retained.deletes))
        self.assertEqual(fixture_body(RUN,SOURCE),retained.data[0])

    def test_real_interruption_after_conditional_create_is_not_reported_success(self):
        class Interrupted(Store):
            def create_fixture(self,run,data):
                super().create_fixture(run,data)
                raise InterruptedError("actual cancellation")
        store=Interrupted()
        # InterruptedError inherits OSError; the current response-lost handler
        # must preserve cancellation rather than claim a successful normal run.
        with self.assertRaises(InterruptedError):
            run_fixture(store,RUN,SOURCE)
        self.assertEqual(1,store.puts)
        self.assertEqual([(RUN,'"fixtureetag"')],store.deletes)
        self.assertIsNone(store.data)

    def test_reconcile_exact_retained_fixture_and_refuse_foreign(self):
        store=Store()
        store.data=(fixture_body(RUN,SOURCE),'"old"')
        result=reconcile_fixture(store,RUN,SOURCE,apply=False)
        self.assertEqual("NotRequested",result["conditionalDelete"])
        self.assertTrue(result["retainedFixtureVerified"])
        self.assertFalse(result["finalAbsent"])
        self.assertEqual([],store.deletes)
        result=reconcile_fixture(store,RUN,SOURCE,apply=True)
        self.assertEqual("Accepted",result["conditionalDelete"])
        self.assertTrue(result["reconciled"])
        self.assertTrue(result["finalAbsent"])
        self.assertEqual([(RUN,'"old"')],store.deletes)
        store.data=(b"foreign",'"other"')
        with self.assertRaises(ValueError):
            reconcile_fixture(store,RUN,SOURCE,apply=True)
        self.assertEqual(b"foreign",store.data[0])

    def test_no_delete_claim_when_already_absent_before_cleanup(self):
        class Vanished(Store):
            def read_fixture(self,run):
                record=super().read_fixture(run)
                self.data=None
                return record
        for interrupt in (False,True):
            store=Vanished()
            out=run_fixture(store,RUN,SOURCE,interrupt_after_readback=interrupt)
            self.assertTrue(out["exactFixtureReadback"])
            self.assertTrue(out["finalAbsent"])
            self.assertEqual("AlreadyAbsent",out["conditionalDelete"])
            self.assertNotIn("createdReopenedAndDeleted",out)
            for apply in (False,True):
                out=reconcile_fixture(store,RUN,SOURCE,apply=apply)
                self.assertEqual("AlreadyAbsent" if apply else "NotRequested",out["conditionalDelete"])
                self.assertTrue(out["finalAbsent"])
                self.assertFalse(out["reconciled"])
            self.assertEqual([],store.deletes)

    def test_replaced_version_with_identical_bytes_is_preserved(self):
        class Changed(Store):
            def read_fixture(self,run):
                record=super().read_fixture(run)
                if record is not None:
                    self.data=(record[0],'"replacement"')
                return record
        for interrupt in (False,True):
            store=Changed()
            with self.assertRaises(ValueError):
                run_fixture(store,RUN,SOURCE,interrupt_after_readback=interrupt)
            self.assertEqual([],store.deletes)
            self.assertEqual((fixture_body(RUN,SOURCE),'"replacement"'),store.data)

    def test_delete_response_and_absence_are_independent(self):
        for status,label in ((202,"Accepted"),(404,"NotFound"),(412,"PreconditionFailed"),(None,"Unconfirmed")):
            for mode in ("run","interrupt","reconcile"):
                with self.subTest(status=status,mode=mode):
                    store=Store(status=status,lost_delete=status is None)
                    if mode=="reconcile":
                        store.data=(fixture_body(RUN,SOURCE),'"version"')
                        out=reconcile_fixture(store,RUN,SOURCE,apply=True)
                        self.assertIs(status==202,out["reconciled"])
                    else:
                        out=run_fixture(store,RUN,SOURCE,interrupt_after_readback=mode=="interrupt")
                    self.assertTrue(out["finalAbsent"])
                    self.assertEqual(label,out["conditionalDelete"])
                    self.assertEqual(1,len(store.deletes))

    def test_transport_returns_only_allowed_delete_status_for_one_conditional_request(self):
        for status in (202,404,412,403,500):
            connection=wire(status)
            connect=Mock(return_value=connection)
            store=FixtureStore("fictional",connect)
            if status in (202,404,412):
                self.assertEqual(status,store.delete_fixture(RUN,'"version"'))
            else:
                with self.assertRaises(ValueError):
                    store.delete_fixture(RUN,'"version"')
            connect.assert_called_once_with("intellimanstdtest.blob.core.windows.net",timeout=20)
            connection.request.assert_called_once()
            self.assertEqual(("DELETE",fixture_path(RUN,"1")),connection.request.call_args.args)
            self.assertEqual('"version"',connection.request.call_args.kwargs["headers"]["If-Match"])
            connection.close.assert_called_once()

    def test_put_response_conflict_or_changed_version_never_authorizes_cleanup(self):
        for status,etag in ((201,None),(201,'"other"'),(409,None),(412,None),(403,None)):
            with self.subTest(status=status,etag=etag):
                store=Store()
                def conflict(run,data):
                    store.data=(data,'"fixtureetag"')
                    if status==403:
                        raise ValueError("denied")
                    return status,etag
                store.create_fixture=conflict
                with self.assertRaises(ValueError):
                    run_fixture(store,RUN,SOURCE)
                self.assertEqual([],store.deletes)
                self.assertEqual(fixture_body(RUN,SOURCE),store.data[0])

    def test_put_is_create_only_and_reads_the_accepted_etag(self):
        for status in (201,409,412):
            connection=wire(status,extra=VERSION)
            store=scripted(connection)
            if status==201:
                self.assertEqual((201,'"version"'),store.create_fixture(RUN,fixture_body(RUN,SOURCE)))
            else:
                with self.assertRaises(ValueError):
                    store.create_fixture(RUN,fixture_body(RUN,SOURCE))
            connection.request.assert_called_once()
            self.assertEqual(("PUT",fixture_path(RUN,"1")),connection.request.call_args.args)
            self.assertEqual("*",connection.request.call_args.kwargs["headers"]["If-None-Match"])
            connection.close.assert_called_once()

    def test_incomplete_or_ambiguous_get_cannot_qualify_cleanup_or_absence(self):
        data = fixture_body(RUN,SOURCE)
        for status, body, headers in ((200,data,VERSION),(404,b"error",ABSENT)):
            for length, extra in ((len(body)+7,""),(None,"Content-Length: 0\r\n"),
                                  (None,"Content-Range: bytes 0-4/40\r\n"),(None,"Transfer-Encoding: chunked\r\n"),
                                  (None,"Content-Encoding: gzip\r\n"),(None,"Trailer: ETag\r\n"),
                                  (None,"x-ms-error-code: other\r\n"),(None,"malformed\r\n")):
                with self.subTest(status=status,extra=extra,length=length):
                    connection = wire(status,body,length=length,extra=headers+extra)
                    store = scripted(connection)
                    with self.assertRaises(ValueError):
                        reconcile_fixture(store,RUN,SOURCE,apply=True)
                    self.assertEqual(1,store.connect.call_count)
                    self.assertEqual(("GET",fixture_path(RUN,"1")),connection.request.call_args.args)
                    connection.close.assert_called_once()
        for final in (wire(404,b"x",extra=ABSENT,length=10),wire(404),wire(404,extra=ABSENT+ABSENT)):
            store = scripted(wire(200,data,extra=VERSION),wire(202),final)
            with self.assertRaises(ValueError):
                reconcile_fixture(store,RUN,SOURCE,apply=True)
            self.assertEqual(3,store.connect.call_count)

    def test_create_teardown_cannot_discard_a_known_response_and_allow_cleanup(self):
        for status,headers in ((412,""),(409,""),(201,""),(201,VERSION),(201,VERSION+VERSION)):
            for boundary in ("close_error","response_error"):
                for failure in (OSError,InterruptedError,http.client.HTTPException):
                    with self.subTest(status=status,boundary=boundary,failure=failure):
                        put = wire(status,extra=headers,**{boundary:failure("fixture close")})
                        other = wire(200,fixture_body(RUN,SOURCE),extra='ETag: "other"\r\n')
                        store = scripted(wire(404,extra=ABSENT),put,other)
                        with self.assertRaises(ValueError):
                            run_fixture(store,RUN,SOURCE)
                        self.assertEqual(2,store.connect.call_count)
                        put.request.assert_called_once()
                        put.close.assert_called_once()
                        other.request.assert_not_called()

    def test_whole_fixture_exchange_uses_one_version_and_complete_typed_absence(self):
        data = fixture_body(RUN,SOURCE)
        steps = [wire(404,extra=ABSENT),wire(201,extra=VERSION),wire(200,data,extra=VERSION),
                 wire(200,data,extra=VERSION),wire(202),wire(404,b"missing",extra=ABSENT)]
        out = run_fixture(scripted(*steps),RUN,SOURCE)
        self.assertEqual(["GET","PUT","GET","GET","DELETE","GET"],
                         [c.request.call_args.args[0] for c in steps])
        self.assertEqual('"version"',steps[4].request.call_args.kwargs["headers"]["If-Match"])
        self.assertEqual(("Accepted","Accepted",True),
                         (out["conditionalCreate"],out["conditionalDelete"],out["finalAbsent"]))
        self.assertNotIn("version",json.dumps(out))

    def settings(self, folder, mode):
        writer = mode in ("run", "interrupt-after-readback")
        source = SOURCE if writer else "b" * 40
        return dict(GITHUB_REPOSITORY=hosted.REPO, GITHUB_REF="refs/heads/main", GITHUB_REF_PROTECTED="true",
                    GITHUB_WORKFLOW_REF=hosted.REPO+"/"+hosted.WORKFLOW+"@refs/heads/main",
                    GITHUB_WORKFLOW_SHA=source, GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_RUN_ATTEMPT="1",
                    GITHUB_RUN_ID=RUN if writer else "56789", GITHUB_SHA=source, RUNNER_TEMP=folder,
                    GITHUB_STEP_SUMMARY=str(Path(folder)/"summary.md"), GITHUB_OUTPUT=str(Path(folder)/"output"),
                    SCENARIO="edge-handoff-storage", OPERATION=mode, FIXTURE_RUN="" if writer else RUN,
                    EXPECTED_SUBSCRIPTION="fictional")

    def test_observations_require_exact_origin_and_observer_including_absent_fixtures(self):
        for mode in ("inspect", "reconcile"):
            for retained in (True, False):
                with self.subTest(mode=mode, retained=retained):
                    store = Store()
                    if retained:
                        store.data = (fixture_body(RUN, SOURCE), '"old"')
                    result = reconcile_fixture(store, RUN, SOURCE, apply=mode=="reconcile")
                    observers = [hosted.Observation(mode, RUN, SOURCE, run, revision) for run, revision in
                                 (("45678", SOURCE), ("56789", SOURCE), ("56789", "b"*40))]
                    for observer in observers:
                        raw = hosted.compact({**observer.header(), **result})
                        self.assertEqual(result["reconciled"], observer.verify(raw)["reconciled"])
                        for other in observers:
                            if observer != other:
                                with self.assertRaises(ValueError):
                                    other.verify(raw)
                        for change in (dict(run="12346"), dict(source="c"*40), dict(originAttempt=True),
                                       dict(observerAttempt=1.0), dict(operation="run"), dict(scenario="other"),
                                       dict(environment="PROD"), dict(schema=2), dict(retainedFixtureVerified=int(retained)),
                                       dict(conditionalDelete="Unconfirmed" if mode=="inspect" else "NotRequested"),
                                       dict(reconciled=not result["reconciled"]), dict(finalAbsent=not result["finalAbsent"]),
                                       dict(runtimeStarted=0), dict(synthetic=False), dict(extra="private")):
                            with self.assertRaises(ValueError):
                                observer.verify(hosted.compact({**observer.header(), **result, **change}))
                        for invalid in (hosted.compact(result), raw+b" ", raw[:-1], b'{"schema":1,'+raw[1:],
                                        b"{}"*1025):
                            with self.assertRaises(ValueError):
                                observer.verify(invalid)

    def test_origin_must_be_a_compatible_terminal_writer_on_attempt_one(self):
        repo = dict(full_name=hosted.REPO, id=42)
        writer = dict(repository=repo, head_repository=repo, id=1, run_attempt=1, status="completed",
                      conclusion="cancelled", head_branch="main", event="workflow_dispatch", path=hosted.WORKFLOW,
                      display_title="TEST fixture (edge-handoff-storage / interrupt-after-readback)", head_sha=SOURCE)
        for change in (dict(id=True), dict(run_attempt=True), dict(run_attempt=2), dict(status="in_progress"),
                       dict(head_repository=dict(repo, id=43)), dict(head_branch="feature/other"), dict(path="other"),
                       dict(display_title="TEST fixture (edge-handoff-storage / inspect)"), dict(head_sha="x"), {}):
            metadata = Mock(returncode=0, stdout=hosted.compact({**writer, **change}))
            with patch.object(hosted.subprocess, "run", side_effect=[metadata, Mock(returncode=0), Mock(returncode=0)]) as call:
                if change:
                    with self.assertRaises(ValueError):
                        hosted.originating("1")
                    self.assertEqual(1, call.call_count)
                else:
                    self.assertEqual(SOURCE, hosted.originating("1"))
                    self.assertEqual(3, call.call_count)
                    self.assertTrue(call.call_args_list[0].args[0][-1].endswith("/runs/1/attempts/1"))
                    self.assertIn("scripts/ci/edge_fixture.py", call.call_args.args[0])

    def test_wrong_workflow_or_preexisting_file_stops_before_storage(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = self.settings(folder, "inspect")
            receipt = Path(folder)/"edge-fixture-result.json"
            for wrong in (dict(GITHUB_REF_PROTECTED="false"), dict(GITHUB_WORKFLOW_SHA=SOURCE),
                          dict(GITHUB_WORKFLOW_REF="other"), dict(GITHUB_RUN_ATTEMPT="2"),
                          dict(GITHUB_RUN_ID=RUN), dict(GITHUB_RUN_ID="001"),
                          dict(GITHUB_SHA="x", GITHUB_WORKFLOW_SHA="x"), {}):
                if not wrong:
                    receipt.write_bytes(b"stale")
                with (patch.dict(os.environ, {**settings, **wrong}, clear=True),
                      patch.object(hosted, "originating", return_value=SOURCE),
                      patch.object(hosted, "require_scope") as scope, patch.object(hosted.azure, "az") as az):
                    with self.assertRaises(ValueError):
                        hosted.main()
                    scope.assert_not_called()
                    az.assert_not_called()
            self.assertEqual(b"stale", receipt.read_bytes())
            self.assertFalse((Path(folder)/"output").exists())

    def test_invalid_writer_result_or_failed_persistence_cannot_signal_upload(self):
        observer = hosted.Observation("run", RUN, SOURCE, RUN, SOURCE)
        result = run_fixture(Store(), RUN, SOURCE)
        for change in (dict(digest="0"*64), dict(exactFixtureReadback=1), dict(profiles=2.0),
                       dict(conditionalCreate="NotRequested"), dict(conditionalDelete="NotRequested"),
                       dict(plannedInterruptionAfterReadback=True), dict(observerRun=RUN),
                       dict(providerCall=True), dict(etag="private"), {}):
            with tempfile.TemporaryDirectory() as folder:
                receipt = Path(folder)/"edge-fixture-result.json"
                with (patch.dict(os.environ, self.settings(folder, "run"), clear=True),
                      patch.object(hosted.os, "fsync", side_effect=OSError("interrupted")) as flush,
                      redirect_stdout(io.StringIO()) as output):
                    with self.assertRaises(ValueError if change else OSError):
                        hosted.publish(receipt, observer, {**result, **change})
                self.assertEqual(int(not change), flush.call_count)
                self.assertEqual("", output.getvalue())
                self.assertFalse((Path(folder)/"output").exists())
                self.assertFalse((Path(folder)/"summary.md").exists())
                self.assertEqual(not change, receipt.exists())

    def test_hosted_summary_preserves_absence_but_cannot_turn_uncertainty_into_a_pass(self):
        for mode in ("run","interrupt-after-readback","reconcile","inspect"):
            for status,lost in ((202,False),(412,False),(404,False),(None,False),(202,True)):
                with self.subTest(mode=mode,status=status,lost=lost), tempfile.TemporaryDirectory() as folder:
                    store=Store(lost=lost,status=status,lost_delete=status is None)
                    writer=mode in ("run","interrupt-after-readback")
                    if not writer:
                        store.data=(fixture_body(RUN,SOURCE),'"version"')
                    summary=Path(folder)/"summary.md"
                    settings = self.settings(folder, mode)
                    with (patch.dict(os.environ,settings,clear=True),patch.object(hosted,"require_scope"),
                          patch.object(hosted,"originating",return_value=SOURCE),
                          patch.object(hosted.azure,"az",return_value="fictional"),
                          patch.object(hosted,"FixtureStore",return_value=store),
                          patch.object(hosted.signal,"signal"),redirect_stdout(io.StringIO()) as output):
                        if mode=="inspect" or (status==202 and not (writer and lost)):
                            hosted.main()
                        else:
                            with self.assertRaises(ValueError):
                                hosted.main()
                    text=output.getvalue().strip()
                    self.assertIn(text,summary.read_text())
                    raw = (Path(folder)/"edge-fixture-result.json").read_bytes()
                    self.assertEqual(raw, text.encode())
                    self.assertEqual("receiptWritten=true\n", (Path(folder)/"output").read_text())
                    observer = hosted.Observation(mode, RUN, SOURCE, settings["GITHUB_RUN_ID"], settings["GITHUB_SHA"])
                    self.assertIs(observer.verify(raw)["finalAbsent"], mode!="inspect")
                    self.assertEqual(int(writer),store.puts)
                    self.assertEqual(int(mode!="inspect"),len(store.deletes))
                    for private in ("fixtureetag","version","fictional","createdReopenedAndDeleted"):
                        self.assertNotIn(private,text)

    def test_preexisting_or_foreign_response_preserved(self):
        existing=Store();existing.data=(b"foreign",'"existing"')
        with self.assertRaises(ValueError):
            run_fixture(existing,RUN,SOURCE)
        self.assertEqual(0,existing.puts)
        self.assertEqual([],existing.deletes)
        foreign=Store(foreign=True)
        with self.assertRaises(ValueError):
            run_fixture(foreign,RUN,SOURCE)
        self.assertEqual(1,foreign.puts)
        self.assertEqual([],foreign.deletes)
        self.assertEqual(b"foreign",foreign.data[0])


if __name__=="__main__":
    unittest.main()
