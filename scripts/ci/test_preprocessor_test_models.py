"""Fictional no-account/no-provider-call #26 projection fixtures."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import subprocess
import sys
import unittest

import catalog_test_models as smoke
import catalog_worker_inputs as catalog
import preprocessor_host_model as common
import preprocessor_test_models as pre
import reliability_test_models as direct


class PreprocessorTestModels(unittest.TestCase):
    def setUp(self):
        self.binding = {'environment': 'TEST', 'accountAlias': 'sender-fixture',
                        'slot': 'im-'+'a'*32, 'accountFingerprint': 'b'*64,
                        'destinationGroups': {'north': '123@g.us', 'south': '456@g.us'}}
        self.keys = {'guardKey': 'c'*64, 'operatorKey': 'd'*64}
        self.edge = {'Intelliman': {'Environment': 'TEST', 'Role': 'Edge', 'PipelineMode': 'Direct',
            'RoutingRevision': 'r-fixture', 'Relay': {'Enabled': True, 'PublicationOutbox': {'Enabled': True},
                'PreprocessSource': {'Enabled': True}},
            'Storage': {'ApplicationState': 'https://intellimanstdtest.table.core.windows.net',
                        'Media': 'https://intellimanstdtest.blob.core.windows.net'},
            'Dapr': {'PubSubName': 'intelliman-edge-queues'},
            'Watchers': {'WhatsApp': {'Enabled': True, 'Sources': {'inbox': {'GroupId': '789@g.us'}}},
                         'FacebookPage': {'Enabled': True, 'Sources': {'page': {'PageId': '999'}}}},
            'Routes': {'WhatsApp': {'legacy': {'SourceId': 'inbox', 'Destinations': ['south', 'north']}},
                       'FacebookPage': {'rewrite': {'SourceId': 'page', 'NextHop': {'Kind': 'Queue', 'Queue': pre.QUEUE},
                          'Preprocess': {'ProfileId': 'caption', 'ProfileVersion': 'v1',
                            'Destinations': [{'AccountAlias': 'sender-fixture', 'GroupAlias': 'north'},
                                             {'AccountAlias': 'sender-fixture', 'GroupAlias': 'south'}]}}}}}}
        self.profile = {'Intelliman': {'Environment': 'TEST', 'Role': 'Preprocessor', 'PipelineMode': 'Direct',
            'Preprocessing': {'Provider': 'OpenAI', 'Endpoint': 'https://provider.example.invalid/v1/',
                'Model': 'fixture-model', 'Profiles': {'caption': {'Version': 'v1', 'Instructions': 'fictional rewrite instruction',
                    'MaximumTextLength': 800, 'RequiredVerbatim': ['fixture literal']}}}}}

    def params(self, edge=None, profile=None, binding=None, enabled=False, key=None, keys=None):
        return pre.parameters(self.binding if binding is None else binding, self.edge if edge is None else edge,
                              self.profile if profile is None else profile, 'e'*64,
                              self.keys if keys is None else keys, enabled, key)

    def test_one_canonical_snapshot_preserves_queue_and_direct_shape_order_without_group_ids(self):
        original = deepcopy(self.edge)
        sender, worker = (p['parameters'] for p in self.params())
        self.assertEqual(self.edge, original)
        self.assertEqual(sender['routeProjection'], worker['routeProjection'])
        self.assertEqual(sender['configurationVersion']['value'], 'r-fixture')
        self.assertEqual(sender['configurationVersion'], worker['configurationVersion'])
        self.assertEqual(sender['mode']['value'], 'standby')
        self.assertFalse(worker['enableWorker']['value'])
        self.assertTrue(worker['provision']['value'])
        self.assertEqual(worker['providerKey']['value'], '')
        self.assertTrue(all(worker[k]['value']==v for k,v in pre.legacy_test_context().items()))
        route = sender['routeProjection']['value']
        self.assertEqual(route['routingRevision'], 'r-fixture')
        self.assertEqual(route['routes'], [
            {'kind': 'WhatsApp', 'routeId': 'legacy', 'sourceId': 'inbox', 'explicit': False,
             'scoped': False, 'targets': [{'groupAlias': 'south','accountAlias': ''},{'groupAlias':'north','accountAlias':''}],
             'queue': False, 'profileId': '', 'profileVersion':''},
            {'kind': 'FacebookPage', 'routeId':'rewrite', 'sourceId':'page','explicit':True,
             'scoped':True,'targets':[{'groupAlias':'north','accountAlias':'sender-fixture'},
                                    {'groupAlias':'south','accountAlias':'sender-fixture'}],
             'queue':True,'profileId':'caption','profileVersion':'v1'}])
        self.assertNotIn('@g.us', json.dumps(worker))
        self.assertNotIn('PageId', json.dumps(worker))
        self.assertNotIn(self.binding['accountFingerprint'], json.dumps(worker))
        self.assertNotIn(self.keys['guardKey'], json.dumps(worker))
        self.assertNotIn('fictional rewrite instruction',json.dumps(sender))
        self.assertNotIn('provider.example.invalid',json.dumps(sender))
        self.assertNotIn('profileProjection',sender)
        self.assertNotIn('fixture-model',json.dumps(sender))
        self.assertEqual(worker['profileProjection']['value']['profiles'][0],
            {'id':'caption','version':'v1','instructions':'fictional rewrite instruction',
             'maximumTextLength':800,'requiredVerbatim':['fixture literal']})

    def test_effective_aliases_are_derived_from_exact_route_targets(self):
        binding=deepcopy(self.binding)
        binding['destinationGroups']['unused']='999@g.us'
        sender,worker=(p['parameters'] for p in self.params(binding=binding))
        self.assertEqual(sender['binding']['value']['destinationGroups'],self.binding['destinationGroups'])
        refs=catalog.references(sender['binding']['value'],sender['configurationVersion']['value'],'TEST')
        self.assertEqual(refs['destinationAliases'],['north','south'])
        self.assertEqual(refs['senderAccountAlias'],'sender-fixture')
        self.assertEqual(refs['routingRevision'],'r-fixture')
        self.assertNotIn('unused',json.dumps(worker))
        self.assertIn('unused',binding['destinationGroups'])

    def test_explicit_worker_only_and_provider_key_only_on_preprocessor(self):
        with self.assertRaises(ValueError):self.params(enabled=True)
        with self.assertRaises(ValueError):self.params(enabled=True,key=self.keys['guardKey'])
        with self.assertRaises(ValueError):self.params(enabled=True,key='   ')
        key='fictional-provider-key-does-not-work'
        sender, worker=(p['parameters'] for p in self.params(enabled=True,key=key))
        self.assertEqual(sender['mode']['value'],'worker')
        self.assertTrue(worker['enableWorker']['value'])
        self.assertEqual(worker['providerKey']['value'],key)
        self.assertNotIn(key,json.dumps(sender))
        self.assertEqual(self.params(key=key)[1]['parameters']['providerKey']['value'],'')

    def test_shared_host_context_uses_explicit_distinct_names_in_both_hosted_scopes(self):
        # Names are supplied, not derived from or required to contain the
        # environment label. This validates shape/independence, not live
        # resource ownership or permission; protected plan verifies that.
        qa={'deploymentLocation':'westus2','preprocessorAppName':'fixture-processor',
            'hostingEnvironmentName':'fixture-host','edgeStorageIdentityName':'fixture-edge-store',
            'edgePublisherIdentityName':'fixture-edge-bus-id','dispatcherIdentityName':'fixture-dispatcher',
            'preprocessorIdentityName':'fixture-processor-id','storageAccountName':'fixturestore',
            'serviceBusNamespaceName':'fixture-namespace','edgePublisherAppName':'fixture-source',
            'edgePublisherComponentName':'fixture-source-queues'}
        prod={k:v.replace('fixture','sample') for k,v in qa.items()}
        for stage,names in (('TEST',qa),('PROD',prod)):
            self.assertEqual(common.host_context(stage,names), {'deploymentStage':stage,**names})
            for bad in (
                {**names,'preprocessorIdentityName':names['dispatcherIdentityName']},
                {**names,'edgePublisherIdentityName':names['edgeStorageIdentityName']},
                {**names,'edgePublisherAppName':names['preprocessorAppName']},
                {**names,'edgePublisherComponentName':names['preprocessorAppName']+'-bus'},
                {**names,'storageAccountName':'invalid/other'},
                {**names,'extraCredentials':'never'},
                {k:v for k,v in names.items() if k!='hostingEnvironmentName'}
            ):
                with self.subTest(stage=stage),self.assertRaises(ValueError):
                    common.host_context(stage,bad)
        with self.assertRaises(ValueError):common.host_context('LOCAL',qa)

    def test_reject_wrong_stage_role_binding_or_non_durable_source(self):
        for path,value in [(('Environment',),'PROD'),(('Role',),'Dispatcher'),(('PipelineMode',),'Other'),
            (('Relay','PublicationOutbox','Enabled'),False),(('Relay','PreprocessSource','Enabled'),False),
            (('Dapr','PubSubName'),pre.PREPROCESS_BUS),(('Storage','Media'),'https://intellimanstdprod.blob.core.windows.net')]:
            edge=deepcopy(self.edge);cursor=edge['Intelliman']
            for part in path[:-1]:cursor=cursor[part]
            cursor[path[-1]]=value
            with self.subTest(path=path), self.assertRaises(ValueError):self.params(edge=edge)
        for binding in [{**self.binding,'environment':'PROD'},{**self.binding,'accountAlias':'different'},
                        {**self.binding,'destinationGroups':{'north':'123@g.us'}}]:
            with self.assertRaises(ValueError):self.params(binding=binding)

    def test_no_worker_projection_with_absent_blank_or_unbounded_revision(self):
        for revision in (None, '', '   ', ' r-fixture', 'r-fixture ', 'x'*129):
            edge=deepcopy(self.edge)
            if revision is None:
                edge['Intelliman'].pop('RoutingRevision')
            else:
                edge['Intelliman']['RoutingRevision']=revision
            for enabled in (False,True):
                with self.subTest(revision=revision, enabled=enabled), self.assertRaises(ValueError):
                    self.params(edge=edge,enabled=enabled,key='fictional-provider-key')

    def test_reject_ambiguous_queue_next_hop_or_profile_version_and_wrong_target(self):
        for change in [
            lambda r:r['NextHop'].update(Queue='dispatchpostcommand'),
            lambda r:r['NextHop'].update(Destinations=['north']),
            lambda r:r.update(Destinations=['north']),
            lambda r:r['Preprocess'].pop('ProfileVersion'),
            lambda r:r['Preprocess'].update(ProfileVersion='v2'),
            lambda r:r['Preprocess'].update(Other='x'),
            lambda r:r['Preprocess'].update(Destinations=['north',{'AccountAlias':'sender-fixture','GroupAlias':'south'}]),
            lambda r:r['Preprocess'].update(Destinations=['north','north']),
            lambda r:r['Preprocess'].update(Destinations=[{'AccountAlias':'foreign','GroupAlias':'north'}]),
            lambda r:r['Preprocess'].update(Destinations=['unknown']),
            lambda r:r.update(NextHop={'Kind':'Destination','Destinations':['north']}),
        ]:
            edge=deepcopy(self.edge)
            change(edge['Intelliman']['Routes']['FacebookPage']['rewrite'])
            with self.assertRaises((ValueError,KeyError)):self.params(edge=edge)

    def test_reject_wrong_profile_role_endpoint_model_injection_and_bad_literals(self):
        for change in [
            lambda p:p.update(Role='Edge'),lambda p:p.update(Environment='PROD'),
            lambda p:p.update(Routes={'fiction':{}}),lambda p:p.update(OPENAI_API_KEY='not-allowed'),
            lambda p:p['Preprocessing'].update(Provider='Other'),
            lambda p:p['Preprocessing'].update(Endpoint='http://provider.invalid'),
            lambda p:p['Preprocessing'].update(Endpoint='https://127.0.0.1/'),
            lambda p:p['Preprocessing'].update(Endpoint='https://me:bad@provider.invalid'),
            lambda p:p['Preprocessing'].update(Endpoint='https://provider.invalid/?hidden=key'),
            lambda p:p['Preprocessing'].update(Model=''),
            lambda p:p['Preprocessing']['Profiles']['caption'].update(Version='v2'),
            lambda p:p['Preprocessing']['Profiles']['caption'].update(MaximumTextLength=True),
            lambda p:p['Preprocessing']['Profiles']['caption'].update(RequiredVerbatim=['one','one']),
            lambda p:p['Preprocessing']['Profiles']['caption'].update(Instructions=' '),
        ]:
            profile=deepcopy(self.profile);change(profile['Intelliman'])
            with self.assertRaises((ValueError,KeyError)):self.params(profile=profile)

    def test_scalar_eventual_destinations_preserve_shape_and_legacy_direct_is_unchanged(self):
        edge=deepcopy(self.edge)
        rewrite=edge['Intelliman']['Routes']['FacebookPage']['rewrite']
        rewrite['Preprocess']['Destinations']=['south','north']
        sender,worker=self.params(edge=edge)
        route=sender['parameters']['routeProjection']['value']['routes'][1]
        self.assertTrue(route['queue']);self.assertFalse(route['scoped'])
        self.assertEqual([x['groupAlias'] for x in route['targets']],['south','north'])
        self.assertEqual(sender['parameters']['routeProjection'],worker['parameters']['routeProjection'])
        # Normal #23 direct-only helper must still reject an AI queue route.
        with self.assertRaises(ValueError):
            direct.parameters(self.binding,self.edge,'e'*64,self.keys)
        rewrite.pop('Preprocess')
        rewrite['NextHop']={'Kind':'Destination','Destinations':['south','north']}
        ordinary=direct.parameters(self.binding,edge,'e'*64,self.keys)['parameters']
        self.assertNotIn('queue',ordinary['routeProjection']['value']['routes'][1])
        self.assertEqual(ordinary['mode']['value'],'standby')

    def test_actual_offline_cli_writes_only_private_role_specific_files_and_derived_references(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            for name,data in [('binding.json',self.binding),('edge.json',self.edge),
                ('profiles.json',self.profile),('keys.json',self.keys),('provider.json',{'providerKey':'fictional-provider-key'})]:
                catalog.create(root/name,data)
            command=[sys.executable,'-B',str(Path(pre.__file__)),'parameters',str(root/'binding.json'),
                str(root/'edge.json'),str(root/'profiles.json'),'--digest','e'*64,'--keys',str(root/'keys.json'),
                '--provider-key-file',str(root/'provider.json'),'--output',str(root/'out')]
            run=subprocess.run(command,capture_output=True,text=True,check=True)
            self.assertNotIn('fictional-provider-key',run.stdout+run.stderr)
            self.assertNotIn('fixture-model',run.stdout+run.stderr)
            out=root/'out'
            self.assertEqual(out.stat().st_mode&0o777,0o700)
            self.assertEqual({p.name for p in out.iterdir()},{'dispatcher.parameters.json','preprocessor.parameters.json','edge-references.json'})
            self.assertTrue(all(p.stat().st_mode&0o777==0o600 for p in out.iterdir()))
            self.assertEqual(json.loads((out/'edge-references.json').read_text()),
                {'routingRevision':'r-fixture','senderAccountAlias':'sender-fixture','destinationAliases':['north','south']})
            self.assertNotIn('fictional-provider-key',(out/'dispatcher.parameters.json').read_text())
            self.assertNotIn('fictional-provider-key',(out/'preprocessor.parameters.json').read_text())
            invalid=deepcopy(self.edge);invalid['Intelliman']['Role']='PROD'
            catalog.create(root/'wrong.json',invalid)
            command[5]=str(root/'wrong.json')
            command[-1]=str(root/'invalid')
            rejected=subprocess.run(command,capture_output=True,text=True)
            self.assertEqual(rejected.returncode,2);self.assertFalse((root/'invalid').exists())

    def test_source_generation_reuses_exact_roles_without_mutating_original_no_send_or_prod(self):
        prod=smoke.ROOT/'CatalogWorkerProd.bicep'
        base_pre=smoke.ROOT/pre.PREPROCESS_SOURCE
        before={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in (prod,base_pre)}
        normal=direct.model(prod.read_text())
        with tempfile.TemporaryDirectory() as directory:
            target=Path(directory)/'derived'
            pre.materialize(target)
            self.assertEqual({p.name for p in target.iterdir()},
                {pre.SENDER_MODEL,pre.PREPROCESS_MODEL,direct.SCALE,'catalog-worker-bundle.cjs'})
            sender=(target/pre.SENDER_MODEL).read_text();worker=(target/pre.PREPROCESS_MODEL).read_text()
            self.assertIn(pre.ROUTE_ENV,sender);self.assertIn(pre.ROUTE_ENV,worker)
            self.assertEqual(worker,base_pre.read_text())
            self.assertIn("Intelliman__Dapr__PreprocessorPublisherAppId",sender)
            self.assertNotIn('OPENAI_API_KEY',sender)
            self.assertIn("Intelliman__Dapr__PublisherAppId', value: edgePublisherAppName",worker)
            self.assertIn("param deploymentStage string",worker)
            self.assertIn("param provision bool = false",worker)
            self.assertNotIn('intelliman-preprocessor-test',worker)
            self.assertNotIn('intellimanstdtest',worker)
            self.assertIn("allowedTopics",worker)
            self.assertIn("preprocesspostcommand,dispatchpostcommand",worker)
            self.assertIn("Intelliman__Role'\n              value: 'Preprocessor'",worker)
            self.assertIn('OPENAI_API_KEY',worker)
            self.assertNotIn('privateSettings',worker)
            self.assertNotIn('WHATSAPP_SENDER_GUARD_KEY',worker)
            self.assertEqual((target/direct.SCALE).read_bytes(),(smoke.ROOT/direct.SCALE).read_bytes())
            self.assertEqual(target.stat().st_mode&0o777,0o700)
            with self.assertRaises(FileExistsError):pre.materialize(target)
            sender_params,worker_params=self.params()
            for name,data in [('sender.json',sender_params),('preprocessor.json',worker_params)]:
                path=Path(directory)/name;catalog.create(path,data);self.assertEqual(path.stat().st_mode&0o777,0o600)
        self.assertEqual(direct.model(prod.read_text()),normal)
        self.assertEqual({p:hashlib.sha256(p.read_bytes()).hexdigest() for p in (prod,base_pre)},before)
        self.assertIn('var consuming = false',smoke.selected_sender(prod.read_text()))
        self.assertNotIn('PreprocessorDispatch',normal)


if __name__=='__main__':
    unittest.main()
