from datetime import datetime, timezone, timedelta
from decimal import Decimal
import json
import unittest

from cost_metadata import query, period, readback, summary
from azure_cost_metadata import request


NOW = datetime(2026, 12, 25, 8, 0, tzinfo=timezone.utc)
SCOPE = "/subscriptions/e4c2f808-7ead-4cb9-84bd-d351d95ad900/resourceGroups/rg-intelliman-test/providers/"


def fixture(rows):
    return {"properties": {"columns": [{"name": "PreTaxCost"}, {"name": "UsageDate"}, {"name": "Currency"}],
                           "rows": rows, "nextLink": None}}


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


if __name__ == "__main__":
    unittest.main()
