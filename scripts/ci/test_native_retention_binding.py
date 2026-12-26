from dataclasses import replace
from datetime import datetime,timedelta,timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit,parse_qs
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"direct/edge"))
from native_retention_mailbox import (RetentionMailbox,make_request,read_request,read_phase,read_final,
                                      make_phase,REQUEST,RECEIPTS)
from native_retention_host import (GraphSample,canonical_custody,read_graph,tick,EdgePresenceStorage,
                                   ENGINE_FORMAT,PODS_FORMAT,CONTAINERS_FORMAT)
from owner_retention_split import Binding,checked_candidate,encode,text_time
from edge_handoff import compact

NOW=datetime(2026,12,25,12,0,0,tzinfo=timezone.utc)
SOURCE="1"*40
CONTROLLER={"source":"2"*40,"manifestSha256":"3"*64,"filesVerified":45}
EDGE=Binding("edge-storage",SOURCE,"12345")
POD1="a"*64;POD2="b"*64;CTR1="c"*64;CTR2="d"*64;CTR3="e"*64
UID=1654
ROOT1="/home/intelliman-test/.local/share/containers/storage"
ROOT2="/home/intelliman-test/isolated-reader-engine/graph"
PRIVATE="fictional-private-source-row"


def graphs():
    return (
        GraphSample("system",ROOT1,1,2,UID,13_000_000_000,
                    POD1+"|intelliman-edge-test|Stopped|"+CTR1+","+CTR2,
                    CTR1+"|"+POD1+"|exited|0|1760000000|1760000010\n"+CTR2+"|"+POD1+"|exited|0|1760000001|1760000010"),
        GraphSample("reader",ROOT2,1,3,UID,13_100_000_000,
                    POD2+"|intelliman-edge-test-p-"+"f"*64+"|Created|"+CTR3,
                    CTR3+"|"+POD2+"|created|0|-62135596800|-62135596800"))


def proof(items=None):
    return canonical_custody(CONTROLLER,items or graphs(),UID)


def request(review=EDGE,controller=CONTROLLER,now=NOW,pre=None):
    return make_request(review,controller,"4"*64,text_time(pre or (now-timedelta(seconds=10))),now)


class MemoryStore(RetentionMailbox):
    def __init__(self):
        self.values={};self.writes=[];self.reads=[];self.lost=None
    def get_blob(self,path):
        self.reads.append(path)
        return self.values.get(path)
    def put_blob(self,path,body,old_etag):
        self.writes.append(path)
        prior=self.values.get(path)
        if (prior is None and old_etag is not None) or (prior is not None and prior[1]!=old_etag):
            return
        self.values[path]=(body,'"etag'+str(len(self.writes))+'"')
        if self.lost==path:raise OSError("synthetic lost response")


class Presence:
    def __init__(self,store=None):
        self.calls=[];self.store=store;self.on_read=None
    def table(self,name):
        self.calls.append(name)
        if self.store is not None:
            r=read_request(self.store.values[REQUEST][0])
            if self.store.phase(r,"before") is None:raise AssertionError("no durable before observation")
        if self.on_read:self.on_read()
        return 200,{"value":[{"PartitionKey":PRIVATE,"RowKey":"private-key"}]},False
    def blobs(self,*_):raise AssertionError("blob forbidden")
    def projection(self,*_):raise AssertionError("projection forbidden")


class Budget:
    def remaining(self):return 60


def run(store,storage,observe,lock=lambda:True):
    return tick(store,storage,lambda:NOW,observe,lock,Budget())


