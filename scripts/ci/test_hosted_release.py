from base64 import b64encode
import copy
import json
import unittest

from hosted_release import installed_release, installed_release_record, legacy_bootstrap_image, failed_install_record, reconciliation_prior, KEYS, REPO, WORKFLOW
from hosted_operator_install import verify_origin_repair_preview
from onboarding_release_schema import COMMON, LEGACY, DIRECTORY, MARKER
from test_onboarding_release_schema import fixture as source_fixture, SOURCE as TEST_SOURCE
from test_onboarding_vendor_provenance import ACTUAL_VENDOR, vendor_fixture
from onboarding_vendor_provenance import MODULES


def fixture(stage="TEST"):
    source = "a" * 40
    run_id = 1234
    tags = dict(zip(KEYS, [source, "1234/1", ACTUAL_VENDOR], strict=True))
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
                  "contents/scripts/ci/catalog-release.json?ref=" + source: file, **vendor_fixture(source)}, record["image"]


def marker_responses(source, common=True):
    values={path.replace(TEST_SOURCE,source):item for path,item in source_fixture(common).items()}
    for path,item in values.items():
        if path.startswith("compare/"):
            item["base_commit"]["sha"]=item["merge_base_commit"]["sha"]=source
    return values


def attempt_fixture(responses, run_id, source, stage, record, mode, successful):
    original=responses["actions/runs/1234/attempts/1"]
    page=responses["actions/runs/1234/attempts/1/jobs?per_page=100"]
    path=f"actions/runs/{run_id}/attempts/1"
    result="success" if successful else "failure"
    responses[path]={**original,"id":run_id,"head_sha":source,"conclusion":result,
                     "display_title":f"Hosted operator installation ({stage.lower()} / {mode})"}
    jobs=copy.deepcopy(page);job=jobs["jobs"][0]
    job.update({"head_sha":source,"run_id":run_id,"conclusion":result})
    job["steps"][1]["conclusion"]=result
    responses[path+"/jobs?per_page=100"]=jobs
    body=json.dumps(record).encode()
    responses["contents/scripts/ci/catalog-release.json?ref="+source]={"path":"scripts/ci/catalog-release.json","type":"file",
        "encoding":"base64","size":len(body),"content":b64encode(body).decode()}
    responses.update(vendor_fixture(source))


