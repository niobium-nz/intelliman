"""IM-111 #178. Reopen a fictional fixture after abrupt writer loss."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import azure_edge_fixture as hosted
import edge_fixture as fixture

RUN = "17801"
SOURCE = "a" * 40
VERSION = '"fictional1"'
CHILD = """
import sys
def offline(event, args):
    if event.startswith(("socket.", "subprocess.", "os.exec", "os.spawn", "os.system", "os.fork")):
        raise RuntimeError("Offline fixture only")
sys.addaudithook(offline)
sys.path.insert(0, sys.argv[1])
from test_edge_fixture_process_loss import child
child(*sys.argv[2:])
"""


class LocalStore:
    """One file in the private test directory, with a persisted conditional version."""
    blob = Path("blob")

    def __init__(self, boundary):
        self.boundary = boundary
        self.deleted = False

    def record(self, run, event):
        if run != RUN:
            raise ValueError("Wrong fixture")
        with Path("trace").open("a", encoding="ascii") as trace:
            trace.write(event + "\n")

    def read_fixture(self, run):
        if self.deleted and self.boundary == "after-delete":
            # The caller received 202 but has not yet checked absence.
            os._exit(82)
        if not self.blob.exists():
            self.record(run, "absent")
            return None
        self.record(run, "read")
        version, data = self.blob.read_bytes().split(b"\n", 1)
        return data, version.decode("ascii")

    def create_fixture(self, run, data):
        self.record(run, "create")
        with self.blob.open("xb") as output:
            output.write(VERSION.encode() + b"\n" + data)
        return 201, VERSION

    def delete_fixture(self, run, etag):
        self.record(run, "delete")
        version, data = self.blob.read_bytes().split(b"\n", 1)
        if etag != version.decode("ascii") or data != fixture.fixture_body(run, SOURCE):
            raise ValueError("Unexpected fixture version")
        self.blob.unlink()
        self.deleted = True
        return 202


def child(operation, observer, boundary):
    # Only the short-lived test child may exit abruptly. No hosted entry point or CLI.
    store = LocalStore(boundary)
    receipt = hosted.Observation(operation, RUN, SOURCE, observer, SOURCE)
    if boundary == "after-readback":
        validate = fixture.validate

        def exit_after_validation(*args):
            validate(*args)
            os._exit(81)

        fixture.validate = exit_after_validation

    if operation == "run":
        result = fixture.run_fixture(store, RUN, SOURCE)
    else:
        result = fixture.reconcile_fixture(store, RUN, SOURCE, apply=operation == "reconcile")

    if boundary == "after-sync":
        sync = os.fsync

        def exit_after_sync(fd):
            sync(fd)
            os._exit(83)

        os.fsync = exit_after_sync

    os.environ.update(GITHUB_OUTPUT=observer + ".output", GITHUB_STEP_SUMMARY=observer + ".summary")
    hosted.publish(Path(observer + ".json"), receipt, result)


class ProcessLossTests(unittest.TestCase):
    def exercise(self, boundary, code, writer_trace):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        sentinel = root / "unrelated"
        sentinel.write_bytes(b"untouched")
        blob = root / "blob"
        trace = []

        def invoke(operation, observer, events, *, stop="", expected=0):
            options = "-BIS" + "O" * sys.flags.optimize
            process = subprocess.run(
                [sys.executable, options, "-c", CHILD, str(Path(__file__).resolve().parent),
                 operation, observer, stop], env={}, stdin=subprocess.DEVNULL, cwd=root,
                timeout=15, capture_output=True, check=False)
            self.assertEqual(expected, process.returncode)
            self.assertEqual(b"", process.stderr)
            trace.extend(events.split())
            self.assertEqual(trace, (root / "trace").read_text().splitlines())
            self.assertEqual(b"untouched", sentinel.read_bytes())
            path = root / (observer + ".json")
            output = root / (observer + ".output")
            summary = root / (observer + ".summary")
            if expected:
                self.assertEqual(b"", process.stdout)
                self.assertFalse(output.exists())
                self.assertFalse(summary.exists())
                if stop != "after-sync":
                    self.assertFalse(path.exists())
                    return
            raw = path.read_bytes()
            result = hosted.Observation(operation, RUN, SOURCE, observer, SOURCE).verify(raw)
            if expected:
                self.assertEqual(("Accepted", "Accepted"), (result["conditionalCreate"], result["conditionalDelete"]))
                with self.assertRaises(ValueError):
                    hosted.Observation("inspect", RUN, SOURCE, "17802", SOURCE).verify(raw)
            else:
                self.assertEqual("receiptWritten=true\n", output.read_text())
                self.assertEqual(raw, process.stdout.strip())
                self.assertIn(raw.decode("ascii"), summary.read_text())
            return result

        invoke("run", RUN, writer_trace, stop=boundary, expected=code)
        retained = boundary == "after-readback"
        before = VERSION.encode() + b"\n" + fixture.fixture_body(RUN, SOURCE) if retained else None
        self.assertEqual(before, blob.read_bytes() if blob.exists() else None)
        inspected = invoke("inspect", "17802", "read" if retained else "absent")
        self.assertEqual("NotRequested", inspected["conditionalDelete"])
        self.assertIs(inspected["retainedFixtureVerified"], retained)
        self.assertEqual(before, blob.read_bytes() if blob.exists() else None)
        cleanup = invoke("reconcile", "17803", "read delete absent" if retained else "absent")
        self.assertEqual("Accepted" if retained else "AlreadyAbsent", cleanup["conditionalDelete"])
        self.assertIs(cleanup["reconciled"], retained)
        self.assertFalse(blob.exists())
        final = invoke("inspect", "17804", "absent")
        self.assertTrue(final["finalAbsent"])
        self.assertEqual("NotRequested", final["conditionalDelete"])
        self.assertFalse(blob.exists())

    def test_writer_lost_after_validated_readback(self):
        self.exercise("after-readback", 81, "absent create read")

    def test_writer_lost_after_accepted_delete(self):
        self.exercise("after-delete", 82, "absent create read read delete")

    def test_synced_receipt_without_upload_signal(self):
        self.exercise("after-sync", 83, "absent create read read delete absent")
