import hashlib
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from check_runtime_fixtures import EXPECTED, NS, PERIODIC, check


class RuntimeFixturesTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "Intelliman.Server.Tests_net10.0_x64.trx"
        self.root = ET.Element("TestRun", xmlns=NS[""])
        self.summary = ET.SubElement(self.root, "ResultSummary", outcome="Completed")
        self.definitions = ET.SubElement(self.root, "TestDefinitions")
        self.results = ET.SubElement(self.root, "Results")
        for index, (name, suite) in enumerate(EXPECTED.items()):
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

    def verify(self):
        ET.ElementTree(self.root).write(self.path)
        return check(self.path.parent)

    def test_aggregate_identifies_exact_report_and_excludes_raw_output(self):
        summary = self.verify()
        self.assertTrue(summary.startswith("21 fictional runtime cases passed for #178"))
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
