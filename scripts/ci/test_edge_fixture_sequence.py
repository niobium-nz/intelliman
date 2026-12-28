"""Fictional native receipt/ZIP evidence; no actual provider or native workflow."""
import base64
import copy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import io
import json
import unittest
import zipfile

from azure_edge_fixture import Observation
from edge_fixture import fixture_body, validate
from edge_fixture_sequence import (
    LOGIN_STEP, MAX_ARCHIVE, MAX_BUNDLE, OBSERVE_STEP, PRESERVE_STEP, REPO, SEQUENCES, SOURCE_STEP, WORKFLOW,
    WORKFLOW_ID, verify_bytes,
)
from edge_handoff import compact
from native_edge_fixture_loss import loss_marker

SOURCE = "a" * 40
TREE = "b" * 40
REPO_ID = 52
ACTOR = 64
START = datetime(2026, 1, 1, tzinfo=timezone.utc)
CHECKED = START + timedelta(hours=1)


def format_time(value):
    return value.isoformat().replace("+00:00", "Z")


def zip_bytes(raw, names=("edge-fixture-result.json",)):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in names:
            archive.writestr(name, raw)
    return output.getvalue()


def bind_archive(row, outer):
    artifact = row["artifacts"]["artifacts"][0]
    artifact["size_in_bytes"] = len(outer)
    artifact["digest"] = "sha256:" + sha256(outer).hexdigest()
    row["archiveBase64"] = base64.b64encode(outer).decode("ascii")


def bind_receipt(row, raw):
    row["nativeLogReceipt"] = raw.decode("ascii")
    bind_archive(row, zip_bytes(raw))


def fixture(mode):
    observations = []
    origin = 1001
    for i, op in enumerate(SEQUENCES[mode]):
        run_id = origin + i
        t = START + timedelta(minutes=i * 2)
        begin, end = t + timedelta(seconds=1), t + timedelta(seconds=30)
        conclusion = "failure" if op == "abrupt-after-readback" else "success"
        record = Observation(op, str(origin), SOURCE, str(run_id), SOURCE)
        if i == 0 and mode == "own-process-loss":
            result = loss_marker(str(origin), SOURCE, fixture_body(str(origin), SOURCE))
        elif i == 0:
            result = {**validate(fixture_body(str(origin), SOURCE), str(origin), SOURCE),
                      "conditionalCreate": "Accepted", "exactFixtureReadback": True,
                      "conditionalDelete": "Accepted", "finalAbsent": True, "providerCall": False,
                      "runtimeStarted": False}
            if mode == "planned-interruption":
                result["plannedInterruptionAfterReadback"] = True
        else:
            retaining = mode == "own-process-loss" and i in (1, 2)
            deleting = op == "reconcile"
            result = {"run": str(origin), "source": SOURCE, "synthetic": True,
                      "conditionalDelete": "Accepted" if deleting else "NotRequested",
                      "retainedFixtureVerified": retaining, "reconciled": deleting,
                      "finalAbsent": deleting or not retaining, "providerCall": False, "runtimeStarted": False}
        raw = compact({**record.header(), **result})
        repository = {"id": REPO_ID, "full_name": REPO}
        run = {"id": run_id, "head_branch": "main", "head_sha": SOURCE, "path": WORKFLOW,
               "display_title": f"TEST fixture (edge-handoff-storage / {op})", "event": "workflow_dispatch",
               "status": "completed", "conclusion": conclusion, "workflow_id": WORKFLOW_ID, "run_attempt": 1,
               "actor": {"id": ACTOR}, "triggering_actor": {"id": ACTOR}, "repository": repository,
               "head_repository": dict(repository), "created_at": format_time(t), "run_started_at": format_time(t),
               "updated_at": format_time(end + timedelta(seconds=1))}
        steps = [{"name": name, "status": "completed", "conclusion": conclusion if name == OBSERVE_STEP else "success"}
                 for name in (SOURCE_STEP, LOGIN_STEP, OBSERVE_STEP, PRESERVE_STEP)]
        job = {"id": 2001 + i, "run_id": run_id, "run_attempt": 1, "head_branch": "main", "head_sha": SOURCE,
               "status": "completed", "conclusion": conclusion, "name": "fixture", "started_at": format_time(begin),
               "completed_at": format_time(end), "steps": steps}
        artifact = {"id": 3001 + i, "name": f"edge-fixture-{run_id}-1", "expired": False,
                    "workflow_run": {"id": run_id, "repository_id": REPO_ID, "head_repository_id": REPO_ID,
                                     "head_branch": "main", "head_sha": SOURCE},
                    "created_at": format_time(t + timedelta(seconds=20)),
                    "updated_at": format_time(t + timedelta(seconds=20)),
                    "expires_at": format_time(t + timedelta(days=30))}
        row = {"run": run, "jobs": {"total_count": 1, "jobs": [job]},
               "artifacts": {"total_count": 1, "artifacts": [artifact]},
               "exit86Count": 1 if conclusion == "failure" else 0}
        bind_receipt(row, raw)
        observations.append(row)
    return {"schema": 1, "source": SOURCE, "tree": TREE, "sourceCommit": {"sha": SOURCE, "tree": {"sha": TREE}},
            "repositoryId": REPO_ID, "expectedActorId": ACTOR, "sequence": mode, "observations": observations}


