import unittest
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'direct' / 'edge'))
from datetime import timedelta
from edge_control_host import tick
from edge_control import make_request
from test_edge_control import Memory, NOW, SOURCE, health


class TickTests(unittest.TestCase):
    def test_no_current_or_expired_request_does_not_observe(self):
        calls=[]
        observe=lambda stage: calls.append(stage)
        store=Memory("TEST")
        self.assertEqual("no-request",tick(store,"TEST",lambda:NOW,observe))
        store.publish(make_request("TEST","1",SOURCE,NOW),NOW)
        self.assertEqual("expired",tick(store,"TEST",lambda:NOW+timedelta(minutes=16),observe))
        self.assertEqual([],calls)

    def test_real_tick_kernel_only_receipt_once_and_verify_on_restart(self):
        store=Memory("TEST")
        req=store.publish(make_request("TEST","1",SOURCE,NOW),NOW)
        calls=[]
        def observe(stage):
            calls.append(stage)
            return health(stage)
        self.assertEqual("receipt-verified",tick(store,"TEST",lambda:NOW,observe))
        self.assertEqual(["TEST"],calls)
        self.assertEqual("already-verified",tick(store,"TEST",lambda:NOW,observe))
        self.assertEqual(["TEST"],calls)
        self.assertIsNotNone(store.get_receipt(req))

    def test_controller_custody_proof_is_required_before_a_new_receipt_and_not_repeated(self):
        store=Memory("TEST")
        req=store.publish(make_request("TEST","1",SOURCE,NOW),NOW)
        def invalid():
            raise ValueError("manifest not confirmed")
        with self.assertRaises(ValueError):
            tick(store,"TEST",lambda:NOW,health,invalid)
        self.assertIsNone(store.get_receipt(req))
        calls=[]
        def custody():
            calls.append(True)
            return {"source":"b"*40,"manifestSha256":"c"*64,"filesVerified":21}
        self.assertEqual("receipt-verified",tick(store,"TEST",lambda:NOW,health,custody))
        self.assertEqual([True],calls)
        self.assertEqual("already-verified",tick(store,"TEST",lambda:NOW,health,invalid))
        self.assertEqual([True],calls)

    def test_replaced_request_during_observation_does_not_write_old_receipt(self):
        store=Memory("TEST")
        req=store.publish(make_request("TEST","1",SOURCE,NOW),NOW)
        def observe(stage):
            # Simulate privileged owner publishing over an expired old pointer.
            later=NOW+timedelta(minutes=16)
            store.publish(make_request("TEST","2",SOURCE,later),later)
            return health(stage)
        with self.assertRaises(ValueError):
            tick(store,"TEST",lambda:NOW,observe)
        self.assertIsNone(store.get_receipt(req))


if __name__=="__main__":
    unittest.main()
