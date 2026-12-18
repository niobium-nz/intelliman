"""Offline tests for the read-only IM-103 broker observations."""
from contextlib import redirect_stdout
import io
import os
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import azure_activation as activation
import azure_broker as broker
from azure_broker import host


class BrokerTests(unittest.TestCase):
    def setUp(self):
        self.scope = "/subscriptions/private/resourceGroups/rg-intelliman-test/providers/"
        self.bus = self.scope + host.BUS
        self.start = "2025-11-01T23:58Z"
        self.span = "2025-11-01T23:58:00Z/2025-11-02T00:08:00Z"
        self.rows = [{"id": self.bus + "/providers/Microsoft.Insights/metrics/" + name,
                      "unit": "Count", "name": {"value": name}, "errorCode": "Success",
                      "timeseries": [{"metadatavalues": [{"name": {"value": "EntityName"}, "value": broker.QUEUE}],
                                      "data": [{"timeStamp": "2025-11-02T00:01:00.000Z",
                                                "total": 0 if name == "AbandonMessage" else 1.0}]}]}
                     for name in broker.METRICS]
        self.reply = {"timespan": self.span, "interval": "PT1M", "value": self.rows}
        self.enterContext(patch.dict(os.environ, WINDOW_START=self.start))
        self.scope_check = self.enterContext(patch.object(host, "checked_scope", return_value=self.scope))
        self.verify = self.enterContext(patch.object(host, "verify"))
        self.hosts = self.enterContext(patch.object(host, "check_hosting"))
        self.az = self.enterContext(patch.object(host, "az", return_value=self.reply))
        self.enterContext(patch.object(activation, "publisher", side_effect=AssertionError("Unexpected publisher")))
        self.out = self.enterContext(redirect_stdout(io.StringIO()))

    def run_inspection(self):
        activation.run("inspect-broker", "", None)

    def test_read_only_exact_test_dispatch_queue_and_fixed_window(self):
        self.run_inspection()
        self.scope_check.assert_called_once_with()
        self.verify.assert_called_once_with(self.bus, host.BUS)
        self.hosts.assert_called_once_with(self.scope)
        self.az.assert_called_once()
        verb, flag, method, option, url = self.az.call_args.args
        self.assertEqual((verb, flag, method, option), ("rest", "--method", "get", "--url"))
        self.assertEqual(url.split("?")[0], "https://management.azure.com" + self.bus +
                         "/providers/Microsoft.Insights/metrics")
        query = parse_qs(urlsplit(url).query)
        self.assertEqual(query["$filter"], ["EntityName eq 'dispatchpostcommand'"])
        self.assertEqual(query["timespan"], [self.span])
        self.assertEqual(query["aggregation"], ["Total"])
        self.assertEqual(query["metricnames"], ["IncomingMessages,OutgoingMessages,CompleteMessage,AbandonMessage"])
        log = self.out.getvalue()
        self.assertNotIn("private", log)
        self.assertRegex(log, r"00:01 +1 +1 +1 +0")
        self.assertRegex(log, r"23:58 +- +- +- +-")

    def test_never_treat_missing_or_null_as_zero(self):
        self.rows[0]["timeseries"] = []
        self.rows[2]["timeseries"][0]["data"][0]["total"] = None
        self.run_inspection()
        self.assertRegex(self.out.getvalue(), r"00:01 +- +1 +- +0")

    def test_window_cannot_be_used_for_any_other_operation(self):
        for op in ("pause", "resume", "publish", "inspect-broker"):
            with self.assertRaises(RuntimeError):
                activation.run(op, host.PROBE, None)
        self.scope_check.assert_not_called()

    def test_invalid_or_incomplete_window_fails_before_cli(self):
        for start in ("", self.start + "&other=1", "2025-02-30T03:00Z", "2099-04-30T03:00Z"):
            with patch.dict(os.environ, WINDOW_START=start), self.assertRaises((RuntimeError, ValueError)):
                self.run_inspection()
        self.scope_check.assert_not_called()

    def test_wrong_resource_dimension_or_service_error_is_inconclusive(self):
        row = self.rows[2]
        series = row["timeseries"][0]
        for obj, changes in [(self.reply, {"interval": "PT5M"}), (self.reply, {"nextLink": "more"}),
                             (self.reply, {"timespan": self.span.replace("00:08", "00:09")}),
                             (self.reply, {"value": self.rows[:3]}), (self.reply, {"value": self.rows + [row]}),
                             (row, {"id": "wrong"}), (row, {"unit": "Bytes"}), (row, {"errorCode": "Denied"}),
                             (row, {"timeseries": [series, series]}), (series, {"metadatavalues": []}),
                             (series["metadatavalues"][0], {"value": "preprocesspostcommand"})]:
            with patch.dict(obj, changes), self.assertRaises((RuntimeError, ValueError)):
                self.run_inspection()
        self.assertNotIn("per minute", self.out.getvalue())

    def test_duplicate_out_of_range_and_invalid_totals_never_print(self):
        series = self.rows[2]["timeseries"][0]
        point = series["data"][0]
        with patch.dict(series, data=[point, point]), self.assertRaises(RuntimeError):
            self.run_inspection()
        for stamp in ("2025-11-02T00:08:00Z", "2025-11-01T23:57:00Z", "2025-11-02T00:01:01Z"):
            with patch.dict(point, timeStamp=stamp), self.assertRaises(RuntimeError):
                self.run_inspection()
        for total in (-1, True, "private", 1.5, float("inf")):
            with patch.dict(point, total=total), self.assertRaises(RuntimeError):
                self.run_inspection()
        self.assertNotIn("per minute", self.out.getvalue())
