import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest

from check_lifecycle_receipt import PHASES, QUEUE, STORAGE, check


def receipt():
    state = {"pending": {q: dict.fromkeys(QUEUE, 0) for q in ("dispatch", "legacy")},
             "replicas": 0, "ingress": False, "trigger": False, "power": "Stopped",
             "storage": dict.fromkeys(STORAGE)}
    return {"environment": "TEST", "source_commit": "a"*40, "image_digest": "sha256:"+"b"*64,
            "routing_revision": "synthetic-test", "before": state, "after": copy.deepcopy(state),
            "phases_ms": dict.fromkeys(PHASES)}


class LifecycleReceiptTests(unittest.TestCase):
    def test_unknown_is_not_zero(self):
        test = receipt()
        test["phases_ms"].update(source=0, broker=800, accepted=1250)
        test["before"]["storage"]["blob_bytes"] = 10
        test["after"]["storage"]["blob_bytes"] = 17
        result = check(test)
        self.assertEqual(1250, result["elapsed_ms"]["source_to_accepted"])
        self.assertEqual(450, result["elapsed_ms"]["broker_to_accepted"])
        self.assertIsNone(result["waha_relative_to_replica_ready_ms"])
        self.assertEqual(7, result["retained_delta"]["blob_bytes"])
        self.assertIsNone(result["retained_delta"]["sender_share_bytes"])

    def test_preheated_worker_and_measured_zero(self):
        test = receipt()
        test["phases_ms"].update(replica_ready=0, waha_working=30, source=60, broker=80, accepted=120, recipient=120)
        self.assertEqual(0, check(test)["elapsed_ms"]["accepted_to_recipient"])

    def test_replica_readiness_readback_can_lag_waha(self):
        test = receipt()
        test["phases_ms"].update(replica_ready=50, waha_working=20, accepted=25)
        self.assertEqual(-30, check(test)["waha_relative_to_replica_ready_ms"])

    def test_bad_standby_or_queue_refused(self):
        for field, value in (("replicas", 1), ("replicas", False), ("trigger", True),
                             ("ingress", True), ("power", "Running")):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                test = receipt()
                test["after"][field] = value
                check(test)
        for queue in ("dispatch", "legacy"):
            for count in QUEUE:
                with self.subTest(queue=queue, count=count), self.assertRaises(ValueError):
                    test = receipt()
                    test["before"]["pending"][queue][count] = 1
                    check(test)

    def test_invalid_report_inputs_refused(self):
        for key, value in (("environment", "PROD"), ("source_commit", "a"*39), ("image_digest", "latest"),
                           ("routing_revision", "spaces disallowed"), ("body", "do not echo")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                test = receipt()
                test[key] = value
                check(test)
        test = receipt()
        test["phases_ms"].update(source=100, accepted=90)
        with self.assertRaises(ValueError):
            check(test)

    def test_cli_refuses_duplicate_or_oversized_receipts_without_echo(self):
        script = Path(__file__).with_name("check_lifecycle_receipt.py")
        for data in (b'{"environment":"invalid","environment":"test"}', b"x"*16385,
                     json.dumps({"unrecognized": "do not echo"}).encode()):
            result = subprocess.run([sys.executable, str(script)], input=data, capture_output=True, check=False)
            self.assertEqual(2, result.returncode)
            self.assertEqual(b"", result.stdout)
            self.assertEqual(b"Lifecycle receipt refused.\n", result.stderr)

    def test_cli_valid_receipt(self):
        script = Path(__file__).with_name("check_lifecycle_receipt.py")
        result = subprocess.run([sys.executable, str(script)], input=json.dumps(receipt()).encode(),
                                capture_output=True, check=True)
        self.assertEqual("matched-reported-values", json.loads(result.stdout)["standby_shape"])
