"""IM-111. Validate private inputs and a synthetic deployment preview without contacting Azure."""
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import azure_direct_preview as preview
import check_worker_parameters as bindings


def fixture():
    return dict(mode="worker", configurationVersion="config.v1", serverDigest="a" * 64,
                destinationAliases=["north", "south-2"],
                destinationGroups={"north": "123@g.us", "south-2": "123-456@g.us"},
                guardKey="b" * 64, operatorKey="synthetic-operator-" * 2)


def encode(values):
    return json.dumps({k: {"value": v} for k, v in values.items()}).encode()


class BindingTests(unittest.TestCase):
    def setUp(self):
        self.expected = dict(mode="worker", image="docker.io/niobiumnz/intelliman@sha256:" + "a" * 64,
                             version="config.v1")

    def test_private_input_matches_both_release_and_configuration(self):
        for mode in ("worker", "operator", "standby"):
            data = bindings.read(io.BytesIO(encode(dict(fixture(), mode=mode))))
            bindings.check(data, **dict(self.expected, mode=mode))

    def test_release_and_mode_mismatch(self):
        for change in (dict(version="config.v2"), dict(mode="operator"),
                       dict(image=self.expected["image"].replace("niobiumnz", "another")),
                       dict(image=self.expected["image"] + "0")):
            with self.assertRaises(ValueError):
                bindings.check(fixture(), **dict(self.expected, **change))

    def test_ambiguous_or_invalid_environment_keys(self):
        for key in ("North", "north", "south_", "so__uth", "alias:extra", "", "x" * 129, "so/uth"):
            data = dict(fixture(), destinationAliases=["north", key],
                        destinationGroups={"north": "1@g.us", key: "2@g.us"})
            with self.assertRaises(ValueError):
                bindings.check(data, **self.expected)

    def test_keys_targets_and_sensitive_fields(self):
        for change in (dict(extra=1), dict(guardKey="0" * 62), dict(operatorKey="b" * 64),
                       dict(operatorKey="a" * 40 + "\n"), dict(destinationAliases=[]),
                       dict(destinationGroups={"north": "123@g.us"}),
                       dict(destinationGroups={"north": "1@g.us", "south-2": "1@g.us"}),
                       dict(destinationGroups={"north": "1@g.us", "south-2": "2@private"})):
            with self.assertRaises(ValueError):
                bindings.check(dict(fixture(), **change), **self.expected)

    def test_reject_duplicate_oversized_or_malformed_parameters(self):
        for raw in (b'{"x":0,"x":1}', b"\xff", b" " * 65537, json.dumps(fixture()).encode(),
                    encode(fixture()).replace(b'"value"', b'"reference"', 1),
                    encode(fixture()).replace(b'"123@g.us"', b'"123@g.us","north":"765@g.us"')):
            with self.assertRaises(ValueError):
                bindings.read(io.BytesIO(raw))

    def test_command_never_prints_private_values(self):
        for data, code in [(fixture(), 0), (dict(fixture(), operatorKey="bad"), 1)]:
            p = subprocess.run([sys.executable, "-I", "-B", bindings.__file__, "worker",
                                self.expected["image"], self.expected["version"]],
                               input=encode(data), capture_output=True, timeout=10)
            self.assertEqual(p.returncode, code)
            for marker in (b"north", b"@g.us", b"synthetic-operator", b"b" * 40, b"Traceback"):
                self.assertNotIn(marker, p.stdout + p.stderr)


class PreviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.model = self.root / "intelliman-direct.json"
        self.model.write_bytes(b"synthetic template")
        self.scope = "/test/"
        self.app = self.scope + preview.APP + "/revisions"
        self.queue = dict(properties=dict(status="Active", messageCount=0,
                                         countDetails=dict(activeMessageCount=0, deadLetterMessageCount=0,
                                                           scheduledMessageCount=0)))
        self.revision = dict(id=self.app + "/ready", name="ready", properties=dict(active=True, replicas=0))
        self.changes = [dict(resourceId=self.scope + path, changeType=kind) for path, kind in
                        ((preview.APP, "Modify"), (preview.COMPONENT, "Modify"), (preview.MOUNT, "Create"))]
        self.calls = []
        self.files = []
        self.result = dict(properties=dict(provisioningState="Succeeded"))
        self.preview = dict(status="Succeeded", changes=self.changes)
        digest = hashlib.sha256(self.model.read_bytes()).hexdigest()
        for p in (patch.dict(os.environ, OPERATION="validate-direct", QUEUE_RUN=""),
                  patch.object(preview, "TEMPLATE", ("direct", digest)),
                  patch.object(preview.host, "checked_scope", return_value=self.scope),
                  patch.object(preview.host, "verify"),
                  patch.object(preview.azure_state, "inventory", return_value=(set(), True)),
                  patch.object(preview.host, "read_resource", return_value=self.queue),
                  patch.object(preview.host, "get_list", side_effect=self.inventory),
                  patch.object(preview.host, "az", side_effect=self.cli)):
            p.start()
            self.addCleanup(p.stop)

    def inventory(self, name):
        if name == self.app:
            return [self.revision]
        self.assertEqual(name, self.revision["id"] + "/replicas")
        return []

    def cli(self, *args):
        self.assertEqual(args[:2], ("deployment", "group"))
        self.assertIn(args[2], ("validate", "what-if"))
        params = args[args.index("--parameters") + 1]
        self.assertTrue(params.startswith("@"))
        private = Path(params[1:])
        self.files.append(private)
        with private.open("rb") as f:
            values = bindings.read(f)
        self.assertEqual(values["serverDigest"], "0" * 64)
        self.assertNotIn(values["guardKey"], str(args))
        self.calls.append((args[2], values["mode"]))
        return self.result if args[2] == "validate" else self.preview

    def test_only_three_validations_and_one_worker_preview(self):
        preview.run(self.root)
        self.assertEqual(self.calls, [("validate", "standby"), ("validate", "operator"),
                                      ("validate", "worker"), ("what-if", "worker")])
        self.assertTrue(all(not f.exists() for f in self.files))

    def test_no_foreign_operation_queue_input_or_wrong_template(self):
        for env in (dict(OPERATION="provision-direct"), dict(QUEUE_RUN="trial")):
            with patch.dict(os.environ, **env), self.assertRaises(RuntimeError):
                preview.run(self.root)
        self.model.write_bytes(b"changed")
        with self.assertRaises(RuntimeError):
            preview.run(self.root)
        preview.host.checked_scope.assert_not_called()
        self.assertEqual(self.calls, [])

    def test_table_queue_and_sender_preconditions(self):
        preview.azure_state.inventory.return_value = (set(), False)
        with self.assertRaises(RuntimeError):
            preview.run(self.root)
        preview.azure_state.inventory.return_value = (set(), True)
        self.queue["properties"]["countDetails"]["scheduledMessageCount"] = 1
        with self.assertRaises(RuntimeError):
            preview.run(self.root)
        self.queue["properties"]["countDetails"]["scheduledMessageCount"] = 0
        self.revision["properties"]["replicas"] = 1
        with self.assertRaises(RuntimeError):
            preview.run(self.root)
        self.assertEqual(self.calls, [])

    def test_reject_new_revision_and_unknown_replicas(self):
        changed = dict(self.revision, name="new", id=self.app + "/new")
        preview.host.get_list.side_effect = [[self.revision], [], [changed], []]
        with self.assertRaisesRegex(RuntimeError, "changed"):
            preview.run(self.root)
        preview.host.get_list.side_effect = [[self.revision], [{}]]
        with self.assertRaisesRegex(RuntimeError, "inventory"):
            preview.run(self.root)

    def test_rejected_validation_stops_and_cleans_temporary_file(self):
        self.result = dict(error=dict(code="example"))
        with self.assertRaises(RuntimeError):
            preview.run(self.root)
        self.assertEqual(self.calls, [("validate", "standby")])
        self.assertFalse(self.files[0].exists())

    def test_preview_rejects_unexpected_changes_and_errors(self):
        for other in [dict(resourceId=self.scope + "other", changeType="Create"), self.changes[0]]:
            with self.assertRaises(RuntimeError):
                preview.inspect_changes(dict(self.preview, changes=self.changes + [other]), self.scope)
        for key in ("Delete", "Unsupported", "NoChange", "Ignore"):
            changed = copy.deepcopy(self.preview)
            changed["changes"][0]["changeType"] = key
            with self.assertRaises(RuntimeError):
                preview.inspect_changes(changed, self.scope)
        with self.assertRaises(RuntimeError):
            preview.inspect_changes(dict(self.preview, status="Failed"), self.scope)
