from copy import deepcopy
from dataclasses import replace
from datetime import datetime,timedelta,timezone
import json
import hashlib
import unittest

from operations_health import ROLES,QUEUES
from owner_retention_split import (Binding,AuthenticatedCandidate,AuthenticatedCustody,NATIVE_PROTOCOL,
                                  collect_candidate,checked_candidate,qualify,encode,text_time,MAX_BYTES)
from test_owner_retention_metadata import StorageFixture
from test_retention_reference_metadata import ChangingReader,health,ADDRESS,JOB,ROW,OTHER

NOW=datetime(2026,12,25,12,0,0,tzinfo=timezone.utc)
BEFORE=NOW-timedelta(seconds=30)
AFTER=NOW+timedelta(seconds=30)
QUALIFIED=AFTER+timedelta(seconds=10)
SOURCE="1"*40
B=Binding("dispatcher",SOURCE,"12345")
EDGE=Binding("edge-storage",SOURCE,"12345")


def stopped():
    report=health()
    report["apps"]={name:{**deepcopy(report["apps"]["sender"]),"activeRevisions":1,
                          "maximumReplicas":1,"observedPublicImageDigests":[]} for name in ROLES}
    report.update(expectedStandby=True,status="observed",findings=[],findingSignature=hashlib.sha256(b"").hexdigest())
    return report


def candidate(binding=B,storage=None):
    storage=storage or StorageFixture()
    return collect_candidate(binding,storage,clock=lambda:NOW)


def receipts(binding=B,raw=None):
    raw=raw or candidate(binding)
    def witness(phase,stamp,c,n):
        return AuthenticatedCustody(binding,phase,text_time(stamp),text_time(stamp),c*64,n*64,
            stopped(),tuple(QUEUES),NATIVE_PROTOCOL,"9"*64,"7"*40,"8"*64,2,True,0,0,0)
    return {"candidate":AuthenticatedCandidate(binding,"dispatcher-managed-job" if binding==B else
                                                "native-storage-controller","5"*64,raw),
            "before":witness("before",BEFORE,"2","3"),
            "after":witness("after",AFTER,"4","6")}


def finish(binding=B,items=None,clock=lambda:QUALIFIED):
    items=items or receipts(binding)
    calls=[]
    def authenticate(item,expected,phase):
        calls.append((item,expected,phase))
        if item!=phase:raise ValueError("foreign")
        return items[phase]
    output=qualify(binding,"candidate","before","after",authenticate,clock=clock)
    return output,calls


