"""Synthetic #24/#31 recovery-control projection; no account or deployment."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import gated_dispatch_test_models as gated
import reliability_test_models as direct
import preprocessor_test_models as mixed
import catalog_test_models as models
import test_reliability_test_models as direct_tests
import test_preprocessor_test_models as mixed_tests

ACTOR = {'environment':'TEST','tenantId':'12345678-1234-4234-8123-123456789abc',
         'subjectId':'abcdef01-1234-4234-8123-123456789abc'}


class GatedDispatcherTests(unittest.TestCase):
    def setUp(self):
        self.d=direct_tests.ReliabilityTestModels(); self.d.setUp()
        self.m=mixed_tests.PreprocessorTestModels(); self.m.setUp()

    def test_default_inert_no_actor_or_new_key(self):
        for fixture,profile in ((self.d,None),(self.m,self.m.profile)):
            sender,pre=gated.parameters(fixture.binding,fixture.edge,'e'*64,fixture.keys,
                                        operator=ACTOR,profiles=profile)
            self.assertEqual(sender['parameters']['mode']['value'],'standby')
            self.assertEqual(sender['parameters']['recoveryActor'],{'value':{}})
            self.assertEqual(sender['parameters']['targetHistoryEnabled'],{'value':False})
            self.assertNotIn(ACTOR['tenantId'],json.dumps(sender))
            self.assertNotIn(ACTOR['subjectId'],json.dumps(sender))
            if pre is not None:
                self.assertFalse(pre['parameters']['enableWorker']['value'])
                self.assertNotIn('recoveryActor',pre['parameters'])

    def test_worker_is_exact_existing_projection_plus_private_actor(self):
        for fixture,profile in ((self.d,None),(self.m,self.m.profile)):
            key='fictional-provider-key' if profile else None
            s,p=gated.parameters(fixture.binding,fixture.edge,'e'*64,fixture.keys,True,ACTOR,profile,key)
            if profile:
                base,expected=mixed.parameters(fixture.binding,fixture.edge,profile,'e'*64,fixture.keys,True,key)
                self.assertEqual(p,expected)
                self.assertNotIn(ACTOR['tenantId'],json.dumps(p))
                self.assertNotIn(ACTOR['subjectId'],json.dumps(p))
            else:
                base=direct.parameters(fixture.binding,fixture.edge,'e'*64,fixture.keys,'worker')
                self.assertIsNone(p)
            self.assertEqual(s['parameters'].pop('recoveryActor'),{'value':ACTOR})
            self.assertEqual(s['parameters'].pop('targetHistoryEnabled'),{'value':False})
            self.assertEqual(s,base)
            self.assertEqual(s['parameters']['operatorKey']['value'],fixture.keys['operatorKey'])
            self.assertNotIn('fictional-provider-key',json.dumps(s))

    def test_one_target_history_switch_is_mode_gated_and_dispatcher_only(self):
        for f,profile in ((self.d,None),(self.m,self.m.profile)):
            key='fictional-provider-key' if profile else None
            off,p0=gated.parameters(f.binding,f.edge,'e'*64,f.keys,True,ACTOR,profile,key)
            on,p1=gated.parameters(f.binding,f.edge,'e'*64,f.keys,True,ACTOR,profile,key,True)
            self.assertEqual(on['parameters'].pop('targetHistoryEnabled'),{'value':True})
            self.assertEqual(off['parameters'].pop('targetHistoryEnabled'),{'value':False})
            self.assertEqual(on,off);self.assertEqual(p0,p1)
            for enabled,history in ((False,True),(True,'true'),(True,1)):
                with self.assertRaises(ValueError):
                    gated.parameters(f.binding,f.edge,'e'*64,f.keys,enabled,ACTOR,profile,key,history)

    def test_reject_missing_wrong_or_malformed_actor_for_worker(self):
        bad=(None,{},{'environment':'PROD',**{k:v for k,v in ACTOR.items() if k!='environment'}},
             {**ACTOR,'tenantId':gated.EMPTY},{**ACTOR,'subjectId':'x'*36},
             {**ACTOR,'subjectId':'f'*32},{**ACTOR,'operatorKey':'not-allowed'},
             {**ACTOR,'tenantId':1},{**ACTOR,'role':'Other'})
        for value in bad:
            for fixture,profile in ((self.d,None),(self.m,self.m.profile)):
                with self.subTest(value=value, mixed=bool(profile)),self.assertRaises(ValueError):
                    gated.parameters(fixture.binding,fixture.edge,'e'*64,fixture.keys,True,value,profile,
                                     'fictional-provider-key' if profile else None)

    def test_existing_route_and_profile_validation_remains(self):
        edge=deepcopy(self.d.edge);edge['Intelliman']['Environment']='PROD'
        with self.assertRaises(ValueError):
            gated.parameters(self.d.binding,edge,'e'*64,self.d.keys,True,ACTOR)
        profile=deepcopy(self.m.profile)
        profile['Intelliman']['Preprocessing']['Profiles']['caption']['Version']='v2'
        with self.assertRaises(ValueError):
            gated.parameters(self.m.binding,self.m.edge,'e'*64,self.m.keys,True,ACTOR,profile,'fictional-provider-key')

    def test_source_mode_uses_same_consuming_switch_without_broadening_models(self):
        source=(models.ROOT/'CatalogWorkerProd.bicep').read_text()
        for base in (direct.model(source),mixed.sender_model(source)):
            output=gated.gate_model(base)
            self.assertIn("param recoveryActor object = {}",output)
            self.assertIn("var recoveryControlEnv = consuming ? [",output)
            self.assertIn("param targetHistoryEnabled bool = false",output)
            self.assertIn("var targetHistoryActive = consuming && targetHistoryEnabled",output)
            self.assertEqual(output.count("value: targetHistoryActive ? 'true' : 'false'"),2)
            self.assertIn("Intelliman__Relay__HistoryRecovery__TargetEnabled",output)
            self.assertIn("INTELLIMAN_TARGET_HISTORY_ENABLED",output)
            self.assertNotIn("TargetHistoryEnabled",base)
            self.assertIn("...recoveryControlEnv",output)
            self.assertIn("mode: consuming ? 'consume' : 'standby'",output)
            self.assertIn("recoveryEnabled: consuming",output)
            self.assertNotIn('recoveryControlEnv',base)
            self.assertIn("(recoveryActor.?environment ?? '') == 'TEST'",output)
            self.assertIn("secretRef: 'operator-key'",output)
            self.assertIn("secretRef: 'recovery-operator-tenant'",output)
            self.assertIn("secretRef: 'recovery-operator-subject'",output)
        self.assertNotIn('RecoveryControl',source)

    def test_cli_rejects_worker_without_actor_and_never_prints_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); fixture=self.d
            for name,value in [('binding',fixture.binding),('edge',fixture.edge),('keys',fixture.keys),('actor',ACTOR)]:
                (root/name).write_text(json.dumps(value))
            def invoke(output,*flags):
                return subprocess.run([sys.executable,'-B',str(Path(gated.__file__).resolve()),'parameters',
                    str(root/'binding'),str(root/'edge'),'--digest','e'*64,'--keys',str(root/'keys'),
                    '--output',str(root/output),*flags],capture_output=True,text=True)
            refused=invoke('bad','--enable-worker')
            self.assertEqual(refused.returncode,2);self.assertFalse((root/'bad').exists())
            history_closed=invoke('history-closed','--target-history','--operator-metadata',str(root/'actor'))
            self.assertEqual(history_closed.returncode,2);self.assertFalse((root/'history-closed').exists())
            saved=invoke('ok','--enable-worker','--target-history','--operator-metadata',str(root/'actor'))
            self.assertEqual(saved.returncode,0)
            self.assertNotIn(ACTOR['tenantId'],saved.stdout+saved.stderr)
            self.assertNotIn(ACTOR['subjectId'],saved.stdout+saved.stderr)
            self.assertEqual((root/'ok').stat().st_mode & 0o777,0o700)
            path=root/'ok/dispatcher.parameters.json'
            self.assertEqual(path.stat().st_mode & 0o777,0o600)
            self.assertEqual(json.loads(path.read_bytes())['parameters']['recoveryActor']['value'],ACTOR)
            self.assertTrue(json.loads(path.read_bytes())['parameters']['targetHistoryEnabled']['value'])


if __name__=='__main__': unittest.main()
