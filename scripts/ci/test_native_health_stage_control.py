import unittest
from datetime import timedelta

from edge_handoff import compact
from native_health_stage_control import StageMailbox,REQUEST,make_request,read_request,read_receipt,tick
from package_native_health import FILES,digest
from test_edge_control import NOW,SOURCE,health
from test_package_native_health import package

BODY=package();DIGEST=digest(BODY)


class MemoryStage(StageMailbox):
    def __init__(self,lost=False):
        super().__init__("fictional");self.data={};self.puts=[];self.lost=lost
    def get_blob(self,path):return self.data.get(path)
    def put_blob(self,path,body,old_etag):
        prior=self.data.get(path)
        if (prior is None)!=(old_etag is None) or prior and prior[1]!=old_etag:raise ValueError("condition failed")
        self.puts.append((path,old_etag));self.data[path]=(body,'"etag'+str(len(self.puts))+'"')
        if self.lost:raise OSError("fictional lost reply")


class Reader:
    def __init__(self):self.reads=[]
    def get(self,source,sha):
        assert (source,sha)==(SOURCE,DIGEST);self.reads.append(source);return BODY


def stopped(stage):return {**health(stage),"graphFreeBytes":12_700_000_000}


def staged(root,body,source,sha):
    assert root=="fictional-root" and body==BODY and (source,sha)==(SOURCE,DIGEST)
    return {"source":source,"packageSha256":sha,"filesVerified":len(FILES)+1,"alreadyStaged":False,
            "freeBytes":12_600_000_000,"staged":True,"activation":False,"serviceChanged":False}


class StageControlTests(unittest.TestCase):
    def body(self,run="123",now=NOW):return make_request(run,SOURCE,DIGEST,now)

    def test_fixed_operation_no_caller_path_cross_stage_or_expired_window(self):
        value=read_request(self.body(),NOW);self.assertEqual("stage-native-health-source",value["operation"])
        for change in ({"operation":"switch"},{"environment":"PROD"},{"path":"/other"},{"packageSha256":"wrong"}):
            with self.assertRaises(ValueError):read_request(compact({**value,**change}),NOW)
        with self.assertRaises(ValueError):read_request(self.body(),NOW+timedelta(minutes=16))

    def test_actual_tick_shape_one_stage_receipt_and_no_activation_on_restart(self):
        store=MemoryStage(lost=True);reader=Reader();req=store.publish(self.body(),NOW)
        with self.assertRaises(ValueError):store.publish(self.body("456"),NOW)
        self.assertEqual([(REQUEST,None)],store.puts)
        self.assertEqual("receipt-verified",tick(store,reader,"fictional-root",lambda:NOW,stopped,staged))
        self.assertEqual("already-verified",tick(store,reader,"fictional-root",lambda:NOW,stopped,lambda *_:self.fail("repeat stage")))
        self.assertEqual([SOURCE],reader.reads)
        receipt=read_receipt(store.get_receipt(req),req)
        self.assertTrue(receipt["result"]["staged"])
        self.assertFalse(receipt["result"]["activation"] or receipt["result"]["serviceChanged"])
        self.assertEqual(2,len(store.puts))
        value={**receipt,"result":{**receipt["result"],"activation":True}}
        with self.assertRaises(ValueError):read_receipt(compact(value),req)

    def test_active_unknown_foreign_or_insufficient_graph_never_stages(self):
        for changed in ({"observedRunningPods":1,"allOwnedPodsStopped":False},{"additionalPodCount":1},{"graphFreeBytes":12_400_000_000}):
            store=MemoryStage();reader=Reader();req=store.publish(self.body(),NOW)
            with self.assertRaises(ValueError):tick(store,reader,"fictional-root",lambda:NOW,lambda s:{**stopped(s),**changed},lambda *_:self.fail("stage"))
            self.assertEqual([],reader.reads);self.assertIsNone(store.get_receipt(req))

    def test_replaced_pointer_or_expired_request_does_not_write_old_receipt(self):
        store=MemoryStage();reader=Reader();req=store.publish(self.body(),NOW)
        later=NOW+timedelta(minutes=16)
        def observing(stage):
            store.publish(self.body("456",later),later)
            return stopped(stage)
        with self.assertRaises(ValueError):tick(store,reader,"fictional-root",lambda:NOW,observing,lambda *_:self.fail("stage"))
        self.assertIsNone(store.get_receipt(req))
        self.assertEqual("expired",tick(store,reader,"fictional-root",lambda:later+timedelta(minutes=16),lambda *_:self.fail("observe")))


if __name__=="__main__":unittest.main()
