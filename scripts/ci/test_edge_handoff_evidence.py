"""Fictional protected GitHub history and Blob readback. No live clients."""
from contextlib import ExitStack
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import edge_handoff_evidence as evidence
import edge_handoff_reconciliation as readback
import release_receipt
from test_edge_handoff_reconciliation import IMAGE, FakeConnection, Store, SyntheticResponse, scope


def packed(name, raw, extra=False):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr(name, raw)
        if extra:
            bundle.writestr("extra", raw)
    return output.getvalue()


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        meta, plan, journal, self.bundle, self.verified = scope("TEST")
        self.plan, self.journal = readback.canonical(plan), readback.canonical(journal)
        repo = dict(full_name=evidence.REPOSITORY, id=evidence.REPOSITORY_ID)
        self.run = dict(meta, repository=repo, head_repository=dict(repo),
                        display_title="Stopped routing revision (test / prepare-stopped)")
        self.head = "f"*40
        self.pin = dict(source="d"*40, run=456, attempt=1, image=IMAGE, image_id="sha256:"+"b"*64)
        self.pub = dict(self.run, id=456, head_sha=self.pin["source"], path=release_receipt.WORKFLOW,
                        workflow_id=454829223, conclusion="success")
        self.page = {"total_count": 2, "artifacts": []}
        self.publications = {"total_count": 1, "artifacts": []}
        self.files = {"actions/runs/123": self.run, "actions/runs/123/artifacts?per_page=100": self.page,
                      "actions/runs/456": self.pub, "actions/runs/456/artifacts?per_page=100": self.publications,
                      "actions/runs/456/attempts/1/jobs?per_page=100": self.jobs()}
        self.expected = {}
        for aid, prefix, raw in ((1, "stopped-routing-plan", self.plan),
                                 (2, "stopped-routing-preparation", self.journal)):
            self.add_artifact(self.run, self.page, aid, prefix, prefix+"-123-1", prefix+".json", raw)
        receipt = release_receipt.create(
            repository=evidence.REPOSITORY, ref="refs/heads/main", event="workflow_dispatch",
            source=self.pin["source"], run="456", attempt="1", profile="optional", archive_id="9",
            archive_artifact_digest="1"*64, archive_sha256="2"*64,
            image_ref=f"{release_receipt.IMAGE}:poc-{self.pin['source']}-456-1",
            checked_id=self.pin["image_id"], distribution_digest="sha256:"+"c"*64, pulled_id=self.pin["image_id"])
        self.add_artifact(self.pub, self.publications, 3, "publication-receipt",
                          "publication-receipt-1", "release-receipt.json", readback.canonical(receipt))
        self.requests = []
        self.stack.enter_context(patch.object(evidence, "exec_checked", side_effect=self.git))
        self.stack.enter_context(patch.object(evidence, "compare", return_value=evidence.Result.MATCH))
        self.env = {"GITHUB_REPOSITORY":evidence.REPOSITORY, "GITHUB_REF":"refs/heads/main",
                    "GITHUB_REF_PROTECTED":"true", "GITHUB_EVENT_NAME":"workflow_dispatch",
                    "GITHUB_RUN_ATTEMPT":"1", "GITHUB_RUN_ID":"789", "GITHUB_SHA":self.head,
                    "GITHUB_WORKFLOW_REF":readback.RECONCILE_REF, "GITHUB_WORKFLOW_SHA":self.head,
                    "PRIOR_RUN":"123", "STAGE":"TEST", "RUNNER_TEMP":str(self.root),
                    "GITHUB_OUTPUT":str(self.root/"output"), "GITHUB_STEP_SUMMARY":str(self.root/"summary")}

    def historical(self):
        common = dict(HALTED_SOURCE="e"*40, HALTED_RUN="123", HALTED_IMAGE=IMAGE, HALTED_PUBLICATION=456)
        self.stack.enter_context(patch.multiple(readback, **common, HALTED_PLAN=evidence.digest(self.plan),
                                                HALTED_JOURNAL=evidence.digest(self.journal)))
        self.stack.enter_context(patch.multiple(evidence, **common, HALTED_ARTIFACTS=self.expected))

    def git(self, args):
        if "rev-list" in args:
            return (self.head + "\n" + "e"*40 + "\n").encode()
        self.assertEqual(["git", "--no-replace-objects", "cat-file", "blob",
                          "e"*40+":scripts/ci/catalog-release.json"], args)
        return readback.canonical(self.pin)

    def jobs(self):
        def job(name, *steps):
            return dict(name=name, status="completed", conclusion="success", run_id=456,
                        run_attempt=1, head_sha=self.pin["source"],
                        steps=[dict(name=step, conclusion="success") for step in steps])
        return {"total_count":2, "jobs":[
            job("Build and check all three roles", "Build the release archive and check the exact image",
                "Hash the exact tested archive before transfer", "Transfer the tested archive only for a public release"),
            job("Publish the tested image to Docker Hub", "Require the checked image and a public target",
                "Push one PoC tag", "Pull anonymously by digest and compare with the checked image",
                "Generate the machine-readable checked publication receipt",
                "Retain the exact publication receipt for promotion")]}

    def add_artifact(self, run, page, aid, prefix, name, filename, value):
        raw = packed(filename, value)
        self.files[f"actions/artifacts/{aid}/zip"] = raw
        self.expected[prefix] = (aid, evidence.digest(raw))
        page["artifacts"].append(dict(id=aid, name=name, size_in_bytes=len(raw), expired=False,
            digest="sha256:"+evidence.digest(raw), workflow_run=dict(id=run["id"], head_sha=run["head_sha"],
                head_branch="main", repository_id=evidence.REPOSITORY_ID, head_repository_id=evidence.REPOSITORY_ID)))

    def api(self, path, *, raw):
        self.assertIs(raw, True)
        self.requests.append(path)
        body = self.files[path]
        return body if isinstance(body, bytes) else readback.canonical(body)

    def collect(self):
        return evidence.collect(self.api, "123", "TEST", self.head, self.root/"edge-reconciliation")

    def test_rotated_pin_only_historical_positive_after_exact_proof(self):
        self.historical()
        with patch.dict(os.environ, self.env, clear=True), patch.object(evidence, "Native") as client:
            client.return_value.api.side_effect = self.api
            client.return_value.current_head.return_value = self.head
            evidence.main()
            checksum = (self.root/"output").read_text().strip().removeprefix("sha256=")
            calls = []
            connection = FakeConnection(SyntheticResponse(200, raw=self.bundle), calls)
            with patch.object(readback, "load", return_value=self.verified) as load, \
                 patch.object(readback, "storage", return_value=Store("TEST", "fictional", lambda *a, **k: connection)):
                os.environ["PRIOR_EVIDENCE_SHA256"] = "0"*64
                with self.assertRaises(ValueError):
                    readback.main()
                load.assert_not_called()
                os.environ["PRIOR_EVIDENCE_SHA256"] = checksum
                readback.main()
        self.assertEqual(["GET"], [call[0] for call in calls])
        receipt = json.loads((self.root/"edge-reconciliation-result.json").read_bytes())
        self.assertEqual("ExactPresent", receipt["observation"])
        self.assertEqual(456, receipt["historicalPublicationRun"])
        self.assertTrue(receipt["historicalHandoffVerified"])
        self.assertTrue(receipt["readOnly"])
        for name in ("privateHandoffVerified", "nativeStagingVerified", "activated"):
            self.assertIs(receipt[name], False)
        self.assertNotIn("fictional", (self.root/"summary").read_text())

    def test_historical_absence_denial_and_changed_projection_hold(self):
        self.historical()
        meta = evidence.origin(self.api, "123", "TEST")
        record = readback.checked_record(meta, self.plan, self.journal, "TEST", "123")
        for response, expected in ((SyntheticResponse(403), "StorageAccessDenied"),
                                   (SyntheticResponse(404, "BlobNotFound"), "VerifiedAbsent"),
                                   (SyntheticResponse(200, raw=b"untrusted"), "Different")):
            calls = []
            connection = FakeConnection(response, calls)
            result = readback.reconcile(record, "789", lambda *_: self.verified,
                                        lambda s: Store(s, "fictional", lambda *a, **k: connection))
            self.assertEqual(expected, result["observation"])
            self.assertEqual(["GET"], [call[0] for call in calls])
            for name in ("historicalHandoffVerified", "privateHandoffVerified", "nativeStagingVerified", "activated"):
                self.assertIs(result[name], False)
        changed = deepcopy(self.verified)
        changed["workerSettings"]["Watchers:FacebookPage:Sources:news:PageId"] = "987"
        result = readback.reconcile(record, "789", lambda *_: changed, lambda _: self.fail("unexpected storage"))
        self.assertEqual("CurrentProjectionChanged", result["observation"])
        self.assertIs(result["historicalHandoffVerified"], False)

    def test_current_pin_still_required_for_every_other_origin(self):
        with patch.object(readback, "publication", return_value=dict(self.pin, image=IMAGE[:-1]+"a")):
            with self.assertRaises(ValueError):
                self.collect()
        with patch.object(readback, "publication", return_value=self.pin):
            self.assertRegex(self.collect(), r"^[a-f0-9]{64}$")
        self.assertNotIn("actions/runs/456", self.requests)

    def test_wrong_origin_ancestry_stage_attempt_and_workflow(self):
        for changes in ({"head_repository":dict(self.run["head_repository"], id=1)},
                        {"display_title":"Stopped routing revision (prod / prepare-stopped)"},
                        {"run_attempt":2}, {"head_sha":"0"*40}):
            with self.subTest(changes=changes), patch.dict(self.run, changes), self.assertRaises(ValueError):
                self.collect()
        for changes in ({"GITHUB_RUN_ATTEMPT":"2"}, {"GITHUB_WORKFLOW_SHA":"0"*40},
                        {"GITHUB_WORKFLOW_REF":"other"}, {"GITHUB_REF_PROTECTED":"false"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                readback.workflow_context(dict(self.env, **changes))
        self.assertFalse((self.root/"edge-reconciliation").exists())

    def test_historical_unavailable_and_mismatched_evidence_never_materialized(self):
        self.historical()
        artifact = self.page["artifacts"][0]
        cases = ((artifact, {"expired":True}, evidence.ExpiredArtifact),
                 (artifact, {"name":"missing"}, evidence.MissingArtifact),
                 (self.publications["artifacts"][0], {"expired":True}, evidence.ExpiredArtifact),
                 (self.page, {"total_count":3}, ValueError),
                 (self.page, {"artifacts":[artifact, deepcopy(artifact)]}, ValueError),
                 (artifact["workflow_run"], {"head_sha":"0"*40}, ValueError),
                 (artifact["workflow_run"], {"head_repository_id":1}, ValueError),
                 (artifact, {"size_in_bytes":True}, ValueError),
                 (artifact, {"id":99}, ValueError),
                 (artifact, {"digest":"sha256:"+"0"*64}, ValueError),
                 (self.files, {"actions/artifacts/2/zip":b"x"*len(self.files["actions/artifacts/2/zip"])}, ValueError),
                 (self.pub, {"run_attempt":2}, ValueError),
                 (self.pub, {"workflow_id":1}, ValueError),
                 (self.pin, {"image_id":"sha256:"+"1"*64}, ValueError))
        for i, (target, changes, error) in enumerate(cases):
            with self.subTest(i=i), patch.dict(target, changes), self.assertRaises(error):
                self.collect()
        with patch.object(readback, "HALTED_JOURNAL", "0"*64), self.assertRaises(ValueError):
            self.collect()
        with patch.object(evidence, "compare", return_value=evidence.Result.UNKNOWN), self.assertRaises(ValueError):
            self.collect()
        self.assertFalse((self.root/"edge-reconciliation").exists())

    def test_reopen_publication_requires_the_same_workflow(self):
        self.historical()
        def changed(path, *, raw):
            if path == "actions/runs/456" and path in self.requests:
                return readback.canonical(dict(self.pub, workflow_id=1))
            return self.api(path, raw=raw)
        with self.assertRaises(ValueError):
            evidence.collect(changed, "123", "TEST", self.head, self.root/"edge-reconciliation")
        self.assertFalse((self.root/"edge-reconciliation").exists())

    def test_replayed_origin_and_non_integer_context(self):
        self.historical()
        with patch.object(evidence, "origin", side_effect=[evidence.origin(self.api,"123","TEST"), {}]), \
             self.assertRaises(ValueError):
            self.collect()
        meta = evidence.origin(self.api, "123", "TEST")
        plan, journal = json.loads(self.plan), json.loads(self.journal)
        for selected in (plan, journal):
            with patch.dict(selected["context"], run=123.0), self.assertRaises(ValueError):
                readback.prior(meta, readback.canonical(plan), readback.canonical(journal), "TEST", IMAGE, "123")

    def test_only_one_bounded_regular_member(self):
        for raw in (packed("../plan", b"x"), packed("plan", b"x", extra=True),
                    packed("plan", b"x"*(evidence.MAX+1)), packed("plan", b"")):
            with self.assertRaises(ValueError):
                evidence.aggregate(raw, "plan")
