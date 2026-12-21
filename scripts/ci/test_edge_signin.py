"""IM-111 (#17). Synthetic signed inputs. No Azure or Apple Container requests."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid4

import check_edge_signin as login
import check_mac_storage as mac
from edge_assertion_fixture import DisposableIssuer


APPLE = login.apple


class EdgeSignInTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.parent = root / login.storage.POD
        self.parent.mkdir(mode=0o700)
        self.issuer = DisposableIssuer(self.parent)
        self.tenant = str(uuid4())
        self.enterContext(patch.dict(os.environ, EXPECTED_TENANT=self.tenant,
                                     INTELLIMAN_EDGE_IDENTITY_ROOT=str(root), EDGE_FEDERATION="private-marker"))
        self.enterContext(patch.object(login.platform, "system", return_value="Darwin"))
        self.enterContext(patch.object(login.platform, "machine", return_value="arm64"))
        self.output = self.enterContext(redirect_stdout(io.StringIO()))
        self.error = self.enterContext(redirect_stderr(io.StringIO()))
        self.scope = self.enterContext(patch.object(login, "checked_scope", return_value="test-scope"))
        bindings = {role: [{"properties": {**value, "audiences": [login.access.AUDIENCE]}}]
                    for role, value in self.issuer.bindings.items()}
        bindings["dispatcher"] = []
        self.records = login.access.IdentityRecords(*({role: str(uuid4()) for role in bindings} for _ in range(2)),
                                                    bindings)
        self.identity = self.enterContext(patch.object(login.access, "identity_records", return_value=self.records))
        grants = {g.label: True for g in login.access.grants("test-scope").values()}
        grants.update({login.access.QUEUE_POLICY: True, login.access.RESTRICTED: True})
        self.grants = self.enterContext(patch.object(login.access, "assignments", return_value=grants))
        self.dll = root / login.storage.NAME
        self.dll.write_bytes(b"fixture")
        self.dll.chmod(0o444)
        self.digest = hashlib.sha256(b"fixture").hexdigest()
        self.enterContext(patch.object(login.storage, "ASSEMBLY", self.dll))
        self.image, _ = login.storage.edge.release()
        self.variant = {"digest": self.image.split("@")[1], "platform": {"os": "linux", "architecture": "amd64"}}
        self.engine = self.enterContext(patch.object(login, "apple", side_effect=self.apple))
        self.calls = []
        self.result = None
        self.index = "1" * 64
        self.variants = [self.variant]
        self.overrides = {}
        self.state = "stopped"
        self.removed = []
        self.cleanup = True
        self.reader, target = os.pipe()
        os.close(target)
        self.addCleanup(os.close, self.reader)

    def apple(self, *args, data=None):
        self.assertNotIn("EDGE_FEDERATION", os.environ)
        if args[0] != "start":
            self.assertIsNone(data)
        if args[0] == "image":
            return json.dumps([{"configuration": {"name": self.image}, "id": self.index,
                                "variants": self.variants}]).encode()
        if args[0] == "create":
            self.created = args
            self.name = args[args.index("--name") + 1]
            self.snapshot = Path(args[args.index("--volume") + 1].split(":")[0])
            self.assertEqual(self.snapshot.read_bytes(), b"fixture")
            self.assertEqual(self.snapshot.stat().st_mode & 0o777, 0o444)
            return self.name.encode()
        self.assertEqual(args[-1], self.name)
        if args[0] == "inspect":
            cfg = {
                "id": self.name, "platform": self.variant["platform"], "readOnly": True, "capDrop": ["ALL"],
                "capAdd": [], "publishedPorts": [], "publishedSockets": [],
                "image": {"reference": self.image, "descriptor": {"digest": "sha256:" + self.index}},
                "initProcess": {"user": {"raw": {"userString": "1654:1654"}}, "executable": "dotnet",
                                "terminal": False, "arguments": self.created[self.created.index(self.image) + 1:]},
                "mounts": [{"destination": "/tmp", "type": {"tmpfs": {}}},
                           {"destination": "/app/" + login.storage.NAME, "source": str(self.snapshot),
                            "type": {"virtiofs": {}}, "options": ["ro"]}],
                **self.overrides,
            }
            return json.dumps([{"configuration": cfg, "id": self.name, "status": {"state": self.state}}]).encode()
        if args[0] == "delete":
            self.assertEqual(args, ("delete", "--force", self.name))
            self.removed.append(self.name)
            return self.name.encode() if self.cleanup else b""
        self.assertEqual(args, ("start", "--attach", "--interactive", self.name))
        self.before_start = self.output.getvalue()
        self.calls.append((self.created, data))
        if isinstance(self.result, BaseException):
            raise self.result
        if self.result is not None:
            return self.result
        return f"TEST {self.created[-1]} sign-in verified\n".encode()

    def call(self, assertion, role="storage", status=2, command=None):
        before = set(self.parent.iterdir())

        def supply(fd):
            with os.fdopen(fd, "wb") as stream:
                stream.write(assertion + b"\n")

        source, target = os.pipe()
        with ThreadPoolExecutor(max_workers=1) as workers:
            write = workers.submit(supply, target)
            with os.fdopen(source, "rb") as stream:
                if command is None:
                    self.assertEqual(login.main(["TEST", role, self.digest], stream), status)
                else:
                    self.assertEqual(mac.main(command, stream), status)
            try:
                write.result()
            except BrokenPipeError:
                self.assertEqual(status, 2)
        self.assertEqual(set(self.parent.iterdir()), before)
        text = self.output.getvalue() + self.error.getvalue()
        for value in ("private-marker", "issuer.invalid", self.tenant, *self.records.clients.values(),
                      assertion.decode("ascii")):
            self.assertNotIn(value, text)

    def test_each_role_uses_its_own_client_and_private_pipe_without_data_clients(self):
        for role in ("storage", "publisher"):
            token = self.issuer.issue(role)
            self.call(token, role, 0)
            args, data = self.calls[-1]
            self.assertEqual(args[-3:], ("TEST", "sign-in", role))
            self.assertIn(self.image, args)
            self.assertEqual(args.count("--volume"), 1)
            self.assertIn("--read-only", args)
            self.assertEqual(args[args.index("--user") + 1], "1654:1654")
            self.assertEqual(args[args.index("--tmpfs") + 1], "/tmp")
            self.assertEqual(args[args.index("--cap-drop") + 1], "ALL")
            self.assertNotIn("--env", args)
            self.assertNotIn("--publish", args)
            self.assertNotIn("--tty", args)
            fields = data.split(b"\n")
            self.assertEqual(len(fields), 5)
            self.assertEqual(fields[:2], [self.tenant.encode(), self.records.clients[role].encode()])
            self.assertEqual(fields[4], token)
            for field in (fields[0], fields[1], token):
                self.assertNotIn(field.decode(), " ".join(args))
            self.assertFalse(self.snapshot.exists())
        self.assertEqual(len(self.calls), 2)

    def test_missing_duplicate_wrong_or_unstable_identity_rejects_before_input(self):
        changed = self.records._replace(clients={**self.records.clients, "publisher": str(uuid4())})
        cases = []
        for role in ("storage", "publisher", "dispatcher"):
            current = deepcopy(self.records)
            current.bindings[role].append({"properties": {}})
            cases.append([current])
        missing = deepcopy(self.records)
        missing.bindings["publisher"].clear()
        cases.append([missing])
        crossed = deepcopy(self.records)
        crossed.bindings["storage"][0]["properties"]["subject"] = "TEST_publisher"
        cases.extend([[crossed], [self.records, changed]])
        for sequence in cases:
            self.identity.side_effect = sequence
            stream = MagicMock()
            stream.fileno.return_value = self.reader
            self.assertEqual(login.main(["TEST", "storage", self.digest], stream), 2)
            stream.read.assert_not_called()
        self.assertFalse(self.calls)

    def test_reject_extra_queue_access_or_missing_roles_before_input(self):
        for key in self.grants.return_value:
            with patch.dict(self.grants.return_value, {key: False}):
                stream = MagicMock()
                stream.fileno.return_value = self.reader
                self.assertEqual(login.main(["TEST", "publisher", self.digest], stream), 2)
                stream.read.assert_not_called()
        self.assertFalse(self.calls)

    def test_change_while_waiting_on_input_stops_before_exchange(self):
        self.scope.side_effect = ["test-scope", "test-scope", "changed", "changed"]
        self.call(self.issuer.issue("storage"))
        self.assertFalse(self.calls)
        self.assertIn("pre-exchange inventory", self.error.getvalue())

    def test_incomplete_role_check_is_not_clearance(self):
        self.grants.return_value = {}
        self.call(self.issuer.issue("publisher"))
        self.assertFalse(self.calls)

    def test_private_files_and_signature_required(self):
        token = self.issuer.issue("storage")
        for item in (self.issuer.issue("publisher"), self.issuer.issue("storage", exp=int(time.time()) - 1),
                     b"a" * 32769, b"private-marker", token[:-8], token.rsplit(b".", 1)[0] + b"." + b"A" * 32000):
            self.call(item)
        self.parent.chmod(0o755)
        self.call(token)
        self.parent.chmod(0o700)
        key = self.parent / "storage.pem"
        key.unlink()
        key.symlink_to("publisher.pem")
        self.call(token)
        self.assertFalse(self.calls)

    def test_output_timeout_and_stale_confirmation_never_start_a_second_exchange(self):
        for result in (b"private-marker", b"TEST publisher sign-in verified\n",
                       subprocess.TimeoutExpired("private-marker", 90, output=b"private-marker"),
                       subprocess.CalledProcessError(2, "private-marker")):
            self.result = result
            self.call(self.issuer.issue("storage"))
            self.assertEqual(len(self.calls), 1)
            self.assertEqual(self.removed[-1], self.name)
            self.assertFalse(self.snapshot.exists())
            self.calls.clear()
        self.result = None
        self.scope.side_effect = ["test-scope"] * 4 + ["changed", "changed"]
        self.call(self.issuer.issue("storage"))
        self.assertEqual(len(self.calls), 1)
        self.assertNotIn("sign-in verified", self.output.getvalue())

    def test_reject_prod_unpinned_or_interactive_requests(self):
        for args in (["PROD", "storage", self.digest], ["TEST", "worker", self.digest],
                     ["TEST", "storage", "0" * 64], ["TEST", "storage", self.digest, "private-marker"]):
            self.assertEqual(login.main(args, io.BytesIO()), 2)
        tty = io.BytesIO()
        tty.isatty = lambda: True
        self.assertEqual(login.main(["TEST", "storage", self.digest], tty), 2)
        self.engine.assert_not_called()
        self.variant["digest"] = "sha256:" + "0" * 64
        self.call(self.issuer.issue("storage"))
        self.scope.assert_not_called()

    def test_storage_verify_announces_fresh_run_before_start_and_uses_only_storage(self):
        self.result = b"SourceObservations verified\nFacebookPollProgress verified\nmedia verified\n"
        for _ in range(2):
            self.call(self.issuer.issue("storage"), status=0, command=["TEST", "verify", self.digest])
            args, data = self.calls[-1]
            self.assertEqual(args[-4:-1], ("TEST", "mac-storage", "verify"))
            self.assertRegex(args[-1], "^[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}$")
            self.assertIn("Run " + args[-1] + "\n", self.before_start)
            self.assertEqual(data.splitlines()[1], self.records.clients["storage"].encode())
            self.assertTrue(self.output.getvalue().endswith(self.result.decode()))
        self.assertNotEqual(self.calls[0][0][-1], self.calls[1][0][-1])

    def test_storage_inspection_preserves_id_without_verifying_writes(self):
        run = uuid4().hex
        command = ["TEST", "inspect", self.digest, run]
        self.result = b"SourceObservations absent\nFacebookPollProgress present\nmedia absent\n"
        self.call(self.issuer.issue("storage"), status=0, command=command)
        self.assertEqual(self.calls[0][0][-4:], ("TEST", "mac-storage", "inspect", run))
        self.assertEqual(self.output.getvalue(), "Run " + run + "\n" + self.result.decode())
        self.result = b"SourceObservations verified\nFacebookPollProgress verified\nmedia verified\n"
        self.call(self.issuer.issue("storage"), command=command)
        self.assertNotIn("verified", self.output.getvalue())
        self.assertEqual(len(self.calls), 2)

    def test_storage_verify_rejects_supplied_ids_wrong_role_and_unconfirmed_bindings(self):
        command = ["TEST", "verify", self.digest]
        for args in ([], ["PROD", "verify", self.digest], command + [uuid4().hex],
                     ["TEST", "inspect", self.digest], ["TEST", "inspect", self.digest, "x"],
                     ["TEST", "publish", self.digest], ["TEST", "verify", "0" * 64]):
            self.call(self.issuer.issue("storage"), command=args)
        self.engine.assert_not_called()
        self.call(self.issuer.issue("publisher"), command=command)
        self.grants.return_value[login.access.QUEUE_POLICY] = False
        self.call(self.issuer.issue("storage"), command=command)
        self.assertFalse(self.calls)
        self.assertNotIn("Run ", self.output.getvalue())

    def test_short_storage_input_never_reaches_the_guest(self):
        self.call(self.issuer.issue("storage", exp=int(time.time()) + 30), command=["TEST", "verify", self.digest])
        self.assertFalse(self.calls)
        self.assertNotIn("Run ", self.output.getvalue())
        self.assertEqual(self.removed, [self.name])

    def test_uncertain_storage_result_allows_only_sanitized_stages_no_replay(self):
        command = ["TEST", "verify", self.digest]
        for failure in (subprocess.CalledProcessError(2, "private-marker", output=b"private-marker\nSTOP media upload\n"),
                        subprocess.TimeoutExpired("private-marker", 90), b"private-marker",
                        b"SourceObservations absent\nFacebookPollProgress absent\nmedia absent\n"):
            self.result = failure
            self.call(self.issuer.issue("storage"), command=command)
            self.assertEqual(len(self.calls), 1)
            self.assertIn("Run " + self.calls[0][0][-1], self.output.getvalue())
            self.assertEqual(self.removed[-1], self.name)
            self.calls.clear()
        self.assertIn("STOP media upload", self.error.getvalue())
        self.assertEqual(self.error.getvalue().count("Do not repeat a write."), 4)
        self.assertNotIn("absent", self.output.getvalue())

    def test_storage_confirmation_requires_cleanup_and_stable_inventory(self):
        self.result = b"SourceObservations verified\nFacebookPollProgress verified\nmedia verified\n"
        command = ["TEST", "verify", self.digest]
        self.cleanup = False
        self.call(self.issuer.issue("storage"), command=command)
        self.cleanup = True
        self.scope.side_effect = ["test-scope"] * 4 + ["changed", "changed"]
        self.call(self.issuer.issue("storage"), command=command)
        self.assertNotIn("verified", self.output.getvalue())
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.error.getvalue().count("inspect only"), 2)

    def test_reject_regular_file_without_reading(self):
        with self.dll.open("rb") as f:
            self.assertEqual(login.main(["TEST", "storage", self.digest], f), 2)
            self.assertEqual(f.tell(), 0)
        self.engine.assert_not_called()

    def test_require_one_pinned_variant_and_matching_stopped_guest(self):
        token = self.issuer.issue("storage")
        self.variants.append({**self.variant, "digest": "sha256:" + "f" * 64})
        self.call(token)
        self.scope.assert_not_called()
        self.variants.pop()
        self.state = "running"
        self.call(token)
        self.state = "stopped"
        for change in ({"image": {"reference": self.image, "descriptor": {"digest": "sha256:" + "f" * 64}}},
                       {"platform": {"os": "linux", "architecture": "arm64"}}, {"readOnly": False},
                       {"mounts": []}, {"publishedPorts": [8080]}, {"initProcess": {}}):
            self.overrides = change
            self.call(token)
        self.assertFalse(self.calls)
        self.assertEqual(len(set(self.removed)), 7)

    def test_unconfirmed_cleanup_is_not_success(self):
        self.cleanup = False
        self.call(self.issuer.issue("storage"))
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.removed, [self.name])
        self.assertNotIn("sign-in verified", self.output.getvalue())

    def test_apple_command_does_not_inherit_private_settings(self):
        with patch.dict(os.environ, AZURE_CLIENT_SECRET="private-marker", GH_TOKEN="private-marker"), \
                patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"result")) as run:
            self.assertEqual(APPLE("run", data=b"fixture"), b"result")
            self.assertNotIn("private-marker", str(run.call_args))
            self.assertEqual(run.call_args.args[0], ["container", "run"])
            self.assertEqual(run.call_args.kwargs["input"], b"fixture")
