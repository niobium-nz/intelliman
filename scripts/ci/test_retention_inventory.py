import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest

from check_retention_inventory import FAMILIES, summarize


def ref(value):
    return f"{value:064x}"


def obj(value, kind, size, *refs):
    return {"ref": ref(value), "kind": kind, "bytes": size, "refs": [ref(x) for x in refs]}


def root(family, state, *refs):
    return {"family": family, "state": state, "refs": [ref(x) for x in refs]}


def fixture():
    # Two retained publication/rewrite payloads share media. A replay audit
    # protects the original payload and exact archived evidence version.
    return {
        "stopped": True,
        "coverage": {family: "complete" for family in FAMILIES},
        "roots": [
            root("publication", "retained", 1), root("preprocess", "retained", 2),
            root("target", "retained", 1), root("replay", "retained", 1, 5),
            root("repair", "retained", 5), root("notice", "retained", 6),
        ],
        "objects": [
            obj(1, "payload", 100, 3), obj(2, "payload", 110, 3),
            obj(3, "media", 500), obj(4, "media", 40),
            obj(5, "evidence", 20), obj(6, "evidence", 10),
            obj(7, "payload", 15, 8), obj(8, "media", 40),
        ],
    }


class RetentionInventoryTests(unittest.TestCase):
    def test_shared_media_terminal_replay_notice_and_unreferenced_parent(self):
        data = fixture()
        before = copy.deepcopy(data)
        result = summarize(data)
        self.assertEqual(result["reported_inventory"], {"count": 8, "bytes": 835})
        self.assertEqual(result["known_referenced"], {"count": 6, "bytes": 780})
        self.assertEqual(result["review_only_unreferenced"], {"count": 2, "bytes": 55})
        self.assertEqual(result["deletions_authorized"], 0)
        self.assertEqual(result["hold_reasons"], [])
        self.assertEqual(data, before)

    def test_active_uncertain_or_exhausted_work_blocks_unreferenced_review(self):
        for family in ("broker", "publication", "preprocess", "target", "repair", "replay", "notice"):
            with self.subTest(family=family):
                data = fixture()
                data["roots"].append(root(family, "unresolved", 4))
                result = summarize(data)
                self.assertEqual(result["unresolved_roots"], 1)
                self.assertEqual(result["known_referenced"]["count"], 7)
                self.assertIsNone(result["review_only_unreferenced"])
                self.assertIn("unresolved_work", result["hold_reasons"])
                self.assertEqual(result["deletions_authorized"], 0)

    def test_unavailable_reference_sources_hold_even_if_queues_report_empty(self):
        for family in FAMILIES:
            with self.subTest(family=family):
                data = fixture()
                data["coverage"][family] = "unavailable"
                result = summarize(data)
                self.assertIsNone(result["review_only_unreferenced"])
                self.assertIn("incomplete_inventory", result["hold_reasons"])

    def test_unknown_and_missing_reference_closure(self):
        data = fixture()
        data["roots"][0]["refs"] = None
        data["objects"][6]["refs"] = None
        data["roots"][1]["refs"].append(ref(999))
        result = summarize(data)
        self.assertEqual(result["hold_reasons"], ["missing_referenced_objects", "unknown_references"])
        self.assertIsNone(result["review_only_unreferenced"])

    def test_standby_unknown_or_active(self):
        for stopped in (None, False):
            data = fixture()
            data["stopped"] = stopped
            result = summarize(data)
            self.assertEqual(result["hold_reasons"], ["not_verified_stopped"])
            self.assertIsNone(result["review_only_unreferenced"])

    def test_optional_disabled_not_same_as_unavailable(self):
        data = fixture()
        data["coverage"]["history"] = "not_enabled"
        self.assertEqual(summarize(data)["hold_reasons"], [])
        data["coverage"]["notice"] = "not_enabled"
        with self.assertRaises(ValueError):
            summarize(data)  # still present retained notices

    def test_invalid_inventory_refused(self):
        for mutate in (
            lambda d: d["coverage"].pop("replay"),
            lambda d: d["coverage"].update(broker="not_enabled"),
            lambda d: d["objects"].append(d["objects"][0]),
            lambda d: d["objects"][0].update(ref="raw-private-value"),
            lambda d: d["objects"][0].update(bytes=-1),
            lambda d: d["roots"][0].update(state="guessed_complete"),
            lambda d: d["roots"][0].update(refs=[ref(1), ref(1)]),
            lambda d: d["objects"][0].update(method="DELETE"),
        ):
            with self.subTest(mutate=mutate):
                data = fixture()
                mutate(data)
                with self.assertRaises(ValueError):
                    summarize(data)

    def test_cli_aggregate_only_and_bad_input_refused_without_echo(self):
        script = Path(__file__).with_name("check_retention_inventory.py")
        command = [sys.executable, "-B", str(script)]
        proc = subprocess.run(command, input=json.dumps(fixture()), text=True, capture_output=True)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(json.loads(proc.stdout), summarize(fixture()))
        self.assertNotIn(ref(3), proc.stdout)
        proc = subprocess.run(command, input='{"private":"nonpublic","private":"duplicate"}',
                              text=True, capture_output=True)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")
        self.assertNotIn("nonpublic", proc.stderr)


if __name__ == "__main__":
    unittest.main()
