"""IM-111 (#17). Synthetic signed inputs. No Azure or Apple Container requests."""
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
        grants.update({login.access.ISOLATED: True, login.access.RESTRICTED: True})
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

    def apple(self, *args, data=None):
        self.assertNotIn("EDGE_FEDERATION", os.environ)
        if args[0] == "image":
            self.assertIsNone(data)
            return json.dumps([{"configuration": {"name": self.image}, "variants": [self.variant]}]).encode()
        self.calls.append((args, data))
        self.snapshot = Path(args[args.index("--volume") + 1].split(":")[0])
        self.assertEqual(self.snapshot.read_bytes(), b"fixture")
        self.assertEqual(self.snapshot.stat().st_mode & 0o777, 0o444)
        if isinstance(self.result, BaseException):
            raise self.result
        if self.result is not None:
            return self.result
        return f"TEST {args[-1]} sign-in verified\n".encode()

    def call(self, assertion, role="storage", status=2):
        before = set(self.parent.iterdir())
        self.assertEqual(login.main(["TEST", role, self.digest], io.BytesIO(assertion + b"\n")), status)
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
            stream.isatty.return_value = False
            self.assertEqual(login.main(["TEST", "storage", self.digest], stream), 2)
            stream.read.assert_not_called()
        self.assertFalse(self.calls)

    def test_reject_extra_queue_access_or_missing_roles_before_input(self):
        for key in self.grants.return_value:
            with patch.dict(self.grants.return_value, {key: False}):
                stream = MagicMock()
                stream.isatty.return_value = False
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
                     b"a" * 32769, b"private-marker", token[:-8]):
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

    def test_apple_command_does_not_inherit_private_settings(self):
        with patch.dict(os.environ, AZURE_CLIENT_SECRET="private-marker", GH_TOKEN="private-marker"), \
                patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"result")) as run:
            self.assertEqual(APPLE("run", data=b"fixture"), b"result")
            self.assertNotIn("private-marker", str(run.call_args))
            self.assertEqual(run.call_args.args[0], ["container", "run"])
            self.assertEqual(run.call_args.kwargs["input"], b"fixture")
