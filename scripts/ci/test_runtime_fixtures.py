import hashlib
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from check_runtime_fixtures import EXPECTED, NS, PERIODIC, READER, check, check_reader


class RuntimeFixturesTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "Intelliman.Server.Tests_net10.0_x64.trx"
        self.report(EXPECTED)

    def report(self, expected):
        self.root = ET.Element("TestRun", xmlns=NS[""])
        self.summary = ET.SubElement(self.root, "ResultSummary", outcome="Completed")
        self.definitions = ET.SubElement(self.root, "TestDefinitions")
        self.results = ET.SubElement(self.root, "Results")
        for index, (name, suite) in enumerate(expected.items()):
            case = ET.SubElement(self.definitions, "UnitTest", name=name, id=str(index))
            ET.SubElement(case, "Execution", id=f"execution-{index}")
            ET.SubElement(case, "TestMethod", className="Intelliman.Server.Tests." + suite,
                          name=name.split(" ")[0], codeBase="/release/Intelliman.Server.Tests.dll")
            result = ET.SubElement(self.results, "UnitTestResult", testId=str(index), executionId=f"execution-{index}",
                                   testName=name, duration="00:01:00.1000000", outcome="Passed")
            if name == PERIODIC:
                self.timer = result
                self.output = ET.SubElement(ET.SubElement(result, "Output"), "StdOut")
                self.output.text = "fictional private output\nPASS notice-periodic real-clock TEST PROD\n"

    def verify(self, checker=check):
        ET.ElementTree(self.root).write(self.path)
        return checker(self.path.parent)

    def reader_report(self):
        self.report(READER)
        self.counters = ET.SubElement(self.summary, "Counters", total="13", executed="13", passed="13",
                                      failed="0", notExecuted="0")
        ET.SubElement(ET.SubElement(self.results[0], "Output"), "StdOut").text = "private fixture output"

    def test_standalone_reader_receipt_is_separate_and_redacted(self):
        with self.assertRaises(ValueError):
            self.verify(check_reader)
        self.reader_report()
        summary = self.verify(check_reader)
        self.assertTrue(summary.startswith("13 standalone reader checks passed for #178"))
        self.assertIn("No native or provider evidence.", summary)
        self.assertIn(hashlib.sha256(self.path.read_bytes()).hexdigest(), summary)
        self.assertNotIn("private", summary)
        with self.assertRaises(ValueError):
            self.verify()

    def test_every_standalone_reader_result_must_be_present_and_pass(self):
        self.reader_report()
        for result in list(self.results):
            result.set("outcome", "NotExecuted")
            with self.subTest(name=result.get("testName"), state="skipped"), self.assertRaises(ValueError):
                self.verify(check_reader)
            result.set("outcome", "Passed")
            self.results.remove(result)
            with self.subTest(name=result.get("testName"), state="missing"), self.assertRaises(ValueError):
                self.verify(check_reader)
            self.results.append(result)

    def test_reader_rejects_extra_cases_and_inconsistent_counts_or_identities(self):
        self.reader_report()
        for item, key, bad in (
                (self.counters, "passed", "12"),
                (self.counters, "total", "14"),
                (self.counters, "notExecuted", "1"),
                (self.results[0], "testName", self.results[1].get("testName")),
                (self.results[0], "executionId", self.results[1].get("executionId")),
                (self.definitions[0].find("TestMethod"), "className", "Other")):
            previous = item.get(key)
            item.set(key, bad)
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.verify(check_reader)
            item.set(key, previous)
        ET.SubElement(self.results, "UnitTestResult", testName="Other", outcome="Passed")
        with self.assertRaises(ValueError):
            self.verify(check_reader)

    def test_aggregate_identifies_exact_report_and_excludes_raw_output(self):
        summary = self.verify()
        self.assertTrue(summary.startswith("24 fictional runtime cases passed for #178"))
        self.assertIn("independently queued original-content relay", summary)
        self.assertIn("retained legacy queue compatibility", summary)
        self.assertIn("No native or provider evidence.", summary)
        self.assertIn(hashlib.sha256(self.path.read_bytes()).hexdigest(), summary)
        self.assertNotIn("private", summary)

    def test_each_outbox_retry_dashboard_replay_admin_and_preprocessing_result_is_required(self):
        pairs = {
            "DispatcherSweepsPersistedWorkWithoutEdgeAndRefusesChangedRevision": ("Test", "Prod"),
            "ActualDaprHandlerDefersProvenPreSubmitMediaFailureWithoutProviderCallUntilPersistedDue": ("Test", "Prod"),
            "RealPrivateHttpSurfaceAuthenticatesBeforeScopedSdkReadsAndRendersReadOnlyShell":
                ('"TEST","PROD",Test', '"PROD","TEST",Prod'),
            "ActualPrivateHttpAndNiobiumSdkReplayCustodyAndConditionalClaim": ('Test,"TEST"', 'Prod,"PROD"'),
            "RealMappedRoleAndSdkPersistPartialOutcomeAcrossFreshHosts": ('"TEST"', '"PROD"'),
            "DispatchCustodyIsFrozenBeforeBrokerHandoffAndRecoveryNeverRewrites": ("False", "True"),
        }
        for method, arguments in pairs.items():
            for args in arguments:
                name = f"{method} ({args})"
                entry, = [item for item in self.results if item.get("testName") == name]
                entry.set("outcome", "NotExecuted")
                with self.subTest(name=name, state="skipped"), self.assertRaises(ValueError):
                    self.verify()
                entry.set("outcome", "Passed")
                self.results.remove(entry)
                with self.subTest(name=name, state="missing"), self.assertRaises(ValueError):
                    self.verify()
                self.results.append(entry)

    def test_independent_relay_routes_and_legacy_grammar_require_exact_fresh_cases(self):
        # These exact existing MVP TestMethods are required, not merely any three
        # passing tests or a report from the old monitor-only fixture.
        names = (
            "ColdSenderRoutesMixedNeutralBacklogWithoutEitherMonitor (True)",
            "ColdSenderRoutesMixedNeutralBacklogWithoutEitherMonitor (False)",
            "IndependentReceiverUsesExistingQueueAndPinnedLegacyGrammarWithoutMonitor",
        )
        for name in names:
            result, = [item for item in self.results if item.get("testName") == name]
            case, = [item for item in self.definitions if item.get("name") == name]
            method = case.find("TestMethod")
            for element, key, incorrect in (
                    (result, "outcome", "NotExecuted"),
                    (result, "outcome", "Failed"),
                    (result, "testName", "MonitorPublishesNeutralThroughThePinnedQueueBeforeSenderExists"),
                    (method, "className", "Intelliman.Server.Tests.Other"),
                    (result, "executionId", "unrelated")):
                original = element.get(key)
                element.set(key, incorrect)
                with self.subTest(name=name, attribute=key, incorrect=incorrect), self.assertRaises(ValueError):
                    self.verify()
                element.set(key, original)
            self.results.remove(result)
            with self.subTest(name=name, state="missing"), self.assertRaises(ValueError):
                self.verify()
            self.results.append(result)
            self.results.append(result)
            with self.subTest(name=name, state="duplicate"), self.assertRaises(ValueError):
                self.verify()
            self.results.remove(result)
        self.verify()

    def test_both_queue_and_recovery_claim_orders_are_required_for_each_scope(self):
        for stage in ("Test", "Prod"):
            for queue_first in ("True", "False"):
                name = f"QueueAndDueSweepShareClaimsWhileTheFirstReceiptIsInFlight ({stage},{queue_first})"
                entry, = [item for item in self.results if item.get("testName") == name]
                entry.set("outcome", "NotExecuted")
                with self.subTest(name=name), self.assertRaises(ValueError):
                    self.verify()
                entry.set("outcome", "Passed")

    def test_incomplete_or_mismatched_receipt_fails(self):
        for element, attribute, value in (
                (self.summary, "outcome", "Aborted"),
                (self.results[-1], "outcome", "NotExecuted"),
                (self.results[-1], "testName", "some other test"),
                (self.results[-1], "executionId", "unrelated"),
                (self.results[-1], "testId", "unknown"),
                (self.definitions[0].find("TestMethod"), "className", "Other"),
                (self.timer, "duration", "00:00:00.1000000")):
            previous = element.get(attribute)
            with self.subTest(attribute=attribute), self.assertRaises(ValueError):
                element.set(attribute, value)
                self.verify()
            element.set(attribute, previous)
        self.output.text = "accelerated"
        with self.assertRaises(ValueError):
            self.verify()

    def test_unrelated_definition_cannot_reuse_a_selected_case_or_execution(self):
        for case_id, execution_id in (("0", "unrelated"), ("unrelated", "execution-0")):
            duplicate = ET.SubElement(self.definitions, "UnitTest", name="Other", id=case_id)
            ET.SubElement(duplicate, "Execution", id=execution_id)
            with self.subTest(case_id=case_id), self.assertRaises(ValueError):
                self.verify()
            self.definitions.remove(duplicate)

    def test_missing_or_ambiguous_report_and_duplicate_case_fail(self):
        with self.assertRaises(ValueError):
            check(self.path.parent)
        self.results.append(self.results[-1])
        with self.assertRaises(ValueError):
            self.verify()
        self.results.remove(self.results[-1])
        self.path.with_name("Intelliman.Server.Tests_other.trx").write_bytes(self.path.read_bytes())
        with self.assertRaises(ValueError):
            self.verify()
