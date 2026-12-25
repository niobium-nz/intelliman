from copy import deepcopy
import json
import unittest
from unittest.mock import MagicMock, patch

from checked_release_pin import FILES, apply, choose, digest, normalized

BASE, OLD, NEW, COMMIT, TREE, UPDATED = (c * 40 for c in "abcdef")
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


class Commit(unittest.TestCase):
    def native(self, *, delta_extra=False, patch_error=False, race=False):
        n=MagicMock()
        n.current_head.side_effect=[BASE, NEW if race else BASE, COMMIT]
        import base64
        def api(path, *, method="GET", payload=None, raw=False):
            if path==f"git/commits/{BASE}":return {"tree":{"sha":TREE}}
            if path=="git/trees":
                self.assertEqual({"base_tree":TREE,"tree":[{"path":FILES["optional"],"mode":"100644","type":"blob","content":normalized(NEW_RECORD).decode()}]},payload)
                return {"sha":UPDATED}
            if path=="git/commits":
                self.assertEqual([BASE],payload["parents"]);return {"sha":COMMIT}
            if path.startswith("compare/"):
                files=[{"filename":FILES["optional"],"status":"modified"}]
                if delta_extra:files.append({"filename":"other","status":"modified"})
                return {"ahead_by":1,"behind_by":0,"files":files}
            if path.startswith("contents/"):return {"content":base64.b64encode(normalized(NEW_RECORD)).decode()}
            if path=="git/refs/heads/main":
                self.assertEqual({"sha":COMMIT,"force":False},payload)
                if patch_error:raise ValueError("uncertain")
                return {"object":{"sha":COMMIT}}
            if path=="dispatches":self.assertEqual({"event_type":"checked-release-pin","client_payload":{"sha":COMMIT}},payload);return None
            self.fail(path)
        n.api.side_effect=api
        return n

    def test_exact_single_record_fast_forward_and_verification(self):
        n=self.native(); result=apply(plan(),n,approved_record=digest(NEW_RECORD))
        self.assertEqual({"status":"pinned-verification-dispatched","source":COMMIT,"activation":False},result)
        self.assertEqual(1,sum(c.args[0]=="git/refs/heads/main" for c in n.api.call_args_list))
        self.assertEqual(1,sum(c.args[0]=="dispatches" for c in n.api.call_args_list))

    def test_noop_and_wrong_preview_do_not_write(self):
        n=self.native();self.assertEqual("already-pinned",apply(plan(False),n,approved_record=digest(OLD_RECORD))["status"]);n.api.assert_not_called()
        n=self.native();with_wrong=plan()
        with self.assertRaises(ValueError):apply(with_wrong,n,approved_record=digest(OLD_RECORD))
        n.api.assert_not_called()

    def test_extra_diff_race_or_uncertain_write_never_dispatch_or_repeat(self):
        for n, expected_patch in ((self.native(delta_extra=True),0),(self.native(race=True),0),(self.native(patch_error=True),1)):
            with self.assertRaises(ValueError):apply(plan(),n,approved_record=digest(NEW_RECORD))
            self.assertEqual(expected_patch,sum(c.args[0]=="git/refs/heads/main" for c in n.api.call_args_list))
            self.assertFalse(any(c.args[0]=="dispatches" for c in n.api.call_args_list))


if __name__ == '__main__':
    unittest.main()
