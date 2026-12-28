"""Fictional-only tests for the held exact hosted fixture loss boundary."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import azure_edge_fixture as hosted
import edge_fixture as fixture
from native_edge_fixture_loss import LOSS, LOSS_EXIT, LossBoundaryStore, loss_marker
from test_edge_fixture import Store
from test_edge_fixture_process_loss import LocalStore, RUN, SOURCE, VERSION, CHILD

# The actual core/controller is imported by a sterile child, but the only
# backing store is the private fictional file. It cannot contact a provider.
LOSS_CHILD = """
import sys
def offline(event, args):
    if event.startswith(("socket.", "subprocess.", "os.exec", "os.spawn", "os.system", "os.fork")):
        raise RuntimeError("Offline fixture only")
sys.addaudithook(offline)
sys.path.insert(0, sys.argv[1])
from test_native_edge_fixture_loss import child
child()
"""


def child():
    # Exercise the exact hosted entry point; substitute only the existing
    # management/credential and storage seams with fictional local values.
    # The audit hook independently forbids real network or native subprocesses.
    os.environ.update(GITHUB_REPOSITORY=hosted.REPO, GITHUB_REF="refs/heads/main",
                      GITHUB_REF_PROTECTED="true", GITHUB_WORKFLOW_REF=hosted.REPO + "/" + hosted.WORKFLOW + "@refs/heads/main",
                      GITHUB_WORKFLOW_SHA=SOURCE, GITHUB_SHA=SOURCE, GITHUB_EVENT_NAME="workflow_dispatch",
                      GITHUB_RUN_ID=RUN, GITHUB_RUN_ATTEMPT="1", SCENARIO="edge-handoff-storage", OPERATION=LOSS,
                      FIXTURE_RUN="", RUNNER_TEMP=str(Path.cwd()), EXPECTED_SUBSCRIPTION="fictional-subscription",
                      GITHUB_OUTPUT=RUN + ".output", GITHUB_STEP_SUMMARY=RUN + ".summary")

    def scope(stage):
        if stage != "TEST":
            raise RuntimeError("Wrong fictional scope")

    def token(*args):
        if args != ("account", "get-access-token", "--resource", "https://storage.azure.com/",
                    "--subscription", "fictional-subscription", "--query", "accessToken"):
            raise RuntimeError("Unexpected fictional token request")
        return "fictional-token"

    def store(value):
        if value != "fictional-token":
            raise RuntimeError("Unexpected fictional store context")
        return LocalStore("")

    hosted.require_scope = scope
    hosted.azure.az = token
    hosted.FixtureStore = store
    hosted.main()
    raise RuntimeError("Fictional process was not lost at the exact boundary")


class LossBoundaryTests(unittest.TestCase):
    def observe(self, store, at_boundary):
        return fixture.run_fixture(LossBoundaryStore(store, RUN, SOURCE, at_boundary), RUN, SOURCE)

    def test_returned_or_failed_marker_keeps_ordinary_conditional_cleanup(self):
        for callback in (Mock(), Mock(side_effect=OSError("fictional persistence failure"))):
            store = Store()
            with self.assertRaises((RuntimeError, OSError)):
                self.observe(store, callback)
            callback.assert_called_once_with(loss_marker(RUN, SOURCE, fixture.fixture_body(RUN, SOURCE)))
            self.assertEqual(1, store.puts)
            self.assertEqual([(RUN, '"fixtureetag"')], store.deletes)
            self.assertIsNone(store.data)

    def test_lost_create_reply_and_lost_readback_do_not_arm_later_cleanup(self):
        callback = Mock()
        store = Store(lost=True)
        result = self.observe(store, callback)
        callback.assert_not_called()
        self.assertEqual("Unconfirmed", result["conditionalCreate"])
        self.assertEqual([(RUN, '"fixtureetag"')], store.deletes)
        self.assertIsNone(store.data)

        class LostReopen(Store):
            def __init__(self):
                super().__init__()
                self.reads = 0

            def read_fixture(self, run):
                self.reads += 1
                if self.reads == 2:
                    raise OSError("fictional first post-create read lost")
                return super().read_fixture(run)

        store = LostReopen()
        with self.assertRaises(OSError):
            self.observe(store, callback)
        callback.assert_not_called()
        self.assertEqual([(RUN, '"fixtureetag"')], store.deletes)
        self.assertIsNone(store.data)

    def test_preexisting_conflict_and_replacement_do_not_arm_exit(self):
        callback = Mock()
        store = Store()
        store.data = (fixture.fixture_body(RUN, SOURCE), '"preexisting"')
        with self.assertRaises(ValueError):
            self.observe(store, callback)
        self.assertEqual(0, store.puts)
        self.assertEqual([], store.deletes)
        self.assertIsNotNone(store.data)

        class Conflict(Store):
            def create_fixture(self, run, data):
                super().create_fixture(run, data)
                return 412, '"fictionalforeign"'

        store = Conflict()
        with self.assertRaises(ValueError):
            self.observe(store, callback)
        self.assertEqual([], store.deletes)
        self.assertIsNotNone(store.data)

        class Replacement(Store):
            def create_fixture(self, run, data):
                value = super().create_fixture(run, data)
                self.data = (data, '"replacement"')
                return value

        store = Replacement()
        with self.assertRaises(ValueError):
            self.observe(store, callback)
        self.assertEqual([], store.deletes)
        self.assertEqual('"replacement"', store.data[1])
        callback.assert_not_called()

    def test_wrong_run_and_data_are_refused_without_transport(self):
        store = Store()
        callback = Mock()
        wrapper = LossBoundaryStore(store, RUN, SOURCE, callback)
        with self.assertRaises(ValueError):
            wrapper.read_fixture("99999")
        self.assertIsNone(wrapper.read_fixture(RUN))
        for run, data in (("99999", fixture.fixture_body(RUN, SOURCE)), (RUN, b"wrong")):
            with self.assertRaises(ValueError):
                wrapper.create_fixture(run, data)
        self.assertEqual(0, store.puts)
        callback.assert_not_called()

    def test_partial_marker_never_asserts_terminal_cleanup_or_matches_other_receipts(self):
        observer = hosted.Observation(LOSS, RUN, SOURCE, RUN, SOURCE)
        partial = loss_marker(RUN, SOURCE, fixture.fixture_body(RUN, SOURCE))
        raw = hosted.compact({**observer.header(), **partial})
        value = observer.verify(raw)
        self.assertEqual("verified-readback", value["phase"])
        self.assertIs(value["terminalResult"], False)
        self.assertIs(value["cleanupRequested"], False)
        self.assertNotIn("conditionalDelete", value)
        self.assertNotIn("finalAbsent", value)
        self.assertNotIn("reconciled", value)
        for change in ({"terminalResult": True}, {"cleanupRequested": True}, {"finalAbsent": True},
                       {"conditionalCreate": "Unconfirmed"}, {"exactFixtureReadback": 1},
                       {"runtimeStarted": True}, {"etag": "fictional"}, {"run": "99999"},
                       {"source": "b" * 40}, {"phase": "complete"}):
            with self.assertRaises(ValueError):
                observer.verify(hosted.compact({**observer.header(), **partial, **change}))
        for op, observer_run in (("run", RUN), ("inspect", "17802"), ("reconcile", "17803")):
            with self.assertRaises(ValueError):
                hosted.Observation(op, RUN, SOURCE, observer_run, SOURCE).verify(raw)

    def test_current_body_inspection_does_not_establish_original_version(self):
        # Original marker deliberately has no ETag or version commitment.
        # An ordinary later inspection is proof of current exact body only.
        body = fixture.fixture_body(RUN, SOURCE)
        marker = loss_marker(RUN, SOURCE, body)
        observations = []
        for version in ('"originalversion"', '"newversion"'):
            store = Store()
            store.data = (body, version)
            value = fixture.reconcile_fixture(store, RUN, SOURCE, apply=False)
            self.assertIs(value["retainedFixtureVerified"], True)
            self.assertEqual("NotRequested", value["conditionalDelete"])
            self.assertIs(value["finalAbsent"], False)
            self.assertEqual((body, version), store.data)
            self.assertEqual([], store.deletes)
            observations.append(value)
        self.assertEqual(observations[0], observations[1])
        for value in (marker, *observations):
            self.assertNotIn("etag", value)
            self.assertNotIn("originalVersionVerified", value)

    def test_new_origin_title_adds_exact_source_compatibility_without_old_core_change(self):
        repo = dict(full_name=hosted.REPO, id=42)
        item = dict(repository=repo, head_repository=repo, id=1, run_attempt=1, status="completed",
                    conclusion="failure", head_branch="main", event="workflow_dispatch", path=hosted.WORKFLOW,
                    display_title=f"TEST fixture (edge-handoff-storage / {LOSS})", head_sha=SOURCE)
        for last in (0, 1):
            result = [Mock(returncode=0, stdout=hosted.compact(item)), Mock(returncode=0), Mock(returncode=0), Mock(returncode=last)]
            with patch.object(hosted.subprocess, "run", side_effect=result) as calls:
                if last:
                    with self.assertRaises(ValueError):
                        hosted.originating("1")
                else:
                    self.assertEqual(SOURCE, hosted.originating("1"))
                self.assertEqual(4, calls.call_count)
                self.assertIn("scripts/ci/native_edge_fixture_loss.py", calls.call_args_list[-1].args[0])
                self.assertIn("scripts/ci/edge_fixture.py", calls.call_args_list[-2].args[0])

    def test_actual_fictional_child_loss_then_separate_inspect_reconcile_absence(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        sentinel = root / "unrelated"
        sentinel.write_bytes(b"untouched")
        script_dir = str(Path(__file__).resolve().parent)
        options = "-BIS" + "O" * sys.flags.optimize

        def invoke(code, args, expected):
            result = subprocess.run([sys.executable, options, "-c", code, script_dir, *args], env={},
                                    stdin=subprocess.DEVNULL, cwd=root, timeout=15,
                                    capture_output=True, check=False)
            self.assertEqual(expected, result.returncode)
            self.assertEqual(b"", result.stderr)
            self.assertEqual(b"untouched", sentinel.read_bytes())
            return result.stdout.strip()

        raw = invoke(LOSS_CHILD, [], LOSS_EXIT)
        marker = hosted.Observation(LOSS, RUN, SOURCE, RUN, SOURCE).verify(raw)
        self.assertEqual(raw, (root / "edge-fixture-result.json").read_bytes())
        self.assertEqual("receiptWritten=true\n", (root / (RUN + ".output")).read_text())
        self.assertIs(marker["terminalResult"], False)
        retained = VERSION.encode("ascii") + b"\n" + fixture.fixture_body(RUN, SOURCE)
        self.assertEqual(retained, (root / "blob").read_bytes())
        self.assertEqual(["absent", "create", "read"], (root / "trace").read_text().splitlines())
        evidence = invoke(CHILD, ["inspect", "17812", ""], 0)
        value = hosted.Observation("inspect", RUN, SOURCE, "17812", SOURCE).verify(evidence)
        self.assertIs(value["retainedFixtureVerified"], True)
        self.assertEqual("NotRequested", value["conditionalDelete"])
        self.assertEqual(retained, (root / "blob").read_bytes())
        evidence = invoke(CHILD, ["reconcile", "17813", ""], 0)
        value = hosted.Observation("reconcile", RUN, SOURCE, "17813", SOURCE).verify(evidence)
        self.assertEqual("Accepted", value["conditionalDelete"])
        self.assertIs(value["finalAbsent"], True)
        evidence = invoke(CHILD, ["inspect", "17814", ""], 0)
        value = hosted.Observation("inspect", RUN, SOURCE, "17814", SOURCE).verify(evidence)
        self.assertIs(value["finalAbsent"], True)
        self.assertFalse((root / "blob").exists())
        self.assertEqual(["absent", "create", "read", "read", "read", "delete", "absent", "absent"],
                         (root / "trace").read_text().splitlines())
