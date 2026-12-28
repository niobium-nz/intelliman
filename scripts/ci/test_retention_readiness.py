import http.client
import io
import json
import unittest
from unittest.mock import Mock

from operations_health import COUNT_FIELDS, QUEUES
from retention_readiness import collect, table_presence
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


def response(body, headers=None):
    if headers is None:
        headers = f"Content-Length: {len(body)}\r\n"
    stream = Mock()
    stream.makefile.return_value = io.BytesIO(f"HTTP/1.1 200 OK\r\n{headers}\r\n".encode() + body)
    result = http.client.HTTPResponse(stream)
    result.begin()
    return result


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
        class Connection:
            def __init__(self, host, timeout):
                self.host = host
            def request(self, method, path, headers):
                calls.append(("table" if ".table." in self.host else "blob", self.host, method, path, headers["x-ms-version"]))
            def getresponse(self): return response(b'{"value":[]}' if calls[-1][0] == "table" else xml([]))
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

    def test_page_framing_is_checked_for_all_three_reads(self):
        connection = Mock()
        storage = Storage("TEST", "fictional", Mock(return_value=connection))
        for read, body in ((lambda: storage.table("TargetDeliveries"), b'{"value":[]}'),
                           (lambda: storage.projection("RewriteResults", None), b'{"value":[]}'),
                           (lambda: storage.blobs(""), xml([]))):
            length = f"Content-Length: {len(body)}\r\n"
            transfer = "Transfer-Encoding: chunked\r\n"
            chunks = f"{len(body):x}\r\n".encode() + body + b"\r\n0\r\n\r\n"
            for headers, raw in (("", body), (f"Content-Length: {len(body)+7}\r\n", body),
                                 (length * 2, body), (transfer + length, chunks),
                                 (length + "Content-Range: bytes 0-11/42\r\n", body),
                                 *((transfer, chunks[:-cut]) for cut in range(1, 6)),
                                 (transfer, chunks[:-7] + b"XX0\r\n\r\n"),
                                 (transfer, chunks[:-2] + b"X-Trailer: unknown\r\n\r\n")):
                with self.subTest(headers=headers, size=len(raw)):
                    connection.getresponse.return_value = response(raw, headers)
                    with self.assertRaises((ValueError, RuntimeError)):
                        read()
            connection.getresponse.return_value = response(chunks, transfer)
            self.assertEqual(200, read()[0])
        for summary in storage.read_observations.values():
            self.assertEqual({"transport-error": 12, "ok": 1}, summary["statusCounts"])

    def test_unknown_or_repeated_table_fields_and_continuations_do_not_establish_absence(self):
        connection = Mock()
        storage = Storage("TEST", "fictional", Mock(return_value=connection))
        cursor = "x-ms-continuation-NextRowKey: "
        for body, header in ((b'{"value":[{}],"value":[]}', ""),
                             (b'{"value":[],"other":1}', ""),
                             (b'{"value":[]}', cursor + "\r\n"),
                             (b'{"value":[]}', (cursor + "private\r\n") * 2)):
            with self.subTest(header=header):
                connection.getresponse.side_effect = lambda: response(body, f"Content-Length: {len(body)}\r\n" + header)
                report = collect(fleet(), list(QUEUES), storage.table, lambda _: (200, xml([])))
                self.assertEqual({"unavailable": 2}, report["tablePresence"]["source"])
                self.assertNotIn("private", json.dumps(report))

    def test_only_an_explicit_unambiguous_flat_blob_page_can_complete_the_listing(self):
        valid = xml([blob("private", "v")])
        for page in (valid.replace(b"<NextMarker></NextMarker>", b""),
                     valid.replace(b"<NextMarker>", b"<NextMarker/><NextMarker>more"),
                     valid.replace(b"<NextMarker>", b"<NextMarker><Value/>"),
                     valid.replace(b"<Blobs>", b"<Blobs/><Blobs>"),
                     valid.replace(b"<Blobs>", b"<Prefix>private</Prefix><Blobs>"),
                     valid.replace(b"<Blobs>", b"<Marker>wrong</Marker><Blobs>"),
                     valid.replace(b"<Blob>", b"<Other/><Blob>"),
                     valid.replace(b"<Name>", b"<Name>other</Name><Name>"),
                     valid.replace(b"<VersionId>", b"<VersionId>v2</VersionId><VersionId>"),
                     valid.replace(b"<Properties>", b"<Properties/><Properties>")):
            with self.subTest(page=page):
                result = collect(fleet(), list(QUEUES), lambda _: (200, {"value": []}, False),
                                 lambda _: (200, page))
                self.assertFalse(result["completeBlobMetadata"])
                self.assertIsNone(result["retentionReview"]["review_only_unreferenced"])
                self.assertNotIn("private", json.dumps(result))

    def test_repeated_blob_cursor_stays_partial_and_snapshots_remain_distinct(self):
        row = blob("private", "v")
        snapshot = row.replace("<Properties>", "<Snapshot>s</Snapshot><Properties>")
        def fetch(marker):
            return 200, xml([snapshot] if marker else [row], "more").replace(
                b"<Blobs>", f"<Marker>{marker}</Marker><MaxResults>256</MaxResults><Blobs>".encode())
        pages = Mock(side_effect=fetch)
        report = collect(fleet(), list(QUEUES), lambda _: (200, {"value": []}, False), pages)
        self.assertEqual(2, pages.call_count)
        self.assertFalse(report["completeBlobMetadata"])
        self.assertEqual(2, report["retentionReview"]["reported_inventory"]["count"])


if __name__ == "__main__":
    unittest.main()
