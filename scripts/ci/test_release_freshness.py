"""Run the operator's actual release preflight against a disposable Git repository."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "scripts/ci/release_freshness.py"
CHECK = ROOT / "scripts/ci/check_release.sh"


class ReleasePreflight(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name)
        self.env = dict(PATH=os.defpath, HOME=str(self.repo), GIT_CONFIG_NOSYSTEM="1",
                        GIT_AUTHOR_NAME="fixture", GIT_AUTHOR_EMAIL="test@example.invalid",
                        GIT_COMMITTER_NAME="fixture", GIT_COMMITTER_EMAIL="test@example.invalid")
        self.exec("git", "init", "--quiet")
        self.write("src/Intelliman.Server/Program.cs", "v1")
        self.source = self.commit()
        self.write("scripts/ci/release_freshness.py", CLI.read_text())
        self.write("bin/gh", '''#!/bin/sh
# Offline fixture: only the two read endpoints at the selected run; no host or credentials.
echo called >> gh.calls
case "$2" in
  repos/niobium-nz/intelliman/actions/runs/51/attempts/1) cat run.json ;;
  repos/niobium-nz/intelliman/actions/runs/51/attempts/1/jobs) cat jobs.json ;;
  *) exit 99 ;;
esac
''')
        (self.repo / "bin/gh").chmod(0o700)
        self.env["PATH"] = str(self.repo / "bin") + os.pathsep + os.defpath
        self.write("jobs.json", json.dumps({"jobs": [{"name": "Publish the tested image to Docker Hub",
            "conclusion": "success", "steps": [{"name": "Pull anonymously by digest and compare with the checked image",
            "conclusion": "success"}]}]}))
        self.pin(self.source)
        self.commit()

    def exec(self, *cmd, check=True):
        return subprocess.run(cmd, cwd=self.repo, env=self.env, text=True, capture_output=True,
                              check=check, timeout=15)

    def write(self, path, value):
        target = self.repo / path
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_text(value)

    def commit(self):
        self.exec("git", "add", ".")
        self.exec("git", "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "fixture")
        return self.exec("git", "rev-parse", "HEAD").stdout.strip()

    def pin(self, source):
        self.write("scripts/ci/catalog-release.json", json.dumps({"source": source, "run": 51,
            "attempt": 1, "image": "docker.io/niobiumnz/intelliman@sha256:" + 64*"1",
            "image_id": "sha256:" + 64*"2"}))
        self.write("run.json", json.dumps({"head_sha": source, "head_branch": "main",
            "event": "workflow_dispatch", "path": ".github/workflows/server-image.yml", "conclusion": "success"}))

    def preflight(self):
        return self.exec("bash", str(CHECK), "catalog", check=False)

    def test_operator_refusal_precedes_publication_lookup_and_matching_pin_recovers(self):
        self.write("src/Intelliman.Server/Program.cs", "v2")
        successor = self.commit()
        self.env["GITHUB_ACTIONS"] = "true"
        result = self.preflight()
        self.assertNotEqual(0, result.returncode)
        self.assertTrue(result.stderr.startswith("::error::STOP: Server build inputs changed"), result.stderr)
        self.assertIn("reviewed release-record PR", result.stderr)
        self.assertFalse((self.repo / "gh.calls").exists())
        self.pin(successor)
        self.commit()
        result = self.preflight()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(["called"] * 2, (self.repo / "gh.calls").read_text().splitlines())

    def test_deployment_and_docs_changes_still_require_publication_evidence(self):
        self.write("src/Intelliman.AppHost/worker.bicep", "v2")
        self.write("docs/guide.md", "v2")
        self.write("src/AGENTS.md", "Source tree guidance")
        self.commit()
        self.assertEqual(0, self.preflight().returncode)
        self.assertEqual(["called"] * 2, (self.repo / "gh.calls").read_text().splitlines())
        self.write("jobs.json", '{"jobs":[]}')
        result = self.preflight()
        self.assertNotEqual(0, result.returncode)
        self.assertNotIn("PASS - Server inputs match protected publication", result.stdout)

    def test_missing_history_is_unconfirmed_and_does_not_offer_a_replacement(self):
        self.pin("f" * 40)
        self.commit()
        result = self.preflight()
        self.assertNotEqual(0, result.returncode)
        self.assertIn("Cannot verify", result.stderr)
        self.assertNotIn("inputs changed", result.stderr)
        self.assertFalse((self.repo / "gh.calls").exists())

    def test_tag_object_cannot_stand_in_for_the_exact_source_commit(self):
        self.exec("git", "tag", "-a", "fixture-tag", self.source, "-m", "fixture")
        self.pin(self.exec("git", "rev-parse", "fixture-tag").stdout.strip())
        self.commit()
        self.assertIn("Cannot verify", self.preflight().stderr)
        self.assertFalse((self.repo / "gh.calls").exists())

    def test_checked_pin_cli_distinguishes_unknown_from_all_stale_without_falling_through(self):
        self.write("src/Intelliman.Server/Program.cs", "changed")
        self.write("bin/gh", """#!/bin/sh
