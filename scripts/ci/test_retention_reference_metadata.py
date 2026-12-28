from copy import deepcopy
from http.client import HTTPMessage
import json
from urllib.parse import urlsplit,parse_qs
import unittest

from retention_reference_metadata import (collect_reference_metadata,projected_rows,validated_reference,
                                          PROJECTIONS, list_objects)
from operations_health import COUNT_FIELDS,QUEUES
from azure_retention_readiness import Storage

DATE="2026-12-25T00:00:00Z"
ADDRESS="a"*64
JOB="b"*64
ROW="c"*64
OTHER="d"*64

def health():
    return {"environment":"TEST","otherAppCount":0,"apps":{"sender":{"power":"Stopped","replicas":0,"provisioning":"Succeeded"}},
            "queues":{q:{"status":"Active","messageCount":0,"countDetails":{k:0 for k in COUNT_FIELDS}} for q in QUEUES}}

def pub(**extra):
    return {"PartitionKey":"1-fictional-private-alias","RowKey":ROW,"Timestamp":DATE,"SchemaVersion":1,
            "JobId":JOB,"PayloadSha256":ADDRESS,"PayloadLength":20,"State":3,"Version":"2","Attempts":1,
            "CapturedAt":DATE,"NextAttemptAt":DATE,"AcknowledgedAt":DATE,**extra}

def rewrite(**extra):
    return {"PartitionKey":"rewrite-v1","RowKey":JOB,"Timestamp":DATE,"SchemaVersion":1,
            "PayloadSha256":ADDRESS,"PayloadLength":20,**extra}

def xml(entries,marker=""):
    return ("<EnumerationResults><Blobs>"+"".join(
        "<Blob><Name>"+name+"</Name><VersionId>"+version+"</VersionId><Properties><Etag>&quot;"+version
        +"&quot;</Etag><Content-Length>"+str(length)+"</Content-Length></Properties></Blob>"
        for name,version,length in entries)+"</Blobs><NextMarker>"+marker+"</NextMarker></EnumerationResults>").encode()

class Reader:
    def __init__(self):
        self.rows={"PublicationIntents":[pub()],"RewriteResults":[rewrite()]};self.calls=[]
        self.blobs=[("/publication/v1/"+ADDRESS,"v1",20),("/publication/v1/"+ADDRESS,"v2",21),
                    ("/direct/v1/"+OTHER,"v3",50)]
    def presence(self,name):
        self.calls.append(("presence",name))
        return 200,{"value":[]},False
    def projection(self,name,marker):
        self.calls.append(("projection",name,marker))
        return 200,{"value":deepcopy(self.rows[name])},None
    def blob_list(self,marker):
        self.calls.append(("blob-list",marker))
        return 200,xml(self.blobs)
    def collect(self,h=None,recheck=None):
        h=h or health()
        return collect_reference_metadata(h,list(QUEUES),self.presence,self.projection,self.blob_list,recheck or (lambda:(deepcopy(h),list(QUEUES))))

class ChangingReader(Reader):
    def __init__(self, value):
        super().__init__()
        self.value = value
        self.reads = 0

    def projection(self, name, marker):
        status, body, continuation = super().projection(name, marker)
        if name == "PublicationIntents":
            self.reads += 1
            if self.reads == 2:
                body["value"][0]["SchemaVersion"] = self.value
        return status, body, continuation


