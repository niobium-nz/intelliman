"""IM-111 (#17). Verify the promotion input chain offline using a real candidate fixture."""
from io import BytesIO
import json
import os
from pathlib import Path
import stat
from unittest.mock import patch
import warnings
import zipfile

import prod_package as pack
import standby_candidate as standby
from test_standby_candidate import CandidateFixture


class PackageFixture(CandidateFixture):
    def setUp(self):
        super().setUp()
        self.assertEqual(standby.main(self.args), 0)
        self.root = self.source.parent.resolve() / "models"
        self.root.mkdir()
        self.source.rename(self.root / "TEST")
        self.output_dir = self.root.parent / "result"
        self.models = {}
        for path in pack.PREREQUISITES:
            file = self.root / path
            file.parent.mkdir(exist_ok=True)
            file.write_bytes(json.dumps({"source": path}).encode())
            self.models[path] = standby.sha(file.read_bytes())
        self.enterContext(patch.object(pack, "PREREQUISITES", self.models))
        self.hosting = self.enterContext(patch.object(pack, "check_hosting"))
        self.env.update(GITHUB_WORKFLOW_REF=standby.REPO + "/.github/workflows/azure-prod.yml@refs/heads/main",
                        GITHUB_RUN_ID="8", INSPECTION_RUN="7")
        revision = self.env["GITHUB_SHA"]
        self.branch = {"protected": True, "commit": {"sha": revision}}
        repo = {"id": 99, "full_name": standby.REPO}
        self.run = {"repository": repo, "head_repository": repo, "head_sha": revision, "head_branch": "main",
                    "path": ".github/workflows/azure-test-services.yml", "event": "workflow_dispatch", "id": 7,
                    "status": "completed", "conclusion": "success", "run_attempt": 1}
        self.ci = dict(self.run, id=5, path=".github/workflows/verify.yml", event="push")
        self.jobs = [{"name": name, "conclusion": "success", "steps": [
            {"name": step, "conclusion": "success"} for step in steps]} for name, steps in pack.CHECKS.items()]
        self.archive_step = {"name": "Archive standby after TEST inspection (installed)", "conclusion": "success"}
        self.steps = next(j for j in self.jobs if j["name"] == pack.PACKAGING)["steps"]
        self.steps.append(self.archive_step)
        self.item = {"id": 9, "name": f"standby-candidate-{revision}-1", "expired": False, "workflow_run": {
            "head_sha": revision, "head_branch": "main", "id": 7, "head_repository_id": 99, "repository_id": 99}}
        self.remote = {
            "branches/main": self.branch,
            "actions/workflows/verify.yml/runs?event=push&branch=main&head_sha=" + revision:
                {"total_count": 1, "workflow_runs": [self.ci]},
            "actions/runs/7": self.run,
            "actions/runs/7/jobs": {"total_count": 4, "jobs": self.jobs},
            "actions/runs/7/artifacts": {"total_count": 1, "artifacts": [self.item]},
        }
        self.members = [(name, (self.package / name).read_bytes()) for name in ("candidate.json", standby.WORKER)]
        self.upload(self.members)
        self.requests = self.enterContext(patch.object(pack, "github", side_effect=self.github))

    def github(self, path):
        if path == "actions/artifacts/9/zip":
            return self.blob
        return json.dumps(self.remote[path]).encode()

    def upload(self, members):
        output = BytesIO()
        with warnings.catch_warnings(), zipfile.ZipFile(output, "w") as archive:
            warnings.filterwarnings("ignore", message="Duplicate name")
            for name, data in members:
                if isinstance(name, str):
                    name = zipfile.ZipInfo(name)
                    name.external_attr = (stat.S_IFREG | 0o600) << 16
                archive.writestr(name, data)
        self.blob = output.getvalue()
        self.item.update(size_in_bytes=len(self.blob), digest="sha256:" + standby.sha(self.blob))


