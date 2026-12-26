import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from checked_release_pin import FILES, Native, choose, digest, main, normalized, proposal

BASE, OLD, NEW = (c * 40 for c in "abc")
OLD_RECORD = {"source": OLD, "run": 9, "attempt": 1,
              "image": "docker.io/niobiumnz/intelliman@sha256:" + "1" * 64, "image_id": "sha256:" + "2" * 64}
NEW_RECORD = {**OLD_RECORD, "source": NEW, "run": 10, "image": "docker.io/niobiumnz/intelliman@sha256:" + "3" * 64}


def plan(changed=True):
    record = NEW_RECORD if changed else OLD_RECORD
    return {"profile": "optional", "path": FILES["optional"], "base": BASE, "record": record,
            "recordSha256": digest(record), "changed": changed}


class Selection(unittest.TestCase):
    def native(self, rows, *, compatible=True, ancestor=True, previous_number=9):
        n = MagicMock()
        n.compatible.return_value = compatible
        n.source_ancestor.return_value = ancestor
        def api(path, **kwargs):
            if path.startswith("actions/workflows/"):
                return {"workflow_runs": rows}
            if path == "actions/runs/9/attempts/1":
                return {"path": ".github/workflows/server-image.yml", "id": 9, "head_sha": OLD, "run_number": previous_number}
            if path.endswith("/jobs?per_page=100") or path.endswith("/artifacts?per_page=100"):
                return {}
            if path.endswith("/zip"):
                return b"fictional archive"
            return {"run_number": 10}
        n.api.side_effect = api
        return n

    def test_latest_compatible_profile_and_no_op(self):
        rows = [{"id": 11, "run_number": 11, "run_attempt": 1, "head_sha": NEW},
                {"id": 10, "run_number": 10, "run_attempt": 1, "head_sha": NEW}]
        n = self.native(rows)
        with patch("checked_release_pin.Path.read_bytes", return_value=normalized(OLD_RECORD)), \
             patch("checked_release_pin.selected_publication", side_effect=[{"ready": False}, {"ready": True,"artifact_id": 123,"artifact_digest":"sha256:"+"4"*64}]), \
             patch("checked_release_pin.prepare_archive", return_value={"profile":"optional","record":NEW_RECORD}):
            selected = choose("optional", BASE, n)
        self.assertEqual(plan(),selected)
        n.registry.assert_called_once_with(NEW_RECORD)
        with patch("checked_release_pin.Path.read_bytes", return_value=normalized(NEW_RECORD)), \
             patch("checked_release_pin.selected_publication", return_value={"ready":True,"artifact_id":123,"artifact_digest":"sha256:"+"4"*64}), \
             patch("checked_release_pin.prepare_archive", return_value={"profile":"optional","record":NEW_RECORD}):
            self.assertFalse(choose("optional", BASE, self.native(rows))["changed"])

    def test_refuses_incompatible_unknown_and_downgrade(self):
        rows=[{"id":10,"run_number":10,"run_attempt":1,"head_sha":NEW}]
        for n in (self.native(rows,compatible=False),self.native(rows,ancestor=False),self.native(rows,previous_number=11)):
            with patch("checked_release_pin.Path.read_bytes", return_value=normalized(OLD_RECORD)), \
                 patch("checked_release_pin.selected_publication", return_value={"ready":True,"artifact_id":123,"artifact_digest":"sha256:"+"4"*64}), \
                 patch("checked_release_pin.prepare_archive", return_value={"profile":"optional","record":NEW_RECORD}), self.assertRaises(ValueError):
                choose("optional", BASE,n)
            n.registry.assert_not_called()