class SequenceTests(unittest.TestCase):
    def verify(self, doc, checked_at=CHECKED):
        return verify_bytes(compact(doc), checked_at=checked_at)

    def refuse(self, doc):
        with self.assertRaisesRegex(ValueError, "^Fixture sequence evidence unconfirmed[.]$"):
            self.verify(doc)

    def change(self, path, value, index=0):
        doc = fixture("own-process-loss")
        current = doc["observations"][index]
        for key in path[:-1]:
            current = current[key]
        current[path[-1]] = value
        self.refuse(doc)

    def change_receipt(self, fields, index):
        doc = fixture("own-process-loss")
        row = doc["observations"][index]
        marker = json.loads(row["nativeLogReceipt"])
        marker.update(fields)
        bind_receipt(row, compact(marker))
        self.refuse(doc)

    def test_all_three_sequences_exact_and_no_excess_acceptance(self):
        for mode in SEQUENCES:
            with self.subTest(mode=mode):
                doc = fixture(mode)
                result = self.verify(doc)
                self.assertIs(result["suppliedNativeReceiptChainVerified"], True)
                self.assertEqual(mode, result["sequence"])
                self.assertEqual([row["run"]["id"] for row in doc["observations"]],
                                 [row["run"] for row in result["observations"]])
                self.assertIs(result["receiptShowsControlledOwnProcessLoss"], mode == "own-process-loss")
                self.assertIs(result["receiptShowsPlannedInterruption"], mode == "planned-interruption")
                self.assertIs(result["separateRetainedBodyObservation"], mode == "own-process-loss")
                self.assertIs(result["receiptShowsConditionalCurrentVersionDeleteAccepted"], True)
                self.assertIs(result["receiptShowsSeparateFinalAbsence"], True)
                for field in ("nativeAcquisitionIndependentlyVerified", "currentStorageStateVerified",
                              "originalVersionContinuityVerified", "trueRunnerCancellationVerified",
                              "deployedQABaselineVerified", "unrelatedResourceBaselineVerified",
                              "providerOrApplicationRuntimeAcceptance", "overallIssueAccepted"):
                    self.assertIs(result[field], False)
                # Only fixed labels, native identities and digests are returned.
                self.assertNotIn("nativeLogReceipt", compact(result).decode())
                self.assertNotIn("archiveBase64", compact(result).decode())
                self.assertNotIn("expectedActorId", result)

    def test_extra_unknown_document_or_row_keys_refuse(self):
        doc = fixture("own-process-loss")
        doc["extra"] = "fictional"
        self.refuse(doc)
        doc = fixture("own-process-loss")
        doc["observations"][0]["extra"] = "fictional"
        self.refuse(doc)

    def test_source_commit_and_tree_must_match_expected(self):
        for path, other in (("sha", "c" * 40), ("tree", {"sha": "c" * 40})):
            doc = fixture("own-process-loss")
            doc["sourceCommit"][path] = other
            self.refuse(doc)

    def test_native_scope_and_latest_attempt_are_strict(self):
        for path, value in ((("run", "run_attempt"), 2), (("run", "run_attempt"), True),
                            (("run", "head_sha"), "c" * 40), (("run", "head_branch"), "feature/x"),
                            (("run", "repository", "id"), 53), (("run", "head_repository", "full_name"), "other/repo"),
                            (("run", "actor", "id"), ACTOR + 1), (("run", "triggering_actor", "id"), str(ACTOR)),
                            (("run", "path"), "other.yml"), (("run", "workflow_id"), WORKFLOW_ID + 1),
                            (("run", "event"), "push"), (("run", "status"), "queued"),
                            (("run", "conclusion"), "success"), (("run", "display_title"), "different"),
                            (("run", "Head_sha"), SOURCE)):
            with self.subTest(path=path, value=value):
                self.change(path, value)

    def test_job_and_artifact_association_strict(self):
        for path, value in ((("jobs", "total_count"), True), (("jobs", "total_count"), 2),
                            (("jobs", "jobs", 0, "run_id"), 999), (("jobs", "jobs", 0, "run_attempt"), 2),
                            (("jobs", "jobs", 0, "head_sha"), "c" * 40),
                            (("artifacts", "total_count"), 2), (("artifacts", "artifacts", 0, "name"), "wrong"),
                            (("artifacts", "artifacts", 0, "expired"), 0),
                            (("artifacts", "artifacts", 0, "workflow_run", "id"), 999),
                            (("artifacts", "artifacts", 0, "workflow_run", "head_repository_id"), REPO_ID + 1),
                            (("artifacts", "artifacts", 0, "workflow_run", "head_sha"), "c" * 40)):
            with self.subTest(path=path):
                self.change(path, value)

    def test_step_order_completion_and_exact_exit(self):
        doc = fixture("own-process-loss")
        s = doc["observations"][0]["jobs"]["jobs"][0]["steps"]
        s[1], s[2] = s[2], s[1]
        self.refuse(doc)
        doc = fixture("own-process-loss")
        s = doc["observations"][0]["jobs"]["jobs"][0]["steps"]
        s.append(copy.deepcopy(s[0]))
        self.refuse(doc)
        self.change(("jobs", "jobs", 0, "steps", 2, "conclusion"), "success")
        self.change(("jobs", "jobs", 0, "steps", 3, "conclusion"), "skipped")
        for value in (0, True, 2):
            self.change(("exit86Count",), value)
        self.change(("exit86Count",), 1, index=1)

    def test_chronology_and_distinct_run_job_artifact(self):
        doc = fixture("own-process-loss")
        doc["observations"][3] = copy.deepcopy(doc["observations"][1])
        self.refuse(doc)
        doc = fixture("own-process-loss")
        doc["observations"][2]["jobs"]["jobs"][0]["id"] = doc["observations"][1]["jobs"]["jobs"][0]["id"]
        self.refuse(doc)
        doc = fixture("own-process-loss")
        doc["observations"][2]["artifacts"]["artifacts"][0]["id"] = doc["observations"][1]["artifacts"]["artifacts"][0]["id"]
        self.refuse(doc)
        doc = fixture("own-process-loss")
        current, prior = doc["observations"][1], doc["observations"][0]
        current["run"]["created_at"] = current["run"]["run_started_at"] = prior["run"]["run_started_at"]
        self.refuse(doc)

    def test_prior_native_terminal_update_cannot_overlap_next_run(self):
        doc = fixture("own-process-loss")
        previous, following = doc["observations"][0], doc["observations"][1]
        # The prior job ended long before the next run, but the native
        # terminal run metadata itself was updated after it started.
        previous["run"]["updated_at"] = "2026-01-01T00:02:01Z"
        self.assertEqual("2026-01-01T00:02:00Z", following["run"]["run_started_at"])
        self.refuse(doc)

    def test_no_stale_future_or_malformed_timestamps(self):
        doc = fixture("own-process-loss")
        with self.assertRaisesRegex(ValueError, "unconfirmed"):
            self.verify(doc, checked_at=START + timedelta(days=31))
        for path, value in ((("run", "run_started_at"), "2026-01-01T00:00:00"),
                            (("run", "updated_at"), "2026-01-02T00:00:00Z"),
                            (("artifacts", "artifacts", 0, "created_at"), "2026-01-01T00:30:00Z"),
                            (("artifacts", "artifacts", 0, "expires_at"), "2026-01-01T00:30:00Z"),
                            (("jobs", "jobs", 0, "completed_at"), "2025-12-30T00:00:00Z")):
            self.change(path, value)

    def test_exact_log_bytes_never_substituted(self):
        doc = fixture("own-process-loss")
        row = doc["observations"][0]
        row["nativeLogReceipt"] += "\n"
        self.refuse(doc)
        doc = fixture("own-process-loss")
        row = doc["observations"][0]
        row["nativeLogReceipt"] = row["nativeLogReceipt"].replace("Accepted", "Unconfirmed")
        self.refuse(doc)

    def test_archive_digest_size_and_encoding(self):
        self.change(("artifacts", "artifacts", 0, "digest"), "sha256:" + "a" * 64)
        self.change(("artifacts", "artifacts", 0, "size_in_bytes"), 99)
        self.change(("archiveBase64",), "not base64")
        self.change(("archiveBase64",), "A" * (4 * ((MAX_ARCHIVE + 2) // 3) + 4))

    def test_archive_closed_member_scope_and_corruption(self):
        for outer in (b"not ZIP", zip_bytes(b"test", ("other.json",)),
                      zip_bytes(b"test", ("edge-fixture-result.json", "second.json")),
                      zip_bytes(b"x" * 2049), zip_bytes(b"test", ("../edge-fixture-result.json",))):
            doc = fixture("own-process-loss")
            bind_archive(doc["observations"][0], outer)
            self.refuse(doc)

    def test_exact_digest_does_not_admit_trailing_or_prefixed_archive(self):
        doc = fixture("own-process-loss")
        row = doc["observations"][0]
        outer = base64.b64decode(row["archiveBase64"])
        for extra in (outer + b"fictional trailer", b"fictional prefix" + outer):
            bind_archive(row, extra)
            self.refuse(doc)
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("edge-fixture-result.json", row["nativeLogReceipt"].encode("ascii"))
            archive.comment = b"fictional comment"
        bind_archive(row, output.getvalue())
        self.refuse(doc)

    def test_matching_native_digest_does_not_make_corrupted_deflate_valid(self):
        doc = fixture("own-process-loss")
        row = doc["observations"][0]
        outer = bytearray(base64.b64decode(row["archiveBase64"]))
        with zipfile.ZipFile(io.BytesIO(outer)) as archive:
            member = archive.infolist()[0]
        start = member.header_offset + 30 + len(member.filename.encode("ascii")) + len(member.extra)
        outer[start:start + member.compress_size] = b"\xff" * member.compress_size
        bind_archive(row, bytes(outer))
        self.refuse(doc)

    def test_abrupt_partial_and_inspection_current_body_semantics(self):
        for change in ({"terminalResult": True}, {"cleanupRequested": True}, {"conditionalCreate": "Unconfirmed"},
                       {"finalAbsent": True}, {"run": "999"}, {"source": "c" * 40}, {"providerCall": True}):
            self.change_receipt(change, 0)
        self.change_receipt({"retainedFixtureVerified": False, "finalAbsent": True}, 1)
        self.change_receipt({"conditionalDelete": "Accepted"}, 1)

    def test_reconciliation_and_final_absence_semantics_fail_closed(self):
        self.change_receipt({"conditionalDelete": "Unconfirmed", "reconciled": False}, 2)
        self.change_receipt({"conditionalDelete": "AlreadyAbsent", "retainedFixtureVerified": False, "reconciled": False}, 2)
        self.change_receipt({"retainedFixtureVerified": True, "finalAbsent": False}, 3)
        self.change_receipt({"observerRun": "1002"}, 3)
        self.change_receipt({"run": "9999"}, 3)

    def test_normal_planned_writer_requires_accepted_deletion(self):
        for mode in ("normal", "planned-interruption"):
            doc = fixture(mode)
            row = doc["observations"][0]
            marker = json.loads(row["nativeLogReceipt"])
            marker["conditionalDelete"] = "Unconfirmed"
            bind_receipt(row, compact(marker))
            self.refuse(doc)

    def test_malformed_bounded_json_is_fixed_refusal(self):
        for raw in (b'{"schema":1,"schema":1}', b'{"x":NaN}', b'{"x":Infinity}', b'\xff',
                    b'[' * 20000 + b'0' + b']' * 20000, b'{"x":' + b'1' * 10000 + b'}'):
            with self.subTest(size=len(raw)):
                with self.assertRaisesRegex(ValueError, "^Fixture sequence evidence unconfirmed[.]$"):
                    verify_bytes(raw, checked_at=CHECKED)
        with self.assertRaisesRegex(ValueError, "^Fixture sequence evidence unconfirmed[.]$"):
            verify_bytes(b"x" * (MAX_BUNDLE + 1), checked_at=CHECKED)


if __name__ == "__main__":
    unittest.main()
