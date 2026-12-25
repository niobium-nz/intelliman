import json
import unittest
from datetime import datetime, timezone, timedelta
from copy import deepcopy

from edge_control import Mailbox, REQUEST, make_request, read_request, read_receipt, make_receipt, object_bytes
from edge_handoff import compact

NOW = datetime(2026,12,25,0,0,tzinfo=timezone.utc)
SOURCE = "a"*40


def health(stage="TEST"):
    return {"environment":stage,"engineVerified":True,"graphFreeBytes":10000,"memoryFreeBytes":10000,
            "observedOwnPods":1,"observedRunningPods":0,"unconfirmedOwnPods":0,"additionalPodCount":0,
            "readOnly":True,"allOwnedPodsStopped":True,"providerContact":False,"mutations":0}


class Memory(Mailbox):
    def __init__(self, stage, lost=False, write=True):
        super().__init__(stage, "fictional")
        self.data={}
        self.puts=[]
        self.lost=lost
        self.write=write

    def get_blob(self,path):
        return self.data.get(path)

    def put_blob(self,path,body,old_etag):
        self.puts.append((path,old_etag))
        prior=self.data.get(path)
        if (prior is None) != (old_etag is None) or prior and prior[1]!=old_etag:
            raise ValueError("condition failed")
        if self.write:
            self.data[path]=(body,'"etag'+str(len(self.puts))+'"')
        if self.lost:
            raise OSError("lost response")


class MailboxTests(unittest.TestCase):
    def request(self,run="123",stage="TEST",now=NOW):
        return make_request(stage,run,SOURCE,now)

    def test_request_scope_expiry_and_allowed_operation(self):
        body=self.request()
        obj=read_request(body,"TEST",NOW)
        self.assertEqual("inspect",obj["operation"])
        for stage,now in (("PROD",NOW),("TEST",NOW+timedelta(minutes=16)),("TEST",NOW-timedelta(minutes=1))):
            with self.assertRaises(ValueError):
                read_request(body,stage,now)
        changed=deepcopy(obj);changed["operation"]="stage"
        with self.assertRaises(ValueError):
            read_request(compact(changed),"TEST",NOW)
        self.assertNotIn("path",obj)
        self.assertNotIn("shell",obj)

    def test_no_replace_active_request_and_exact_receipt_allows_next(self):
        m=Memory("TEST")
        req=m.publish(self.request(),NOW)
        self.assertEqual([(REQUEST,None)],m.puts)
        self.assertEqual(req,m.publish(self.request(),NOW))
        self.assertEqual(1,len(m.puts))
        with self.assertRaises(ValueError):
            m.publish(self.request("124"),NOW)
        self.assertEqual(1,len(m.puts))
        out=m.observe_once(req,health(),NOW)
        self.assertEqual(req["requestId"],out["requestId"])
        self.assertEqual(out,m.observe_once(req,health(),NOW))
        self.assertEqual(2,len(m.puts))
        next_req=m.publish(self.request("124"),NOW)
        self.assertNotEqual(req["requestId"],next_req["requestId"])
        self.assertEqual((REQUEST,'"etag1"'),m.puts[-1])

    def test_lost_publication_and_receipt_readback_never_repeat(self):
        m=Memory("TEST",lost=True)
        req=m.publish(self.request(),NOW)
        self.assertEqual(1,len(m.puts))
        result=m.observe_once(req,health(),NOW)
        self.assertEqual(req["requestId"],result["requestId"])
        self.assertEqual(2,len(m.puts))
        absent=Memory("TEST",lost=True,write=False)
        with self.assertRaises(ValueError):
            absent.publish(self.request(),NOW)
        self.assertEqual(1,len(absent.puts))

    def test_unknown_or_active_health_not_silently_promoted(self):
        req=read_request(self.request(),"TEST",NOW)
        value=health();value["unconfirmedOwnPods"]=1
        with self.assertRaises(ValueError):
            make_receipt(req,value,NOW)
        value["allOwnedPodsStopped"]=False
        receipt=make_receipt(req,value,NOW)
        self.assertFalse(read_receipt(receipt,req)["health"]["allOwnedPodsStopped"])
        self.assertNotIn("private",json.dumps(object_bytes(receipt)))
        value["providerContact"]=True
        with self.assertRaises(ValueError):
            make_receipt(req,value,NOW)

    def test_controller_receipt_distinguishes_actual_execution_from_request_and_legacy(self):
        m=Memory("TEST");req=m.publish(self.request(),NOW)
        legacy=read_receipt(make_receipt(req,health(),NOW),req)
        self.assertEqual(1,legacy["schema"]);self.assertNotIn("controller",legacy)
        controller={"source":"b"*40,"manifestSha256":"c"*64,"filesVerified":21}
        new=m.observe_once(req,health(),NOW,controller)
        self.assertEqual(2,new["schema"])
        self.assertEqual(SOURCE,new["source"])
        self.assertEqual(controller,new["controller"])
        self.assertEqual(new,read_receipt(m.get_receipt(req),req))
        self.assertEqual(new,m.observe_once(req,health(),NOW,controller))
        self.assertEqual(2,len(m.puts))
        for changed in ({**controller,"nativeHost":"fictional"},{**controller,"filesVerified":True},
                        {**controller,"manifestSha256":"bad"},{**controller,"source":"bad"}):
            with self.assertRaises(ValueError):
                make_receipt(req,health(),NOW,changed)
        tampered=deepcopy(new);tampered["schema"]=1
        with self.assertRaises(ValueError):
            read_receipt(compact(tampered),req)
        tampered=deepcopy(new);del tampered["controller"]
        with self.assertRaises(ValueError):
            read_receipt(compact(tampered),req)

    def test_expiry_replacement_and_foreign_receipt_refusal(self):
        m=Memory("TEST")
        req=m.publish(self.request(),NOW)
        later=NOW+timedelta(minutes=16)
        next_req=m.publish(self.request("124",now=later),later)
        self.assertNotEqual(req["requestId"],next_req["requestId"])
        with self.assertRaises(ValueError):
            read_receipt(make_receipt(req,health(),NOW),next_req)


if __name__=="__main__":
    unittest.main()
