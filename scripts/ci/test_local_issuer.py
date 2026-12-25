"""IM-111. Only disposable keys, synthetic domains and offline checks."""
from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from edge_assertion_fixture import DisposableIssuer

COMMAND = Path(__file__).resolve().parents[1] / "direct" / "edge" / "local_issuer.py"
SPEC = importlib.util.spec_from_file_location("issuer", COMMAND)
issuer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(issuer)
DIGEST = "c" * 64
RUN = "f" * 12 + "4aaa8" + "e" * 15


class IssuerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pins = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve() / "public"
        cls.pins.mkdir()
        cls.fixture = DisposableIssuer(cls.pins)

    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.addCleanup(os.umask, os.umask(0o077))
        self.enterContext(patch.dict(os.environ, HOME=str(home), INTELLIMAN_EDGE_IDENTITY_ROOT=str(home / "runtime")))
        self.root = home / "runtime" / issuer.POD
        self.keys = home / ".intelliman-test-issuer"
        self.path = home / "export"
        self.output = self.path / issuer.POD
        for directory in (self.keys, self.root, self.path):
            directory.mkdir(parents=True, mode=0o700)
        self.pair = {}
        for purpose in issuer.ROLES:
            shutil.copy(self.fixture.keys[purpose], self.keys / (purpose + ".key"))
            shutil.copy(self.pins / (purpose + ".pem"), self.root)
            self.pair[purpose] = {"issuer": f"https://issuer.invalid/{issuer.POD}/{purpose}/",
                                  "subject": f"TEST_private-marker-{purpose}"}
        self.settings = self.root / "bindings.json"
        self.settings.write_text(json.dumps(self.pair))
        self.log = self.enterContext(redirect_stdout(io.StringIO()))
        self.err = self.enterContext(redirect_stderr(io.StringIO()))

    def run_local(self, *args, expected=0):
        rc = issuer.main(["TEST", *map(str, args)])
        self.assertEqual(rc, expected)
        for marker in ("issuer.invalid", "private-marker", "PRIVATE KEY", "PUBLIC KEY", "eyJ", str(self.root)):
            self.assertNotIn(marker, self.log.getvalue() + self.err.getvalue())

    def rehearsal(self):
        self.files = [self.root / role / "token" for role in ("storage", "bus")]
        for target in self.files:
            target.parent.mkdir(mode=0o711)
            target.parent.chmod(0o711)
            target.write_bytes(b"private-marker")
            target.chmod(0o400)
            os.utime(target, (1000, 1000))

        def mapped(*args):
            if args[0] == "info":
                return "true linux amd64"
            if args[:2] == ("unshare", "chown"):
                return ""
            if args[:2] == ("unshare", "stat"):
                return "1654:1654:400"
            raise AssertionError()

        self.podman = self.enterContext(patch.object(issuer.projection.edge, "podman", side_effect=mapped))
        self.clock = self.enterContext(patch.object(issuer, "time"))
        self.enterContext(patch.object(issuer.projection, "time", self.clock))
        self.elapsed = 0
        self.clock.monotonic.side_effect = lambda: self.elapsed
        self.clock.time.side_effect = lambda: 2000 + self.elapsed
        self.clock.sleep.side_effect = KeyboardInterrupt
        self.real_replace = os.replace
        self.replace = self.enterContext(patch.object(issuer.os, "replace", wraps=os.replace))

    def test_maintain_refreshes_both_on_a_fixed_schedule_and_releases_lock(self):
        self.rehearsal()
        waited = []
        signed = issuer.assertion

        def sign(inputs, role, *, renewing):
            self.elapsed += 2
            return signed(inputs, role, renewing=renewing)

        def observe(delay):
            with self.assertRaises(BlockingIOError), issuer.projection.exclusive():
                pass
            waited.append(delay)
            if len(waited) == 3:
                raise KeyboardInterrupt()
            self.elapsed += delay

        self.clock.sleep.side_effect = observe
        with patch.object(issuer, "assertion", side_effect=sign):
            self.run_local("maintain", expected=2)
        self.assertEqual(waited, [176] * 3)
        self.assertEqual(self.replace.call_count, 6)
        self.assertEqual(self.log.getvalue().count("both TEST assertions refreshed"), 3)
        with issuer.projection.exclusive() as directories:
            for index, role in enumerate(issuer.ROLES):
                path = directories()[role] / "token"
                claims = json.loads(issuer.projection.decode(path.read_bytes().split(b".")[1]))
                self.assertEqual(claims["iat"], 2362 + index * 2)
                self.assertEqual(claims["exp"] - claims["iat"], 900 if role == "publisher" else 600)
                self.assertEqual(claims["sub"], self.pair[role]["subject"])
                self.assertEqual(path.stat().st_mtime, claims["iat"])

    def test_maintain_requires_both_mounts_and_both_keys_before_any_write(self):
        self.rehearsal()
        (self.keys / "publisher.key").unlink()
        self.run_local("maintain", expected=2)
        shutil.copy(self.fixture.keys["publisher"], self.keys / "publisher.key")
        self.files[1].unlink()
        self.run_local("maintain", expected=2)
        self.replace.assert_not_called()
        self.clock.sleep.assert_not_called()

    def test_stale_publisher_prevents_both_writes(self):
        self.rehearsal()
        os.utime(self.files[1], (2000, 2000))
        self.run_local("maintain", expected=2)
        self.replace.assert_not_called()
        self.clock.sleep.assert_not_called()

    def test_publisher_changed_during_signing_prevents_both_writes(self):
        self.rehearsal()
        signed = issuer.assertion

        def change(inputs, role, *, renewing):
            token = signed(inputs, role, renewing=renewing)
            if role == "publisher":
                os.utime(self.files[1], (1500, 1500))
            return token

        with patch.object(issuer, "assertion", side_effect=change):
            self.run_local("maintain", expected=2)
        self.replace.assert_not_called()
        self.clock.sleep.assert_not_called()

    def test_maintain_requires_rootless_linux_and_refuses_parallel_or_other_targets(self):
        self.rehearsal()
        self.run_local("maintain", "publisher", expected=2)
        self.assertEqual(issuer.main(["LOCAL", "maintain"]), 2)
        self.podman.assert_not_called()
        with issuer.projection.exclusive():
            self.run_local("maintain", expected=2)
        self.podman.side_effect = None
        self.podman.return_value = "false linux amd64"
        self.run_local("maintain", expected=2)
        self.replace.assert_not_called()

    def test_uncertain_first_or_second_rename_stops_without_retry(self):
        self.rehearsal()
        for index in (0, 1):
            self.elapsed += 180
            self.replace.reset_mock()

            def unconfirmed(source, target):
                self.real_replace(source, target)
                if target == self.files[index]:
                    raise OSError("private-marker")

            self.replace.side_effect = unconfirmed
            self.run_local("maintain", expected=2)
            self.assertEqual(self.replace.call_count, index + 1)
        self.assertFalse(self.log.getvalue())
        self.clock.sleep.assert_not_called()

    def test_missed_interval_and_clock_jump_do_not_trigger_catchup(self):
        self.rehearsal()
        for jump in (False, True):
            def late(delay):
                self.clock.sleep.side_effect = KeyboardInterrupt
                self.elapsed += delay + (0 if jump else 60)
                if jump:
                    self.clock.time.side_effect = lambda: 2100 + self.elapsed

            self.replace.reset_mock()
            self.clock.sleep.side_effect = late
            self.run_local("maintain", expected=2)
            self.assertEqual(self.replace.call_count, 2)

    def test_overrun_during_signing_stops_before_rename(self):
        self.rehearsal()
        signed = issuer.assertion

        def slow(inputs, role, *, renewing):
            self.elapsed += 31
            return signed(inputs, role, renewing=renewing)

        with patch.object(issuer, "assertion", side_effect=slow):
            self.run_local("maintain", expected=2)
        self.replace.assert_not_called()

    def test_changed_bindings_file_or_mount_stops_next_cycle(self):
        self.rehearsal()
        for change in ("binding", "file", "mount"):
            def alter(delay):
                self.elapsed += delay
                if change == "binding":
                    self.pair["publisher"]["subject"] += "-changed"
                    self.settings.write_text(json.dumps(self.pair))
                elif change == "file":
                    os.utime(self.files[1], (1100, 1100))
                else:
                    old = self.root / "bus"
                    old.rename(self.root / "old")
                    old.mkdir()
                    old.chmod(0o711)
                    (self.root / "old" / "token").rename(old / "token")
                self.clock.sleep.side_effect = KeyboardInterrupt

            self.replace.reset_mock()
            self.clock.sleep.side_effect = alter
            self.run_local("maintain", expected=2)
            self.assertEqual(self.replace.call_count, 2)

    def test_public_only_bundle_and_exact_comparison(self):
        self.keys.rename(self.keys.with_name("offline"))
        self.run_local("prepare", self.path)
        self.run_local("compare", self.path)
        files = [p for p in self.output.rglob("*") if p.is_file()]
        self.assertEqual(len(files), 4)
        for p in files:
            self.assertNotIn(b"private-marker", p.read_bytes())
            self.assertEqual(p.stat().st_mode & 0o777, 0o600)
        for role in issuer.ROLES:
            directory = self.output / role
            discovery = json.loads((directory / ".well-known/openid-configuration").read_text())
            self.assertEqual(discovery["issuer"], self.pair[role]["issuer"])
            self.assertEqual(discovery["jwks_uri"], discovery["issuer"] + "openid/v1/jwks")
            key, = json.loads((directory / "openid/v1/jwks").read_text())["keys"]
            self.assertEqual(set(key), {"kid", "use", "alg", "kty", "n", "e"})
        self.run_local("prepare", self.path, expected=2)
        self.run_local("check", expected=2)

    def test_changed_missing_linked_or_extra_public_data_fails(self):
        self.run_local("prepare", self.path)
        target = self.output / "storage/openid/v1/jwks"
        data = target.read_bytes()
        target.write_bytes(data + b" ")
        self.run_local("compare", self.path, expected=2)
        target.unlink()
        self.run_local("compare", self.path, expected=2)
        outside = self.path.parent / "saved"
        outside.write_bytes(data)
        target.symlink_to(outside)
        self.run_local("compare", self.path, expected=2)
        target.unlink()
        target.write_bytes(data)
        outside.unlink()
        (self.output / "extra").touch()
        self.run_local("compare", self.path, expected=2)

    def test_private_siblings_refused_on_prepare_and_compare_without_touching_them(self):
        sibling = self.path / "bindings.json"
        sentinel = b"private-marker"
        sibling.write_bytes(sentinel)
        self.run_local("prepare", self.path, expected=2)
        self.assertEqual(sibling.read_bytes(), sentinel)
        self.assertFalse(self.output.exists())
        sibling.unlink()
        self.run_local("prepare", self.path)
        sibling.write_bytes(sentinel)
        self.run_local("compare", self.path, expected=2)
        self.assertEqual(sibling.read_bytes(), sentinel)

    def test_checkout_and_empty_federation_directory_refused(self):
        receipts = Path.home() / ".intelliman-test-federation"
        receipts.mkdir(mode=0o700)
        self.run_local("prepare", receipts, expected=2)
        self.assertEqual(list(receipts.iterdir()), [])
        with patch.object(issuer, "CHECKOUT", self.path):
            self.run_local("prepare", self.path, expected=2)
        self.assertFalse(self.output.exists())

    def test_crossed_shared_or_malformed_issuer_rejected(self):
        for alternative in [self.pair["storage"]["issuer"], "https://other.invalid/intelliman-edge-test/publisher/",
                            "https://issuer.invalid/other/", "http://issuer.invalid/intelliman-edge-test/publisher/",
                            "https://issuer.invalid/../intelliman-edge-test/publisher/"]:
            with patch.dict(self.pair["publisher"], issuer=alternative):
                self.settings.write_text(json.dumps(self.pair))
                self.run_local("prepare", self.path, expected=2)
        self.settings.write_text(json.dumps(self.pair))
        (self.root / "publisher.pem").unlink()
        shutil.copy(self.pins / "storage.pem", self.root / "publisher.pem")
        self.run_local("prepare", self.path, expected=2)
        self.assertFalse(self.output.exists())

    def test_invalid_private_key_or_wrong_permissions_never_reach_consumer(self):
        target = self.keys / "publisher.key"
        with patch.object(issuer, "deliver") as send:
            target.chmod(0o644)
            self.run_local("signin", "publisher", DIGEST, expected=2)
            target.unlink()
            target.symlink_to(self.fixture.keys["publisher"])
            self.run_local("signin", "publisher", DIGEST, expected=2)
            target.unlink()
            shutil.copy(self.fixture.keys["storage"], target)
            self.run_local("signin", "publisher", DIGEST, expected=2)
            send.assert_not_called()

    def test_real_signatures_lifetimes_key_lookup_and_rotation(self):
        self.run_local("check")
        inputs = issuer.load()
        _, pair, pins, keys = inputs
        seen = set()
        for role in issuer.ROLES:
            other = next(r for r in issuer.ROLES if r != role)
            for _ in range(2):
                token = issuer.assertion(inputs, role)
                header, claims, _ = token.split(b".")
                metadata = json.loads(issuer.projection.decode(header))
                body = json.loads(issuer.projection.decode(claims))
                self.assertEqual(metadata["kid"], keys[role]["kid"])
                self.assertNotEqual(metadata["kid"], keys[other]["kid"])
                self.assertEqual((body["iss"], body["sub"]), (pair[role]["issuer"], pair[role]["subject"]))
                self.assertEqual(body["aud"], "api://AzureADTokenExchange")
                self.assertEqual(body["exp"] - body["iat"], 600)
                self.assertNotIn(body["jti"], seen)
                seen.add(body["jti"])
                with self.assertRaises(subprocess.CalledProcessError):
                    issuer.projection.verify(token, pair[role], pins[other], self.path)

    def test_only_existing_consumers_and_test_operations(self):
        with patch.object(issuer, "load") as read:
            for args in (("issue", "storage"), ("signin", "bus", DIGEST), ("signin", "storage", "bad"),
                         ("verify-storage", DIGEST, RUN), ("inspect-storage", DIGEST, "wrong"),
                         ("project", "publisher", "other"), ("check", "extra"), ("sh", "echo")):
                self.run_local(*args, expected=2)
            self.assertEqual(issuer.main(["LOCAL", "check"]), 2)
            read.assert_not_called()
        for args, role, name in [
            (["signin", "publisher", DIGEST], "publisher", "check_edge_signin.py"),
            (["project", "storage", "refresh"], "storage", "project_identity.py"),
            (["inspect-storage", DIGEST, RUN], "storage", "check_mac_storage.py"),
            (["verify-storage", DIGEST], "storage", "check_mac_storage.py"),
            (["health-mailbox"], "storage", "edge_control_host.py")
        ]:
            purpose, command = issuer.consumer(args)
            self.assertEqual(purpose, role)
            self.assertEqual(Path(command[command.index("TEST") - 1]).name, name)

    def test_prod_issuer_uses_only_its_own_key_root_and_subjects(self):
        home = Path.home()
        prod = home / "runtime" / "intelliman-edge-prod"
        keys = home / ".intelliman-prod-issuer"
        export = home / "prod-export"
        pins = home / "prod-fixture" / "public"
        for path in (prod, keys, export, pins): path.mkdir(parents=True, mode=0o700)
        fixture = DisposableIssuer(pins)
        pair = {}
        for purpose in issuer.ROLES:
            shutil.copy(fixture.keys[purpose], keys / (purpose + ".key"))
            shutil.copy(pins / (purpose + ".pem"), prod)
            pair[purpose] = {"issuer": f"https://issuer.invalid/intelliman-edge-prod/{purpose}/",
                             "subject": f"PROD_private-marker-{purpose}"}
        (prod / "bindings.json").write_text(json.dumps(pair))
        self.assertEqual(issuer.main(["PROD", "prepare", str(export)]), 0)
        self.assertEqual(issuer.main(["PROD", "check"]), 0)
        self.assertEqual(list(export.iterdir()), [export / "intelliman-edge-prod"])
        self.assertEqual(issuer.POD, "intelliman-edge-test")
        self.assertEqual(issuer.projection.POD, "intelliman-edge-test")
        with issuer.scope("PROD"):
            inputs = issuer.load()
            self.assertEqual(inputs[0], prod)
            token = issuer.assertion(inputs, "storage")
            claims = json.loads(issuer.projection.decode(token.split(b".")[1]))
            self.assertEqual(claims["iss"], pair["storage"]["issuer"])
            self.assertEqual(claims["sub"], pair["storage"]["subject"])
            self.assertEqual(issuer.consumer(["project", "storage", "install"])[1][-3:], ["PROD", "storage", "install"])
            # TEST-only historical Apple probes must never silently target PROD.
            with self.assertRaises(ValueError): issuer.consumer(["signin", "storage", DIGEST])
            with self.assertRaises(ValueError): issuer.consumer(["health-mailbox"])
        self.assertEqual(issuer.load()[0], self.root)
        self.assertNotIn("private-marker", self.log.getvalue() + self.err.getvalue())

    def test_single_private_handoff_and_no_retry_on_failure(self):
        for code in (0, 2):
            with patch.object(issuer, "deliver", return_value=code) as handoff:
                self.run_local("project", "storage", "install", expected=code)
                handoff.assert_called_once()
                command, token = handoff.call_args.args
                self.assertNotIn(token.decode("ascii"), str(command))
                self.assertEqual(command[-3:], ["TEST", "storage", "install"])
                self.assertEqual(json.loads(issuer.projection.decode(token.split(b".")[1]))["sub"],
                                 self.pair["storage"]["subject"])

    def test_reject_private_as_public_and_export_overlap(self):
        self.run_local("prepare", self.keys, expected=2)
        self.run_local("prepare", self.root, expected=2)
        self.path.chmod(0o755)
        self.run_local("prepare", self.path, expected=2)
        self.path.chmod(0o700)
        (self.root / "storage.pem").unlink()
        shutil.copy(self.fixture.keys["storage"], self.root / "storage.pem")
        self.run_local("prepare", self.path, expected=2)
        self.assertFalse(self.output.exists())

    def test_external_cli_with_no_real_home_or_endpoint_and_independent_jwks_verification(self):
        env = {key: os.environ[key] for key in ("HOME", "PATH", "INTELLIMAN_EDGE_IDENTITY_ROOT")}
        for args in (["prepare", str(self.path)], ["compare", str(self.path)], ["check"]):
            result = subprocess.run([sys.executable, "-I", "-B", str(COMMAND), "TEST", *args],
                                    env=env, capture_output=True, timeout=40)
            self.assertEqual(result.returncode, 0)
            self.assertTrue(result.stdout.startswith(b"PASS - ") and not result.stderr)
            self.assertFalse(any(x in result.stdout for x in (b"eyJ", b"issuer.invalid", b"private-marker")))
        inputs = issuer.load()
        for role in issuer.ROLES:
            path = self.output / role
            request = dict(token=issuer.assertion(inputs, role).decode("ascii"), binding=self.pair[role],
                           operation="project", role=role,
                           discovery=json.loads((path / ".well-known/openid-configuration").read_bytes()),
                           jwks=json.loads((path / "openid/v1/jwks").read_bytes()))
            other = "storage" if role == "publisher" else "publisher"
            wrong = json.loads((self.output / other / "openid/v1/jwks").read_bytes())
            renewed = issuer.assertion(inputs, role, renewing=True).decode("ascii")
            mismatch = 2 if role == "publisher" else 0
            for changes, expected in (({}, 0), (dict(jwks=wrong), 2), (dict(binding=self.pair[other]), 2),
                                      (dict(role=other), 2), (dict(operation="unknown"), 2),
                                      (dict(token=renewed, operation="maintain"), 0),
                                      (dict(token=renewed), mismatch), (dict(operation="maintain"), mismatch)):
                payload = json.dumps(dict(request, **changes)).encode()
                result = subprocess.run(["node", str(Path(__file__).with_name("check_issuer_assertion.cjs"))],
                                        input=payload, capture_output=True, timeout=15)
                self.assertEqual(result.returncode, expected)
                self.assertFalse(result.stdout or result.stderr)
