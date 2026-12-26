"""Regression guard: withdrawn special-infrastructure proposal is offline only."""
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]

class WithdrawnFixture(unittest.TestCase):
    def test_workflows_cannot_sign_into_cloud_or_dispatch_native_mode(self):
        for relative in ('notice-fixture-foundation.yml', 'notice-hosted-reusable.yml'):
            with self.subTest(workflow=relative):
                source = (ROOT / '.github/workflows' / relative).read_text()
                for forbidden in ('azure/login', 'id-token:', 'secrets.', 'environment:',
                                  '  native:', '  reconcile:', 'fixture_run:',
                                  'azure_notice_reusable.py', 'notice_fixture_foundation.py | tee'):
                    self.assertNotIn(forbidden, source)
                self.assertIn('offline', source)
                self.assertIn('contents: read', source)

    def test_old_native_cli_fails_closed_before_any_operation(self):
        for script in ('notice_fixture_foundation.py', 'azure_notice_reusable.py'):
            with self.subTest(script=script):
                p = subprocess.run([sys.executable, '-B', str(ROOT / 'scripts/ci' / script)],
                                   env={}, capture_output=True, text=True, timeout=10)
                self.assertNotEqual(0, p.returncode)
                self.assertIn('fixture proposal withdrawn', p.stderr)

if __name__ == '__main__':
    unittest.main()
