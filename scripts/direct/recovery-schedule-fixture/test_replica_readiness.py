import unittest
from replica_readiness import inspect_replica
REV='/subscriptions/fictional/resourceGroups/fixture/providers/Microsoft.App/containerApps/fixture/revisions/fixture-one'
def r(p=None):return {'id':REV+'/replicas/fictional-replica','properties':p}
class Tests(unittest.TestCase):
    def test_pending(self):
        for p in (None,{}, {'containers':[]},{'containers':[{}]},{'containers':[{'name':'proof'}]},
                  {'containers':[{'name':'proof','ready':False,'started':False,'restartCount':0}]},
                  {'containers':[{'name':'platform-placeholder'},{}], 'initContainers':[{'name':'platform-init'}]}):
            with self.subTest(p=p):
                s=inspect_replica(r(p),REV);self.assertEqual(s['readiness'],'Pending');self.assertNotIn('fictional-replica',str(s))
                self.assertNotIn('platform-placeholder',str(s))
    def test_ready(self):
        s=inspect_replica(r({'containers':[{'name':'proof','ready':True,'started':True,'restartCount':0,'runningState':'Running'}]}),REV)
        self.assertEqual(s['readiness'],'Ready');self.assertTrue(s['expectedNamePresent'])
    def test_ready_with_status_only_entries(self):
        s=inspect_replica(r({'containers':[{'name':'proof','ready':True,'started':True,'restartCount':0},{'name':'platform-status'},{}]}),REV)
        self.assertEqual(s['readiness'],'Ready');self.assertEqual(s['expectedNameCount'],1)
        self.assertEqual(s['otherNamedEntryCount'],1);self.assertEqual(s['unknownEntryCount'],1)
    def test_ready_with_optional_started_metadata(self):
        s=inspect_replica(r({'containers':[{'name':'proof','ready':True,'restartCount':0}]}),REV)
        self.assertEqual(s['readiness'],'Ready');self.assertIsNone(s['started'])
    def test_known_initial_restart_is_metadata_for_reconciliation(self):
        s=inspect_replica(r({'containers':[{'name':'proof','ready':True,'started':True,'restartCount':1}]}),REV)
        self.assertEqual(s['readiness'],'Ready');self.assertEqual(s['restartCount'],1)
    def test_wrong_scope(self):
        with self.assertRaises(RuntimeError):inspect_replica({'id':'/other'},REV)
    def test_real_status_violations(self):
        for p in ({'containers':[{'name':'proof'},{'name':'proof'}]},{'containers':{}},
                  {'initContainers':{}},{'containers':[{'name':'proof','restartCount':-1}]},
                  {'containers':[{'name':'proof','ready':'true'}]}):
            with self.subTest(p=p),self.assertRaises(RuntimeError):inspect_replica(r(p),REV)
    def test_no_raw_details(self):
        s=inspect_replica(r({'containers':[{'name':'proof','runningStateDetails':'private text','containerId':'private id','execEndpoint':'private endpoint'}]}),REV)
        self.assertNotIn('private',str(s));self.assertEqual(s['readiness'],'Pending')
if __name__=='__main__':unittest.main()