class InstalledReleaseTests(unittest.TestCase):
    def test_known_installed_provenance_is_resolved_from_exact_run_and_commit(self):
        for stage in ("TEST", "PROD"):
            tags, responses, image = fixture(stage)
            calls = []
            def fetch(path):
                calls.append(path)
                return responses[path]
            self.assertEqual((image, ACTUAL_VENDOR), installed_release(tags, stage, fetch))
            self.assertEqual(list(responses), calls)
        self.assertIsNone(installed_release({"other": "keep"}, "TEST", lambda _: self.fail("unexpected lookup")))

    def test_repair_requires_exact_successful_same_source_same_environment_repair_preview(self):
        for stage in ("TEST","PROD"):
            for fault in (None, "ordinary-preview", "install", "other-source", "other-environment",
                          "failed", "retry", "skipped-job", "different-publication"):
                tags, responses, _ = fixture(stage)
                source="a"*40
                file=responses["contents/scripts/ci/catalog-release.json?ref="+source]
                from base64 import b64decode
                record=json.loads(b64decode(file["content"]))
                base="actions/runs/1234/attempts/1"
                run=responses[base]
                run["display_title"]=f"Hosted operator installation ({stage.lower()} / preview-origin-repair)"
                if fault=="ordinary-preview":
                    run["display_title"]=f"Hosted operator installation ({stage.lower()} / preview)"
                elif fault=="install":
                    run["display_title"]=f"Hosted operator installation ({stage.lower()} / install)"
                elif fault=="other-source":
                    run["head_sha"]="f"*40
                elif fault=="other-environment":
                    run["display_title"]=f"Hosted operator installation ({'prod' if stage=='TEST' else 'test'} / preview-origin-repair)"
                elif fault=="failed":
                    run["conclusion"]="failure"
                elif fault=="retry":
                    run["run_attempt"]=2
                elif fault=="skipped-job":
                    responses[base+"/jobs?per_page=100"]["jobs"][0]["steps"][1]["conclusion"]="skipped"
                elif fault=="different-publication":
                    record["image"]="docker.io/niobiumnz/intelliman@sha256:"+"f"*64
                if fault:
                    with self.assertRaises(ValueError, msg=f"{stage}/{fault}"):
                        verify_origin_repair_preview(1234, stage, source, record, responses.__getitem__)
                else:
                    verify_origin_repair_preview(1234, stage, source, record, responses.__getitem__)
                    # A native auth repair preview must never be mistaken for
                    # installed image/release provenance.
                    with self.assertRaises(ValueError):
                        installed_release(tags, stage, responses.__getitem__)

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


    def test_mutable_tag_or_different_historical_bundle_cannot_establish_vendor_provenance(self):
        for stage in ("TEST","PROD"):
            tags,responses,_=fixture(stage)
            changed={**tags,KEYS[2]:"b"*64}
            with self.assertRaises(ValueError):installed_release(changed,stage,responses.__getitem__)
            source=tags[KEYS[0]]
            responses.update(vendor_fixture(source,{MODULES[0][1]:b"/* different exact historical module */"}))
            with self.assertRaises(ValueError):installed_release(tags,stage,responses.__getitem__)

    def test_public_provenance_phase_never_conveys_tag_values_or_raw_responses(self):
        tags,responses,_=fixture()
        responses.update(marker_responses("c"*40))
        phases=[]
        installed_release_record(tags,"TEST",responses.__getitem__,report_phase=phases.append)
        self.assertEqual(["installed-provenance-tags","installed-provenance-run","installed-provenance-job",
                          "installed-provenance-publication","installed-provenance-vendor","installed-image-schema"],phases)
        for label,path in (("installed-provenance-run","actions/runs/1234/attempts/1"),
                           ("installed-provenance-job","actions/runs/1234/attempts/1/jobs?per_page=100"),
                           ("installed-image-schema",f"contents/{DIRECTORY}?ref="+"c"*40)):
            bad=dict(responses)
            bad[path]={"unexpected":"fictional-private-payload"}
            phases=[]
            with self.assertRaises(ValueError):
                installed_release_record(tags,"TEST",bad.__getitem__,report_phase=phases.append)
            self.assertEqual(label,phases[-1])
            self.assertNotIn("fictional-private-payload",repr(phases))
            self.assertNotIn(ACTUAL_VENDOR,repr(phases))

    def test_installed_release_schema_uses_image_source_not_latest_pin_or_app_metadata(self):
        for stage in ("TEST", "PROD"):
            for common in (False, True):
                tags, responses, image = fixture(stage)
                inputs = source_fixture(common)
                inputs = {path.replace(TEST_SOURCE, "c" * 40): item for path, item in inputs.items()}
                for path,item in inputs.items():
                    if path.startswith("compare/"):
                        item["base_commit"]["sha"]=item["merge_base_commit"]["sha"]="c"*40
                responses.update(inputs)
                result=installed_release_record(tags,stage,responses.__getitem__)
                self.assertEqual(image,result.image)
                self.assertEqual("c"*40,result.image_source)
                self.assertEqual(COMMON if common else LEGACY,result.schema)
                self.assertEqual(ACTUAL_VENDOR,result.vendor)
                self.assertEqual("sha256:"+"e"*64,result.image_id)
        self.assertIsNone(installed_release_record({}, "TEST", lambda _: self.fail("unexpected lookup")))

    def test_installed_schema_read_failure_is_not_literal_legacy_fallback(self):
        tags, responses, _ = fixture()
        with self.assertRaises(KeyError): installed_release_record(tags,"TEST",responses.__getitem__)
        responses[f"contents/{DIRECTORY}?ref="+"c"*40] = {"message":"Forbidden"}
        with self.assertRaises(ValueError): installed_release_record(tags,"TEST",responses.__getitem__)


    def test_reconcile_only_exact_failed_install_and_recovery_receipts_not_ordinary_success(self):
        for stage in ("TEST","PROD"):
            tags,responses,_=fixture(stage)
            responses.update(marker_responses("c"*40,False))
            target={"source":"7"*40,"run":999,"attempt":1,"image":"docker.io/niobiumnz/intelliman@sha256:"+"8"*64,
                    "image_id":"sha256:"+"9"*64}
            vendor=ACTUAL_VENDOR
            failed_source="f"*40
            attempt_fixture(responses,2345,failed_source,stage,target,"install",False)
            responses.update(marker_responses(target["source"]))
            fetch=responses.__getitem__
            self.assertEqual(failed_source,failed_install_record(2345,stage,target,vendor,fetch))
            failed_job=responses["actions/runs/2345/attempts/1/jobs?per_page=100"]["jobs"][0]
            failed_job["conclusion"]="success";failed_job["steps"][1]["conclusion"]="success"
            self.assertEqual(failed_source,failed_install_record(2345,stage,target,vendor,fetch))
            failed_job["conclusion"]="failure";failed_job["steps"][1]["conclusion"]="failure"
            self.assertFalse(reconciliation_prior(tags,stage,target,vendor,2345,fetch))
            failed_tags=dict(zip(KEYS,[failed_source,"2345/1",vendor],strict=True))
            with self.assertRaises(ValueError):installed_release_record(failed_tags,stage,fetch)
            self.assertFalse(reconciliation_prior(failed_tags,stage,target,vendor,2345,fetch))
            # A prior uncertain recovery tag write can be reconciled again only
            # against the same exact checked target and selected failed install.
            attempt_fixture(responses,3456,"6"*40,stage,target,"reconcile-stopped",False)
            retry_tags=dict(zip(KEYS,["6"*40,"3456/1",vendor],strict=True))
            self.assertFalse(reconciliation_prior(retry_tags,stage,target,vendor,2345,fetch))
            attempt_fixture(responses,4567,"5"*40,stage,target,"reconcile-stopped",True)
            recovered_tags=dict(zip(KEYS,["5"*40,"4567/1",vendor],strict=True))
            recovered=installed_release_record(recovered_tags,stage,fetch)
            self.assertEqual("reconcile-stopped",recovered.install_kind)
            self.assertEqual(target["image"],recovered.image)
            self.assertTrue(reconciliation_prior(recovered_tags,stage,target,vendor,2345,fetch))
            for wrong in (dict(failed_tags,**{KEYS[0]:"4"*40}),dict(failed_tags,**{KEYS[2]:"4"*64}),
                          dict(failed_tags,**{KEYS[1]:"1234/1"}),{}):
                with self.assertRaises((ValueError,KeyError)):reconciliation_prior(wrong,stage,target,vendor,2345,fetch)
            with self.assertRaises(ValueError):failed_install_record(1234,stage,target,vendor,fetch)
            with self.assertRaises(ValueError):failed_install_record(2345,"PROD" if stage=="TEST" else "TEST",target,vendor,fetch)
            with self.assertRaises(ValueError):failed_install_record(2345,stage,{**target,"image_id":"sha256:"+"4"*64},vendor,fetch)
            # The same immutable Server image does not establish the
            # historical sidecar bytes. Fail on an independently valid but
            # different module from the exact failed install or failed recovery.
            different={MODULES[0][1]:b"/* different historical operator module */"}
            responses.update(vendor_fixture(failed_source,different))
            with self.assertRaises(ValueError):reconciliation_prior(tags,stage,target,vendor,2345,fetch)
            responses.update(vendor_fixture(failed_source))
            responses.update(vendor_fixture("6"*40,different))
            with self.assertRaises(ValueError):reconciliation_prior(retry_tags,stage,target,vendor,2345,fetch)
            responses.update(vendor_fixture("6"*40))
            responses.update(vendor_fixture("5"*40,different))
            with self.assertRaises(ValueError):installed_release_record(recovered_tags,stage,fetch)
            responses.update(vendor_fixture("5"*40))
            responses["actions/runs/2345/attempts/1/jobs?per_page=100"]["jobs"][0]["steps"][1]["conclusion"]="skipped"
            with self.assertRaises(ValueError):failed_install_record(2345,stage,target,vendor,fetch)

    def test_legacy_bootstrap_refuses_common_only_checked_image_source(self):
        record={"source":TEST_SOURCE,"image":"docker.io/niobiumnz/intelliman@sha256:"+"a"*64}
        self.assertEqual(record["image"],legacy_bootstrap_image(record,source_fixture(False).__getitem__))
        with self.assertRaises(ValueError):legacy_bootstrap_image(record,source_fixture(True).__getitem__)


if __name__ == "__main__":
    unittest.main()
