"""The generated TEST-only sender variant is exercised without an account."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import time
import unittest

from azure_page_trial import ANCHOR, parse, worker_model


class SinglePhotoTrial(unittest.TestCase):
    def setUp(self):
        self.now = int(time.time())
        self.payload = {"selection": "a"*64, "caption": hashlib.sha256(b"original caption").hexdigest(),
                        "photo": hashlib.sha256(b"\xff\xd8\xff\x01").hexdigest(), "expires": self.now + 600}

    def test_only_exact_trial_accepted_and_expired_trial_can_be_removed(self):
        def apply(raw, operation="enable-worker-mode", aliases=("only",)):
            return parse(raw, operation, aliases, now=lambda: self.now)
        self.assertIsNone(apply(""))
        self.assertEqual(apply(json.dumps(self.payload)).selection, "a"*64)
        data = self.payload
        for bad in (data | {"expires": data["expires"]+1200}, data | {"expires": self.now-1},
                    data | {"expires": True}, data | {"caption": "\";"}, data | {"other": "ignored"}):
            with self.assertRaises(ValueError):
                apply(json.dumps(bad))
        with self.assertRaises(ValueError):
            apply(json.dumps(data)[:-1]+',"caption":"anything"}')
        with self.assertRaises(ValueError):
            apply(json.dumps(data), "open-operator-mode")
        with self.assertRaises(ValueError):
            apply(json.dumps(data), aliases=("only", "extra"))
        self.assertIsNotNone(apply(json.dumps(data | {"expires": self.now-1}), "disable-worker-mode"))

    def test_exact_guard_changes_only_one_call_site(self):
        trial = parse(json.dumps(self.payload), "enable-worker-mode", ("only",))
        for script in ("missing", ANCHOR + ANCHOR):
            with self.assertRaises(ValueError):
                worker_model({"script": script}, trial)
        base = {"image": "unchanged", "script": ANCHOR}
        self.assertIs(worker_model(base, None), base)
        new = worker_model(base, trial)
        self.assertEqual(new["image"], base["image"])
        self.assertIn(ANCHOR, new["script"])
        self.assertEqual(base["script"], ANCHOR)

    def test_real_guard_only_attempts_once_after_lost_response_and_new_instance(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "The CI-pinned Node runtime is required.")
        test = Path(__file__).resolve().parents[1] / "direct" / "page-trial-guard-fixture.cjs"
        guard = test.with_name("guard.cjs").read_text()
        inputs = json.dumps(dict(valid=worker_model({"script": guard}, parse(json.dumps(self.payload),
                      "enable-worker-mode", ("only",)))["script"],
                      expired=worker_model({"script": guard}, parse(json.dumps(self.payload | {"expires": self.now-2}),
                      "disable-worker-mode", ("only",)))["script"]))
        run = subprocess.run([node, str(test)], input=inputs, text=True, capture_output=True, timeout=40)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.strip(), "One exact TEST photo attempt survived a lost response and restart.")
