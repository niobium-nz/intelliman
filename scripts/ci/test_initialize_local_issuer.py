import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / 'direct' / 'edge' / 'initialize_local_issuer.py'
SPEC = importlib.util.spec_from_file_location('initialize_local_issuer', SOURCE)
init = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(init)

class InitIssuerTests(unittest.TestCase):
    def test_distinct_prod_signers_not_replaced_or_reused_for_test(self):
        with tempfile.TemporaryDirectory() as path, patch.dict(os.environ, HOME=path, INTELLIMAN_EDGE_IDENTITY_ROOT=path):
            root = Path(path)
            old = os.umask(0o077)
            try:
                init.initialize('PROD','https://issuer.invalid/intelliman-edge-prod/')
                prod = root / 'intelliman-edge-prod'
                self.assertFalse((root / 'intelliman-edge-test').exists())
                pair = json.loads((prod/'bindings.json').read_text())
                self.assertEqual(pair['storage']['subject'],'intelliman-edge-prod/storage')
                self.assertEqual(pair['publisher']['subject'],'intelliman-edge-prod/publisher')
                self.assertNotEqual((prod/'storage.pem').read_bytes(),(prod/'publisher.pem').read_bytes())
                key = root/'.intelliman-prod-issuer'/'storage.key'
                original = key.read_bytes()
                self.assertEqual(key.stat().st_mode & 0o777,0o600)
                with self.assertRaises(ValueError): init.initialize('PROD','https://issuer.invalid/intelliman-edge-prod/')
                with self.assertRaises(ValueError): init.initialize('TEST','https://issuer.invalid/intelliman-edge-prod/')
                self.assertEqual(original,key.read_bytes())
            finally:
                os.umask(old)

if __name__ == '__main__': unittest.main()
