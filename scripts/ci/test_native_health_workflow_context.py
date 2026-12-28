"""Scheduled and explicit native health admission remains exact TEST-only."""
from contextlib import redirect_stdout
from datetime import timedelta, timezone
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import azure_native_edge_health as requester
from azure_native_edge_health import PACKAGE_DEFINITION, checked_context, historical_files, verify_controller
from edge_control import REQUEST, make_receipt
from package_native_health import FILES, MANIFEST, canonical, checked_files, digest
from test_edge_control import Memory, NOW, health
from test_package_native_health import SOURCE, package


class NativeHealthWorkflowContextTests(unittest.TestCase):
    def test_scheduled_and_manual_are_same_fixed_scope(self):
        for event in ("schedule", "workflow_dispatch"):
            env = {"GITHUB_REPOSITORY": "niobium-nz/intelliman", "GITHUB_REF": "refs/heads/main",
                   "GITHUB_REF_PROTECTED": "true", "GITHUB_EVENT_NAME": event,
                   "GITHUB_RUN_ATTEMPT": "1", "STAGE": "PROD"}
            self.assertEqual(checked_context(env), "TEST")

    def test_wrong_or_replayed_context_refused(self):
        env = {"GITHUB_REPOSITORY": "niobium-nz/intelliman", "GITHUB_REF": "refs/heads/main",
               "GITHUB_REF_PROTECTED": "true", "GITHUB_EVENT_NAME": "schedule", "GITHUB_RUN_ATTEMPT": "1"}
        for key, value in (("GITHUB_REPOSITORY", "fork/intelliman"), ("GITHUB_REF", "refs/heads/feature/test"),
                           ("GITHUB_REF_PROTECTED", "false"), ("GITHUB_EVENT_NAME", "pull_request"),
                           ("GITHUB_RUN_ATTEMPT", "2")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                checked_context(dict(env, **{key: value}))


class NativeReceiptDeadlineTests(unittest.TestCase):
    """Run the fixed TEST requester with real request and receipt validation."""

    def run_request(self, available, *, start=0, finish=None, clock_step=0, oversleep=0, publication_delay=0):
        store = Memory("TEST")
        elapsed = 0
        reads = []

        def now(zone):
            self.assertEqual(zone, timezone.utc)
            return NOW + timedelta(seconds=start + elapsed + (clock_step if reads else 0))

        def sleep(delay):
            nonlocal elapsed
            self.assertGreater(delay, 0)
            elapsed += delay + oversleep

        def receive(request):
            nonlocal elapsed
            self.assertLess(len(reads), 40)
            reads.append(elapsed)
            if elapsed < available:
                return None
            observed = NOW + timedelta(seconds=elapsed)
            if finish is not None:
                elapsed = finish
            return make_receipt(request, health(), observed)

        publish = store.publish

        def publish_once(body, created):
            nonlocal elapsed
            request = publish(body, created)
            elapsed += publication_delay
            return request

        store.publish = publish_once
        store.get_receipt = receive
        with TemporaryDirectory() as temp, redirect_stdout(StringIO()) as output:
            summary = Path(temp) / "summary"
            env = {"GITHUB_REPOSITORY": "niobium-nz/intelliman", "GITHUB_REF": "refs/heads/main",
                   "GITHUB_REF_PROTECTED": "true", "GITHUB_EVENT_NAME": "schedule", "GITHUB_RUN_ATTEMPT": "1",
                   "GITHUB_RUN_ID": "42", "GITHUB_SHA": SOURCE, "GITHUB_STEP_SUMMARY": str(summary),
                   "EXPECTED_SUBSCRIPTION": "synthetic"}
            with patch.dict(requester.os.environ, env, clear=True), patch.object(requester, "require_scope"), \
                    patch.object(requester.azure, "az", return_value="fictional"), \
                    patch.object(requester, "Mailbox", return_value=store), \
                    patch.object(requester, "datetime") as utc, patch.object(requester, "time") as timer:
                utc.now.side_effect = now
                timer.monotonic.side_effect = lambda: elapsed
                timer.sleep.side_effect = sleep
                code = 0
                try:
                    requester.main()
                except SystemExit as exc:
                    code = exc.code
            pending, result = map(json.loads, output.getvalue().splitlines())
            self.assertEqual(summary.read_text().count("~~~json"), 2)
        self.assertEqual([(REQUEST, None)], store.puts)
        self.assertEqual("pending", pending["nativeReceipt"])
        self.assertEqual(pending["requestId"], result["requestId"])
        self.assertIs(result["activation"], False)
        self.assertEqual("TEST", result["environment"])
        if code:
            self.assertEqual(2, code)
            self.assertEqual("not-reported-before-expiry", result["nativeReceipt"])
            self.assertNotIn("host", result)
        else:
            self.assertEqual("verified", result["nativeReceipt"])
            self.assertEqual(health(), result["host"])
        return code, reads, elapsed

    def test_normal_cadence_and_final_window(self):
        self.assertEqual((0, [0, 30, 60], 60), self.run_request(35))
        for available in (871, 895, 899):
            with self.subTest(available=available):
                code, reads, elapsed = self.run_request(available)
                self.assertEqual(0, code)
                self.assertLess(elapsed, 900)
                self.assertEqual(list(range(0, 900, 30)), reads[:30])
                self.assertLessEqual(len(reads), 35)

    def test_late_response_is_not_a_timely_observation(self):
        for finish in (900, 901):
            with self.subTest(finish=finish):
                code, reads, elapsed = self.run_request(870, finish=finish)
                self.assertEqual(2, code)
                self.assertEqual(870, reads[-1])
                self.assertEqual(finish, elapsed)
        self.assertEqual(0, self.run_request(870, finish=899.9)[0])

    def test_no_receipt_stops_at_exact_request_expiry(self):
        for start in (0, 0.75):
            with self.subTest(start=start):
                code, reads, elapsed = self.run_request(999, start=start)
                self.assertEqual(2, code)
                self.assertEqual(900 - start, elapsed)
                self.assertTrue(899 <= reads[-1] + start < 900)
                self.assertLessEqual(len(reads), 35)

    def test_publication_uses_the_same_deadline(self):
        self.assertEqual((2, [], 900), self.run_request(0, publication_delay=900))
        self.assertEqual((0, [897, 898], 898), self.run_request(898, publication_delay=897))

    def test_oversleep_and_clock_adjustments_cannot_extend_request(self):
        self.assertEqual((2, [0], 930), self.run_request(999, oversleep=900))
        self.assertEqual((2, [0], 0), self.run_request(999, clock_step=901))
        code, reads, elapsed = self.run_request(999, clock_step=-30)
        self.assertEqual(2, code)
        self.assertEqual(900, elapsed)
        self.assertLess(reads[-1], 900)


class NativeControllerProvenanceTests(unittest.TestCase):
    def test_real_manifest_reconstruction_on_main_ancestor_source(self):
        body=package(changes={PACKAGE_DEFINITION:("FILES = "+repr(FILES)+"\n").encode()})
        blobs=checked_files(body,SOURCE,digest(body))
        request="b"*40
        controller={"source":SOURCE,"manifestSha256":digest(blobs[MANIFEST]),"filesVerified":len(FILES)+1}
        reply={"schema":2,"source":request,"controller":controller}
        calls=[]
        def read(source,name):
            self.assertEqual(SOURCE,source);calls.append(name);return blobs[name]
        self.assertEqual({**controller,"sourceVerified":True},verify_controller(reply,request,
                         lambda source,head:source==SOURCE and head==request,read))
        self.assertEqual([PACKAGE_DEFINITION]+[name for name in FILES if name!=PACKAGE_DEFINITION],calls)
        calls.clear()
        self.assertEqual({"sourceVerified":False,"reason":"legacy-receipt"},
                         verify_controller({"schema":1,"source":request},request,lambda *_:False,read))
        self.assertEqual([],calls)
        for wrong in ({**reply,"source":SOURCE},{**reply,"schema":1},
                      {**reply,"controller":{**controller,"manifestSha256":"c"*64}},
                      {**reply,"controller":{**controller,"filesVerified":1}}):
            with self.assertRaises(ValueError):verify_controller(wrong,request,lambda *_:True,read)
        with self.assertRaises(ValueError):verify_controller(reply,request,lambda *_:False,read)
        with self.assertRaises(ValueError):verify_controller(reply,request,lambda *_:True,
            lambda source,name:b"altered" if name==FILES[0] else blobs[name])


    def test_historical_subset_manifest_verified_without_importing_or_reading_new_files(self):
        old=tuple(name for name in FILES if name!="scripts/ci/native_health_stage_control.py")
        historical={name:("old public source "+name).encode() for name in old}
        historical[PACKAGE_DEFINITION]=("FILES = "+repr(old)+"\nraise RuntimeError('must never execute')\n").encode()
        manifest=canonical({"schema":1,"source":SOURCE,"files":{
            name:{"length":len(raw),"sha256":digest(raw)} for name,raw in historical.items()}})
        controller={"source":SOURCE,"manifestSha256":digest(manifest),"filesVerified":len(old)+1}
        request="b"*40
        reads=[]
        def read(source,name):
            self.assertEqual(source,SOURCE);reads.append(name);return historical[name]
        self.assertEqual({**controller,"sourceVerified":True},
                         verify_controller({"schema":2,"source":request,"controller":controller},
                                           request,lambda *_:True,read))
        self.assertEqual(set(old),set(reads))
        self.assertEqual(len(old),len(reads))

    def test_historical_allowlist_cannot_select_secret_new_path_dynamic_expression_or_duplicate(self):
        for declaration in (
            "FILES = ('/private/key',)",
            "FILES = "+repr((PACKAGE_DEFINITION,"../../private/key")),
            "FILES = "+repr((PACKAGE_DEFINITION,PACKAGE_DEFINITION)),
            "FILES = "+repr((PACKAGE_DEFINITION,))+"\nFILES += ('anything',)",
            "FILES = tuple(['scripts/ci/package_native_health.py'])",
            "import os\nFILES = os.listdir()",
            "FILES = ['scripts/ci/package_native_health.py']",
            "FILES = ()",
        ):
            with self.subTest(declaration=declaration),self.assertRaises(ValueError):
                historical_files(declaration.encode())
