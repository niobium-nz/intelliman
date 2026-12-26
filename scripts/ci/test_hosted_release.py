from base64 import b64encode
import copy
import json
import unittest

from hosted_release import installed_release, installed_release_record, legacy_bootstrap_image, KEYS, REPO, WORKFLOW
from onboarding_release_schema import COMMON, LEGACY, DIRECTORY, MARKER
from test_onboarding_release_schema import fixture as source_fixture, SOURCE as TEST_SOURCE


def fixture(stage="TEST"):
    source = "a" * 40
    run_id = 1234
    tags = dict(zip(KEYS, [source, "1234/1", "b" * 64], strict=True))
    base = "actions/runs/1234/attempts/1"
    repository = {"full_name": REPO, "id": 19}
    run = {"repository": repository, "head_repository": repository, "id": run_id, "run_attempt": 1,
           "head_sha": source, "head_branch": "main", "event": "workflow_dispatch", "path": WORKFLOW,
           "status": "completed", "conclusion": "success", "display_title": f"Hosted operator installation ({stage.lower()} / install)"}
    job = {"name": "Install or verify exact stopped hosted operator", "head_sha": source, "run_id": run_id, "run_attempt": 1,
           "status": "completed", "conclusion": "success", "steps": [
               {"name": "Verify existing checked public image and one-time identity configuration", "conclusion": "success"},
               {"name": "Apply only exact stopped operator upgrade", "conclusion": "success"}]}
    record = {"source": "c" * 40, "run": 876, "attempt": 1,
              "image": "docker.io/niobiumnz/intelliman@sha256:" + "d" * 64, "image_id": "sha256:" + "e" * 64}
    body = json.dumps(record).encode()
    file = {"path": "scripts/ci/catalog-release.json", "type": "file", "encoding": "base64",
            "size": len(body), "content": b64encode(body).decode()}
    return tags, {base: run, base + "/jobs?per_page=100": {"total_count": 1, "jobs": [job]},
                  "contents/scripts/ci/catalog-release.json?ref=" + source: file}, record["image"]


class InstalledReleaseTests(unittest.TestCase):
    def test_known_installed_provenance_is_resolved_from_exact_run_and_commit(self):
        for stage in ("TEST", "PROD"):
            tags, responses, image = fixture(stage)
            calls = []
            def fetch(path):
                calls.append(path)
                return responses[path]
            self.assertEqual((image, "b" * 64), installed_release(tags, stage, fetch))
            self.assertEqual(list(responses), calls)
        self.assertIsNone(installed_release({"other": "keep"}, "TEST", lambda _: self.fail("unexpected lookup")))

    def test_partial_tags_and_wrong_run_source_stage_preview_or_job_never_fall_back(self):
        for fault in ("partial", "preview", "stage", "sha", "failed", "job", "file"):
            tags, responses, _ = fixture()
            base = "actions/runs/1234/attempts/1"
            if fault == "partial":
                tags.pop(KEYS[2])
            elif fault == "preview":
                responses[base]["display_title"] = "Hosted operator installation (test / preview)"
            elif fault == "stage":
                responses[base]["display_title"] = "Hosted operator installation (prod / install)"
            elif fault == "sha":
                responses[base]["head_sha"] = "f" * 40
            elif fault == "failed":
                responses[base]["conclusion"] = "failure"
            elif fault == "job":
                responses[base + "/jobs?per_page=100"]["jobs"][0]["steps"][1]["conclusion"] = "skipped"
            else:
                responses["contents/scripts/ci/catalog-release.json?ref=" + "a" * 40]["size"] += 1
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                installed_release(tags, "TEST", responses.__getitem__)


    def test_installed_release_schema_uses_image_source_not_latest_pin_or_app_metadata(self):
        for stage in ("TEST", "PROD"):
            for common in (False, True):
                tags, responses, image = fixture(stage)
                inputs = source_fixture(common)
                inputs = {path.replace(TEST_SOURCE, "c" * 40): item for path, item in inputs.items()}
                responses.update(inputs)
                result=installed_release_record(tags,stage,responses.__getitem__)
                self.assertEqual(image,result.image)
                self.assertEqual("c"*40,result.image_source)
                self.assertEqual(COMMON if common else LEGACY,result.schema)
                self.assertEqual("b"*64,result.vendor)
                self.assertEqual("sha256:"+"e"*64,result.image_id)
        self.assertIsNone(installed_release_record({}, "TEST", lambda _: self.fail("unexpected lookup")))

    def test_installed_schema_read_failure_is_not_literal_legacy_fallback(self):
        tags, responses, _ = fixture()
        with self.assertRaises(KeyError): installed_release_record(tags,"TEST",responses.__getitem__)
        responses[f"contents/{DIRECTORY}?ref="+"c"*40] = {"message":"Forbidden"}
        with self.assertRaises(ValueError): installed_release_record(tags,"TEST",responses.__getitem__)


    def test_legacy_bootstrap_refuses_common_only_checked_image_source(self):
        record={"source":TEST_SOURCE,"image":"docker.io/niobiumnz/intelliman@sha256:"+"a"*64}
        self.assertEqual(record["image"],legacy_bootstrap_image(record,source_fixture(False).__getitem__))
        with self.assertRaises(ValueError):legacy_bootstrap_image(record,source_fixture(True).__getitem__)


if __name__ == "__main__":
    unittest.main()
