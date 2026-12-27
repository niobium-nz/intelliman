"""Actual offline command fixtures; no API credentials, services, or live actions."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from stopped_test_promotion_intent import (
    canonical, OPERATION, parse_request, PIN, REQUEST, request_id,
)

CLI = Path(__file__).with_name("stopped_test_promotion_intent.py").resolve()
IMAGE = "docker.io/niobiumnz/intelliman@sha256:" + "1" * 64


def intent(source, pin, **changes):
    value = {"schema": 1, "sourceBeforeIntent": source, "targetEnvironment": "test",
             "operation": OPERATION, "catalogRecordSha256": hashlib.sha256(pin).hexdigest(),
             "image": IMAGE, **changes}
    value["requestId"] = request_id(value)
    return value


class Parser(unittest.TestCase):
    def test_only_canonical_exact_fixed_operation_and_request_id(self):
        value = intent("a" * 40, b"fictional")
        self.assertEqual(value, parse_request(canonical(value)))
        for field, bad in [
            ("schema", True), ("schema", 2), ("schema", "1"),
            ("targetEnvironment", "prod"), ("targetEnvironment", ["test"]),
            ("operation", "promote-stopped-prod"), ("operation", "preview-test"),
            ("operation", "verify-linked-test"), ("operation", "test-install-and-verify\n"),
            ("sourceBeforeIntent", "a" * 39), ("sourceBeforeIntent", "A" * 40),
            ("sourceBeforeIntent", "main"), ("image", "other.registry/image:latest"),
            ("image", "docker.io/niobiumnz/intelliman:latest"),
            ("catalogRecordSha256", False), ("catalogRecordSha256", "A" * 64),
        ]:
            with self.subTest(field=field, bad=bad):
                changed = {**value, field: bad}
                changed["requestId"] = request_id(changed)
                with self.assertRaises(ValueError):
                    parse_request(canonical(changed))
        for malformed in [
            b"", b"[]" , canonical({**value, "unexpected": "x"}),
            canonical({key: val for key, val in value.items() if key != "schema"}),
            canonical({**value, "requestId": "f" * 64}),
            canonical(value).replace(b'"schema": 1,', b'"schema": 1, "schema": 1,'),
            canonical(value).replace(b'  "schema"', b' "schema"'),
            canonical(value) + b"\n", b"x" * 2049, b"\xff",
        ]:
            with self.subTest(malformed=malformed[:30]), self.assertRaises(ValueError):
                parse_request(malformed)


class GitRehearsal(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.env = {"PATH": os.defpath, "HOME": temp.name, "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ALLOW_PROTOCOL": "",
                    "GIT_AUTHOR_NAME": "fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
                    "GIT_COMMITTER_NAME": "fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid"}
        self.exec("git", "init", "--quiet")
        self.write("src/Intelliman.Server/Program.cs", b"fictional build inputs\n")
        self.source = self.commit("fictional checked source")
        self.pin = canonical({"image": IMAGE, "image_id": "sha256:" + "2" * 64,
                              "attempt": 1, "run": 51, "source": self.source})
        self.write(PIN, self.pin)
        self.base = self.commit("fictional checked pin")

    def exec(self, *args, check=True):
        return subprocess.run(args, cwd=self.repo, env=self.env, check=check,
                              capture_output=True, timeout=15)

    def write(self, path, data):
        dest = self.repo / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)

    def commit(self, message):
        self.exec("git", "add", ".")
        self.exec("git", "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", message)
        return self.exec("git", "rev-parse", "HEAD").stdout.decode().strip()

    def cli(self, merged, reviewed):
        return self.exec(sys.executable, "-B", "-E", "-s", str(CLI), merged, reviewed, check=False)

    def request(self, **changes):
        self.write(REQUEST, canonical(intent(self.base, self.pin, **changes)))

    def squash(self):
        reviewed = self.commit("fictional reviewed head")
        self.exec("git", "reset", "--soft", self.base)
        self.exec("git", "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "fictional squash")
        merged = self.exec("git", "rev-parse", "HEAD").stdout.decode().strip()
        self.assertNotEqual(merged, reviewed)
        return merged, reviewed

    def refused(self, merged, reviewed):
        result = self.cli(merged, reviewed)
        self.assertNotEqual(0, result.returncode, result.stdout)
        self.assertEqual(b"", result.stdout)
        self.assertEqual(b"STOP: Local TEST intent provenance unconfirmed; no dispatch is authorized.\n",
                         result.stderr)

    def test_exact_one_file_squash_proves_only_local_shape(self):
        self.request()
        merged, reviewed = self.squash()
        before = self.exec("git", "status", "--porcelain").stdout
        result = self.cli(merged, reviewed)
        self.assertEqual(0, result.returncode, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual("local-source-shape-only", data["classification"])
        self.assertEqual((self.base, merged, reviewed, IMAGE, "test", OPERATION),
                         tuple(data[k] for k in ("base", "merged", "reviewedHeadClaim", "image",
                                                 "targetEnvironment", "operation")))
        self.assertEqual(hashlib.sha256(self.pin).hexdigest(), data["catalogRecordSha256"])
        self.assertEqual(hashlib.sha256((self.repo / REQUEST).read_bytes()).hexdigest(), data["requestSha256"])
        self.assertFalse(data["dispatchAuthorized"])
        self.assertFalse(data["nativeEvidenceVerified"])
        self.assertFalse(data["installedStateVerified"])
        self.assertEqual(before, self.exec("git", "status", "--porcelain").stdout)
        # A subsequent ordinary commit retaining the request is not a request.
        self.write("notes.md", b"ordinary")
        later = self.commit("ordinary update")
        self.refused(later, reviewed)

    def test_wrong_base_or_mixed_delta(self):
        self.request(sourceBeforeIntent=self.source)
        merged, reviewed = self.squash()
        self.refused(merged, reviewed)
        self.exec("git", "reset", "--hard", self.base)
        self.request()
        self.write("docs/unrelated.md", b"mixed")
        self.refused(*self.squash())

    def test_wrong_pin_or_image(self):
        for changes in ({"catalogRecordSha256": "3" * 64},
                        {"image": "docker.io/niobiumnz/intelliman@sha256:" + "3" * 64}):
            with self.subTest(changes=changes):
                self.exec("git", "reset", "--hard", self.base)
                self.request(**changes)
                self.refused(*self.squash())

    def test_only_regular_nonexecutable_request(self):
        self.request()
        (self.repo / REQUEST).chmod(0o755)
        self.refused(*self.squash())
        self.exec("git", "reset", "--hard", self.base)
        (self.repo / REQUEST).symlink_to(Path("catalog-release.json"))
        self.refused(*self.squash())

    def test_changed_server_inputs_since_publication_refused(self):
        self.write("src/Intelliman.Server/Program.cs", b"changed build inputs\n")
        self.base = self.commit("changed server")
        self.request()
        self.refused(*self.squash())

    def test_source_gitlink_change_not_hidden_by_local_diff_configuration(self):
        self.exec("git", "config", "diff.ignoreSubmodules", "all")
        self.exec("git", "update-index", "--add", "--cacheinfo",
                  "160000," + self.source + ",src/FictionalModule")
        self.exec("git", "-c", "commit.gpgsign=false", "commit", "--quiet",
                  "-m", "unexpected source gitlink")
        self.base = self.exec("git", "rev-parse", "HEAD").stdout.decode().strip()
        # Build a request-only reviewed squash from the changed source base.
        # Keep the gitlink in the object tree even though no submodule exists.
        self.request()
        self.exec("git", "add", "--", REQUEST)
        self.exec("git", "-c", "commit.gpgsign=false", "commit", "--quiet",
                  "-m", "reviewed request")
        reviewed = self.exec("git", "rev-parse", "HEAD").stdout.decode().strip()
        tree = self.exec("git", "rev-parse", reviewed + "^{tree}").stdout.decode().strip()
        merged = self.exec("git", "commit-tree", tree, "-p", self.base,
                           "-m", "request squash").stdout.decode().strip()
        self.refused(merged, reviewed)

    def test_extra_gitlink_cannot_be_hidden_from_the_request_delta(self):
        self.exec("git", "config", "diff.ignoreSubmodules", "all")
        self.request()
        self.exec("git", "add", "--", REQUEST)
        self.exec("git", "update-index", "--add", "--cacheinfo",
                  "160000," + self.source + ",docs/FictionalModule")
        self.exec("git", "-c", "commit.gpgsign=false", "commit", "--quiet",
                  "-m", "mixed request and gitlink")
        reviewed = self.exec("git", "rev-parse", "HEAD").stdout.decode().strip()
        tree = self.exec("git", "rev-parse", reviewed + "^{tree}").stdout.decode().strip()
        merged = self.exec("git", "commit-tree", tree, "-p", self.base,
                           "-m", "mixed squash").stdout.decode().strip()
        self.refused(merged, reviewed)

    def test_noncanonical_pin_refused_even_if_request_hash_matches(self):
        self.pin += b"\n"
        self.write(PIN, self.pin)
        self.base = self.commit("noncanonical pin")
        self.request()
        self.refused(*self.squash())

    def test_invalid_typed_pin_has_only_fixed_stop(self):
        initial = self.base
        original = json.loads(self.pin)
        for value in (
            {**original, "attempt": True},
            {**original, "run": "51"},
            {**original, "image_id": "untrusted-pin-value"},
            {**original, "unexpected": "untrusted-pin-value"},
            {key: val for key, val in original.items() if key != "source"},
        ):
            with self.subTest(value=value):
                self.exec("git", "reset", "--hard", initial)
                self.pin = canonical(value)
                self.write(PIN, self.pin)
                self.base = self.commit("invalid typed pin")
                self.request()
                self.refused(*self.squash())

    def test_review_tree_or_ancestry_unknown(self):
        self.request()
        merged, reviewed = self.squash()
        self.refused(merged, self.base)
        self.refused(merged, merged)
        self.refused(merged, "a" * 40)
        self.refused("main", reviewed)
        self.refused("a" * 40, reviewed)
        # A same-tree forged head from the wrong history is not a comparison.
        tree = self.exec("git", "rev-parse", reviewed + "^{tree}").stdout.decode().strip()
        unrelated = self.exec("git", "commit-tree", tree, "-m", "wrong ancestry").stdout.decode().strip()
        self.refused(merged, unrelated)
        # Legacy grafts otherwise forge ancestry even with --no-replace-objects.
        self.write(".git/info/grafts", (unrelated + " " + self.base + "\n").encode())
        # Independently reproduce the legacy default comparison's false base.
        self.assertEqual(self.base, self.exec("git", "--no-replace-objects", "merge-base", "--all",
                                             self.base, unrelated).stdout.decode().strip())
        self.refused(merged, unrelated)

    def test_merge_commit_or_unchanged_intent_refused(self):
        self.request()
        merged, reviewed = self.squash()
        tree = self.exec("git", "rev-parse", merged + "^{tree}").stdout.decode().strip()
        not_squash = self.exec("git", "commit-tree", tree, "-p", self.base, "-p", reviewed,
                              "-m", "merge instead of squash").stdout.decode().strip()
        self.refused(not_squash, reviewed)
        unchanged = self.exec("git", "commit-tree", tree, "-p", merged,
                              "-m", "no request delta").stdout.decode().strip()
        self.refused(unchanged, reviewed)

    def test_git_replacements_cannot_substitute_different_commit(self):
        self.request()
        merged, reviewed = self.squash()
        self.exec("git", "replace", self.base, merged)
        self.assertEqual(0, self.cli(merged, reviewed).returncode)

    def test_deep_json_does_not_emit_untrusted_data(self):
        self.write(REQUEST, b"[" * 1010 + b"]" * 1010)
        self.refused(*self.squash())

    def test_current_workflow_has_no_active_intent_caller(self):
        root = CLI.parents[2]
        for workflow in (root / ".github" / "workflows").glob("*.yml"):
            self.assertNotIn(REQUEST, workflow.read_text())
            self.assertNotIn(CLI.name, workflow.read_text())
        self.assertFalse((root / REQUEST).exists())


if __name__ == "__main__":
    unittest.main()