class NativeProjectionTests(unittest.TestCase):
    def test_exact_stable_projection_ignores_order_and_capacity_but_not_custody(self):
        a,b=graphs();first=proof()
        shuffled=replace(a,pods=a.pods.replace(CTR1+","+CTR2,CTR2+","+CTR1),
                         containers="\n".join(reversed(a.containers.splitlines())),free_bytes=13_800_000_000)
        self.assertEqual(first["custodyDigest"],proof([b,shuffled])["custodyDigest"])
        self.assertEqual(2,first["ownedPods"]);self.assertEqual(3,first["ownedContainers"])
        self.assertEqual(2,first["graphCount"])
        for changed in (replace(a,inode=42),
                        replace(a,containers=a.containers.replace("|0|1760000000","|1|1760000020")),
                        replace(a,pods=a.pods.replace("|Stopped|","|Exited|")),
                        replace(a,containers=a.containers.replace("1760000010","1760000011"))):
            with self.subTest(changed=changed):
                self.assertNotEqual(first["custodyDigest"],proof([changed,b])["custodyDigest"])
        raw=json.dumps(first)
        for private in (ROOT1,ROOT2,POD1,POD2,CTR1,CTR2,CTR3,"intelliman-edge-test"):
            self.assertNotIn(private,raw)

    def test_foreign_running_truncated_or_mismatched_graph_refused(self):
        a,b=graphs()
        bad=(replace(a,pods=a.pods.replace(POD1,POD1[:12])),
             replace(a,pods=a.pods.replace("intelliman-edge-test","foreign")),
             replace(a,pods=a.pods.replace("Stopped","Running")),
             replace(a,containers=a.containers.replace("|exited|","|running|")),
             replace(a,containers=a.containers.replace(POD1,"9"*64)),
             replace(a,containers=a.containers.replace(POD1,"")),
             replace(a,containers=a.containers.split("\n")[0]),
             replace(a,containers=a.containers+"\n"+a.containers.split("\n")[0]),
             replace(a,pods=a.pods.replace(CTR1+","+CTR2,CTR1+","+CTR1)),
             replace(a,containers=a.containers.replace("|0|1760000000","|-1|1760000000")),
             replace(a,free_bytes=12_499_999_999),replace(a,owner=0))
        for item in bad:
            with self.subTest(item=item),self.assertRaises(ValueError):proof([item,b])
        for items in ([a],[a,replace(b,root=a.root)],[a,replace(b,device=a.device,inode=a.inode)],
                      [a,replace(b,pods=b.pods.replace(POD2,POD1),containers=b.containers.replace(POD2,POD1))]):
            with self.subTest(items=items),self.assertRaises(ValueError):proof(items)

    def test_exact_projected_read_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls=[]
            def runner(args):
                calls.append(args)
                if args==["info","--format",ENGINE_FORMAT]:return "true|linux|amd64|"+tmp
                if args==["pod","ps","--no-trunc","--format",PODS_FORMAT]:return graphs()[0].pods
                if args==["ps","--all","--external","--no-trunc","--pod","--format",CONTAINERS_FORMAT]:return graphs()[0].containers
                raise AssertionError("foreign command")
            with patch("native_retention_host.os.statvfs",return_value=SimpleNamespace(f_bavail=13_000_000_000,f_frsize=1)):
                actual=read_graph("system",runner,tmp,os.getuid(),Budget())
            self.assertEqual(3,len(calls));self.assertEqual(tmp,actual.root)
            self.assertFalse(any("inspect" in args or "secret" in args or "start" in args for args in calls))