class SplitTests(unittest.TestCase):
    def test_submicrosecond_publication_order_in_dispatcher_counts(self):
        for fraction, invalid in (("1234567", 1), ("1234568", 0), ("1234569", 0)):
            with self.subTest(fraction=fraction):
                storage = StorageFixture()
                row = storage.reader.rows["PublicationIntents"][0]
                row.update(CapturedAt="2026-12-25T01:02:03.1234568Z",
                           NextAttemptAt="2026-12-25T01:02:04Z",
                           AcknowledgedAt=f"2026-12-25T01:02:03.{fraction}Z")
                counts = checked_candidate(candidate(B, storage), B)["knownReferenceMetadata"]
                self.assertEqual(invalid, counts["invalidProjectionRecords"])
                self.assertEqual(2 - invalid, counts["matchedRootRecords"])

    def test_exact_role_local_reads_and_no_private_output(self):
        receiver=StorageFixture()
        raw=candidate(B,receiver)
        result=checked_candidate(raw,B)
        self.assertEqual("unqualified-local-candidate",result["status"])
        self.assertEqual(16,len(receiver.reader.calls))
        self.assertTrue(result["localSnapshotStable"])
        self.assertEqual(2,result["knownReferenceMetadata"]["matchedRootRecords"])
        self.assertEqual(2,result["knownReferenceMetadata"]["knownReferencedObjects"])
        self.assertEqual(41,result["knownReferenceMetadata"]["knownReferencedBytes"])
        self.assertEqual({"count":3,"bytes":91},result["blobInventory"])
        for private in (ADDRESS,JOB,ROW,OTHER,"1-fictional-private-alias","/publication/v1/"):
            self.assertNotIn(private.encode(),raw)
        e=StorageFixture();local=checked_candidate(candidate(EDGE,e),EDGE)
        self.assertEqual(10,len(e.reader.calls));self.assertTrue(all(c[0]=="presence" for c in e.reader.calls))
        self.assertIsNone(local["knownReferenceMetadata"]);self.assertIsNone(local["blobInventory"])
        self.assertNotEqual(B.nonce,EDGE.nonce)
        with self.assertRaises(ValueError):Binding("dispatcher",SOURCE,"12345","PROD")
        with self.assertRaises(ValueError):Binding("publisher",SOURCE,"12345")
        with self.assertRaises(ValueError):Binding("dispatcher",SOURCE,"12345",attempt=2)

    def test_exact_qualification_distinct_receipts_and_redaction(self):
        output,calls=finish()
        # Fictional conflicting/ambiguous version counts are still unresolved.
        self.assertEqual("qualified-partial-observation",output["status"])
        self.assertEqual(2,output["knownReferenceMetadata"]["matchedRootRecords"])
        self.assertEqual(["candidate","before","after"],[x[2] for x in calls])
        self.assertTrue(all(x[1]==B for x in calls))
        self.assertIsNone(output["unreferencedSuggestions"])
        self.assertEqual(0,output["deletionsAuthorized"])
        raw=json.dumps(output)
        for private in (ADDRESS,ROW,OTHER,"2"*64,"3"*64,"4"*64,"5"*64,"6"*64,"8"*64,"9"*64):
            self.assertNotIn(private,raw)
        other,_=finish(EDGE)
        self.assertEqual("qualified-sampled-observation",other["status"])
        self.assertIsNone(other["knownReferenceMetadata"])

    def test_foreign_or_invalid_candidate(self):
        for binding in (Binding("dispatcher",SOURCE,"99999"),EDGE):
            items=receipts(B)
            out,_=finish(binding,items)
            self.assertEqual("held",out["status"]);self.assertIsNone(out["knownReferenceMetadata"])
        items=receipts()
        for change in ({"unreferencedSuggestions":{"count":1}},{"rawKey":"private"}, {"payloadBodiesRead":1},
                       {"blobInventory":{"count":3,"bytes":True}},{"knownReferenceMetadata":{"matchedRootRecords":1000000}},
                       {"tablePresence":{"foreign":{"empty":1}}}):
            raw=encode({**json.loads(candidate()),**change})
            forged={**items,"candidate":replace(items["candidate"],body=raw)}
            out,calls=finish(items=forged)
            self.assertEqual("held",out["status"]);self.assertEqual(1,len(calls))
            self.assertIsNone(out["knownReferenceMetadata"])
        for raw in (b" "* (MAX_BYTES+1),b'{"schema":1,"schema":2}',b'['*2048):
            out,_=finish(items={**items,"candidate":replace(items["candidate"],body=raw)})
            self.assertEqual("held",out["status"])
        out,_=finish(items={**items,"candidate":replace(items["candidate"],origin="native-storage-controller")})
        self.assertEqual("held",out["status"])

    def test_no_authentication_accepts_no_claim(self):
        items=receipts()
        def unavailable(value,binding,phase):
            if phase=="candidate":return items[phase]
            raise RuntimeError("secret raw failure not disclosed")
        result=qualify(B,"candidate","before","after",unavailable,clock=lambda:QUALIFIED)
        self.assertEqual("held",result["status"])
        self.assertNotIn("secret",json.dumps(result))
        # Current health schema alone, even well-formed, isn't native custody.
        out,_=finish(items={**items,"before":stopped()})
        self.assertEqual("held",out["status"])

    def test_stale_phase_binding_or_nonindependent_custody(self):
        items=receipts();a=items["after"];b=items["before"]
        for change in (
            {"phase":"before"},{"binding":EDGE},{"native_protocol":"health-v2"},{"native_graph_count":1},
            {"native_stopped":False},{"native_running":1},{"native_unconfirmed":1},{"native_additional":1},
            {"native_custody_digest":"e"*64},{"native_custody_digest":a.native_receipt_id},
            {"native_custody_digest":a.native_controller_manifest},
            {"native_controller_source":"f"*40},{"native_controller_manifest":"e"*64},
            {"native_receipt_id":b.native_receipt_id},{"cloud_receipt_id":b.cloud_receipt_id},
            {"cloud_at":text_time(NOW-timedelta(seconds=1))},{"native_at":text_time(NOW-timedelta(seconds=1))},
            {"cloud_at":text_time(QUALIFIED+timedelta(seconds=1))},
            {"queues":tuple(QUEUES)+("foreign",)}):
            with self.subTest(change=change):
                out,_=finish(items={**items,"after":replace(a,**change)})
                self.assertEqual("held",out["status"]);self.assertIsNone(out["knownReferenceMetadata"])
        out,_=finish(items={**items,"before":replace(b,native_at=text_time(NOW-timedelta(minutes=7)))})
        self.assertEqual("held",out["status"])
        out,_=finish(items=items,clock=lambda:AFTER+timedelta(minutes=3))
        self.assertEqual("held",out["status"])

    def test_cloud_drift_and_incomplete_five_app_snapshot(self):
        items=receipts();a=items["after"]
        for report in (health(),{**stopped(),"status":"attention"},{**stopped(),"environment":"PROD"}):
            out,_=finish(items={**items,"after":replace(a,cloud_report=report)})
            self.assertEqual("held",out["status"])
        report=stopped();report["apps"]["sender"]["power"]="Running"
        out,_=finish(items={**items,"after":replace(a,cloud_report=report)})
        self.assertEqual("held",out["status"])

    def test_local_drift_never_qualifies_even_if_custody_matches(self):
        store=StorageFixture();old=store.reader.projection;calls=0
        def projected(name,marker):
            nonlocal calls
            calls+=1;s,body,next=old(name,marker)
            if calls>2 and name=="PublicationIntents":body["value"][0]["Timestamp"]="2026-12-25T00:00:01Z"
            return s,body,next
        store.reader.projection=projected
        raw=candidate(B,store);data=checked_candidate(raw,B)
        self.assertFalse(data["localSnapshotStable"])
        self.assertIsNone(data["knownReferenceMetadata"])
        out,_=finish(items=receipts(raw=raw))
        self.assertEqual("local-metadata-drift",out["reason"])
        self.assertIsNone(out["blobInventory"])

    def test_equal_numeric_values_with_different_types_cannot_qualify(self):
        for changed in (True, 1.0):
            with self.subTest(changed=changed):
                store = StorageFixture()
                store.reader = ChangingReader(changed)
                raw = candidate(B, store)
                data = checked_candidate(raw, B)
                self.assertFalse(data["localSnapshotStable"])
                self.assertIsNone(data["knownReferenceMetadata"])
                out, _ = finish(items=receipts(raw=raw))
                self.assertEqual("local-metadata-drift", out["reason"])
                self.assertIsNone(out["blobInventory"])

    def test_partial_denied_no_join_or_zero_inventory_inference(self):
        class Denied(StorageFixture):
            def projection(self,name,marker):
                return (403,None,None) if name=="PublicationIntents" else super().projection(name,marker)
            def blobs(self,marker):return 403,None
        raw=candidate(B,Denied());data=checked_candidate(raw,B)
        self.assertFalse(data["blobMetadataComplete"]);self.assertIsNone(data["blobInventory"])
        self.assertIsNone(data["knownReferenceMetadata"])
        out,_=finish(items=receipts(raw=raw))
        self.assertEqual("qualified-partial-observation",out["status"])
        self.assertEqual(1,out["tablePresence"]["publication"]["unavailable"])
        self.assertIsNone(out["knownReferenceMetadata"]);self.assertIsNone(out["unreferencedSuggestions"])
        class Partial(StorageFixture):
            def projection(self,name,marker):
                s,body,_=super().projection(name,marker)
                return s,body,("same-marker",None)
        raw=candidate(B,Partial());data=checked_candidate(raw,B)
        self.assertTrue(data["blobMetadataComplete"])
        self.assertFalse(data["tablePresence"]["publication"]["projectionComplete"])
        self.assertIsNone(data["knownReferenceMetadata"])

    def test_duration_budget_refuses_overrun(self):
        store=StorageFixture();ticks=iter([0,61]+[61]*20)
        with self.assertRaises(ValueError):collect_candidate(EDGE,store,clock=lambda:NOW,monotonic=lambda:next(ticks))
        self.assertEqual([],store.reader.calls)

if __name__=="__main__":unittest.main()
