import copy
import json
import unittest

from operations_health import COUNT_FIELDS, QUEUES
from retention_readiness import TABLES, blob_page, collect, table_presence
from azure_retention_readiness import Storage


def fleet():
    return {"environment": "TEST", "otherAppCount": 0,
            "apps": {"sender": {"power": "Stopped", "replicas": 0, "provisioning": "Succeeded"}},
            "queues": {name: {"status": "Active", "messageCount": 0,
                "countDetails": {field: 0 for field in COUNT_FIELDS}} for name in QUEUES}}


def blob(name, version, size=42):
    return f"<Blob><Name>{name}</Name><VersionId>{version}</VersionId><Properties><Etag>fixture-tag</Etag><Content-Length>{size}</Content-Length></Properties></Blob>"


def xml(rows, marker=""):
    return ("<EnumerationResults><Blobs>" + "".join(rows) + "</Blobs><NextMarker>" + marker + "</NextMarker></EnumerationResults>").encode()


class ReadinessTests(unittest.TestCase):
    def test_exact_metadata_is_aggregate_only_and_not_a_deletion_decision(self):
        names = list(QUEUES)
        media = "/direct/v1/" + "a" * 64
        payload = "/publication/v1/fictional-secret"
        def empty(name):
            return 200, {"value": []}, False
        def blobs(marker):
            self.assertEqual("", marker)
            return 200, xml([blob(media, "version1"), blob(media, "version2"), blob(payload, "version3", 23)])
        out = collect(fleet(), names, empty, blobs)
        self.assertTrue(out["cloudStopped"])
        self.assertEqual("unverified", out["nativeEdgeCustody"])
        self.assertEqual("observed-empty-cloud-only", out["brokerObservation"])
        self.assertTrue(out["completeBlobMetadata"])
        self.assertEqual({"count": 3, "bytes": 107}, out["retentionReview"]["reported_inventory"])
        self.assertIsNone(out["retentionReview"]["review_only_unreferenced"])
        self.assertIn("unknown_references", out["retentionReview"]["hold_reasons"])
        self.assertEqual(0, out["deletionsAuthorized"])
        self.assertEqual(0, out["payloadBodiesRead"])
        self.assertNotIn("fictional-secret", json.dumps(out))
        self.assertNotIn("version1", json.dumps(out))

    def test_nonempty_or_denied_or_continuation_table_never_means_no_references(self):
        def presence(name):
            if name == "PublicationIntents":
                return 200, {"value": [{"PartitionKey": "private-fixture", "RowKey": "private-row"}]}, True
            if name == "TargetDeliveries":
                return 403, None, False
            return 200, {"value": []}, name == "PreprocessInputs"
        out = collect(fleet(), list(QUEUES), presence, lambda _: (200, xml([])))
        self.assertEqual({"nonempty": 1}, out["tablePresence"]["publication"])
        self.assertEqual({"unavailable": 1}, out["tablePresence"]["target"])
        self.assertEqual({"empty": 1, "unavailable": 1}, out["tablePresence"]["preprocess"])
        self.assertIn("unresolved_work", out["retentionReview"]["hold_reasons"])
        self.assertIsNone(out["retentionReview"]["review_only_unreferenced"])
        self.assertNotIn("private-fixture", json.dumps(out))

    def test_running_or_unknown_apps_do_not_read_storage_just_for_review(self):
        state = fleet()
        state["apps"]["sender"]["power"] = "Running"
        def denied(*_):
            self.fail("unexpected storage read")
        out = collect(state, list(QUEUES), denied, denied)
        self.assertFalse(out["cloudStopped"])
        self.assertFalse(out["completeBlobMetadata"])
        self.assertEqual({}, out["tablePresence"])
        self.assertIsNone(out["retentionReview"]["review_only_unreferenced"])

    def test_paged_or_truncated_or_duplicate_blob_versions_not_marked_complete(self):
        def empty(name):
            return 200, {"value": []}, False
        def pages(marker):
            return 200, xml([blob("/direct/v1/" + ("a" if not marker else "b") * 64, "v1")], "next" if not marker else "")
        self.assertEqual(2, collect(fleet(), list(QUEUES), empty, pages)["retentionReview"]["reported_inventory"]["count"])
        def duplicate(marker):
            return 200, xml([blob("/direct/v1/" + "a" * 64, "v1")], "same")
        result = collect(fleet(), list(QUEUES), empty, duplicate)
        self.assertFalse(result["completeBlobMetadata"])
        self.assertIsNone(result["retentionReview"]["review_only_unreferenced"])
        self.assertEqual("unavailable", table_presence(200, {"value": []}, True))

    def test_http_transport_reads_only_key_presence_or_media_list_not_payload(self):
        calls = []
        class Response:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *_): pass
            def getheader(self, *_): return None
            def read(self, limit): return b'{"value":[]}' if calls[-1][0] == "table" else xml([])
        class Connection:
            def __init__(self, host, timeout):
                self.host = host
            def request(self, method, path, headers):
                calls.append(("table" if ".table." in self.host else "blob", self.host, method, path, headers["x-ms-version"]))
            def getresponse(self): return Response()
            def close(self): pass
        storage = Storage("TEST", "synthetic-only", Connection)
        self.assertEqual((200, {"value": []}, False), storage.table("SourceObservations"))
        self.assertEqual((200, xml([])), storage.blobs(""))
        self.assertEqual(("table", "intellimanstdtest.table.core.windows.net", "GET"), calls[0][:3])
        self.assertIn("%24select=PartitionKey%2CRowKey", calls[0][3])
        self.assertEqual(("blob", "intellimanstdtest.blob.core.windows.net", "GET"), calls[1][:3])
        self.assertTrue(calls[1][3].startswith("/intelliman-media?restype=container&comp=list"))
        with self.assertRaises(ValueError): storage.table("WhatsAppSenderOnboarding")
        self.assertEqual(2, len(calls))


if __name__ == "__main__":
    unittest.main()