class NativeMailboxTests(unittest.TestCase):
    def test_request_exact_test_only_and_fresh(self):
        self.assertEqual(EDGE.public(),read_request(request(),NOW,admit=True)["binding"])
        with self.assertRaises(ValueError):request(Binding("dispatcher",SOURCE,"12345"))
        body=read_request(request())
        for change in ({"operation":"run-command"},{"binding":{**EDGE.public(),"environment":"PROD"}},
                       {"binding":{**EDGE.public(),"attempt":2}},{"extra":"foreign"}):
            with self.subTest(change=change),self.assertRaises(ValueError):read_request(compact({**body,**change}),NOW)
        with self.assertRaises(ValueError):read_request(request(),NOW+timedelta(seconds=370),admit=True)
        with self.assertRaises(ValueError):read_request(request(),NOW+timedelta(minutes=15))

    def test_exact_candidate_before_and_after_no_repeat_read(self):
        store=MemoryStore();r=store.publish(request(),NOW);storage=Presence(store);calls=[]
        def observe():calls.append("observe");return proof()
        self.assertEqual("retention-candidate-receipt",run(store,storage,observe))
        self.assertEqual(2,len(calls));self.assertEqual(10,len(storage.calls))
        before=store.phase(r,"before");after=store.phase(r,"after");final=store.final(r,before,after)
        self.assertEqual("candidate-ready",final["status"])
        self.assertNotEqual(before["evidenceId"],after["evidenceId"])
        self.assertEqual(before["proof"]["custodyDigest"],after["proof"]["custodyDigest"])
        self.assertEqual(r,final["request"])
        self.assertEqual("unqualified-local-candidate",final["candidate"]["status"])
        self.assertIsNone(final["candidate"]["knownReferenceMetadata"])
        self.assertIsNone(final["candidate"]["unreferencedSuggestions"])
        for private in (ROOT1,ROOT2,POD1,POD2,CTR1,CTR2,CTR3,PRIVATE,"private-key"):
            self.assertNotIn(private,json.dumps(final))
        self.assertEqual([REQUEST,RECEIPTS+EDGE.nonce+"/before.json",RECEIPTS+EDGE.nonce+"/after.json",
                          RECEIPTS+EDGE.nonce+"/final.json"],store.writes)
        self.assertEqual("retention-receipt-existing",run(store,storage,observe))
        self.assertEqual(10,len(storage.calls));self.assertEqual(4,len(store.writes))
        with self.assertRaises(ValueError):store.path(r,"../../foreign")

    def test_foreign_controller_or_custody_drift_holds(self):
        store=MemoryStore();r=store.publish(request(),NOW);storage=Presence()
        p=proof();changed=proof([replace(graphs()[0],inode=42),graphs()[1]])
        values=iter([p,changed])
        self.assertEqual("retention-held",run(store,storage,lambda:next(values)))
        result=store.final(r,store.phase(r,"before"),store.phase(r,"after"))
        self.assertEqual("native-custody-drift",result["reason"]);self.assertIsNone(result["candidate"])
        store=MemoryStore();r=store.publish(request(),NOW);storage=Presence()
        wrong={**p,"controller":{**CONTROLLER,"source":"9"*40}}
        self.assertEqual("retention-held",run(store,storage,lambda:wrong))
        self.assertEqual([],storage.calls);self.assertIsNone(store.final(r,None,None)["candidate"])

    def test_incomplete_before_or_changed_pointer_never_repeats(self):
        store=MemoryStore();r=store.publish(request(),NOW);storage=Presence()
        store.record_phase(r,"before",proof(),NOW)
        self.assertEqual("retention-incomplete-held",run(store,storage,proof));self.assertEqual([],storage.calls)
        store=MemoryStore();r=store.publish(request(),NOW)
        storage=Presence()
        later=request(Binding("edge-storage",SOURCE,"12346"))
        def changed():
            store.values[REQUEST]=(later,'"foreign"')
        storage.on_read=changed
        with self.assertRaises(ValueError):run(store,storage,proof)
        self.assertIsNone(store.final(r,store.phase(r,"before"),None))
        self.assertEqual(2,len(store.writes))

    def test_lost_receipt_response_independent_readback_not_repeat(self):
        store=MemoryStore();r=store.publish(request(),NOW);storage=Presence(store)
        path=store.path(r,"before");store.lost=path
        self.assertEqual("retention-candidate-receipt",run(store,storage,proof))
        self.assertEqual(1,store.writes.count(path));self.assertEqual(10,len(storage.calls))

    def test_exact_origin_binding_and_tamper_refused(self):
        store=MemoryStore();r=store.publish(request(),NOW)
        with self.assertRaises(ValueError):store.publish(request(Binding("edge-storage",SOURCE,"12346")),NOW)
        self.assertEqual("retention-candidate-receipt",run(store,Presence(),proof))
        before=store.phase(r,"before");after=store.phase(r,"after");final=store.final(r,before,after)
        with self.assertRaises(ValueError):read_phase(compact({**before,"proof":{**before["proof"],"ownedPods":9}}),r,"before")
        with self.assertRaises(ValueError):read_final(compact({**final,"afterEvidenceId":"6"*64}),r,before,after)
        with self.assertRaises(ValueError):read_final(compact(final),read_request(request(Binding("edge-storage",SOURCE,"12346"))),before,after)
        self.assertEqual(r,read_request(compact(final["request"])))

    def test_fixed_wire_paths_refuse_generic_or_receipt_replace(self):
        calls=[]
        def connect(*args,**kwargs):
            calls.append(args);raise AssertionError("foreign path reached transport")
        store=RetentionMailbox("fictional",connect=connect)
        for path in ("/intelliman-media/direct/v1/"+"a"*64,REQUEST+"/extra",
                     RECEIPTS+EDGE.nonce+"/other.json",RECEIPTS+"../before.json",
                     "/routing-edge-handoffs/control/native-health-stage-current.json"):
            with self.subTest(path=path):
                with self.assertRaises(ValueError):store.get_blob(path)
                with self.assertRaises(ValueError):store.put_blob(path,b"{}",None)
        with self.assertRaises(ValueError):store.put_blob(RECEIPTS+EDGE.nonce+"/before.json",b"{}",'"old"')
        self.assertEqual([],calls)

    def test_lock_denied_before_metadata(self):
        store=MemoryStore();store.publish(request(),NOW);storage=Presence()
        with self.assertRaises(ValueError):run(store,storage,proof,lock=lambda:False)
        self.assertEqual([],storage.calls);self.assertEqual(1,len(store.writes))


