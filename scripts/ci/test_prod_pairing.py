"""IM-111/112. Offline first pairing tests; no provider, real account, or message."""
from copy import deepcopy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import check_prod_pairing as pairing
import check_worker_parameters as bindings
import prod_standby
import standby_candidate as standby
import test_direct_model as direct_models


class FirstProductionPairingInputs(unittest.TestCase):
    def setUp(self):
        fixture = direct_models.FirstPairingTests()
        fixture.setUp()
        self.base, self.candidate = fixture.standby, fixture.pairing
        record = standby.publication(Path(prod_standby.__file__).with_name("direct-release.json").read_bytes())
        self.image = record["image"]
        self.digest = self.image.removeprefix(standby.IMAGE)
        self.version = "prod-first-pairing-fixture"
        for model in (self.base, self.candidate):
            model["parameters"].update(
                serverDigest={"type": "string", "defaultValue": self.digest, "allowedValues": [self.digest]},
                configurationVersion={"type": "string"}, guardKey={"type": "securestring"},
                operatorKey={"type": "securestring"}, destinationGroups={"type": "secureObject"})
        self.raw_standby = standby.canonical(self.base).encode()
        self.enterContext(patch.object(prod_standby, "PIN", standby.sha(self.raw_standby)))
        self.params = dict(mode="bootstrap", serverDigest=self.digest, configurationVersion=self.version,
                           guardKey="a" * 64, operatorKey="synthetic-private-operator-" * 2,
                           destinationAliases=[], destinationGroups={})

    def check(self, parameters=None):
        return pairing.compare(self.raw_standby, standby.canonical(self.candidate).encode(),
                               self.params if parameters is None else parameters, self.version)

    def test_exact_pairing_model_and_private_bootstrap_bindings(self):
        accepted = self.check()
        self.assertEqual(accepted, dict(environment="PROD", mode="bootstrap", image=self.image,
            standbyTemplateSha256=standby.sha(self.raw_standby),
            pairingTemplateSha256=standby.sha(standby.canonical(self.candidate).encode()), operation="offline-check"))
        with self.assertRaises(ValueError):
            bindings.check(self.params, mode="bootstrap", image=self.image, version=self.version)

    def test_bad_mode_wrong_image_or_version_and_unapproved_bindings_refused(self):
        for drift in ({"mode": "worker"}, {"mode": "operator"}, {"mode": "standby"},
                      {"serverDigest": "0" * 64}, {"configurationVersion": "other"},
                      {"guardKey": "not-a-key"}, {"operatorKey": self.params["guardKey"]},
                      {"destinationGroups": {"fixture": "not-a-group"}}, {"destinationAliases": ["fixture"]},
                      {"destinationGroups": {"fixture": "123456789@g.us"}},
                      {"destinationAliases": ["fixture"], "destinationGroups": {"fixture": "123456789@g.us"}},
                      {"receiver": "unexpected"}):
            with self.subTest(fields=list(drift)), self.assertRaises(ValueError):
                self.check({**self.params, **drift})

    def test_drift_in_compiled_models_is_not_a_valid_input_set(self):
        with patch.object(prod_standby, "PIN", "0" * 64), self.assertRaises(RuntimeError):
            self.check()
        for changed in (dict(stage="TEST"), dict(consuming=True)):
            with patch.dict(self.candidate["variables"], changed), self.assertRaises(ValueError):
                self.check()
        props = self.candidate["resources"]["sender"]["properties"]
        with patch.dict(props["configuration"], {"ingress": {"external": True}}), self.assertRaises(ValueError):
            self.check()
        with patch.dict(props["template"]["scale"], {"minReplicas": 2}), self.assertRaises(ValueError):
            self.check()

    def test_cli_reads_only_bounded_stdin_and_never_prints_private_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            checked, candidate = (Path(folder) / n for n in ("checked.json", "candidate.json"))
            checked.write_bytes(self.raw_standby)
            candidate.write_text(standby.canonical(self.candidate), encoding="utf-8")
            args = [str(checked), str(candidate), self.version]
            out, error = io.StringIO(), io.StringIO()
            params = standby.canonical({k: {"value": v} for k, v in self.params.items()}).encode()
            self.assertEqual(pairing.main(args, io.BytesIO(params), out, error), 0)
            self.assertEqual(json.loads(out.getvalue())["mode"], "bootstrap")
            self.assertFalse(error.getvalue())
            for value in (self.params["operatorKey"], self.params["guardKey"], "123456789@g.us"):
                self.assertNotIn(value, out.getvalue())
            for payload in (b"a" * 65537, params[:-1], b'{"guardKey":{},"guardKey":{}}'):
                refused, notice = io.StringIO(), io.StringIO()
                self.assertEqual(pairing.main(args, io.BytesIO(payload), refused, notice), 1)
                self.assertFalse(refused.getvalue())
                self.assertNotIn("123456789@g.us", notice.getvalue())
