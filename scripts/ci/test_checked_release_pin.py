import json
import os
from pathlib import Path
import tempfile
import subprocess
import unittest
from unittest.mock import MagicMock, patch

from checked_release_pin import (FILES, MONITOR_FILES, MONITOR_CONTRACT, Native, choose, digest, main, normalized,
                                 monitor_record, monitor_normalized, monitor_digest, proposal)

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


class MonitorSelection(unittest.TestCase):
    def native(self, rows, *, current=None, compatible=True, ancestor=True, previous_number=9):
        n = Selection().native(rows, compatible=compatible, ancestor=ancestor, previous_number=previous_number)
        inherited = n.api.side_effect
        def api(path, **kwargs):
            value = inherited(path, **kwargs)
            if path == "actions/runs/9/attempts/1":
                value.update(run_attempt=1, head_branch="main", status="completed", conclusion="success")
            return value
        n.api.side_effect = api
        n.monitor_pin.return_value = current
        n.monitor_source_ancestor.return_value = ancestor
        return n

    @staticmethod
    def role_record(record, target):
        return record | {"role": "monitor", "environment": MONITOR_FILES[target][1],
                         "queueContract": MONITOR_CONTRACT}

    def select(self, n, target, record=NEW_RECORD, profile="optional"):
        with patch("checked_release_pin.Path.read_bytes", side_effect=AssertionError("legacy or sender pin read")), \
             patch("checked_release_pin.selected_publication", return_value={"ready":True,"artifact_id":123,"artifact_digest":"sha256:"+"4"*64}), \
             patch("checked_release_pin.prepare_archive",return_value={"profile":profile,"record":record}):
            return choose("optional", BASE, n, target=target)

    def test_first_real_absence_is_role_local_and_not_an_install(self):
        rows=[{"id":10,"run_number":10,"run_attempt":1,"head_sha":NEW}]
        for target in MONITOR_FILES:
            with self.subTest(target=target):
                n=self.native(rows)
                got=self.select(n,target)
                record=self.role_record(NEW_RECORD,target)
                expected={"target":target,"profile":"optional","path":MONITOR_FILES[target][0],"base":BASE,
                    "record":record,"recordSha256":monitor_digest(record,target),"currentRecordPresent":False,
                    "currentRecordSha256":None,"changed":True}
                self.assertEqual(expected,got)
                n.monitor_pin.assert_called_once_with(MONITOR_FILES[target][0],BASE)
                n.source_ancestor.assert_not_called()
                n.monitor_source_ancestor.assert_not_called()
                n.registry.assert_called_once_with(NEW_RECORD)
                report=proposal(got,BASE,origin_run="10",origin_source=NEW)
                self.assertEqual(2,report["schema"])
                self.assertEqual(record,report["record"])
                self.assertFalse(report["activation"])
                self.assertFalse(report["repositoryMutation"])
                self.assertFalse(report["currentRecordPresent"])
                self.assertIsNone(report["currentRecordSha256"])
                self.assertTrue(report["changed"])

    def test_same_role_no_op_and_monotonic_successor_only(self):
        rows=[{"id":10,"run_number":10,"run_attempt":1,"head_sha":NEW}]
        target="monitor-test"
        old = self.role_record(OLD_RECORD,target)
        new = self.role_record(NEW_RECORD,target)
        for record,changed in ((old,True),(new,False)):
            n=self.native(rows,current=monitor_normalized(record,target))
            got=self.select(n,target)
            self.assertEqual(changed,got["changed"])
            self.assertTrue(got["currentRecordPresent"])
            self.assertEqual(monitor_digest(record,target),got["currentRecordSha256"])
            n.monitor_source_ancestor.assert_called_once_with(record["source"],NEW)
            n.source_ancestor.assert_not_called()
            self.assertEqual(changed,proposal(got,BASE)["changed"])
        for n in (self.native(rows,current=monitor_normalized(old,target),ancestor=False),
                  self.native(rows,current=monitor_normalized(old,target),previous_number=11)):
            with self.assertRaises(ValueError):self.select(n,target)
            n.registry.assert_not_called()

    def test_missing_or_malformed_evidence_never_chooses_other_pin(self):
        rows=[{"id":10,"run_number":10,"run_attempt":1,"head_sha":NEW}]
        target="monitor-test"
        old=self.role_record(OLD_RECORD,target)
        for record in (OLD_RECORD,dict(old,role="sender"),dict(old,environment="PROD"),
                       dict(old,queueContract="Legacy"),dict(old,attempt=2),dict(old,run=True),dict(old,extra="unknown")):
            n=self.native(rows,current=json.dumps(record).encode())
            with self.assertRaises(ValueError):self.select(n,target)
            n.api.assert_not_called()
        for raw in (b"",b"{}",b"[" + b"1"*65536+b"]",
                    json.dumps(old).replace('"role": "monitor"', '"role": "sender", "role": "monitor"').encode()):
            n=self.native(rows,current=raw)
            with self.assertRaises(ValueError):self.select(n,target)
            n.api.assert_not_called()
        for variant,record,profile in (("retry",dict(NEW_RECORD,attempt=2),"optional"),
                                       ("wrong-profile",NEW_RECORD,"ordinary"),
                                       ("invalid-run",dict(NEW_RECORD,run=True),"optional")):
            n=self.native(rows)
            with self.subTest(variant=variant),self.assertRaises(ValueError):self.select(n,target,record,profile)
            n.registry.assert_not_called()
        n=self.native(rows)
        with self.assertRaises(ValueError):self.select(n,"sender")
        n.monitor_pin.assert_not_called()

    def test_proposal_scope_base_origin_and_prior_witness_are_exact(self):
        n=self.native([{"id":10,"run_number":10,"run_attempt":1,"head_sha":NEW}])
        valid=self.select(n,"monitor-test")
        for bad in (dict(valid,base=OLD),dict(valid,path=FILES["optional"]),
                    dict(valid,target="monitor-prod"),dict(valid,record=dict(valid["record"],environment="PROD")),
                    dict(valid,currentRecordPresent=True),dict(valid,currentRecordPresent=0),
                    dict(valid,currentRecordSha256="1"*64),dict(valid,changed=False),
                    dict(valid,recordSha256=monitor_digest(self.role_record(OLD_RECORD,"monitor-test"),"monitor-test"))):
            with self.assertRaises(ValueError):proposal(bad,BASE)
        for run,source in (("9",NEW),("10",OLD),("","c"*40),("10","")):
            with self.assertRaises(ValueError):proposal(valid,BASE,origin_run=run,origin_source=source)

    def test_new_target_main_artifact_does_not_create_pin(self):
        rows=[{"id":10,"run_number":10,"run_attempt":1,"head_sha":NEW}]
        n=self.native(rows)
        target="monitor-prod"
        result=self.select(n,target)
        for variant in ("ok","stale-main","mismatched-origin"):
            with self.subTest(variant=variant),tempfile.TemporaryDirectory() as directory:
                root=Path(directory)
                env=dict(GITHUB_REPOSITORY="niobium-nz/intelliman",GITHUB_REF="refs/heads/main",
                    GITHUB_EVENT_NAME="workflow_dispatch",GITHUB_RUN_ATTEMPT="1",GITHUB_REF_PROTECTED="true",
                    GITHUB_SHA=BASE,PROFILE="optional",TARGET=target,RUNNER_TEMP=directory,
                    GITHUB_STEP_SUMMARY=str(root/"summary"),BOUND_ORIGIN_RUN="11" if variant=="mismatched-origin" else "10",
                    BOUND_ORIGIN_SOURCE=NEW)
                native=MagicMock();native.current_head.side_effect=[BASE,NEW if variant=="stale-main" else BASE]
                with patch.dict(os.environ,env,clear=True),patch("checked_release_pin.Native",return_value=native), \
                     patch("checked_release_pin.exec_checked",return_value=(BASE+"\n").encode()), \
                     patch("checked_release_pin.choose",return_value=result) as choose_record:
                    if variant=="ok":
                        main()
                        self.assertEqual(proposal(result,BASE,origin_run="10",origin_source=NEW),
                            json.loads((root/"checked-release-proposal.json").read_text()))
                        choose_record.assert_called_once_with("optional",BASE,native,target=target)
                    else:
                        with self.assertRaises(ValueError):main()
                        self.assertFalse((root/"checked-release-proposal.json").exists())
                self.assertFalse((root/MONITOR_FILES[target][0]).exists())
                native.api.assert_not_called()