class Response:
    def __init__(self,status=200,body=b'{"value":[]}'):
        self.status=status;self.body=body;self.reads=0
    def read(self,limit):
        self.reads+=1
        return self.body
    def getheader(self,key):return None
    def __enter__(self):return self
    def __exit__(self,*_):return False


class Wire:
    def __init__(self,response):self.response=response;self.calls=[]
    def connect(self,host,timeout):
        self.calls.append(("connect",host,timeout));return self
    def request(self,method,path,headers):
        self.calls.append((method,path,headers))
    def getresponse(self):return self.response
    def close(self):pass


class TransportTests(unittest.TestCase):
    def test_key_projection_only_and_denied_body_not_read(self):
        wire=Wire(Response(403,b"private-denied-body"))
        storage=EdgePresenceStorage("fictional-token",wire.connect)
        status,body,continued=storage.table("SourceObservations")
        self.assertEqual((403,None,False),(status,body,continued));self.assertEqual(0,wire.response.reads)
        self.assertEqual(("connect","intellimanstdtest.table.core.windows.net",10),wire.calls[0])
        method,path,_=wire.calls[1]
        self.assertEqual("GET",method);self.assertEqual("/SourceObservations()",urlsplit(path).path)
        self.assertEqual({"$top":["1"],"$select":["PartitionKey,RowKey"]},parse_qs(urlsplit(path).query))
        with self.assertRaises(ValueError):storage.table("PublicationIntents")
        with self.assertRaises(ValueError):storage.blobs("")
        with self.assertRaises(ValueError):storage.projection("PublicationIntents",None)
        self.assertEqual(2,len(wire.calls))
        good=Wire(Response(200,json.dumps({"value":[{"PartitionKey":"p","RowKey":"r",
                        "Timestamp":"2026-12-25T00:00:00Z","odata.etag":"W/\"fictional\""}]}).encode()))
        self.assertEqual((200,{"value":[{"PartitionKey":"p","RowKey":"r"}]},False),
                          EdgePresenceStorage("fictional",good.connect).table("SessionRecoveryNotices"))
        bad=Wire(Response(200,b'{"value":[{"PartitionKey":"p","RowKey":"r","IntentJson":"not requested"}]}'))
        with self.assertRaises(ValueError):EdgePresenceStorage("fictional",bad.connect).table("SessionRecoveryNotices")


if __name__=="__main__":unittest.main()