class ProductionPackageTests(PackageFixture):
    def refused(self):
        self.assertEqual(pack.main([self.root, self.output_dir]), 2)
        self.assertFalse(self.output_dir.exists())
        self.assertNotIn("private-marker", self.output.getvalue() + self.error.getvalue())

    def test_exact_worker_and_only_approved_prerequisites(self):
        (self.root / "private-marker").write_text("private-marker")
        self.assertEqual(pack.main([self.root]), 0)
        self.requests.assert_not_called()
        self.assertEqual(pack.main([self.root, self.output_dir]), 0)
        self.hosting.assert_called_once_with({"source": "hosting/intelliman-prod-hosting.json"}, self.model)
        files = {p.name: p.read_bytes() for p in self.output_dir.iterdir()}
        receipt = json.loads(files.pop("manifest.json"))
        self.assertEqual(receipt["inspectionRun"], 7)
        self.assertEqual(receipt["packageRun"], 8)
        self.assertEqual(receipt["source"]["testEvidence"], "installed")
        self.assertEqual(receipt["source"]["verificationRun"], 5)
        self.assertEqual(receipt["source"]["artifact"], 9)
        self.assertEqual(receipt["source"]["digest"], self.item["digest"])
        self.assertEqual(receipt["image"], self.release["image"])
        self.assertEqual(receipt["files"], {k: standby.sha(v) for k, v in files.items()})
        self.assertEqual(set(files), {Path(k).name for k in self.models} | {"candidate.json", standby.WORKER})
        for name, original in self.members:
            self.assertEqual(files[name], original)
        self.assertEqual(pack.main([self.root, self.output_dir]), 2)

    def test_refuse_other_workflow_or_unprotected_or_invalid_input_before_fetch(self):
        for key, value in (("GITHUB_EVENT_NAME", "push"), ("GITHUB_REF", "refs/heads/feature/a"),
                           ("GITHUB_REPOSITORY", "other"), ("GITHUB_WORKFLOW_REF", "other"),
                           ("GITHUB_REF_PROTECTED", "false"), ("GITHUB_RUN_ATTEMPT", "2"),
                           ("INSPECTION_RUN", "../private-marker"), ("INSPECTION_RUN", "0")):
            with self.subTest(key=key), patch.dict(os.environ, {key: value}):
                self.refused()
        self.requests.assert_not_called()

    def test_refuse_stale_revision_failed_main_or_other_inspection(self):
        for target, changes in (
            (self.branch, dict(protected=False)), (self.branch["commit"], dict(sha="0" * 40)),
            (self.ci, dict(conclusion="failure")), (self.ci, dict(event="pull_request")),
            (self.run, dict(head_repository={"full_name": "untrusted"})), (self.run, dict(head_sha="0" * 40)),
            (self.run, dict(run_attempt=2)), (self.run, dict(id=8)), (self.run, dict(head_branch="feature/x")),
            (self.run, dict(event="workflow_run")), (self.run, dict(status="in_progress")),
            (self.run, dict(path=".github/workflows/other.yml")), (self.run, dict(conclusion="cancelled")),
        ):
            with self.subTest(fields=list(changes)), patch.dict(target, changes):
                self.refused()

    def test_require_all_four_successful_jobs_and_their_steps(self):
        for job in self.jobs:
            for changes in (dict(conclusion="skipped"), dict(steps=[]), dict(name="unrelated")):
                with self.subTest(job=job["name"]), patch.dict(job, changes):
                    self.refused()
            with patch.dict(job["steps"][0], conclusion="failure"):
                self.refused()

    def test_reject_missing_uncertain_or_conflicting_archive_steps(self):
        for changes in (dict(name="unexpected"), dict(conclusion="skipped"),
                        dict(name="Archive standby after TEST inspection (preview)")):
            with patch.dict(self.archive_step, changes):
                self.refused()
        self.steps.append(dict(self.archive_step, name="Archive standby after TEST inspection (preview)"))
        self.refused()

    def test_reject_missing_duplicate_expired_or_misbound_candidate(self):
        listing = self.remote["actions/runs/7/artifacts"]
        for target, changes in (
            (listing, dict(total_count=2)), (listing, dict(total_count=2, artifacts=[self.item, self.item])),
            (self.item, dict(expired=True)), (self.item, dict(name="test-arm-1")),
            (self.item, dict(size_in_bytes=pack.LIMIT + 1)), (self.item, dict(id="private-marker")),
            (self.item["workflow_run"], dict(id=1)), (self.item["workflow_run"], dict(head_repository_id=1)),
            (self.item["workflow_run"], dict(head_sha="2" * 40)),
        ):
            with self.subTest(fields=list(changes)), patch.dict(target, changes):
                self.refused()

    def test_verify_download_digest_and_length_before_unpacking(self):
        with patch.object(pack.zipfile, "ZipFile") as unzip:
            for changes in (dict(digest="sha256:" + "1" * 64), dict(size_in_bytes=1)):
                with patch.dict(self.item, changes):
                    self.refused()
            unzip.assert_not_called()

    def test_refuse_extra_duplicate_nonregular_or_oversized_members(self):
        link = zipfile.ZipInfo(standby.WORKER)
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for members in (self.members + [("../private-marker", b"x")], [self.members[0]] * 2,
                        [self.members[0], (link, self.members[1][1])],
                        [self.members[0], (standby.WORKER, b"x" * (pack.LIMIT + 1))]):
            self.upload(members)
            self.refused()

    def test_reject_different_release_or_edited_template_even_with_fresh_checksum(self):
        original = json.loads(self.members[0][1])
        for changes in (dict(revision="2" * 40), dict(mode="worker"), dict(inspectionRun=6),
                        dict(release={**self.release, "image": "private-marker"}), dict(extra="private-marker")):
            receipt = (standby.canonical({**original, **changes}) + "\n").encode()
            self.upload([("candidate.json", receipt), self.members[1]])
            self.refused()
        self.model["variables"]["stage"] = "TEST"
        data = json.dumps(self.model).encode()
        self.upload([("candidate.json", standby.receipt(data, self.release, "6" * 40, 7, "installed")),
                     (standby.WORKER, data)])
        self.refused()

    def test_template_drift_links_or_mismatched_host_stop_before_output(self):
        self.hosting.side_effect = ValueError("private-marker")
        self.refused()
        self.hosting.side_effect = None
        for path in self.models:
            file = self.root / path
            content = file.read_bytes()
            file.write_bytes(b"private-marker")
            self.refused()
            file.unlink()
            alternate = self.root / file.name
            alternate.write_bytes(content)
            file.symlink_to(alternate)
            self.refused()
            file.unlink()
            file.write_bytes(content)

    def test_recheck_main_and_inspection_after_download(self):
        def changed(path):
            if path == "actions/artifacts/9/zip":
                self.run["run_attempt"] = 2
            return self.github(path)

        self.requests.side_effect = changed
        self.refused()
        self.hosting.assert_called_once()
