import unittest
from xml.etree import ElementTree as ET

from coverage_gate import check


def report(*counts):
    root = ET.Element("coverage")
    packages = ET.SubElement(root, "packages")
    for name, (covered, total) in zip(("Contracts", "Core", "Server", "AppHost"), counts):
        node = ET.SubElement(packages, "package", name=f"Intelliman.{name}")
        for tag in ("classes", "class", "lines"):
            node = ET.SubElement(node, tag)
        for index in range(total):
            ET.SubElement(node, "line", hits="1" if index < covered else "0")
    return root


class CoverageGateTests(unittest.TestCase):
    def test_exact_thresholds_pass(self):
        summary = check(report((8, 10), (8, 10), (10, 10), (10, 10)))
        self.assertIn("| Combined | 36/40 | 90.00% | 90% |", summary)

    def test_large_module_cannot_hide_low_module_coverage(self):
        with self.assertRaisesRegex(ValueError, "Intelliman.Core"):
            check(report((100, 100), (7, 10), (10, 10), (10, 10)))

    def test_combined_gate_is_weighted_by_lines(self):
        with self.assertRaisesRegex(ValueError, "Combined"):
            check(report((1, 1), (1, 1), (1, 1), (89, 100)))

    def test_missing_or_empty_modules_fail(self):
        for last in ([], [(0, 0)]):
            with self.assertRaises(ValueError):
                check(report((10, 10), (10, 10), (10, 10), *last))
