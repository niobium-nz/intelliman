"""Fictional-only checks of the bounded pre-cancellation marker and owned hold."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import azure_edge_fixture as hosted
import edge_fixture as fixture
import native_edge_fixture_cancel as cancel
from native_edge_fixture_loss import LossBoundaryStore, loss_marker
from test_edge_fixture import Store
from test_edge_fixture_process_loss import RUN, SOURCE, VERSION
from test_edge_fixture_sequence import fixture as sequence_fixture, CHECKED
from edge_fixture_sequence import SEQUENCES, verify_bytes


READY = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
CHILD = """
import signal
import sys
def offline(event, args):
    if event.startswith(("socket.", "subprocess.", "os.exec", "os.spawn", "os.system", "os.fork")):
        raise RuntimeError("Offline fixture only")
sys.addaudithook(offline)
sys.path.insert(0, sys.argv[1])
import test_native_edge_fixture_loss as prior
from native_edge_fixture_cancel import CANCEL
prior.LOSS = CANCEL
try:
    prior.child()
except InterruptedError:
    sys.exit(87)
"""


class CancellationBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.observer = hosted.Observation(cancel.CANCEL, RUN, SOURCE, RUN, SOURCE)
        self.partial = loss_marker(RUN, SOURCE, fixture.fixture_body(RUN, SOURCE))
        self.marker = cancel.cancel_marker(self.partial, cancel.timestamp(READY))
        self.path = self.directory / cancel.MARKER_NAME

    def raw(self, **updates):
        return hosted.compact({**self.observer.header(), **self.marker, **updates})

    def persist(self, marker=None):
        raw = self.raw() if marker is None else hosted.compact({**self.observer.header(), **marker})
        self.observer.verify(raw)
        with self.path.open("xb") as stream:
            stream.write(raw)
        return raw

    def test_marker_strict_nonterminal_time_and_no_version(self):
        marker = self.observer.verify(self.raw())
        self.assertEqual("2026-01-01T00:03:00Z", marker["boundaryExpiresUtc"])
        self.assertIs(marker["nativeCancellationPending"], True)
        self.assertIs(marker["terminalResult"], False)
        self.assertIs(marker["cleanupRequested"], False)
        for extra in ({"etag": VERSION}, {"finalAbsent": True}, {"conditionalDelete": "Accepted"},
                      {"nativeCancellationPending": 1}, {"terminalResult": True}, {"cleanupRequested": True},
                      {"boundaryReadyUtc": "2026-01-01T00:00:00+00:00"},
                      {"boundaryReadyUtc": "2026-02-30T00:00:00Z"},
                      {"boundaryExpiresUtc": "2026-01-01T00:03:01Z"}, {"run": "123"},
                      {"source": "b" * 40}, {"operation": "abrupt-after-readback"}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                self.observer.verify(self.raw(**extra))
        for operation in ("run", "abrupt-after-readback"):
            with self.assertRaises(ValueError):
                hosted.Observation(operation, RUN, SOURCE, RUN, SOURCE).verify(self.raw())

    def test_exact_latch_and_readonly_check_decline_stale_or_changed_marker(self):
        raw = self.persist()
        cancel.publish_ready(self.directory, raw)
        sentinel = cancel.ready_path(self.directory)
        self.assertEqual(sha256(raw).hexdigest().encode() + b"\n", sentinel.read_bytes())
        self.assertEqual((raw, READY + timedelta(seconds=180)),
                         cancel.verify_ready(self.directory, self.observer, now=lambda: READY))
        for current in (READY - timedelta(seconds=1), READY + timedelta(seconds=151),
                        READY + timedelta(seconds=180)):
            with self.assertRaises(ValueError):
                cancel.verify_ready(self.directory, self.observer, now=lambda: current)
        self.assertEqual(raw, self.path.read_bytes())
        with self.assertRaises(ValueError):
            cancel.publish_ready(self.directory, raw)
        self.path.write_bytes(raw + b"\n")
        with self.assertRaises(ValueError):
            cancel.verify_ready(self.directory, self.observer, now=lambda: READY)

    def test_symlink_or_wrong_latch_refused_without_following(self):
        raw = self.persist()
        latch = cancel.ready_path(self.directory)
        latch.symlink_to(self.path)
        with self.assertRaises(OSError):
            cancel.verify_ready(self.directory, self.observer, now=lambda: READY)
        with self.assertRaises(ValueError):
            cancel.publish_ready(self.directory, raw)
        latch.unlink()
        latch.write_bytes(b"0" * 64 + b"\n")
        with self.assertRaises(ValueError):
            cancel.verify_ready(self.directory, self.observer, now=lambda: READY)
        self.assertEqual(raw, self.path.read_bytes())

    def test_wait_for_readiness_is_monotonic_and_bounded(self):
        elapsed = [0.0]
        def advance(seconds):
            self.assertGreaterEqual(seconds, 0)
            elapsed[0] += seconds
        with self.assertRaises(ValueError):
            cancel.wait_ready(self.directory, self.observer, now=lambda: READY,
                              monotonic=lambda: elapsed[0], sleep=advance)
        self.assertEqual(cancel.READY_WAIT_SECONDS, elapsed[0])
        self.assertFalse(cancel.ready_path(self.directory).exists())

    def test_timeout_or_signal_propagates_inside_original_cleanup(self):
        for interrupt, expected in ((False, TimeoutError), (True, InterruptedError)):
            with self.subTest(interrupt=interrupt):
                root = Path(self.enterContext(tempfile.TemporaryDirectory()))
                store, elapsed = Store(), [0.0]
                def publish(marker):
                    raw = hosted.compact({**self.observer.header(), **marker})
                    self.observer.verify(raw)
                    (root / cancel.MARKER_NAME).write_bytes(raw)
                def pause(seconds):
                    self.assertTrue(cancel.ready_path(root).is_file())
                    if interrupt:
                        raise InterruptedError("fictional own writer signal")
                    self.assertGreater(seconds, 0)
                    self.assertLessEqual(seconds, 1)
                    elapsed[0] += seconds
                def boundary(partial):
                    cancel.hold_writer(root, partial, publish, now=lambda: READY,
                                       monotonic=lambda: elapsed[0], sleep=pause)
                with self.assertRaises(expected):
                    fixture.run_fixture(LossBoundaryStore(store, RUN, SOURCE, boundary), RUN, SOURCE)
                self.assertEqual(1, store.puts)
                self.assertEqual([(RUN, '"fixtureetag"')], store.deletes)
                self.assertIsNone(store.data)
                self.assertEqual(0 if interrupt else cancel.HOLD_SECONDS, elapsed[0])
                final = self.observer.verify((root / cancel.MARKER_NAME).read_bytes())
                self.assertIs(final["terminalResult"], False)
                self.assertNotIn("conditionalDelete", final)

    def test_conflict_or_unknown_create_never_publishes_cancel_latch(self):
        callback = Mock()
        store = Store(lost=True)
        result = fixture.run_fixture(LossBoundaryStore(store, RUN, SOURCE, callback), RUN, SOURCE)
        self.assertEqual("Unconfirmed", result["conditionalCreate"])
        store = Store()
        store.data = (fixture.fixture_body(RUN, SOURCE), VERSION)
        with self.assertRaises(ValueError):
            fixture.run_fixture(LossBoundaryStore(store, RUN, SOURCE, callback), RUN, SOURCE)
        callback.assert_not_called()
        self.assertEqual([], store.deletes)
        self.assertFalse(cancel.ready_path(self.directory).exists())

    def test_originating_cancel_binds_exact_additional_source(self):
        repo = dict(full_name=hosted.REPO, id=42)
        item = dict(repository=repo, head_repository=repo, id=1, run_attempt=1, status="completed",
                    conclusion="cancelled", head_branch="main", event="workflow_dispatch", path=hosted.WORKFLOW,
                    display_title=f"TEST fixture (edge-handoff-storage / {cancel.CANCEL})", head_sha=SOURCE)
        for status in (0, 1):
            result = [Mock(returncode=0, stdout=hosted.compact(item)), *[Mock(returncode=0) for _ in range(3)],
                      Mock(returncode=status)]
            with patch.object(hosted.subprocess, "run", side_effect=result) as calls:
                if status:
                    with self.assertRaises(ValueError):
                        hosted.originating("1")
                else:
                    self.assertEqual(SOURCE, hosted.originating("1"))
                self.assertEqual(5, calls.call_count)
                self.assertIn("scripts/ci/native_edge_fixture_loss.py", calls.call_args_list[-2].args[0])
                for path in ("scripts/ci/native_edge_fixture_cancel.py", "scripts/ci/azure_edge_fixture.py", hosted.WORKFLOW):
                    self.assertIn(path, calls.call_args_list[-1].args[0])

    def test_prior_sequences_allow_only_all_four_dormant_steps_in_order(self):
        def new_steps():
            return [{"name": name, "status": "completed", "conclusion": "skipped"} for name in cancel.CANCEL_STEPS]
        for mode in SEQUENCES:
            old = sequence_fixture(mode)
            expected = verify_bytes(hosted.compact(old), checked_at=CHECKED)
            for row in old["observations"]:
                row["jobs"]["jobs"][0]["steps"].extend(new_steps())
            self.assertEqual(expected, verify_bytes(hosted.compact(old), checked_at=CHECKED))
        for variant in (new_steps()[1:], list(reversed(new_steps())),
                        new_steps() + new_steps()[:1], [dict(new_steps()[0], conclusion="success"), *new_steps()[1:]]):
            value = sequence_fixture("normal")
            value["observations"][0]["jobs"]["jobs"][0]["steps"].extend(variant)
            with self.assertRaises(ValueError):
                verify_bytes(hosted.compact(value), checked_at=CHECKED)
        value = sequence_fixture("normal")
        steps = value["observations"][0]["jobs"]["jobs"][0]["steps"]
        steps[0:0] = new_steps()
        with self.assertRaises(ValueError):
            verify_bytes(hosted.compact(value), checked_at=CHECKED)

    def test_actual_owned_fictional_child_signal_exercises_cleanup(self):
        sentinel = self.directory / "unrelated"
        sentinel.write_bytes(b"untouched")
        options = "-BIS" + "O" * sys.flags.optimize
        with subprocess.Popen([sys.executable, options, "-c", CHILD, str(Path(__file__).resolve().parent)],
                              env={}, cwd=self.directory, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
            try:
                deadline = time.monotonic() + 10
                latch = cancel.ready_path(self.directory)
                while not latch.exists() and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertIsNone(process.poll())
                raw, _ = cancel.verify_ready(self.directory, self.observer)
                self.assertEqual(VERSION.encode() + b"\n" + fixture.fixture_body(RUN, SOURCE),
                                 (self.directory / "blob").read_bytes())
                self.assertEqual(["absent", "create", "read"], (self.directory / "trace").read_text().splitlines())
                # Only this test's own Popen child is signalled, never a runner.
                process.send_signal(signal.SIGINT)
                stdout, stderr = process.communicate(timeout=10)
                self.assertEqual(87, process.returncode)
                self.assertEqual(b"", stderr)
                self.assertEqual(raw + b"\n", stdout)
                self.assertFalse((self.directory / "blob").exists())
                self.assertEqual(["absent", "create", "read", "read", "delete", "absent"],
                                 (self.directory / "trace").read_text().splitlines())
                self.assertEqual(b"untouched", sentinel.read_bytes())
                self.assertEqual(raw, self.path.read_bytes())
                self.assertIs(self.observer.verify(raw)["terminalResult"], False)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate(timeout=10)


if __name__ == "__main__":
    unittest.main()