class NativeMonitorCustody(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.cwd=Path.cwd()
        os.chdir(self.temporary.name)
        self.addCleanup(os.chdir,self.cwd)
        Path("scripts/ci").mkdir(parents=True)
        # An existing legacy pin is not a monitor pin.
        Path(FILES["optional"]).write_bytes(normalized(OLD_RECORD))
        self.git("init","-q")
        self.commit()
        self.path=Path(MONITOR_FILES["monitor-test"][0])
        self.record=MonitorSelection.role_record(NEW_RECORD,"monitor-test")
        self.raw=monitor_normalized(self.record,"monitor-test")

    def git(self,*args):
        env = dict(PATH=os.defpath, HOME=self.temporary.name, GIT_CONFIG_NOSYSTEM="1",
                   GIT_CONFIG_GLOBAL="/dev/null", GIT_TERMINAL_PROMPT="0")
        return subprocess.run(["git","-c","user.email=fixture@example.invalid","-c","user.name=Fictional",
            "-c","commit.gpgsign=false","-c","core.hooksPath=/dev/null",*args],
            env=env,capture_output=True,check=True,timeout=15).stdout

    def commit(self):
        self.git("add",".")
        self.git("commit","-qm","invented fixture")
        return self.git("rev-parse","HEAD").decode().strip()

    def test_only_exact_git_and_local_absence_can_be_first(self):
        head=self.git("rev-parse","HEAD").decode().strip()
        self.assertIsNone(Native().monitor_pin(str(self.path),head))
        self.path.write_bytes(self.raw)
        with self.assertRaises(ValueError):Native().monitor_pin(str(self.path),head)
        self.path.unlink()
        self.path.symlink_to("missing")
        with self.assertRaises(ValueError):Native().monitor_pin(str(self.path),head)
        self.path.unlink()
        self.path.mkdir()
        with self.assertRaises(ValueError):Native().monitor_pin(str(self.path),head)
        self.path.rmdir()
        with self.assertRaises(ValueError):Native().monitor_pin(str(self.path),"f"*40)

    def test_exact_tracked_regular_bytes_only(self):
        self.path.write_bytes(self.raw)
        head=self.commit()
        self.assertEqual(self.raw,Native().monitor_pin(str(self.path),head))
        self.path.write_bytes(self.raw+b" ")
        with self.assertRaises(ValueError):Native().monitor_pin(str(self.path),head)
        self.path.write_bytes(self.raw)
        self.path.chmod(0o755)
        with self.assertRaises(ValueError):Native().monitor_pin(str(self.path),head)
        self.path.unlink()
        with self.assertRaises(OSError):Native().monitor_pin(str(self.path),head)
        self.path.symlink_to(Path(FILES["optional"]).name)
        with self.assertRaises(OSError):Native().monitor_pin(str(self.path),head)

    def test_staged_only_selected_drift_cannot_qualify_absence_or_presence(self):
        head=self.git("rev-parse","HEAD").decode().strip()
        self.path.write_bytes(self.raw)
        self.git("add",str(self.path))
        self.path.unlink()
        # HEAD and working tree are both absent, but the index is not.
        with self.assertRaises(ValueError):Native().monitor_pin(str(self.path),head)
        self.path.write_bytes(self.raw)
        head=self.commit()
        self.git("rm","--cached",str(self.path))
        # HEAD and working bytes match, but the staged deletion is not safe.
        with self.assertRaises(ValueError):Native().monitor_pin(str(self.path),head)
        self.git("add",str(self.path))
        self.assertEqual(self.raw,Native().monitor_pin(str(self.path),head))
        self.path.write_bytes(self.raw+b" ")
        self.git("add",str(self.path))
        self.path.write_bytes(self.raw)
        # Staged different blob despite exact restored working bytes.
        with self.assertRaises(ValueError):Native().monitor_pin(str(self.path),head)

    def test_monitor_ancestry_ignores_local_replacement_refs(self):
        original=self.git("rev-parse","HEAD").decode().strip()
        original_tree=self.git("rev-parse","HEAD^{tree}").decode().strip()
        unrelated=self.git("commit-tree",original_tree,"-m","invented unrelated root").decode().strip()
        successor=self.git("commit-tree",original_tree,"-p",unrelated,"-m","invented replacement").decode().strip()
        self.assertFalse(Native().monitor_source_ancestor(unrelated,original))
        self.git("replace",original,successor)
        # The unchanged legacy helper follows the Git history view; the new
        # monitor path binds original object identity and must still refuse.
        self.assertTrue(Native().source_ancestor(unrelated,original))
        self.assertFalse(Native().monitor_source_ancestor(unrelated,original))
        self.assertTrue(Native().monitor_source_ancestor(unrelated,successor))
        self.git("tag","-a","fictional-tag",unrelated,"-m","invented annotated tag")
        tag=self.git("rev-parse","fictional-tag").decode().strip()
        with self.assertRaises(ValueError):Native().monitor_source_ancestor(tag,successor)

    def test_committed_nonregular_path_or_unknown_tree_refuses(self):
        self.path.symlink_to(Path(FILES["optional"]).name)
        head=self.commit()
        with self.assertRaises(ValueError):Native().monitor_pin(str(self.path),head)
        self.path.unlink()
        self.path.mkdir()
        (self.path/"not-a-record").write_bytes(b"fictional")
        head=self.commit()
        with self.assertRaises(ValueError):Native().monitor_pin(str(self.path),head)
        with patch("checked_release_pin.exec_checked",side_effect=[(head+"\n").encode(),ValueError("unconfirmed tree")]):
            with self.assertRaises(ValueError):Native().monitor_pin(str(self.path),head)
        with patch("checked_release_pin.exec_checked",side_effect=[(head+"\n").encode(),b""]):
            with self.assertRaises(ValueError):Native().monitor_pin(str(self.path),head)
        exact_parent=b"040000 tree "+b"1"*40+b"\tscripts/ci\x00"
        exact_leaf=b"100644 blob "+b"2"*40+b"\t"+str(self.path).encode()+b"\x00"
        conflict=b"100644 "+b"2"*40+b" 1\t"+str(self.path).encode()+b"\x00"
        with patch("checked_release_pin.exec_checked",side_effect=[(head+"\n").encode(),exact_parent,exact_leaf,conflict]):
            with self.assertRaises(ValueError):Native().monitor_pin(str(self.path),head)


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
        self.assertIn("options: [legacy, monitor-test, monitor-prod]",preview)
        self.assertIn("TARGET: ${{ inputs.target }}",preview)
        self.assertIn("actions: read",preview)
        self.assertIn("contents: read",preview)
        self.assertNotIn("id-token: write",preview)
        self.assertNotIn("repository_dispatch",preview)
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
