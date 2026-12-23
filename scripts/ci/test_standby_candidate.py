"""IM-111 (#17). Exercise the promotion boundary without accounts or network."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import standby_candidate as candidate


class CandidateFixture(unittest.TestCase):
    def setUp(self):
        self.output = self.enterContext(redirect_stdout(StringIO()))
        self.error = self.enterContext(redirect_stderr(StringIO()))
        root = Path(self.enterContext(TemporaryDirectory()))
        self.source, self.prod, self.package = root / "test", root / "prod", root / "output"
        self.source.mkdir()
        self.prod.mkdir()
        record = Path(__file__).with_name("direct-release.json").read_bytes()
        self.release = json.loads(record)
        self.digest = self.release["image"].split(":")[-1]
        self.env = self.enterContext(patch.dict(os.environ, clear=True, GITHUB_REPOSITORY="niobium-nz/intelliman",
            GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_REF="refs/heads/main", GITHUB_REF_PROTECTED="true",
            GITHUB_RUN_ATTEMPT="1", CHECKED_IMAGE=self.release["image"], GITHUB_SHA="6" * 40, GITHUB_RUN_ID="7",
            OPERATION="inspect-release", TEST_EVIDENCE="installed", PRIVATE_SETTING="private-marker"))

        template = {
            "metadata": {"_generator": {"name": "bicep", "templateHash": "123", "version": "test"}},
            "variables": {"stage": "TEST", "script": "guard", "vendor": "pinned"},
            "parameters": {"serverDigest": {"type": "string"},
                           "guardKey": {"type": "securestring"}, "operatorKey": {"type": "securestring"},
                           "configurationVersion": {"type": "string"},
                           "destinationAliases": {"type": "array", "items": {"type": "string"}, "minLength": 1},
                           "destinationGroups": {"type": "secureObject"},
                           "mode": {"type": "string", "defaultValue": "standby", "allowedValues": ["standby", "operator", "worker"]}},
            "resources": {
                "mount": {"name": "[format('mount/{0}', 'im102-sender')]"},
                "sender": {"properties": {"template": {"volumes": [{"storageName": "im102-sender"}],
                                                        "scale": {"maxReplicas": 1},
                                                        "containers": [{"name": "dispatcher",
                                                             "env": "[createObject(" + candidate.DIRECT_FLAG + ")]"}]}}},
            },
        }
        source = json.dumps(template).encode()
        (self.source / candidate.WORKER).write_bytes(source)
        self.enterContext(patch.object(candidate, "TEMPLATE", ("direct", candidate.sha(source))))
        self.model = deepcopy(template)
        self.model["metadata"]["_generator"]["templateHash"] = "456"
        self.model["variables"]["stage"] = "PROD"
        self.model["resources"]["mount"]["name"] = "[format('mount/{0}', 'direct-sender-prod')]"
        self.layout = self.model["resources"]["sender"]["properties"]["template"]
        self.layout["volumes"][0]["storageName"] = "direct-sender-prod"
        self.model["parameters"]["serverDigest"].update(defaultValue=self.digest, allowedValues=[self.digest])
        self.model["parameters"]["mode"]["allowedValues"] = ["standby"]
        self.model["parameters"]["destinationAliases"] = deepcopy(candidate.EMPTY_ALIASES)
        self.layout["containers"][0]["env"] = "[createObject('name', 'Intelliman__Direct__Enabled', 'value', 'false')]"
        self.worker = self.prod / candidate.WORKER
        self.worker.write_bytes(json.dumps(self.model).encode())
        self.args = [self.source, self.prod, self.package]


class StandbyCandidateTests(CandidateFixture):
    def test_offline_comparison_creates_nothing(self):
        self.env.clear()
        self.assertEqual(candidate.main(self.args[:2]), 0)
        self.assertFalse(self.package.exists())

    def test_only_checked_bytes_and_public_receipt_are_packaged(self):
        (self.prod / "settings.json").write_text("private-marker")
        self.assertEqual(candidate.main(self.args), 0)
        self.assertEqual({p.name for p in self.package.iterdir()}, {candidate.WORKER, "candidate.json"})
        self.assertEqual((self.package / candidate.WORKER).read_bytes(), self.worker.read_bytes())
        receipt = json.loads((self.package / "candidate.json").read_bytes())
        self.assertEqual(receipt, {
            "environment": "PROD", "mode": "standby", "revision": "6" * 40, "inspectionRun": 7,
            "testEvidence": "installed", "release": self.release,
            "standbyTemplateSha256": candidate.sha(self.worker.read_bytes()),
            "testTemplateSha256": candidate.sha((self.source / candidate.WORKER).read_bytes())})
        self.assertNotIn("private-marker", self.output.getvalue() + self.error.getvalue())
        self.assertEqual(candidate.main(self.args), 2)

    def test_never_packages_a_different_image_or_an_unapproved_context(self):
        for key, value in (
            ("CHECKED_IMAGE", candidate.IMAGE + "0" * 64), ("GITHUB_SHA", "private-marker"),
            ("GITHUB_RUN_ATTEMPT", "2"), ("GITHUB_REF_PROTECTED", "false"), ("GITHUB_RUN_ID", "0"),
            ("GITHUB_EVENT_NAME", "pull_request"), ("GITHUB_REF", "refs/heads/feature/test"),
            ("GITHUB_REPOSITORY", "other/intelliman"), ("OPERATION", "validate-direct"),
            ("TEST_EVIDENCE", ""), ("TEST_EVIDENCE", "Installed"),
        ):
            with self.subTest(key=key), patch.dict(os.environ, {key: value}):
                self.assertEqual(candidate.main(self.args), 2)
                self.assertFalse(self.package.exists())
        self.assertNotIn("private-marker", self.error.getvalue())

    def test_refuse_template_drift_including_type_activation_and_mount(self):
        for obj, changes in (
            (self.model["parameters"]["serverDigest"], {"allowedValues": [self.digest, "0" * 64]}),
            (self.model["parameters"]["mode"], {"allowedValues": ["standby", "worker"]}),
            (self.model["parameters"]["mode"], {"defaultValue": "operator"}),
            (self.model["parameters"]["destinationAliases"], {"allowedValues": [["unexpected"]]}),
            (self.layout["containers"][0], {"env": "[createObject(" + candidate.DIRECT_FLAG + ")]"}),
            (self.model["variables"], {"stage": "TEST"}), (self.model["variables"], {"script": "private-marker"}),
            (self.model["metadata"]["_generator"], {"version": "different"}),
            (self.model["resources"]["mount"], {"name": "im102-sender"}),
            (self.layout["volumes"][0], {"storageName": "im102-sender"}),
            (self.layout["scale"], {"maxReplicas": True}),
            (self.model, {"outputs": {"private": "private-marker"}}),
        ):
            with self.subTest(field=list(changes)), patch.dict(obj, changes):
                self.worker.write_bytes(json.dumps(self.model).encode())
                self.assertEqual(candidate.main(self.args), 2)
                self.assertFalse(self.package.exists())
        self.assertNotIn("private-marker", self.error.getvalue())

    def test_exact_test_template_and_unambiguous_candidate_required(self):
        self.worker.write_bytes(b'{"mode":"standby","mode":"worker"}')
        self.assertEqual(candidate.main(self.args), 2)
        self.worker.write_bytes(json.dumps(self.model).encode())
        with (self.source / candidate.WORKER).open("ab") as file:
            file.write(b" ")
        self.assertEqual(candidate.main(self.args), 2)
        self.assertFalse(self.package.exists())

    def test_release_metadata_must_be_exact_and_public(self):
        for change in [dict(attempt=True), dict(source="main"), dict(image_id="sha256:bad"),
                       dict(image="other@sha256:" + self.digest), dict(extra="private-marker")]:
            with self.assertRaises(RuntimeError):
                candidate.publication(json.dumps({**self.release, **change}))
        with self.assertRaises(ValueError):
            candidate.publication('{"source":"duplicate","source":"ambiguous"}')