echo "$4" >> pin.calls
case "$4" in
  /repos/niobium-nz/intelliman/git/ref/heads/main) printf '{"object":{"sha":"%s"}}' "$GITHUB_SHA" ;;
  /repos/niobium-nz/intelliman/actions/workflows/server-image.yml/runs*) cat candidates.json ;;
  *) exit 99 ;;
esac
""")
        self.write("bin/docker", "#!/bin/sh\necho unexpected >> registry.calls\nexit 99\n")
        (self.repo / "bin/docker").chmod(0o700)
        head = self.commit()
        self.env.update(GITHUB_ACTIONS="true", GITHUB_REPOSITORY="niobium-nz/intelliman",
            GITHUB_REF="refs/heads/main", GITHUB_REF_PROTECTED="true", GITHUB_SHA=head,
            GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_RUN_ATTEMPT="1", PROFILE="optional",
            RUNNER_TEMP=str(self.repo), GITHUB_STEP_SUMMARY=str(self.repo / "summary"))
        for sources, diagnostic in (
                (["f"*40, head], "Cannot verify candidate source ancestry/build inputs"),
                ([self.source], "stale Server build inputs")):
            with self.subTest(diagnostic=diagnostic):
                self.write("candidates.json", json.dumps({"workflow_runs": [
                    {"id": i, "run_number": i, "run_attempt": 1, "head_sha": source}
                    for i, source in zip((13, 12), sources)]}))
                self.write("pin.calls", "")
                outcome = self.exec(sys.executable, "-B", "-E", "-s",
                                    str(ROOT / "scripts/ci/checked_release_pin.py"), check=False)
                self.assertEqual(1, outcome.returncode)
                self.assertIn("::error::STOP:", outcome.stderr)
                self.assertIn(diagnostic, outcome.stderr)
                self.assertNotIn(head, outcome.stderr)
                calls = (self.repo / "pin.calls").read_text().splitlines()
                self.assertEqual(2, len(calls))  # No per-candidate run/receipt lookup or fallback.
                self.assertFalse((self.repo / "registry.calls").exists())
                self.assertFalse((self.repo / "checked-release-proposal.json").exists())

    def test_shared_build_and_contract_edits_refuse_at_the_operator_entrypoint(self):
        for path in ("Directory.Build.props", "Directory.Build.targets", "NuGet.Config", "global.json",
                     ".gitattributes", "src/Intelliman.Contracts/Example.cs", "src/Intelliman.Core/A.cs",
                     "src/Intelliman.Server/AGENTS.md", "src/AGENTS.md.props", "src/Other.md",
                     "src/AGENTS.md/Nested.cs"):
            with self.subTest(path=path):
                self.write(path, "# changed\n")
                self.commit()
                self.assertIn("Server build inputs changed", self.preflight().stderr)
                (self.repo / path).unlink()
                self.commit()
        self.assertFalse((self.repo / "gh.calls").exists())
