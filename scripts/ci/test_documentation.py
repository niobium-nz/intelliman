"""Keep design rules, links, automatic reminders and project facts synchronized."""
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import doc_context as context
import generate_docs as generated
from doc_context import ROOT


def anchors(text):
    ids = set(re.findall(r'<a (?:id|name)="([^"]+)"', text))
    for title in re.findall(r"^#{1,6} (.+)$", text, re.M):
        slug = re.sub(r"[^\w -]", "", title.lower().strip()).replace(" ", "-")
        candidate = slug
        suffix = 0
        while candidate in ids:
            suffix += 1
            candidate = f"{slug}-{suffix}"
        ids.add(candidate)
    return ids


class DocumentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.routes = context.catalog()
        cls.files = generated.repository_files()
        cls.docs = {p: (ROOT / p).read_text(encoding="utf-8-sig")
                    for p in cls.files if p.endswith(".md")}

    def test_one_current_source_per_rule(self):
        blocks = Counter()
        for path, text in self.docs.items():
            entries = context.BLOCK.findall(text)
            self.assertEqual(len(entries), len(re.findall(r"^<!-- rule:", text, re.M)), path)
            self.assertEqual(len(entries), len(re.findall(r"^<!-- /rule -->", text, re.M)), path)
            blocks.update(i for i, _ in entries)
        self.assertEqual(blocks, Counter(rule["id"] for rule in self.routes))
        files = {p.casefold() for p in self.files}
        for rule in self.routes:
            with self.subTest(rule=rule["id"]):
                self.assertEqual(blocks[rule["id"]], 1)
                self.assertTrue(rule["terms"] and rule["paths"] and rule["tests"])
                self.assertIn("docs/" + rule["guide"], self.docs)
                self.assertNotRegex(rule["guide"], r"^(evidence/|backlog/bodies/)")
                self.assertTrue(10 <= len(rule["rule"].split()) <= 95)
                self.assertNotIn("<!--", rule["rule"])
                for term in rule["terms"]:
                    self.assertTrue(context.words(term).strip())
                for pat in rule["paths"]:
                    self.assertTrue(fnmatch.filter(files, pat.casefold()), pat)
                for path in rule["tests"]:
                    self.assertIn(path, self.files)

    def test_generated_navigation_hooks_and_dependencies(self):
        for path, expected in ((generated.INDEX, generated.task_index(self.routes)),
                               (generated.HOOKS, generated.hook_config(self.routes)),
                               (generated.INVENTORY, generated.project_inventory())):
            with self.subTest(file=path.name):
                self.assertEqual(path.read_text(encoding="utf-8"), expected,
                                 "Review changes and run python3 scripts/generate_docs.py")
        self.assertLessEqual((ROOT / "AGENTS.md").stat().st_size, 12288)

    def test_relative_links_and_reachability(self):
        graph = {path: set() for path in self.docs}
        headings = {p: anchors(text) for p, text in self.docs.items()}
        for path, text in self.docs.items():
            prose = re.sub(r"^```.*?^```", "", text, flags=re.M | re.S)
            for ref in re.findall(r"\]\(([^\s)]+)\)", prose):
                if re.match(r"(?:[a-zA-Z]+:|//)", ref):
                    continue
                file, _, fragment = unquote(ref).partition("#")
                target = os.path.normpath(os.path.join(os.path.dirname(path), file)).replace("\\", "/") if file else path
                with self.subTest(path=path, link=ref):
                    self.assertTrue(target in self.files or target == "." or
                                    any(f.startswith(target + "/") for f in self.files), f"Missing {target}")
                    if fragment and target in headings:
                        self.assertIn(fragment, headings[target])
                if target in self.docs:
                    graph[path].add(target)
        todo = ["docs/README.md"]
        seen = set()
        while todo:
            page = todo.pop()
            if page not in seen:
                seen.add(page)
                todo.extend(graph[page])
        missing = sorted(p for p in self.docs if p.startswith("docs/") and p not in seen)
        self.assertEqual([], missing, "Connect new documentation to the task index")

    def test_source_paths_have_guidance(self):
        sources = (".cs", ".csproj", ".html", ".js", ".py", ".cjs", ".mjs", ".sh", ".ps1",
                   ".bicep", ".bicepparam", ".yml", ".yaml")
        missing = sorted(p for p in self.files if p.endswith(sources) and not p.startswith("docs/")
                         and not context.lookup(self.routes, paths=[p]))
        self.assertEqual([], missing, "Review the matching guide and add a meaningful route")

    def test_paired_exports_route_to_both_model_and_ownership_checks(self):
        for path in ("scripts/ci/verify_paired_exports.sh", "scripts/ci/check_direct_parity.py",
                     "scripts/ci/test_direct_parity.py"):
            with self.subTest(path=path):
                routes = context.lookup(self.routes, paths=[path])
                self.assertLessEqual({"worker", "parity"}, {r["id"] for r in routes})

    def test_before_design(self):
        cases = {
            "Inspect TEST worker topology": ["health"],
            "Recover a partial dispatch": ["ledger"],
            "What if a Facebook only Edge has no WAHA session?": ["accounts"],
            "Allow local SQLite for message history": ["accounts"],
            "Change reader and sender accounts": [
                "accounts"
            ],
            "IM-111": [
                "planning"
            ],
            "review a PR": [
                "review"
            ],
            "preprocess": [
                "preprocess"
            ],
            "dead letter": [
                "dlq"
            ],
            "recovery": [
                "recovery"
            ],
            "group administration": [
                "groups"
            ],
            "Edge authentication": [
                "accounts"
            ],
            "WAHA session": [
                "accounts"
            ],
            "Change the documentation routes": [
                "documentation"
            ]
        }
        for phrase, expected in cases.items():
            with self.subTest(task=phrase):
                self.assertLessEqual(set(expected), {r["id"] for r in context.lookup(self.routes, phrase)})
        self.assertFalse(context.lookup(self.routes, "Change punctuation in a greeting"))
        self.assertFalse(context.lookup(self.routes, paths=["../../other-repo/example.cs"]))

    def test_actual_hooks_and_privacy(self):
        hooks = json.loads(generated.hook_config(self.routes))["hooks"]
        for event in [
            {"hook_event_name": "UserPromptSubmit", "prompt": "Review documentation routes sensitive-example"},
            {"hook_event_name": "PreToolUse", "tool_name": "apply_patch",
             "tool_input": {"command": "*** Update File: doc_context.py\n+sensitive-example"}},
        ]:
            name = event["hook_event_name"]
            # Use only the constructed command. Never execute arbitrary commands read from the config.
            command = hooks[name][0]["hooks"][0]["command"]
            run = subprocess.run(["sh", "-c", command], cwd=ROOT / "scripts", input=json.dumps(event),
                                 text=True, capture_output=True, check=True, timeout=5)
            output = json.loads(run.stdout)["hookSpecificOutput"]
            self.assertEqual(output["hookEventName"], name)
            self.assertIn("[documentation]", output["additionalContext"])
            self.assertNotIn("sensitive-example", output["additionalContext"])
        self.assertEqual(context.hook(self.routes, dict(event, tool_name="Bash")), {})
        self.assertIn("Also matched", context.render(self.routes, 1800))

    def test_hook_runs_only_the_verified_snapshot(self):
        # Simulate an editor saving a new version as the launcher finishes reading.
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.py"
            original = b'print("first", __name__, __file__)'
            path.write_bytes(original)
            digest = hashlib.sha256(original).hexdigest()
            args = ["-c", str(path), digest, "--hook", "test"]
            read = Path.read_bytes

            def save_after_read(file):
                snapshot = read(file)
                file.write_bytes(b'print("second")')
                return snapshot

            with (patch.object(Path, "read_bytes", save_after_read),
                  patch.object(sys, "argv", args.copy()), patch("builtins.print") as output):
                exec(generated.HOOK_LAUNCHER, {})
                output.assert_called_once_with("first", "__main__", str(path))
                self.assertEqual(sys.argv, [str(path), "--hook", "test"])

            # The next invocation sees the edit and must stop before executing it.
            with patch.object(sys, "argv", args), patch("builtins.print") as output:
                with self.assertRaisesRegex(SystemExit, "Helper changed"):
                    exec(generated.HOOK_LAUNCHER, {})
                output.assert_not_called()

    def test_changed_guidance_requires_review(self):
        routes = [dict(r) for r in self.routes]
        routes[0]["rule"] += " Changed."
        self.assertNotEqual(context.fingerprint(routes), context.fingerprint(self.routes))
        self.assertNotEqual(generated.hook_config(routes), generated.hook_config(self.routes))


if __name__ == "__main__":
    unittest.main()
