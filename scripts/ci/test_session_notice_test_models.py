"""Fictional TEST session notices, no provider, account, queue or cloud calls."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import session_notice_test_models as notice
import test_reliability_test_models as direct_tests
import test_preprocessor_test_models as mixed_tests
import test_gated_dispatch_test_models as gate_tests

CONFIG={'environment':'TEST','from':'sender@example.invalid','to':'recipient@example.invalid',
        'resendApiKey':'fictional-resend-key',
        'maintenance':{'revision':'cadence-1','anchorUtc':'2027-01-01T00:00:00Z','intervalDays':30}}

class NoticeProjectionTests(unittest.TestCase):
    def setUp(self):
        self.d=direct_tests.ReliabilityTestModels();self.d.setUp()
        self.m=mixed_tests.PreprocessorTestModels();self.m.setUp()
        for f in (self.d,self.m):
            wa=f.edge['Intelliman']['Watchers']['WhatsApp']
            wa['Sources']['inbox']['AccountAlias']='reader-one'
            wa['Runtime']={'AccountAlias':'reader-one','AccountFingerprint':'f'*64}

    def params(self,fixture=None,edge=None,enabled=True,config=CONFIG,actor=gate_tests.ACTOR,target_history=False):
        fixture=fixture or self.d
        profile=fixture.profile if fixture is self.m else None
        return notice.parameters(fixture.binding,fixture.edge if edge is None else edge,'e'*64,fixture.keys,
                                 enabled,actor,profile,'fictional-ai-key' if profile else None,config,target_history)

    def test_default_unchanged_and_no_credentials(self):
        for f in (self.d,self.m):
            for enabled in (False,True):
                sender,pre,edge=self.params(f,enabled=enabled,config=None)
                self.assertEqual(sender['parameters']['noticeProjection']['value'],{})
                self.assertEqual(edge,f.edge)
                self.assertNotIn('SessionNotices',json.dumps(edge))
                if pre:self.assertNotIn('noticeProjection',pre['parameters'])
        with self.assertRaises(ValueError):self.params(enabled=False)
        with self.assertRaises(ValueError):self.params(actor=None)

    def test_same_target_history_switch_with_or_without_notices(self):
        for f in (self.d,self.m):
            for config in (None,CONFIG):
                off,pre_off,edge_off=self.params(f,config=config)
                on,pre_on,edge_on=self.params(f,config=config,target_history=True)
                self.assertEqual(off['parameters'].pop('targetHistoryEnabled'),{'value':False})
                self.assertEqual(on['parameters'].pop('targetHistoryEnabled'),{'value':True})
                self.assertEqual(off,on);self.assertEqual(pre_off,pre_on);self.assertEqual(edge_off,edge_on)
        with self.assertRaises(ValueError):self.params(enabled=False,config=None,target_history=True)

    def test_notice_sender_only_mail_and_identity_from_same_gate(self):
        for f in (self.d,self.m):
            original=deepcopy(f.edge)
            sender,pre,edge=self.params(f)
            self.assertEqual(f.edge,original)
            p=sender['parameters']['noticeProjection']['value']
            self.assertEqual(p['readerAccounts'],[{'alias':'reader-one','sources':['1-inbox']}])
            self.assertEqual(p['from'],CONFIG['from'])
            self.assertEqual(p['to'],CONFIG['to'])
            self.assertEqual(p['resendApiKey'],CONFIG['resendApiKey'])
            self.assertEqual(p['maintenance'],CONFIG['maintenance'])
            self.assertNotIn('@g.us',json.dumps(p));self.assertNotIn('f'*64,json.dumps(p))
            r=edge['Intelliman']['Relay']
            self.assertEqual(r['RecoveryControl'],{'Enabled':False,'OperatorTenantId':gate_tests.ACTOR['tenantId'],
                                                   'OperatorSubjectId':gate_tests.ACTOR['subjectId']})
            self.assertEqual(r['SessionNotices'],{'Enabled':True,'Maintenance':{
                'Revision':'cadence-1','AnchorUtc':'2027-01-01T00:00:00Z','IntervalDays':30}})
            self.assertEqual(edge['Intelliman']['Watchers'],original['Intelliman']['Watchers'])
            self.assertEqual(edge['Intelliman']['Routes'],original['Intelliman']['Routes'])
            for value in (CONFIG['from'],CONFIG['to'],CONFIG['resendApiKey']):
                self.assertNotIn(value,json.dumps(edge))
                if pre:self.assertNotIn(value,json.dumps(pre))

    def test_multiple_reader_source_accounts_and_legacy_fallback(self):
        edge=deepcopy(self.d.edge)
        wa=edge['Intelliman']['Watchers']['WhatsApp']
        wa['AccountAlias']='reader-legacy'
        wa['Sources']['second']={'GroupId':'987@g.us'}
        wa['Sources']['third']={'GroupId':'654@g.us','AccountAlias':'reader-one'}
        routes=edge['Intelliman']['Routes']['WhatsApp']
        routes['another']={'SourceId':'second','Destinations':['north']}
        routes['third']={'SourceId':'third','Destinations':['south']}
        sender,_,projected=self.params(edge=edge)
        p=sender['parameters']['noticeProjection']['value']
        self.assertEqual(p['readerAccounts'],[{'alias':'reader-one','sources':['1-inbox','1-third']},
            {'alias':'reader-legacy','sources':['1-second']}])
        self.assertEqual(projected['Intelliman']['Watchers']['WhatsApp']['Runtime'],wa['Runtime'])
        # A legacy-only single current reader is valid.
        edge=deepcopy(self.d.edge);wa=edge['Intelliman']['Watchers']['WhatsApp']
        wa['AccountAlias']='reader-legacy';wa['Sources']['inbox'].pop('AccountAlias');wa.pop('Runtime')
        self.assertEqual(self.params(edge=edge)[0]['parameters']['noticeProjection']['value']['readerAccounts'],
                         [{'alias':'reader-legacy','sources':['1-inbox']}])

    def test_facebook_only_has_no_phantom_reader_or_edge_notice(self):
        for f in (self.d,self.m):
            edge=deepcopy(f.edge);root=edge['Intelliman']
            root['Watchers'].pop('WhatsApp');root['Routes'].pop('WhatsApp')
            sender,pre,source=self.params(f,edge=edge)
            self.assertEqual(sender['parameters']['noticeProjection']['value']['readerAccounts'],[])
            self.assertEqual(source,edge)
            self.assertNotIn('SessionNotices',json.dumps(source))
            if pre:self.assertNotIn(CONFIG['resendApiKey'],json.dumps(pre))

    def test_wrong_scope_or_duplicate_reader_group_and_bad_metadata_reject(self):
        for modify in (
            lambda w:w['Sources']['inbox'].pop('AccountAlias'),
            lambda w:w['Sources']['inbox'].update(AccountAlias='bad__path'),
            lambda w:w['Runtime'].update(AccountAlias='wrong'),
            lambda w:w['Runtime'].update(AccountFingerprint='not-fingerprint'),
            lambda w:w['Sources']['inbox'].update(GroupId='not-group'),
            lambda w:w.update(AccountAlias='invalid!'),
        ):
            edge=deepcopy(self.d.edge);modify(edge['Intelliman']['Watchers']['WhatsApp'])
            with self.assertRaises(ValueError):self.params(edge=edge)
        edge=deepcopy(self.d.edge);root=edge['Intelliman']
        root['Watchers']['WhatsApp']['Sources']['again']={'GroupId':'789@g.us','AccountAlias':'reader-one'}
        root['Routes']['WhatsApp']['again']={'SourceId':'again','Destinations':['north']}
        with self.assertRaises(ValueError):self.params(edge=edge)
        edge=deepcopy(self.d.edge);edge['Intelliman']['Relay']['SessionNotices']={'Enabled':True,'ResendApiKey':'unused'}
        with self.assertRaises(ValueError):self.params(edge=edge)

    def test_notice_addresses_credentials_and_maintenance_are_explicit(self):
        for config in ({**CONFIG,'environment':'PROD'},{**CONFIG,'to':'Name <x@example.invalid>'},
                       {**CONFIG,'from':'x@example.invalid,y@example.invalid'},{**CONFIG,'resendApiKey':' '},
                       {**CONFIG,'resendApiKey':self.d.keys['operatorKey']},
                       {**CONFIG,'resendApiKey':'fictional-ai-key'}):
            with self.assertRaises(ValueError):
                self.params(self.m if config['resendApiKey']=='fictional-ai-key' else self.d,config=config)
        for changes in ({'anchorUtc':'2027-01-01T00:00:00+13:00'},{'intervalDays':0},{'intervalDays':True},
                        {'intervalDays':366},{'revision':'bad__key'},{'anchorUtc':'invalid'},
                        {'anchorUtc':'0001-01-01T00:00:00Z'}):
            with self.assertRaises(ValueError):self.params(config={**CONFIG,'maintenance':{**CONFIG['maintenance'],**changes}})
        no_schedule={k:v for k,v in CONFIG.items() if k!='maintenance'}
        self.assertEqual(self.params(config=no_schedule)[2]['Intelliman']['Relay']['SessionNotices'],{'Enabled':True})

    def test_cli_private_files_never_echo_mail_or_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);f=self.d
            for name,data in [('binding',f.binding),('edge',f.edge),('keys',f.keys),
                              ('actor',gate_tests.ACTOR),('notice',CONFIG)]:
                (root/name).write_text(json.dumps(data))
            proc=subprocess.run([sys.executable,'-B',str(Path(notice.__file__).resolve()),'parameters',
                str(root/'binding'),str(root/'edge'),'--digest','e'*64,'--keys',str(root/'keys'),
                '--operator-metadata',str(root/'actor'),'--private-notice',str(root/'notice'),
                '--enable-worker','--target-history','--output',str(root/'out')],capture_output=True,text=True)
            self.assertEqual(proc.returncode,0,proc.stderr)
            self.assertTrue(json.loads((root/'out/dispatcher.parameters.json').read_bytes())['parameters']['targetHistoryEnabled']['value'])
            self.assertEqual((root/'out').stat().st_mode&0o777,0o700)
            for p in (root/'out').iterdir(): self.assertEqual(p.stat().st_mode&0o777,0o600)
            for v in (CONFIG['from'],CONFIG['to'],CONFIG['resendApiKey']):
                self.assertNotIn(v,proc.stdout+proc.stderr)
                self.assertNotIn(v,(root/'out/edge-settings.json').read_text())

if __name__=='__main__':unittest.main()
