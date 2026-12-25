"""Pure checked-image receipt tests; no credentials, registry or provider calls."""
import copy
import hashlib
import io
import json
import unittest
import zipfile

from release_receipt import IMAGE, REPOSITORY, WORKFLOW, create, deployment_record, prepare_archive, selected_publication


class ReleaseReceiptTests(unittest.TestCase):
    def setUp(self):
        self.values = dict(repository=REPOSITORY, ref="refs/heads/main", event="workflow_dispatch",
                           source="a"*40, run="123", attempt="2", profile="optional",
                           archive_id="4", archive_artifact_digest="b"*64, archive_sha256="c"*64,
                           image_ref=f"{IMAGE}:poc-{'a'*40}-123-2", checked_id="sha256:"+"d"*64,
                           distribution_digest="sha256:"+"e"*64, pulled_id="sha256:"+"d"*64)
        self.receipt = create(**self.values)

    def pin(self, receipt):
        return deployment_record(receipt, source="a"*40, run=123, attempt=2, profile="optional")

    def test_exact_record_roundtrip(self):
        self.assertEqual(self.receipt["workflow"], WORKFLOW)
        self.assertEqual(self.receipt["checked_archive"], dict(artifact_id=4,
            artifact_digest="sha256:"+"b"*64, sha256="sha256:"+"c"*64))
        self.assertEqual(self.pin(self.receipt), dict(source="a"*40, run=123, attempt=2,
            image=f"{IMAGE}@sha256:"+"e"*64, image_id="sha256:"+"d"*64))
        self.assertEqual(create(**dict(self.values, archive_artifact_digest="sha256:"+"b"*64)),
                         self.receipt)

    def test_ordinary_profile_independent(self):
        receipt = create(**dict(self.values, profile="ordinary"))
        self.assertEqual(deployment_record(receipt, source="a"*40, run=123, attempt=2,
                         profile="ordinary")["image_id"], self.receipt["image_id"])
        with self.assertRaises(ValueError):
            self.pin(receipt)

    def test_reject_malformed_or_cross_run_before_receipt(self):
        for key, value in [("repository", "fork/intelliman"), ("ref", "refs/heads/feature/x"),
                           ("event", "push"), ("source", "a"*40+"\n"), ("run", "0123"),
                           ("attempt", "3"), ("profile", "other"), ("archive_id", "../4"),
                           ("archive_artifact_digest", "B"*64), ("archive_sha256", "short"),
                           ("image_ref", f"{IMAGE}:latest"), ("checked_id", "sha256:"+"f"*64),
                           ("pulled_id", "sha256:"+"f"*64), ("distribution_digest", "sha256:"+"g"*64)]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                create(**dict(self.values, **{key: value}))

    def test_pin_rejects_wrong_shape_or_internal_mismatch(self):
        for key, value in [("schema", True), ("schema", 2), ("source", "f"*40),
                           ("repository", "fork/intelliman"), ("workflow", ".github/other.yml"),
                           ("run", 123.0), ("run", 124), ("attempt", 3), ("profile", "ordinary"),
                           ("tag", "latest"), ("image", "docker.io/elsewhere/app@sha256:"+"e"*64),
                           ("anonymous_pull_image_id", "sha256:"+"f"*64),
                           ("image_id", "sha256:"+"f"*64), ("unexpected", True)]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                self.pin(dict(self.receipt, **{key: value}))
        for key, value in [("artifact_id", True), ("artifact_id", 4.0),
                           ("artifact_digest", "b"*64), ("sha256", "c"*64), ("other", True)]:
            receipt = copy.deepcopy(self.receipt)
            receipt["checked_archive"][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                self.pin(receipt)

    def zip_receipt(self, name="release-receipt.json", extra=False):
        result = io.BytesIO()
        with zipfile.ZipFile(result, "w") as archive:
            archive.writestr(name, json.dumps(self.receipt))
            if extra:
                archive.writestr("another-entry", "not expected")
        return result.getvalue()

    def test_exact_bounded_receipt_archive(self):
        body = self.zip_receipt()
        value = prepare_archive(body, expected_digest="sha256:"+hashlib.sha256(body).hexdigest(),
                                source="a"*40, run=123, attempt=2)
        self.assertEqual(value, dict(profile="optional", record=self.pin(self.receipt)))

    def test_archive_rejects_wrong_digest_path_extra_and_source(self):
        body = self.zip_receipt()
        values = dict(expected_digest="sha256:"+hashlib.sha256(body).hexdigest(),
                      source="a"*40, run=123, attempt=2)
        for key, bad in [("expected_digest", "sha256:"+"0"*64), ("source", "f"*40),
                         ("run", 124), ("attempt", 1)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                prepare_archive(body, **dict(values, **{key: bad}))
        for body in (self.zip_receipt("../release-receipt.json"), self.zip_receipt(extra=True)):
            with self.assertRaises(ValueError):
                prepare_archive(body, **dict(values, expected_digest="sha256:"+hashlib.sha256(body).hexdigest()))


class PublicationSelectionTests(unittest.TestCase):
    def setUp(self):
        self.expect = dict(repository=REPOSITORY, source="a"*40, run="123", attempt="2")
        repo = dict(full_name=REPOSITORY, id=101)
        self.run_receipt = dict(repository=repo, head_repository=dict(repo), id=123,
                        run_attempt=2, head_sha="a"*40, head_branch="main",
                        event="workflow_dispatch", path=WORKFLOW, status="completed", conclusion="success")
        def job(name, steps):
            return dict(name=name, status="completed", conclusion="success", run_id=123,
                        run_attempt=2, head_sha="a"*40,
                        steps=[dict(name=step, conclusion="success") for step in steps])
        self.jobs = dict(total_count=2, jobs=[
            job("Build and check all three roles", ["Build the release archive and check the exact image",
                 "Hash the exact tested archive before transfer", "Transfer the tested archive only for a public release"]),
            job("Publish the tested image to Docker Hub", ["Require the checked image and a public target",
                 "Push one PoC tag", "Pull anonymously by digest and compare with the checked image",
                 "Generate the machine-readable checked publication receipt",
                 "Retain the exact publication receipt for promotion"])])
        self.artifacts = dict(total_count=1, artifacts=[dict(name="publication-receipt-2", id=77,
            expired=False, size_in_bytes=300, digest="sha256:"+"e"*64,
            workflow_run=dict(id=123, head_sha="a"*40, head_branch="main",
                              repository_id=101, head_repository_id=101))])

    def select(self, run=None, jobs=None, artifacts=None):
        return selected_publication(self.run_receipt if run is None else run,
                                    self.jobs if jobs is None else jobs,
                                    self.artifacts if artifacts is None else artifacts,
                                    **self.expect)

    def test_exact_published_receipt(self):
        self.assertEqual(self.select(), dict(ready=True, artifact_id=77,
                                             artifact_digest="sha256:"+"e"*64))

    def test_check_only_is_not_a_release(self):
        jobs = copy.deepcopy(self.jobs)
        jobs["jobs"][1]["conclusion"] = "skipped"
        jobs["jobs"][0]["steps"] = jobs["jobs"][0]["steps"][:1]
        self.assertEqual(self.select(jobs=jobs), dict(ready=False))
        jobs["jobs"].pop()
        jobs["total_count"] = 1
        self.assertEqual(self.select(jobs=jobs), dict(ready=False))

    def test_reject_fork_wrong_attempt_path_source_or_outcome(self):
        for key, value in [("head_repository", {"full_name": "fork/intelliman", "id": 555}),
                           ("repository", {"full_name": REPOSITORY, "id": 555}),
                           ("id", 124), ("run_attempt", 1), ("head_sha", "b"*40),
                           ("head_branch", "feature/name"), ("event", "push"),
                           ("path", ".github/workflows/verify.yml"), ("status", "in_progress"),
                           ("conclusion", "failure")]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.select(run=dict(self.run_receipt, **{key: value}))

    def test_reject_partial_duplicate_and_failed_native_jobs(self):
        for key, value in [("run_id", 124), ("run_attempt", 1), ("head_sha", "b"*40),
                           ("status", "in_progress"), ("conclusion", "failure"), ("steps", [])]:
            jobs = copy.deepcopy(self.jobs)
            jobs["jobs"][1][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.select(jobs=jobs)
        jobs = copy.deepcopy(self.jobs)
        jobs["jobs"][1]["steps"][-1]["conclusion"] = "skipped"
        with self.assertRaises(ValueError):
            self.select(jobs=jobs)
        with self.assertRaises(ValueError):
            self.select(jobs=dict(self.jobs, total_count=3))

    def test_reject_wrong_artifact_custody_and_duplicates(self):
        for key, value in [("expired", True), ("name", "publication-receipt-1"), ("size_in_bytes", 131073),
                           ("digest", "sha256:"+"g"*64), ("id", 0)]:
            artifacts = copy.deepcopy(self.artifacts)
            artifacts["artifacts"][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.select(artifacts=artifacts)
        for key, value in [("id", 124), ("head_sha", "b"*40),
                           ("head_branch", "feature/x"), ("head_repository_id", 102)]:
            artifacts = copy.deepcopy(self.artifacts)
            artifacts["artifacts"][0]["workflow_run"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.select(artifacts=artifacts)
        with self.assertRaises(ValueError):
            self.select(artifacts=dict(total_count=2, artifacts=self.artifacts["artifacts"]*2))


class QualifiedPublicationTests(ReleaseReceiptTests):
    def test_schema2_exact_qualification_reuses_pin(self):
        qualification=dict(source="a"*40,run=77,attempt=1,artifact_id=91,artifact_digest="sha256:"+"a"*64,
                           receipt_sha256="sha256:"+"b"*64,event="push")
        receipt=create(**dict(self.values,attempt="1",image_ref=f"{IMAGE}:poc-{'a'*40}-123-1",
                              qualifying_ci=qualification))
        self.assertEqual(receipt["schema"],2)
        self.assertEqual(receipt["qualifying_ci"],qualification)
        pin=deployment_record(receipt,source="a"*40,run=123,attempt=1,profile="optional")
        self.assertEqual(pin["image_id"],self.receipt["image_id"])
        for v in (dict(qualification,attempt=2),dict(qualification,artifact_id=True),
                  dict(qualification,event="pull_request"),dict(qualification,receipt_sha256="bad"),dict(qualification,source="f"*40)):
            with self.subTest(v=v),self.assertRaises(ValueError):
                deployment_record(dict(receipt,qualifying_ci=v),source="a"*40,run=123,attempt=1,profile="optional")
        with self.assertRaises(ValueError):create(**dict(self.values,qualifying_ci=qualification))
