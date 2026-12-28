from datetime import datetime, timezone, timedelta
from decimal import Decimal
from functools import partial
import http.client
import io
import json
import unittest
from unittest.mock import Mock, mock_open, patch

import azure_cost_metadata
from cost_metadata import query, period, readback, summary
from azure_cost_metadata import request


NOW = datetime(2026, 12, 25, 8, 0, tzinfo=timezone.utc)
SCOPE = "/subscriptions/e4c2f808-7ead-4cb9-84bd-d351d95ad900/resourceGroups/rg-intelliman-test/providers/"


def fixture(rows):
    return {"properties": {"columns": [{"name": "PreTaxCost"}, {"name": "UsageDate"}, {"name": "Currency"}],
                           "rows": rows, "nextLink": None}}


def wire(headers, body):
    stream = Mock()
    stream.makefile.return_value = io.BytesIO(b"HTTP/1.1 200 OK\r\n" + headers.encode() + b"\r\n" + body)
    reply = http.client.HTTPResponse(stream)
    reply.begin()
    return reply


def length(body):
    return f"Content-Length: {len(body)}\r\n"


def chunked(body):
    return f"{len(body):x}\r\n".encode() + body + b"\r\n0\r\n\r\n"


class CostMetadataTests(unittest.TestCase):
    def test_exact_project_group_and_complete_utc_days_with_lag(self):
        url, body = query(SCOPE, "TEST", NOW)
        self.assertEqual(SCOPE, url.removeprefix("https://management.azure.com").split("Microsoft.CostManagement")[0])
        self.assertEqual("2026-12-16T00:00:00Z", body["timePeriod"]["from"])
        self.assertEqual("2026-12-22T23:59:59Z", body["timePeriod"]["to"])
        self.assertEqual("Daily", body["dataset"]["granularity"])
        with self.assertRaises(ValueError): query(SCOPE, "PROD", NOW)

    def test_private_values_and_currency_are_not_returned_in_public_summary(self):
        first, _ = period(NOW)
        rows = [[Decimal("148.736543"), int((first + timedelta(days=n)).strftime("%Y%m%d")), "NZD"] for n in range(7)]
        private = readback(fixture(rows), NOW)
        self.assertEqual(Decimal("148.736543"), private["rows"][(first, "NZD")])
        info = summary(private)
        self.assertEqual("available", info["costMetadata"])
        self.assertEqual(7, info["reportedDays"])
        self.assertFalse(info["dataFinal"])
        self.assertNotIn("148.736543", json.dumps(info))
        self.assertNotIn("NZD", json.dumps(info))

    def test_missing_days_unknown_not_zero_and_mixed_currency_kept_separate(self):
        value = readback(fixture([[0, 20261220, "NZD"], [3.5, 20261220, "USD"]]), NOW)
        self.assertEqual("partial", summary(value)["costMetadata"])
        self.assertEqual(1, summary(value)["reportedDays"])
        self.assertEqual(2, len(value["rows"]))
        self.assertEqual("unavailable", summary(readback(fixture([]), NOW))["costMetadata"])
        bad = fixture([[0, 20261224, "NZD"]])
        with self.assertRaises(ValueError): readback(bad, NOW)
        bad = fixture([])
        bad["properties"]["nextLink"] = "https://fixture.invalid"
        with self.assertRaises(ValueError): readback(bad, NOW)

    def test_single_cost_query_no_redirect_or_retry(self):
        calls = []
        class Response:
            status = 302
            def __enter__(self): return self
            def __exit__(self, *_): pass
        class Connection:
            def __init__(self, host, timeout): self.host = host
            def request(self, method, path, body, headers):
                calls.append((self.host, method, path, json.loads(body)))
            def getresponse(self): return Response()
            def close(self): pass
        url, body = query(SCOPE, "TEST", NOW)
        self.assertIsNone(request(url, body, "fictional-only", Connection))
        self.assertEqual(1, len(calls))
        self.assertEqual(("management.azure.com", "POST"), calls[0][:2])
        self.assertTrue(calls[0][2].endswith("Microsoft.CostManagement/query?api-version=2025-03-01"))

    def test_complete_query_supports_fixed_length_and_chunked_replies(self):
        url, body = query(SCOPE, "TEST", NOW)
        raw = json.dumps(fixture([[12.345, 20261220, "NZD"]])).encode()
        transfer = "Transfer-Encoding: chunked\r\n"
        split = b"1\r\n" + raw[:1] + b"\r\n" + chunked(raw[1:])
        for headers, data in ((length(raw), raw), (transfer, chunked(raw)), (transfer, split)):
            with self.subTest(headers=headers):
                channel = Mock()
                channel.getresponse.return_value = wire(headers, data)
                result = request(url, body, "fixture", Mock(return_value=channel))
                self.assertIsInstance(result["properties"]["rows"][0][0], Decimal)
                self.assertEqual("partial", summary(readback(result, NOW))["costMetadata"])
                channel.request.assert_called_once()
                channel.close.assert_called_once()

    def test_only_absent_or_null_continuation_can_complete_the_query(self):
        value = fixture([[0, 20261216 + i, "NZD"] for i in range(7)])
        del value["properties"]["nextLink"]
        self.assertEqual("available", summary(readback(value, NOW))["costMetadata"])
        for scope in (value, value["properties"]):
            for key, marker in (("nextLink", False), ("nextLink", []), ("nextLink", 0), ("nextLink", ""),
                                ("nextLink", "more"), ("error", {})):
                with self.subTest(key=key, marker=marker), patch.dict(scope, {key: marker}):
                    with self.assertRaises(ValueError):
                        readback(value, NOW)

    def test_incomplete_or_ambiguous_replies_report_unavailable_without_retry(self):
        raw = json.dumps(fixture([[12.345, 20261216 + i, "NZD"] for i in range(7)])).encode()
        duplicate = raw.replace(b'"nextLink": null', b'"nextLink": "more", "nextLink": null')
        invalid_amount = raw.replace(b'12.345', b'1e999999999999999999999')
        transfer = "Transfer-Encoding: chunked\r\n"
        size = length(raw)
        oversize = raw.ljust(128 * 1024 + 1)
        env = {"GITHUB_REPOSITORY": "niobium-nz/intelliman", "GITHUB_REF": "refs/heads/main",
               "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_RUN_ATTEMPT": "1", "STAGE": "TEST",
               "EXPECTED_SUBSCRIPTION": "fictional", "GITHUB_STEP_SUMMARY": "fixture"}
        for headers, data in (("", raw), (length(raw + b" "), raw), (size * 2, raw),
                              (size + "Content-Range: bytes 0-10/42\r\n", raw),
                              (size + transfer, chunked(raw)),
                              *((transfer, chunked(raw)[:-cut]) for cut in range(1, 6)),
                              (transfer, chunked(raw)[:-7] + b"XX0\r\n\r\n"),
                              (transfer, chunked(raw)[:-2] + b"X-Trailer: unknown\r\n\r\n"),
                              (length(oversize), oversize), (transfer, chunked(oversize)),
                              (length(duplicate), duplicate), (length(invalid_amount), invalid_amount)):
            channel = Mock()
            channel.getresponse.return_value = wire(headers, data)
            query_once = partial(request, connect=Mock(return_value=channel))
            with (self.subTest(headers=headers, size=len(data)), patch.dict("os.environ", env, clear=True),
                  patch.object(azure_cost_metadata, "require_scope", return_value=SCOPE),
                  patch.object(azure_cost_metadata.azure, "az", return_value="fixture"),
                  patch.object(azure_cost_metadata, "datetime") as clock,
                  patch.object(azure_cost_metadata, "request", query_once),
                  patch("sys.stdout", new_callable=io.StringIO) as output,
                  patch("builtins.open", mock_open()) as report):
                clock.now.return_value = NOW
                azure_cost_metadata.main()
                channel.request.assert_called_once()
                channel.close.assert_called_once()
                expected = {"environment": "TEST", **summary(readback(fixture([]), NOW))}
                self.assertEqual(expected, json.loads(output.getvalue()))
                report().write.assert_called_once_with("\n~~~json\n" + output.getvalue() + "~~~\n")


if __name__ == "__main__":
    unittest.main()