class ReviewProposal(unittest.TestCase):
    def test_only_exact_base_profile_record_and_optional_origin_pair(self):
        got=proposal(plan(),BASE,origin_run="10",origin_source=NEW)
        self.assertEqual({"schema":1,"base":BASE,"profile":"optional","path":FILES["optional"],
            "record":NEW_RECORD,"recordSha256":digest(NEW_RECORD),"changed":True,
            "activation":False,"repositoryMutation":False},got)
        self.assertFalse(proposal(plan(False),BASE)["changed"])
        for value,head,run,source in (
            (plan(),OLD,"",""),
            (dict(plan(),path=FILES["ordinary"]),BASE,"",""),
            (dict(plan(),recordSha256=digest(OLD_RECORD)),BASE,"",""),
            (plan(),BASE,"9",NEW),(plan(),BASE,"10",OLD),(plan(),BASE,"10",""),
            (plan(),BASE,"",NEW),(plan(),BASE,"10",NEW.upper())):
            with self.subTest(head=head,run=run,source=source),self.assertRaises(ValueError):
                proposal(value,head,origin_run=run,origin_source=source)

    def test_native_api_has_no_write_operation(self):
        with patch("checked_release_pin.exec_checked",return_value=b'{"ok":true}') as run:
            self.assertEqual({"ok":True},Native().api("git/ref/heads/main"))
            run.assert_called_once_with(["gh","api","--method","GET",
                "/repos/niobium-nz/intelliman/git/ref/heads/main"])
            with self.assertRaises(TypeError):
                Native().api("git/refs/heads/main",method="PATCH")
            self.assertEqual(1,run.call_count)

    def test_fresh_proposal_artifact_and_stale_or_unprotected_rejection(self):
        for variant in ("ok","changed-main","unprotected","origin-mismatch"):
            with self.subTest(variant=variant),tempfile.TemporaryDirectory() as directory:
                root=Path(directory);summary=root/"summary"
                env=dict(GITHUB_REPOSITORY="niobium-nz/intelliman",GITHUB_REF="refs/heads/main",
                    GITHUB_EVENT_NAME="workflow_dispatch",GITHUB_RUN_ATTEMPT="1",
                    GITHUB_REF_PROTECTED="false" if variant=="unprotected" else "true",
                    GITHUB_SHA=BASE,PROFILE="optional",RUNNER_TEMP=directory,
                    GITHUB_STEP_SUMMARY=str(summary),BOUND_ORIGIN_RUN="11" if variant=="origin-mismatch" else "10",
                    BOUND_ORIGIN_SOURCE=NEW)
                native=MagicMock();native.current_head.side_effect=[BASE,NEW if variant=="changed-main" else BASE]
                with patch.dict(os.environ,env,clear=True),patch("checked_release_pin.Native",return_value=native), \
                     patch("checked_release_pin.exec_checked",return_value=(BASE+"\n").encode()), \
                     patch("checked_release_pin.choose",return_value=plan()):
                    if variant=="ok":
                        main()
                        path=root/"checked-release-proposal.json"
                        self.assertEqual(proposal(plan(),BASE,origin_run="10",origin_source=NEW),json.loads(path.read_text()))
                        self.assertTrue(summary.exists())
                    else:
                        with self.assertRaises(ValueError):main()
                        self.assertFalse((root/"checked-release-proposal.json").exists())
                native.api.assert_not_called()

    def test_workflows_no_longer_expose_a_direct_pin_or_temporary_release_exception(self):
        root=Path(__file__).resolve().parents[2]/".github"/"workflows"
        image=(root/"server-image.yml").read_text()
        preview=(root/"pin-checked-server-release.yml").read_text()
        for text in (image,preview):
            self.assertNotIn("contents: write",text)
            self.assertNotIn("actions: write",text)
            self.assertNotIn("pin_after_publish",text)
            self.assertNotIn("test_candidate_sha",text)
        self.assertIn("github.ref_protected",image)
        self.assertIn("checked-release-proposal.json",preview)
        self.assertNotIn("PIN_OPERATION",preview)
        self.assertFalse((root.parent.parent/"scripts"/"ci"/"checked_publication_pin_handoff.py").exists())
        verify=(root/"verify.yml").read_text()
        self.assertNotIn("repository_dispatch",verify)
        self.assertNotIn("post-pin-inventory",verify)
        self.assertNotIn("id-token: write",verify)
        inventory=(root/"azure-test-feature.yml").read_text()
        self.assertIn("github.event.workflow_run.event == 'push'",inventory)


if __name__ == '__main__':
    unittest.main()