class ReferenceMetadataTests(unittest.TestCase):
    def test_shared_address_retains_every_possible_version_aggregate_only(self):
        r=Reader();data=r.collect()
        self.assertEqual("possible-content-address-versions-only", data["knownReferenceMetadata"]["certainty"])
        self.assertTrue(data["stableMetadataReadback"] and data["stableCloudStandbyAndEmptyBroker"])
        self.assertEqual({"count":2,"bytes":41},data["retentionReview"]["known_referenced"])
        self.assertEqual(3,data["retentionReview"]["reported_inventory"]["count"])
        self.assertEqual(2,data["knownReferenceMetadata"]["matchedRootRecords"])
        self.assertEqual(2,data["knownReferenceMetadata"]["multiplePossibleVersionRecords"])
        self.assertEqual(2,data["knownReferenceMetadata"]["conflictingLengthRecords"])
        self.assertEqual(0,data["payloadBodiesRead"]);self.assertEqual(0,data["deletionsAuthorized"])
        self.assertIsNone(data["retentionReview"]["review_only_unreferenced"])
        serialized=json.dumps(data)
        for value in ("1-fictional-private-alias",ADDRESS,JOB,ROW,OTHER,"/publication/v1/"):
            self.assertNotIn(value,serialized)
    def test_bad_state_or_unknown_address_never_infers_reference(self):
        r=Reader();r.rows={"PublicationIntents":[pub(State=2)],"RewriteResults":[rewrite(PayloadSha256="e"*64)]}
        data=r.collect()
        self.assertEqual(1,data["knownReferenceMetadata"]["invalidProjectionRecords"])
        self.assertEqual(1,data["knownReferenceMetadata"]["missingAddressRecords"])
        self.assertEqual(0,data["retentionReview"]["known_referenced"]["count"])
        self.assertIsNone(data["retentionReview"]["review_only_unreferenced"])
    def test_safe_state_metadata_contract_exact_dates_and_int64(self):
        self.assertEqual((ADDRESS,20),validated_reference("PublicationIntents",pub()))
        self.assertEqual((ADDRESS,20),validated_reference("PublicationIntents",
                pub(State=2,AcknowledgedAt=None,ClaimId="f"*32,ClaimExpiresAt="2026-12-25T00:00:10Z")))
        for changed in ({"Version":"02"},{"Version":2**63},{"PayloadLength":0},{"JobId":"foreign"},{"State":9},
                        {"AcknowledgedAt":"2026-12-24T00:00:00Z"},{"ProviderCaption":"never requested"},{"ClaimId":"unexpected"}):
            with self.assertRaises(ValueError):validated_reference("PublicationIntents",pub(**changed))
    def test_publication_order_preserves_fractional_ticks(self):
        second = "2026-12-25T00:00:00"
        captured = second + ".0000002Z"
        for field, state in (
            ("NextAttemptAt", {"State": 1, "AcknowledgedAt": None}),
            ("ClaimExpiresAt", {"State": 2, "AcknowledgedAt": None, "ClaimId": "f" * 32}),
            ("AcknowledgedAt", {"State": 3}),
            ("ActionRequiredAt", {"State": 4, "AcknowledgedAt": None, "Problem": 1}),
        ):
            for suffix, valid in (
                (".0000001Z", False),
                (".000000199+00:00", False),
                (".00000020+00:00", field != "ClaimExpiresAt"),
                (".000000201Z", True),
                (".0000003Z", True),
            ):
                with self.subTest(field=field, suffix=suffix):
                    row = pub(CapturedAt=captured, NextAttemptAt=captured, **state)
                    row[field] = second + suffix
                    reader = Reader()
                    reader.rows["PublicationIntents"] = [row]
                    data = reader.collect()
                    counts = data["knownReferenceMetadata"]
                    self.assertEqual(0 if valid else 1, counts["invalidProjectionRecords"])
                    self.assertEqual(2 if valid else 1, counts["matchedRootRecords"])
                    self.assertIsNone(data["retentionReview"]["review_only_unreferenced"])
                    self.assertEqual(0, data["deletionsAuthorized"])

    def test_numeric_type_change_is_drift_even_when_python_values_compare_equal(self):
        for changed in (True, 1.0):
            with self.subTest(changed=changed):
                result = ChangingReader(changed).collect()
                self.assertFalse(result["stableMetadataReadback"])
                counts = result["knownReferenceMetadata"]
                self.assertEqual("unavailable", counts["certainty"])
                self.assertEqual((0, 0), (counts["matchedRootRecords"], counts["missingAddressRecords"]))

    def test_cloud_counts_must_be_integers_on_both_observations(self):
        for value in (False, 0.0):
            for field in ("replicas", "otherAppCount"):
                with self.subTest(value=value, field=field):
                    altered = health()
                    scope = altered if field == "otherAppCount" else altered["apps"]["sender"]
                    scope[field] = value
                    reader = Reader()
                    self.assertFalse(reader.collect(h=altered)["cloudStopped"])
                    self.assertEqual([], reader.calls)
                    result = reader.collect(recheck=lambda: (altered, list(QUEUES)))
                    self.assertFalse(result["stableCloudStandbyAndEmptyBroker"])
                    self.assertEqual("unavailable", result["knownReferenceMetadata"]["certainty"])

    def test_drift_between_metadata_observations_never_reports_mixed_reference_set(self):
        r=Reader()
        original=r.projection;calls=0
        def changed(name,marker):
            nonlocal calls
            calls+=1
            status,body,cont=original(name,marker)
            if calls>2 and name=="PublicationIntents":body["value"][0]["Timestamp"]="2026-12-25T00:00:01Z"
            return status,body,cont
        r.projection=changed;data=r.collect()
        self.assertFalse(data["stableMetadataReadback"])
        self.assertEqual(0,data["knownReferenceMetadata"]["matchedRootRecords"])
        self.assertIsNone(data["retentionReview"]["review_only_unreferenced"])
    def test_cloud_active_never_contacts_storage_and_new_queue_hold(self):
        r=Reader();h=health();h["apps"]["sender"].update(power="Running",replicas=1)
        result=r.collect(h=h);self.assertEqual([],r.calls);self.assertFalse(result["cloudStopped"])
        r=Reader();h=health()
        result=r.collect(h=h,recheck=lambda:(h,list(QUEUES)+["unexpected"]))
        self.assertFalse(result["stableCloudStandbyAndEmptyBroker"]);self.assertEqual(0,result["knownReferenceMetadata"]["matchedRootRecords"])
    def test_opaque_continuation_and_duplicate_keys_hold_incomplete(self):
        rows=[]
        def read(table,key):
            rows.append(key)
            return 200,{"value":[pub()]},("opaque+",None)
        seen,complete=projected_rows("PublicationIntents",read)
        self.assertFalse(complete);self.assertEqual([None,("opaque+",None)],rows);self.assertEqual(1,len(seen))
    def test_blob_deleted_metadata_drift_is_not_stable_even_same_version_identity(self):
        r=Reader();calls=0
        def list_blob(marker):
            nonlocal calls
            calls+=1
            raw=xml(r.blobs)
            return 200,raw if calls==1 else raw.replace(b"<VersionId>v1</VersionId>",b"<VersionId>v1</VersionId><Deleted>true</Deleted>")
        r.blob_list=list_blob;data=r.collect()
        self.assertFalse(data["stableMetadataReadback"]);self.assertEqual(0,data["knownReferenceMetadata"]["matchedRootRecords"])

    def test_identical_partial_scans_cannot_report_matches_or_missing_addresses(self):
        for partial in ("empty page", "possible match", *PROJECTIONS):
            with self.subTest(partial=partial):
                reader = Reader()
                if partial in PROJECTIONS:
                    def projection(name, marker):
                        if marker:
                            return 403, None, None
                        return 200, {"value": reader.rows[name]}, (None, "more") if name == partial else None
                    reader.projection = projection
                else:
                    entries = [] if partial == "empty page" else reader.blobs[:1]
                    reader.blob_list = lambda marker: (403, None) if marker else (200, xml(entries, "more"))
                report = reader.collect()
                self.assertTrue(report["stableMetadataReadback"])
                self.assertEqual("unavailable", report["knownReferenceMetadata"]["certainty"])
                for field in ("matchedRootRecords", "missingAddressRecords", "multiplePossibleVersionRecords",
                              "conflictingLengthRecords", "invalidProjectionRecords"):
                    self.assertEqual(0, report["knownReferenceMetadata"][field])
                self.assertEqual(0, report["retentionReview"]["known_referenced"]["count"])
                self.assertIsNone(report["retentionReview"]["review_only_unreferenced"])

