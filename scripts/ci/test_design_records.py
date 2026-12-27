"""Validate the versioned design without inferring live tracker or environment status."""
import csv
import graphlib
import json
import re
import unittest
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs"
BACKLOG = DOCS / "backlog"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


class DesignRecordTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = read_json(BACKLOG / "intelliman_issue_catalogue.json")

    def test_tracker_mapping_and_original_bodies(self):
        mapping = read_json(BACKLOG / "issue_map.json")["issues"]
        by_key = {row["planning_key"]: row for row in mapping}
        with (BACKLOG / "intelliman_issue_inventory.csv").open(encoding="utf-8-sig") as f:
            inventory = {row["id"]: row for row in csv.DictReader(f)}
        planned = self.catalog["epics"] + self.catalog["issues"]
        self.assertEqual(len(planned), 32)
        self.assertEqual(len({row["number"] for row in mapping}), 32)
        self.assertEqual(set(by_key), {r["id"] for r in planned})
        self.assertEqual(set(by_key), set(inventory))
        index = (BACKLOG / "ISSUE_INDEX.md").read_text(encoding="utf-8")
        for entry in planned:
            key = entry["id"]
            with self.subTest(issue=key):
                number = by_key[key]["number"]
                url = f"https://github.com/niobium-nz/intelliman/issues/{number}"
                self.assertIn(f"[{key} (#{number})]({url})", index)
                self.assertEqual(by_key[key]["url"], url)
                for record in (entry, inventory[key]):
                    self.assertEqual(record["github_url"], url)
                    self.assertEqual(int(record["github_issue_number"]), number)
                    self.assertEqual(record["body_file"], f"bodies/{key}.md")
                text = (BACKLOG / entry["body_file"]).read_text(encoding="utf-8")
                self.assertTrue(text.startswith(f"# [{key}] "))
                self.assertEqual(text.split("\n", 2)[2].strip(), entry["body_markdown"].strip())

    def test_requirements_and_dependency_order(self):
        work = {i["id"]: i for i in self.catalog["issues"]}
        requirements = {r["id"]: set(r["issues"]) for r in self.catalog["requirement_traceability"]}
        design = (DOCS / "01_Architecture.md").read_text(encoding="utf-8")
        self.assertEqual(set(requirements), set(re.findall(r"^\| (R\d+) \|", design, re.M)))
        self.assertEqual(len(requirements), 29)
        for req, keys in requirements.items():
            self.assertTrue(keys)
            self.assertEqual(keys, {k for k, i in work.items() if req in i["requirements"]})
        dependencies = {}
        for key, issue in work.items():
            self.assertLessEqual(set(issue["requirements"]), set(requirements))
            deps = set(issue["depends_on"]) | {c["id"] for c in issue["conditional_dependencies"]}
            self.assertLessEqual(deps, set(work))
            dependencies[key] = deps
        self.assertEqual(set(graphlib.TopologicalSorter(dependencies).static_order()), set(work))

    def test_diagrams_and_configuration_examples(self):
        sources = []
        for path in DOCS.glob("0*.md"):
            sources.extend(re.findall(r"^```mermaid\n(.*?)\n```", path.read_text(encoding="utf-8"), re.M | re.S))
        copies = []
        for path in (DOCS / "diagrams").glob("*_*.md"):
            blocks = re.findall(r"^```mermaid\n(.*?)\n```", path.read_text(encoding="utf-8"), re.M | re.S)
            self.assertEqual(len(blocks), 1, path)
            self.assertRegex(blocks[0], r"^(flowchart |sequenceDiagram|classDiagram)")
            copies.extend(blocks)
        self.assertEqual(len(copies), 7)
        self.assertCountEqual(copies, sources)
        for path in (DOCS / "examples").glob("*.json"):
            self.assertIsInstance(read_json(path), dict, path)


if __name__ == "__main__":
    unittest.main()
