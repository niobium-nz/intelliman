from copy import deepcopy
import json
import unittest

from operations_health import QUEUES
from owner_retention_metadata import OWNERS, collect_owner
from test_retention_reference_metadata import Reader, health, ADDRESS, JOB, ROW, OTHER

RECEIPT="9"*64

class StorageFixture:
    # Reader already retains fictional Blob entries in an attribute named
    # 'blobs'; expose these three explicit interfaces without shadowing it.
    def __init__(self):
        self.reader=Reader()
    def table(self,name):return self.reader.presence(name)
    def projection(self,name,marker):return self.reader.projection(name,marker)
    def blobs(self,marker):return self.reader.blob_list(marker)

def observe(role, storage, state=None, native=RECEIPT, recheck=None):
    state=state or health()
    return collect_owner(role,state,list(QUEUES),native,storage,
                         recheck or (lambda:(deepcopy(state),list(QUEUES),native)))

class OwnerRetentionTests(unittest.TestCase):
    def test_native_edge_only_fixed_presence_no_projection_or_blobs(self):
        store=StorageFixture()
        result=observe("edge-storage",store)
        calls=store.reader.calls
        self.assertEqual(set(OWNERS["edge-storage"].presence),
                         {name for op,name,*_ in calls if op=="presence"})
        self.assertTrue(all(op=="presence" for op,*_ in calls))
        self.assertEqual(10,len(calls))
        self.assertTrue(result["nativeStandbyStable"])
        self.assertFalse(result["completeBlobMetadata"])
        self.assertEqual("controller-required",result["identityBinding"])
        self.assertIsNone(result["unreferencedSuggestions"])

    def test_dispatcher_scoped_same_reader_references_without_raw_data(self):
        store=StorageFixture()
        result=observe("dispatcher",store)
        self.assertEqual(16,len(store.reader.calls))
        self.assertEqual(set(OWNERS["dispatcher"].presence),{name for op,name,*_ in store.reader.calls if op=="presence"})
        self.assertEqual(set(OWNERS["dispatcher"].projection),{name for op,name,*_ in store.reader.calls if op=="projection"})
        self.assertTrue(result["completeBlobMetadata"])
        self.assertEqual(2,result["knownReferenceMetadata"]["matchedRootRecords"])
        report=json.dumps(result)
        for value in (ADDRESS,JOB,ROW,OTHER,RECEIPT,"1-fictional-private-alias","/publication/v1/"):
            self.assertNotIn(value,report)
        self.assertIsNone(result["unreferencedSuggestions"])

    def test_invalid_role_production_active_queue_or_unverified_native_no_read(self):
        store=StorageFixture()
        with self.assertRaises(ValueError):observe("publisher",store)
        for stage,power,count,native in (("PROD","Stopped",0,RECEIPT),
                ("TEST","Running",0,RECEIPT),("TEST","Stopped",1,RECEIPT),
                ("TEST","Stopped",0,None),("TEST","Stopped",0,"unverified")):
            state=health()
            state["environment"]=stage
            state["apps"]["sender"]["power"]=power
            state["queues"][next(iter(QUEUES))]["messageCount"]=count
            result=observe("dispatcher",store,state,native)
            self.assertFalse(result["admitted"])
        rejected=collect_owner("dispatcher",health(),list(QUEUES)+["unexpected"],
                               RECEIPT,store,lambda:(health(),list(QUEUES),RECEIPT))
        self.assertFalse(rejected["admitted"])
        self.assertEqual([],store.reader.calls)

    def test_cross_sample_native_drift_or_absence_suppresses_known_refs(self):
        for observed in ("8"*64,None):
            store=StorageFixture()
            result=observe("dispatcher",store,recheck=lambda:(health(),list(QUEUES),observed))
            self.assertFalse(result["nativeStandbyStable"])
            self.assertFalse(result["cloudStandbyStable"])
            self.assertEqual(0,result["knownReferenceMetadata"]["matchedRootRecords"])
            self.assertFalse(result["completeBlobMetadata"])
            self.assertIsNone(result["unreferencedSuggestions"])

    def test_missing_owner_grant_and_partial_return_do_not_infer_empty(self):
        class Denied(StorageFixture):
            def projection(self,name,marker):return 403,None,None
            def blobs(self,marker):return 404,None
        result=observe("dispatcher",Denied())
        self.assertFalse(result["completeBlobMetadata"])
        self.assertEqual(0,result["knownReferenceMetadata"]["matchedRootRecords"])
        self.assertEqual(1,result["tablePresence"]["publication"]["unavailable"])
        self.assertIsNone(result["unreferencedSuggestions"])
        self.assertEqual("controller-required",result["identityBinding"])

if __name__=="__main__":unittest.main()