class WireResponse:
    status=200
    headers = HTTPMessage()
    headers["Content-Length"] = "12"
    headers["x-ms-continuation-NextPartitionKey"] = "opaque +/?&"
    def getheader(self,name):
        return self.headers.get(name)
    def read(self,limit):return b'{"value":[]}'
    def __enter__(self):return self
    def __exit__(self,*_):pass

class Wire:
    def __init__(self):self.calls=[]
    def connect(self,host,timeout):
        if host!="intellimanstdtest.table.core.windows.net" or timeout!=25:raise AssertionError("foreign endpoint")
        return self
    def request(self,method,path,headers):
        self.calls.append((method,path))
    def getresponse(self):return WireResponse()
    def close(self):pass

class ProjectionTransportTests(unittest.TestCase):
    def test_storage_unavailability_reports_only_bounded_status_and_known_codes(self):
        class Denied(WireResponse):
            status=403
            def getheader(self,name):return "AuthorizationPermissionMismatch" if name=="x-ms-error-code" else None
            def read(self,_):raise AssertionError("denied response body must not be read")
        class DeniedWire(Wire):
            def connect(self,host,timeout):
                if host not in ("intellimanstdtest.table.core.windows.net","intellimanstdtest.blob.core.windows.net") or timeout!=25:
                    raise AssertionError("foreign endpoint")
                return self
            def getresponse(self):return Denied()
        wire=DeniedWire();s=Storage("TEST","fictional-token",connect=wire.connect)
        self.assertEqual((403,None,False),s.table("PublicationIntents"))
        self.assertEqual((403,None,None),s.projection("PublicationIntents",None))
        self.assertEqual((403,None),s.blobs(""))
        for name in ("table-presence","table-projection","blob-list"):
            self.assertEqual({"forbidden":1},s.read_observations[name]["statusCounts"])
            self.assertEqual({"AuthorizationPermissionMismatch":1},s.read_observations[name]["serviceCodeCounts"])
        s.record("table-projection",403,"private-identifier")
        self.assertEqual(1,s.read_observations["table-projection"]["serviceCodeCounts"]["other"])
        self.assertNotIn("private-identifier",json.dumps(s.read_observations))
        self.assertNotIn("PublicationIntents",json.dumps(s.read_observations))
        self.assertNotIn("fictional-token",json.dumps(s.read_observations))
        self.assertTrue(all(method=="GET" for method,_ in wire.calls))

    def test_fixed_get_projection_and_bounded_opaque_continuation_encoding(self):
        wire=Wire();s=Storage("TEST","fictional-token",connect=wire.connect)
        code,body,marker=s.projection("PublicationIntents",None)
        self.assertEqual(("opaque +/?&",None),marker)
        s.projection("PublicationIntents",marker)
        query=parse_qs(urlsplit(wire.calls[1][1]).query)
        self.assertEqual(["opaque +/?&"],query["NextPartitionKey"])
        self.assertEqual([",".join(PROJECTIONS["PublicationIntents"])],query["$select"])
        for field in ("IntentJson","PlanJson","StateJson","Caption","Body","Credential"):
            self.assertNotIn(field,wire.calls[1][1])
        with self.assertRaises(ValueError):s.projection("UnauthorizedTable",None)
        self.assertEqual([("GET","/PublicationIntents()"),("GET","/PublicationIntents()")],
                         [(method,urlsplit(path).path) for method,path in wire.calls])

if __name__=="__main__":unittest.main()
