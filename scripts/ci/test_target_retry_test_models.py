"""Exact common optional target-retry CLI across all standard TEST worker projections."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import test_reliability_test_models as direct_test
import test_preprocessor_test_models as mixed_test
import test_gated_dispatch_test_models as gated_test
import reliability_test_models as direct
import preprocessor_test_models as mixed
import gated_dispatch_test_models as gated
import session_notice_test_models as notice


class TargetRetryProjectionTests(unittest.TestCase):
    def test_cli_all_six_dispatcher_paths_only(self):
        names = [item[0] for item in direct.TARGET_RETRY]
        retry = ['--target-max-attempts','2','--target-initial-backoff-seconds','9','--target-max-backoff-seconds','18']
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for mod, use_mixed in ((direct,False),(mixed,True),(gated,False),(gated,True),(notice,False),(notice,True)):
                with self.subTest(module=mod.__name__, mixed=use_mixed):
                    folder = root / (mod.__name__ + str(use_mixed)); folder.mkdir()
                    fixture = mixed_test.PreprocessorTestModels() if use_mixed else direct_test.ReliabilityTestModels()
                    fixture.setUp()
                    for field,value in [('binding',fixture.binding),('edge',fixture.edge),('keys',fixture.keys),
                                        ('operator',gated_test.ACTOR),('provider',{'providerKey':'fictional-provider-key'})]:
                        (folder/field).write_text(json.dumps(value))
                    common = [sys.executable,'-B',str(Path(mod.__file__).resolve()),'parameters',str(folder/'binding'),str(folder/'edge')]
                    if use_mixed:
                        (folder/'profiles').write_text(json.dumps(fixture.profile))
                        common += [str(folder/'profiles')] if mod is mixed else ['--private-profiles',str(folder/'profiles')]
                        common += ['--provider-key-file',str(folder/'provider')]
                    common += ['--digest','e'*64,'--keys',str(folder/'keys')]
                    if mod in (gated,notice): common += ['--operator-metadata',str(folder/'operator')]
                    mode = ['--mode','worker'] if mod is direct else ['--enable-worker']
                    def invoke(label,*flags):
                        output = folder/label
                        process = subprocess.run(common + ['--output',str(output)] + list(flags),capture_output=True,text=True)
                        return process,output
                    def load(path):
                        return json.loads((path if mod is direct else path/'dispatcher.parameters.json').read_bytes())['parameters']
                    baseline,path = invoke('default',*mode)
                    self.assertEqual(baseline.returncode,0,baseline.stderr)
                    baseline_values = load(path)
                    self.assertFalse(set(names) & baseline_values.keys())
                    custom,path = invoke('custom',*mode,*retry)
                    self.assertEqual(custom.returncode,0,custom.stderr)
                    selected = load(path)
                    self.assertEqual([selected.pop(name)['value'] for name in names],[2,9,18])
                    self.assertEqual(selected,baseline_values)
                    if use_mixed:
                        pa = json.loads((path/'preprocessor.parameters.json').read_bytes())
                        pb = json.loads((folder/'default'/'preprocessor.parameters.json').read_bytes())
                        self.assertEqual(pa,pb)
                        self.assertFalse(set(names)&pa['parameters'].keys())
                    if mod is notice:
                        self.assertEqual((path/'edge-settings.json').read_bytes(),(folder/'default'/'edge-settings.json').read_bytes())
                    standby,path = invoke('standby')
                    self.assertEqual(standby.returncode,0,standby.stderr)
                    self.assertFalse(set(names) & load(path).keys())
                    for label,flags in [('disabled',retry),('invalid',mode+['--target-max-attempts','11']),
                                         ('bad-pair',mode+['--target-initial-backoff-seconds','30','--target-max-backoff-seconds','29'])]:
                        failed,path=invoke(label,*flags)
                        self.assertEqual(failed.returncode,2)
                        self.assertFalse(path.exists())


if __name__ == '__main__': unittest.main()
