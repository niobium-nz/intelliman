"""IM-111 (#17). Signed disposable assertions, real file replacement and no network."""
import json
from contextlib import redirect_stderr, redirect_stdout
import fcntl
import importlib.util
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from edge_assertion_fixture import DisposableIssuer


SOURCE = Path(__file__).resolve().parents[1] / "direct" / "edge" / "project_identity.py"
SPEC = importlib.util.spec_from_file_location("project_identity", SOURCE)
project = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(project)


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, INTELLIMAN_EDGE_IDENTITY_ROOT=str(root)))
        self.parent = root / project.POD
        self.parent.mkdir(mode=0o700)
        self.storage = self.parent / "storage" / "token"
        self.bus = self.parent / "bus" / "token"
        for file in (self.storage, self.bus):
            file.parent.mkdir()
            file.parent.chmod(0o711)
        self.signer = DisposableIssuer(self.parent)
        self.podman = self.enterContext(patch.object(project.edge, "podman", side_effect=self.mapped))
        if sys.platform != "linux":
            # Linux CI exercises renameat2 directly. The Mac rehearses the
            # create-only boundary with a file still owned by this test user.
            self.enterContext(patch.object(project, "install", side_effect=self.create_only))
        self.out = self.enterContext(redirect_stdout(io.StringIO()))
        self.err = self.enterContext(redirect_stderr(io.StringIO()))

    @staticmethod
    def create_only(source, target):
        os.link(source, target)
        source.unlink()

    def mapped(self, *args):
        if args[0] == "info":
            return "true linux amd64"
        self.assertEqual(args[0], "unshare")
        if args[1] == "chown":
            self.assertEqual(args[2], "1654:1654")
            self.assertEqual(Path(args[-1]).parent.parent, self.parent)
            return ""
        self.assertEqual(args[1:4], ("stat", "-c", "%u:%g:%a"))
        return "1654:1654:400"

    def call(self, assertion, purpose="storage", operation="install", status=0):
        rc = project.main(["TEST", purpose, operation], io.BytesIO(assertion + b"\n"))
        self.assertEqual(rc, status)
        logs = self.out.getvalue() + self.err.getvalue() + str(self.podman.call_args_list)
        self.assertNotIn("issuer.invalid", logs)
        self.assertNotIn("private-marker", logs)
        self.assertNotIn(assertion.decode("ascii"), logs)

    def test_each_role_rotates_atomically_without_replacing_a_directory(self):
        for purpose, target, other in (("storage", self.storage, self.bus), ("publisher", self.bus, self.storage)):
            before = other.read_bytes() if other.exists() else None
            folder = target.parent.stat()
            original = self.signer.issue(purpose)
            self.call(original, purpose)
            self.assertEqual(target.read_bytes(), original)
            self.assertEqual(target.stat().st_mode & 0o777, 0o400)
            self.assertEqual(target.stat().st_nlink, 1)
            with target.open("rb") as old:
                fresh = self.signer.issue(purpose, aud=[project.edge.bindings.AUDIENCE])
                self.call(fresh, purpose, "refresh")
                self.assertEqual(old.read(), original)
                self.assertEqual(target.read_bytes(), fresh)
            self.assertEqual(target.stat().st_mtime_ns, self.signer.timestamp * 10**9)
            self.assertTrue(os.path.samestat(folder, target.parent.stat()))
            self.assertEqual(list(target.parent.iterdir()), [target])
            self.assertEqual(other.read_bytes() if other.exists() else None, before)

    def test_reject_overwrite_missing_target_stale_and_crossed_inputs(self):
        first = self.signer.issue("storage")
        current = self.signer.issue("storage")
        self.call(first, operation="refresh", status=2)
        self.call(current)
        self.call(self.signer.issue("storage"), status=2)
        for token in (first, current, self.signer.issue("publisher"),
                      self.signer.issue("publisher", sub="TEST_storage")):
            self.call(token, operation="refresh", status=2)
            self.assertEqual(self.storage.read_bytes(), current)

    def test_reject_signed_wrong_claims_before_writing(self):
        now = int(time.time())
        for change in (dict(sub="TEST_publisher"), dict(iss="https://issuer.invalid/TEST"),
                       dict(aud=[project.edge.bindings.AUDIENCE, "other"]), dict(aud="other"),
                       dict(exp=now), dict(exp="private-marker"), dict(iat=True), dict(iat=now + 120),
                       dict(nbf=now + 120), dict(header=dict(alg="none")),
                       dict(header=dict(alg="RS256", jku="https://issuer.invalid")),
                       dict(header=dict(alg="RS256", crit=["other"])),
                       dict(raw=b'{"sub":"private-marker","sub":"TEST_storage"}')):
            with self.subTest(fields=list(change)):
                self.call(self.signer.issue("storage", **change), status=2)
                self.assertFalse(self.storage.exists())

    def test_key_and_signature_are_required_and_errors_stay_private(self):
        data = self.signer.issue("storage")
        for bad in (b"private-marker", data + b".extra", data[:-12], data + b"=", b"x" * (project.LIMIT + 1)):
            self.call(bad, status=2)
        (self.parent / "storage.pem").unlink()
        (self.parent / "storage.pem").symlink_to("publisher.pem")
        self.call(data, status=2)
        self.assertFalse(self.storage.exists())

    def test_failure_before_rename_preserves_existing_file_and_removes_temporary_files(self):
        first = self.signer.issue("storage")
        self.call(first)
        files = set(self.parent.iterdir())
        with patch.object(project.os, "replace", side_effect=OSError("private-marker")) as replace:
            self.call(self.signer.issue("storage"), operation="refresh", status=2)
            replace.assert_called_once()
        self.assertEqual(self.storage.read_bytes(), first)
        self.assertEqual(set(self.parent.iterdir()), files)
        self.assertEqual(list(self.storage.parent.iterdir()), [self.storage])

    def test_recheck_time_after_podman_without_retrying_a_completed_write(self):
        self.call(self.signer.issue("storage"))
        now = int(time.time())
        for final in (now + 30, now - 1):
            with self.subTest(clock=final):
                fresh = self.signer.issue("storage", nbf=now, exp=now + 30)
                with patch.object(project, "time") as clock, \
                        patch.object(project.os, "replace", wraps=os.replace) as replace:
                    clock.time.side_effect = [now, now, final]
                    self.call(fresh, operation="refresh", status=2)
                    replace.assert_called_once()
                    self.assertEqual(clock.time.call_count, 3)
                self.assertEqual(self.storage.read_bytes(), fresh)
        self.assertIn("Inspect file metadata privately", self.err.getvalue())

    def test_refuse_wrong_file_time_before_replacing_current_assertion(self):
        first = self.signer.issue("storage")
        self.call(first)
        with patch.object(project.os, "utime"):
            self.call(self.signer.issue("storage"), operation="refresh", status=2)
        self.assertEqual(self.storage.read_bytes(), first)

    def test_unrelated_private_binding_input_never_reaches_child_processes(self):
        token = self.signer.issue("storage")
        run = subprocess.run
        seen = []

        def record(tool):
            seen.append((tool, "EDGE_FEDERATION" in os.environ))

        def child(cmd, **kwargs):
            record(cmd[0])
            return run(cmd, **kwargs)

        def podman(*args):
            record("podman")
            return self.mapped(*args)

        with patch.dict(os.environ, EDGE_FEDERATION="private-marker"), \
                patch.object(project.subprocess, "run", side_effect=child):
            self.podman.side_effect = podman
            self.call(token)
        self.assertEqual(set(seen), {("podman", False), ("openssl", False)})

    def test_after_rename_an_uncertain_result_stops_without_a_second_write(self):
        self.call(self.signer.issue("storage"))
        fresh = self.signer.issue("storage")
        original = project.mapped
        checks = []

        def inspect(path):
            if path == self.storage:
                checks.append(path.stat().st_ino)
                if checks[-1] != checks[0]:
                    raise OSError("private-marker")
            original(path)

        with patch.object(project, "mapped", side_effect=inspect), \
                patch.object(project.os, "replace", wraps=os.replace) as replace:
            self.call(fresh, operation="refresh", status=2)
            replace.assert_called_once()
        self.assertEqual(self.storage.read_bytes(), fresh)
        self.assertIn("Inspect file metadata privately", self.err.getvalue())

    def test_unsafe_files_directories_and_concurrent_install_fail_closed(self):
        data = self.signer.issue("storage")
        fd = os.open(self.parent, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            self.call(data, status=2)
        finally:
            os.close(fd)
        self.parent.chmod(0o755)
        self.call(data, status=2)
        self.parent.chmod(0o700)
        self.storage.symlink_to(self.parent / "bindings.json")
        self.call(data, operation="refresh", status=2)
        self.storage.unlink()
        self.storage.write_bytes(b"original")
        os.link(self.storage, self.bus)
        self.call(data, operation="refresh", status=2)
        source = self.parent / "new"
        source.write_bytes(b"replacement")
        with self.assertRaises(OSError):
            project.install(source, self.storage)
        self.assertEqual(self.storage.read_bytes(), b"original")

    def test_unexpected_mapping_or_setup_failure_cannot_publish(self):
        self.podman.side_effect = lambda *args: "0:0:400" if args[0:2] == ("unshare", "stat") else self.mapped(*args)
        self.call(self.signer.issue("storage"), status=2)
        self.podman.side_effect = subprocess.TimeoutExpired("private-marker", 1)
        self.call(self.signer.issue("storage"), status=2)
        self.assertFalse(self.storage.exists())

    def test_prod_projection_uses_only_the_explicit_prod_directory(self):
        # Distinct fixture paths and subject; no actual cloud token access.
        prod = self.parent.parent / "intelliman-edge-prod"
        prod.mkdir(mode=0o700)
        for name in ("storage", "bus"):
            folder = prod / name
            folder.mkdir(mode=0o711)
            folder.chmod(0o711)
        pair = {role: {"issuer": f"https://issuer.invalid/intelliman-edge-prod/{role}/",
                       "subject": f"PROD_{role}"} for role in ("storage", "publisher")}
        settings = prod / "bindings.json"
        settings.write_text(json.dumps(pair))
        settings.chmod(0o400)
        for role in ("storage", "publisher"):
            pin = prod / (role + ".pem")
            pin.write_bytes((self.parent / (role + ".pem")).read_bytes())
            pin.chmod(0o400)
        previous = self.signer.bindings
        previous_parent = self.parent
        try:
            self.signer.bindings = pair
            self.parent = prod
            token = self.signer.issue("storage")
            self.assertEqual(project.main(["PROD", "storage", "install"], io.BytesIO(token)), 0)
            self.assertEqual((prod / "storage" / "token").read_bytes(), token)
            self.assertFalse(self.storage.exists())
            self.assertFalse((prod / "bus" / "token").exists())
            self.assertEqual(project.POD, "intelliman-edge-test")
        finally:
            self.signer.bindings = previous
            self.parent = previous_parent

    def test_no_local_interactive_or_unknown_operation(self):
        for arguments in (["LOCAL", "storage", "install"], ["TEST", "bus", "refresh"],
                          ["TEST", "storage", "overwrite"], ["TEST", "storage", "install", "private-marker"]):
            self.assertEqual(project.main(arguments, io.BytesIO()), 2)
        tty = io.BytesIO()
        tty.isatty = lambda: True
        self.assertEqual(project.main(["TEST", "storage", "install"], tty), 2)
        self.podman.assert_not_called()
