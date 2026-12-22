"""IM-111 (#17). Never access a real engine, credential or storage endpoint."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import importlib.util
from io import BytesIO, StringIO
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1] / "direct" / "edge" / "check_storage.py"
spec = importlib.util.spec_from_file_location("check_storage", SOURCE)
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)
RUN = "c4be3ffe28ba4bbc96be4f76c957a95f"
SHA = hashlib.sha256(b"fixture").hexdigest()
VERIFIED = "SourceObservations verified\nFacebookPollProgress verified\nmedia verified"
SEEN = "SourceObservations present\nFacebookPollProgress absent\nmedia absent"


class StorageCheckTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.dll = folder / probe.NAME
        self.dll.write_bytes(b"fixture")
        self.dll.chmod(0o644)
        self.enterContext(patch.object(probe, "ASSEMBLY", self.dll))
        self.identities = self.enterContext(patch.object(probe.edge, "check_identities"))
        self.engine = self.enterContext(patch.object(probe.edge, "podman"))
        self.engine.side_effect = self.engine_call
        self.runs = []
        self.result = VERIFIED
        self.image, self.image_id = probe.edge.release()

    def engine_call(self, *args):
        if args[0] == "info":
            return "true linux amd64"
        if args[:2] == ("image", "inspect"):
            return self.image_id + " linux amd64"
        if args[0] == "secret":
            self.assertEqual(args[1], "exists")
            self.assertIn(args[2], [probe.POD + "-storage-tenant", probe.POD + "-storage-client"])
            return ""
        self.assertEqual(args[0], "run")
        mount, = [a for a in args if a.endswith(f":/app/{probe.NAME}:ro")]
        self.snapshot = Path(mount.split(":")[0])
        self.assertNotEqual(self.snapshot, self.dll)
        self.assertEqual(self.snapshot.read_bytes(), b"fixture")
        self.assertEqual(self.snapshot.stat().st_mode & 0o777, 0o444)
        self.assertEqual(self.snapshot.parent.stat().st_mode & 0o777, 0o700)
        self.runs.append(args)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    def reader(self, data, result, ok=False, mode=probe.READER_MODE):
        with (patch.object(probe.sys, "stdin", SimpleNamespace(buffer=BytesIO(data))),
              patch.object(probe.subprocess, "run", side_effect=result if isinstance(result, Exception) else None,
                           return_value=SimpleNamespace(stdout=result)) as runner,
              redirect_stderr(StringIO()) as error, redirect_stdout(StringIO()) as out):
            self.assertEqual(probe.main([mode, SHA]), 0 if ok else 2)
        return runner, out.getvalue(), error.getvalue()

    def test_reader_readback_passes_private_criteria_through_stdin_only(self):
        data = b'{"trial":"secret-private-input"}'
        runner, out, error = self.reader(data, (probe.READER_SUCCESS + "\n").encode(), True)
        self.assertEqual(out, probe.READER_SUCCESS + "\n")
        self.assertEqual(error, "")
        argv, = runner.call_args.args
        self.assertEqual(argv[-2:], ["TEST", "reader-readback"])
        self.assertIn("--interactive", argv)
        self.assertIn(self.image, argv)
        self.assertEqual(runner.call_args.kwargs["input"], data)
        self.assertEqual(argv.count("--volume"), 2)
        self.assertNotIn("secret-private-input", " ".join(argv))
        for marker in ("bus-", "reader-auth", "waha", "settings", "--publish", "--pod"):
            self.assertNotIn(marker, " ".join(argv).lower())
        self.assertEqual(len(self.runs), 0)

    def test_reader_readback_rejects_overflow_and_never_echoes_failure_content(self):
        runner, out, err = self.reader(b"x" * (probe.READER_REQUEST_MAX + 1), b"anything")
        runner.assert_not_called()
        self.assertEqual(out, "")
        self.assertEqual(err, "STOP TEST reader readback. No write was requested.\n")
        runner, out, err = self.reader(b"{}", subprocess.CalledProcessError(
            2, "private", output=b"should-not-leak", stderr=b"private"))
        runner.assert_called_once()
        self.assertEqual(out, "")
        self.assertNotIn("should-not-leak", err)
        self.assertEqual(err, "STOP TEST reader readback. No write was requested.\n")

    def test_page_readback_has_only_the_test_storage_projection_and_stdio(self):
        data = b'{"postId":"private-test-criteria"}'
        runner, out, err = self.reader(data, probe.PAGE_SUCCESS.encode(), True, probe.PAGE_MODE)
        argv, = runner.call_args.args
        self.assertEqual(argv[-2:], ["TEST", "page-readback"])
        self.assertEqual(runner.call_args.kwargs["input"], data)
        self.assertEqual(argv.count("--volume"), 2)
        self.assertEqual(out, probe.PAGE_SUCCESS + "\n")
        self.assertEqual(err, "")
        self.assertNotIn(data.decode(), " ".join(argv))
        for marker in ("bus-", "reader-auth", "waha", "settings", "--publish", "--pod"):
            self.assertNotIn(marker, " ".join(argv).lower())
        self.assertEqual(len(self.runs), 0)

    def test_page_readback_never_echoes_an_unexpected_storage_result(self):
        _, out, err = self.reader(b"{}", b"private unexpected output", mode=probe.PAGE_MODE)
        self.assertEqual(out, "")
        self.assertEqual(err, "STOP TEST Page readback. No write was requested.\n")

    def invoke(self, args, ok=False):
        with redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as error:
            self.assertEqual(probe.main(args), 0 if ok else 2)
        self.assertEqual(error.getvalue(), "" if ok else
                         "STOP Edge storage check. If a run ID was printed, inspect only. Do not repeat a write.\n")
        return out.getvalue()

    def test_fresh_id_and_only_storage_in_the_pinned_image(self):
        output = self.invoke(["verify", SHA], True)
        self.identities.assert_called_once_with(probe.POD)
        args, = self.runs
        run = args[-1]
        self.assertEqual(probe.uuid.UUID(run).version, 4)
        self.assertEqual(output, f"Run {run}\n{VERIFIED}\n")
        self.assertEqual(args[-3:], ("TEST", "verify", run))
        self.assertIn(self.image, args)
        self.assertIn("--entrypoint=dotnet", args)
        self.assertIn("--user=1654:1654", args)
        self.assertIn("--rm", args)
        self.assertTrue(set(probe.edge.COMMON).issubset(args))
        self.assertEqual([a for a in args if a.startswith("--secret=")], [
            "--secret=intelliman-edge-test-storage-tenant,type=env,target=AZURE_TENANT_ID",
            "--secret=intelliman-edge-test-storage-client,type=env,target=AZURE_CLIENT_ID"])
        self.assertEqual(args.count("--volume"), 2)
        self.assertFalse(self.snapshot.parent.exists())
        self.assertIn(f"{probe.edge.identity_dir(probe.POD, 'storage')}:/run/intelliman-identity:ro", args)
        for forbidden in ("--pod", "--publish", "bus-", "settings", "waha", "reader", "daprd", "prod"):
            self.assertNotIn(forbidden, " ".join(a for a in args if not a.endswith(":ro")).lower())

    def test_concurrent_build_cannot_replace_the_verified_bytes(self):
        self.identities.side_effect = lambda _: self.dll.write_bytes(b"replacement")
        self.invoke(["verify", SHA], True)
        self.assertEqual(self.dll.read_bytes(), b"replacement")
        self.assertFalse(self.snapshot.parent.exists())

    def test_inspect_is_read_only_and_cannot_claim_verification(self):
        self.result = SEEN
        self.assertEqual(self.invoke(["inspect", SHA, RUN], True), f"Run {RUN}\n{SEEN}\n")
        self.assertEqual(self.runs[0][-3:], ("TEST", "inspect", RUN))
        self.result = VERIFIED
        self.assertEqual(self.invoke(["inspect", SHA, RUN]), "Run " + RUN + "\n")
        self.assertEqual(len(self.runs), 2)

    def test_unknown_result_never_retried_or_echoed(self):
        for error in (subprocess.TimeoutExpired("private", 90, output=b"private"),
                      subprocess.CalledProcessError(2, "private", output="private"),
                      VERIFIED + "\nprivate", SEEN, "", "\n".join(VERIFIED.splitlines()[::-1])):
            self.runs.clear()
            self.result = error
            self.assertRegex(self.invoke(["verify", SHA]), r"^Run [a-f0-9]{32}\n$")
            self.assertEqual(len(self.runs), 1)
            self.assertFalse(self.snapshot.parent.exists())

    def test_only_recognised_failure_stages_can_leave_the_wrapper(self):
        for label in ("STOP setup", "STOP SourceObservations insert", "STOP media cleanup"):
            error = subprocess.CalledProcessError(2, "private", output="private\n" + label, stderr="private")
            self.assertEqual(probe.failed_stage(error), label)
            error.output += " private"
            self.assertEqual(probe.failed_stage(error), "STOP Edge storage check")
        self.assertEqual(probe.failed_stage(subprocess.TimeoutExpired("private", 90)), "STOP Edge storage check")

    def test_invalid_modes_id_or_unverified_assembly_cannot_run(self):
        for args in ([], ["PROD", SHA], ["verify", SHA, RUN], ["inspect", SHA],
                     ["inspect", SHA, "0" * 32], ["inspect", SHA, RUN + "\n"],
                     ["verify", "a" * 64], ["inspect", "bad", RUN]):
            self.assertEqual(self.invoke(args), "")
        self.dll.chmod(0o666)
        self.assertEqual(self.invoke(["verify", SHA]), "")
        real = self.dll.rename(self.dll.parent / "elsewhere")
        self.dll.symlink_to(real)
        self.assertEqual(self.invoke(["verify", SHA]), "")
        self.engine.assert_not_called()

    def test_wrong_image_and_projection_stop_before_any_run(self):
        good = self.image_id
        self.image_id = "0" * 64
        self.assertEqual(self.invoke(["verify", SHA]), "")
        self.identities.assert_not_called()
        self.image_id = good
        self.identities.side_effect = ValueError("private")
        self.assertEqual(self.invoke(["inspect", SHA, RUN]), "")
        self.assertEqual(self.runs, [])
