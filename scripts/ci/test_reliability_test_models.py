"""Synthetic source-only fixtures for #23; no provider or Azure operations."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import catalog_test_models as smoke
import catalog_worker_inputs as catalog
import reliability_test_models as reliability


class ReliabilityTestModels(unittest.TestCase):
    def setUp(self):
        self.binding = {'environment': 'TEST', 'accountAlias': 'sender-fixture',
                        'slot': 'im-' + 'a' * 32, 'accountFingerprint': 'b' * 64,
                        'destinationGroups': {'north': '123@g.us', 'south': '456@g.us'}}
        self.keys = {'guardKey': 'c' * 64, 'operatorKey': 'd' * 64}
        self.edge = {'Intelliman': {'Environment': 'TEST', 'Role': 'Edge', 'PipelineMode': 'Direct',
            'Relay': {'Enabled': True}, 'RoutingRevision': 'fixture-revision',
            'Storage': {'ApplicationState': 'https://intellimanstdtest.table.core.windows.net',
                        'Media': 'https://intellimanstdtest.blob.core.windows.net'},
            'Dapr': {'PubSubName': 'intelliman-edge-queues'},
            'Watchers': {'WhatsApp': {'Enabled': True, 'Sources': {'inbox': {'GroupId': '789@g.us'}}},
                         'FacebookPage': {'Enabled': True, 'Sources': {'page': {'PageId': '999'}}}},
            'Routes': {'WhatsApp': {'legacy': {'SourceId': 'inbox', 'Destinations': ['south', 'north']}},
                       'FacebookPage': {'scoped': {'SourceId': 'page', 'NextHop': {'Kind': 'Destination',
                           'Destinations': [{'AccountAlias': 'sender-fixture', 'GroupAlias': 'north'},
                                            {'AccountAlias': 'sender-fixture', 'GroupAlias': 'south'}]}}}}}}

    def params(self, edge=None, binding=None, mode='standby'):
        return reliability.parameters(self.binding if binding is None else binding,
                                      self.edge if edge is None else edge, 'e' * 64, self.keys, mode)

    def test_preserve_exact_ordered_scoped_and_unscoped_source_routes_and_one_revision(self):
        result = self.params()['parameters']
        self.assertEqual(result['mode']['value'], 'standby')
        self.assertEqual(result['binding']['value'], self.binding)
        self.assertEqual(result['configurationVersion']['value'], 'fixture-revision')
        self.assertEqual(result['routeProjection']['value']['routes'], [
            {'kind': 'WhatsApp', 'routeId': 'legacy', 'sourceId': 'inbox', 'explicit': False,
             'scoped': False, 'targets': [{'groupAlias': 'south', 'accountAlias': ''},
                                          {'groupAlias': 'north', 'accountAlias': ''}]},
            {'kind': 'FacebookPage', 'routeId': 'scoped', 'sourceId': 'page', 'explicit': True,
             'scoped': True, 'targets': [{'groupAlias': 'north', 'accountAlias': 'sender-fixture'},
                                         {'groupAlias': 'south', 'accountAlias': 'sender-fixture'}]}])
        projection = json.dumps(result['routeProjection'])
        self.assertNotIn('@g.us', projection)
        self.assertNotIn('PageId', projection)
        self.assertNotIn(self.binding['accountFingerprint'], projection)
        self.assertNotIn(self.binding['slot'], projection)
        worker = self.params(mode='worker')['parameters']
        self.assertEqual(worker, {**result, 'mode': {'value': 'worker'}})
        with self.assertRaises(ValueError):
            self.params(mode='operator')

    def test_bounded_retry_inputs_default_unchanged_and_no_standby_override(self):
        names = [x[0] for x in reliability.TARGET_RETRY]
        default = self.params(mode='worker')['parameters']
        self.assertFalse(set(names) & default.keys())
        output = reliability.parameters(self.binding, self.edge, 'e'*64, self.keys, 'worker', (2,9,18))['parameters']
        self.assertEqual([output.pop(name)['value'] for name in names], [2,9,18])
        self.assertEqual(output, default)
        for values in ((1,1,1),(10,300,300),(None,1,None)):
            result = reliability.retry_parameters(values, True)
            self.assertEqual(list(result), names)
        for values in ((0,1,1),(11,1,1),(1,0,1),(1,1,301),(1,20,19),(1,None,29),
                       (True,1,1),(1,1,1.0),('2',1,1),(1,2),(None,None,0)):
            with self.subTest(values=values),self.assertRaises(ValueError):
                reliability.retry_parameters(values, True)
        with self.assertRaises(ValueError):
            reliability.parameters(self.binding,self.edge,'e'*64,self.keys,'standby',(2,9,18))

    def test_legacy_revision_and_scalar_explicit_destination_are_not_rewritten(self):
        edge = deepcopy(self.edge)
        root = edge['Intelliman']
        root['ConfigurationVersion'] = root.pop('RoutingRevision')
        route = root['Routes']['WhatsApp']['legacy']
        route['NextHop'] = {'Kind': 'Destination', 'Destinations': route.pop('Destinations')}
        output = self.params(edge)['parameters']
        selected = output['routeProjection']['value']['routes'][0]
        self.assertTrue(selected['explicit'])
        self.assertFalse(selected['scoped'])
        self.assertEqual([x['groupAlias'] for x in selected['targets']], ['south', 'north'])
        self.assertTrue(all(x['accountAlias'] == '' for x in selected['targets']))
        self.assertEqual(output['configurationVersion']['value'], 'fixture-revision')

    def test_reject_crossed_environment_role_component_storage_revision_and_account(self):
        for path, value in [
            (('Environment',), 'PROD'),
            (('Role',), 'Dispatcher'),
            (('Storage', 'ApplicationState'), 'https://intellimanstdprod.table.core.windows.net'),
            (('Storage', 'Media'), 'https://intellimanstdprod.blob.core.windows.net'),
            (('Dapr', 'PubSubName'), 'intelliman-sender-test-bus'),
            (('RoutingRevision',), 'invalid revision!'),
            (('ConfigurationVersion',), 'another-revision'),
        ]:
            with self.subTest(path=path):
                edge = deepcopy(self.edge)
                cursor = edge['Intelliman']
                for part in path[:-1]:
                    cursor = cursor[part]
                cursor[path[-1]] = value
                with self.assertRaises(ValueError):
                    self.params(edge, mode='worker')
        for change in [{'environment': 'PROD'}, {'accountAlias': 'other-sender'},
                       {'destinationGroups': {'north': '123@g.us'}},
                       {'destinationGroups': {'north': '123@g.us', 'south': '123@g.us'}},
                       {'slot': 'default'}, {'accountFingerprint': 'fake'}]:
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    self.params(binding={**self.binding, **change}, mode='worker')

    def test_reject_unsupported_or_ambiguous_routes(self):
        root = self.edge['Intelliman']
        for route in [
            {'SourceId': 'wrong-source', 'Destinations': ['north']},
            {'SourceId': 'inbox', 'Destinations': ['north', 'north']},
            {'SourceId': 'inbox', 'Destinations': ['unknown']},
            {'SourceId': 'inbox', 'Destinations': []},
            {'SourceId': 'inbox', 'NextHop': {'Kind': 'Queue', 'Queue': 'preprocesspostcommand'}},
            {'SourceId': 'inbox', 'Destinations': ['north'], 'Preprocess': {'ProfileId': 'caption'}},
            {'SourceId': 'inbox', 'Destinations': ['north'], 'NextHop': {'Kind': 'Destination', 'Destinations': ['north']}},
            {'SourceId': 'inbox', 'NextHop': {'Kind': 'Destination',
                'Destinations': [{'AccountAlias': 'sender-fixture', 'GroupAlias': 'north'}, 'south']}},
            {'SourceId': 'inbox', 'NextHop': {'Kind': 'Destination',
                'Destinations': [{'AccountAlias': 'other-sender', 'GroupAlias': 'north'}]}},
            {'SourceId': 'inbox', 'NextHop': {'Kind': 'Destination', 'Destinations': ['north'], 'Extra': True}},
        ]:
            with self.subTest(route=route):
                edge = deepcopy(self.edge)
                edge['Intelliman']['Routes']['WhatsApp']['legacy'] = route
                with self.assertRaises(ValueError):
                    self.params(edge, mode='worker')
        for modify in [
            lambda item: item['Routes']['WhatsApp'].update({'Legacy': root['Routes']['WhatsApp']['legacy']}),
            lambda item: item['Routes']['WhatsApp'].update({'scoped': root['Routes']['WhatsApp']['legacy']}),
            lambda item: item['Routes']['WhatsApp'].update({'bad__alias': root['Routes']['WhatsApp']['legacy']}),
            lambda item: item['Routes'].update({'Other': {}}),
            lambda item: item['Watchers']['WhatsApp'].update({'Enabled': False}),
            lambda item: item['Watchers']['WhatsApp']['Sources'].update({'extra': {'GroupId': '111@g.us'}}),
        ]:
            edge = deepcopy(self.edge)
            modify(edge['Intelliman'])
            with self.assertRaises(ValueError):
                self.params(edge, mode='worker')

    def test_distinct_projection_consumes_existing_exact_scale_and_keeps_old_smoke_inert(self):
        prod = smoke.ROOT / 'CatalogWorkerProd.bicep'
        before = hashlib.sha256(prod.read_bytes()).hexdigest()
        old_before = smoke.selected_sender(prod.read_text())
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / 'worker'
            reliability.materialize(target)
            self.assertEqual({p.name for p in target.iterdir()},
                {reliability.MODEL, reliability.SCALE, 'catalog-worker-bundle.cjs'})
            source = (target / reliability.MODEL).read_text()
            self.assertEqual((target / reliability.SCALE).read_bytes(), (smoke.ROOT / reliability.SCALE).read_bytes())
            self.assertIn("var senderName = 'intelliman-sender-test'", source)
            self.assertIn("name: 'onboarding-sender-test'", source)
            self.assertIn("name: 'intelliman-sender-test-bus'", source)
            self.assertIn("var stage = 'TEST'", source)
            self.assertIn("param mode string = 'standby'", source)
            self.assertIn("var consuming = mode == 'worker' && binding.environment == stage", source)
            self.assertIn('scale: recoveryScale.outputs.scale', source)
            self.assertIn("mode: consuming ? 'consume' : 'standby'", source)
            self.assertIn("'Intelliman__WhatsApp__CatalogAccountFingerprint', secretRef: 'catalog-account-fingerprint'", source)
            self.assertIn("'Intelliman__Dapr__RecoveryPublisherAppId', value: senderName", source)
            self.assertIn("'Intelliman__Storage__ApplicationState', value: storage.properties.primaryEndpoints.table", source)
            self.assertIn("value: consuming ? 'worker' : 'standby'", source)
            self.assertIn("dapr: consuming ?", source)
            self.assertNotIn('intelliman-catalog-smoke-test', source)
            self.assertNotIn('onboarding-sender-prod', source)
            self.assertNotIn('listKeys()', source)
            for field in ('PreprocessorDispatch', 'HistoryRecovery', 'RecoveryControl', 'SessionNotices', 'LegacyCatalog'):
                self.assertNotIn(f'__{field}__', source)
            with self.assertRaises(FileExistsError):
                reliability.materialize(target)
            output = Path(root) / 'params.json'
            catalog.create(output, self.params())
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(FileExistsError):
                catalog.create(output, self.params())
        self.assertEqual(hashlib.sha256(prod.read_bytes()).hexdigest(), before)
        self.assertEqual(smoke.selected_sender(prod.read_text()), old_before)
        self.assertIn('var consuming = false', old_before)
        self.assertNotIn("'worker'", old_before)
        with self.assertRaises(ValueError):
            catalog.parameters(self.binding, 'fixture-revision', 'e' * 64, 'worker', self.keys, 'TEST')


if __name__ == '__main__':
    unittest.main()
