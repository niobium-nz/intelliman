import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import catalog_worker_inputs as catalog

class CatalogWorkerTests(unittest.TestCase):
    def setUp(self):
        self.value = {'environment': 'PROD', 'accountAlias': 'sender-a', 'slot': 'im-' + 'a'*32,
                      'accountFingerprint': 'b'*64, 'destinationGroups': {'news':'123@g.us','sports':'456@g.us'}}
        self.keys = {'guardKey': 'c'*64, 'operatorKey': 'd'*64}

    def test_selects_only_private_binding_and_logical_public_references(self):
        refs = catalog.references(self.value, 'r1')
        self.assertEqual(refs, {'routingRevision':'r1','destinationAliases':['news','sports'],'senderAccountAlias':'sender-a'})
        self.assertNotIn('@g.us', json.dumps(refs))
        self.assertNotIn(self.value['slot'], json.dumps(refs))
        params = catalog.parameters(self.value,'r1','e'*64,'standby',self.keys)
        self.assertEqual(params['parameters']['binding']['value'], self.value)
        self.assertEqual(params['parameters']['mode']['value'], 'standby')
        with TemporaryDirectory() as root:
            path = Path(root) / 'private.json'
            catalog.create(path, params)
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(path.read_text()), params)
            with self.assertRaises(FileExistsError): catalog.create(path, {})

    def test_test_binding_is_explicit_and_never_queue_worker(self):
        fixture={**self.value,'environment':'TEST'}
        params=catalog.parameters(fixture,'r1','e'*64,'operator',self.keys,'TEST')
        self.assertEqual(params['parameters']['binding']['value']['environment'],'TEST')
        with self.assertRaises(ValueError): catalog.parameters(fixture,'r1','e'*64,'worker',self.keys,'TEST')
        with self.assertRaises(ValueError): catalog.parameters(self.value,'r1','e'*64,'operator',self.keys,'TEST')

    def test_reject_other_scope_duplicate_address_invalid_alias_or_missing_key(self):
        for change in ({'environment':'TEST'}, {'slot':'default'}, {'accountFingerprint':'raw'},
                       {'destinationGroups':{'a':'123@g.us','b':'123@g.us'}}, {'destinationGroups':{'a__b':'123@g.us'}}, {'destinationGroups':{}}):
            with self.subTest(change=change):
                with self.assertRaises(ValueError): catalog.binding({**self.value, **change})
        with self.assertRaises(ValueError): catalog.parameters(self.value,'r1','e'*64,'worker',{'guardKey':'c'*64,'operatorKey':'c'*64})
        with self.assertRaises(ValueError): catalog.parameters(self.value,'r1','fake','standby',self.keys)

if __name__ == '__main__': unittest.main()
