"""IM-103 #9. Offline publisher and evidence checks. No real login, bus, sidecar or message."""
from contextlib import nullcontext, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch
from uuid import uuid4

import azure_publish as probe
from azure_publish import activation, host, sender, worker


class PublishTests(unittest.TestCase):
    def setUp(self):
        enter = self.enterContext
        self.output = enter(redirect_stdout(StringIO()))
        self.run_id = str(uuid4())
        self.revision = sender.APP + "--fake"
        self.replica = self.revision + "-replica"
        self.binary = Path("/unused")
        enter(patch.dict(os.environ, GITHUB_REF="refs/heads/main", GITHUB_REF_PROTECTED="true",
                         GITHUB_REPOSITORY=probe.REPO, GITHUB_RUN_ATTEMPT="1", GITHUB_RUN_ID="123", GITHUB_SHA="head",
                         GITHUB_EVENT_NAME="workflow_dispatch", QUEUE_RUN=self.run_id, OPERATION="publish"))
        self.cli = enter(patch.object(subprocess, "run", side_effect=AssertionError("No external CLI")))
        enter(patch.object(subprocess, "Popen", side_effect=AssertionError("No sidecar")))
        enter(patch.object(sender, "get", side_effect=AssertionError("No sender request")))
        self.scope = "/test/"
        enter(patch.object(host, "checked_scope", return_value=self.scope))
        enter(patch.object(sender, "context", return_value=("domain", "identity")))
        self.guard = enter(patch.object(worker, "guard"))
        self.state = enter(patch.object(worker, "snapshot", side_effect=[self.app(), self.app(), self.app(1)]))
        self.start = enter(patch.object(activation, "publisher", return_value=nullcontext("key")))
        self.exchange = activation.exchange
        self.submit = enter(patch.object(activation, "exchange"))
        self.running = enter(patch.object(activation, "running", return_value="Stopped"))
        self.empty = enter(patch.object(activation, "queues_empty", return_value=True))
        self.replicas = enter(patch.object(host, "get_list", side_effect=lambda path: [
            {"id": path + "/" + self.replica, "name": self.replica}]))
        self.monotonic = enter(patch.object(probe.time, "monotonic", return_value=1))
        enter(patch.object(probe.time, "sleep"))
        self.logs = "\n".join(["private content", "prefix F05 Direct callback " + self.run_id
                               + " reported delivery 1 initial lock remaining 52000 ms",
                               "  F05 Direct startup WORKING after 1400 ms",
                               "  F05 Direct handoff " + self.run_id + " confirmed True after 80 ms",
                               "  F05 Direct decision " + self.run_id + " SUCCESS after 1483 ms"])
        self.row = {"id": 123, "display_title": "F05 publish " + self.run_id, "head_sha": "head",
                    "head_branch": "main", "event": "workflow_dispatch", "run_attempt": 1}

    def app(self, count=0, revision=None):
        return {"properties": {"latestReadyRevisionName": revision or self.revision}}, count

    def invoke(self):
        probe.run(*probe.inputs(), self.binary)

    def history(self, rows, count=None):
        self.cli.side_effect = None
        pages = [{"total_count": count if count is not None else len(rows), "workflow_runs": [r]} for r in rows]
        self.cli.return_value = subprocess.CompletedProcess([], 0, b"\n".join(json.dumps(p).encode() for p in pages))
        probe.preflight(*probe.inputs())

    def test_fresh_attempt_only_with_no_unexpected_inputs(self):
        for field, value in [("OPERATION", "deploy"), ("GITHUB_REF_PROTECTED", "false"),
                             ("GITHUB_REF", "refs/heads/other"), ("GITHUB_REPOSITORY", "other"),
                             ("GITHUB_EVENT_NAME", "push"), ("GITHUB_RUN_ATTEMPT", "2"),
                             ("QUEUE_RUN", "other"), ("QUEUE_RUN", self.run_id + "\n")]:
            with self.subTest(field=field), patch.dict(os.environ, {field: value}):
                self.assertRaises(RuntimeError, self.invoke)
        self.guard.assert_not_called()

    def test_inspection_skips_history_and_publication(self):
        with patch.dict(os.environ, OPERATION="inspect"):
            probe.preflight(*probe.inputs())
            self.invoke()
        self.cli.assert_not_called()
        self.guard.assert_called_once_with(self.scope, "identity", True)
        self.state.assert_called_once_with(self.scope, "domain", "identity", worker.WORKER, self.run_id)
        self.start.assert_not_called()
        self.submit.assert_not_called()

    def test_history_requires_a_unique_retained_attempt_for_this_head(self):
        self.history([dict(self.row, id=122, display_title="F05 inspect " + self.run_id), self.row])
        self.assertIn("--paginate", self.cli.call_args.args[0])
        self.assertIn(probe.WORKFLOW, self.cli.call_args.args[0][-1])
        for rows in ([], [self.row, self.row], [dict(self.row, id=1, conclusion="cancelled"), self.row],
                     [dict(self.row, head_sha="old")], [dict(self.row, run_attempt=2)], [dict(self.row, id=121)]):
            self.assertRaises(RuntimeError, self.history, rows)
        self.assertRaises(RuntimeError, self.history, [self.row], 2)
        self.cli.return_value = subprocess.CompletedProcess([], 1, "private content")
        self.assertRaises(RuntimeError, probe.preflight, *probe.inputs())
        self.assertNotIn("private content", self.output.getvalue())
        self.submit.assert_not_called()

    def test_approval_run_and_idle_revision_checked_twice_before_submit(self):
        for states in ([self.app(1)], [self.app(), self.app(1)], [self.app(), self.app(revision="changed")]):
            self.state.side_effect = states
            self.assertRaises(RuntimeError, self.invoke)
        self.guard.side_effect = RuntimeError("Grant no longer present")
        self.assertRaises(RuntimeError, self.invoke)
        self.submit.assert_not_called()

    def test_missing_confirmation_never_repeats(self):
        self.submit.side_effect = TimeoutError
        self.assertRaises(TimeoutError, self.invoke)
        self.submit.assert_called_once_with("key", probe.fixture(self.run_id), direct=True)
        self.replicas.assert_not_called()

    def test_dispatch_only_component_and_route(self):
        component = activation.COMPONENT.with_name("direct.yaml").read_bytes()
        self.assertEqual(sha256(component).hexdigest(), activation.DIRECT_SHA)
        self.assertEqual(component, activation.COMPONENT.read_bytes().replace(b"preprocesspostcommand", b"dispatchpostcommand"))
        with patch.object(activation.http.client, "HTTPConnection") as factory:
            connection = factory.return_value
            connection.getresponse.return_value.status = 204
            self.exchange("key", probe.fixture(self.run_id), direct=True)
            method, url, body, headers = connection.request.call_args.args
            self.assertEqual((method, url), ("POST", "/v1.0/publish/intelliman-probe-test-bus/dispatchpostcommand"))
            self.assertEqual(headers["dapr-api-token"], "key")
            data = json.loads(body)
            self.assertEqual(data["jobId"], self.run_id)
            self.assertEqual(data["post"]["text"], "Intelliman TEST · " + self.run_id + "\nKia ora 🌿")
            self.assertEqual(data["destinations"], [{"destinationId": "selected-test-group"}])
            connection.getresponse.return_value.status = 202
            self.assertRaises(RuntimeError, self.exchange, "key", data, direct=True)
            self.assertEqual(connection.request.call_count, 2)

    def test_one_cold_receipt_rechecked_without_disclosing_console_data(self):
        self.cli.side_effect = [subprocess.TimeoutExpired([], 24), subprocess.CompletedProcess([], 1, "private content"),
                                subprocess.CompletedProcess([], 0, self.logs), subprocess.CompletedProcess([], 0, self.logs)]
        self.invoke()
        self.start.assert_called_once_with(self.binary, direct=True)
        self.submit.assert_called_once_with("key", probe.fixture(self.run_id), direct=True)
        self.assertEqual(self.guard.call_count, 3)
        self.assertEqual(self.state.call_count, 3)
        command = self.cli.call_args.args[0]
        self.assertIn("dispatcher", command)
        self.assertIn(self.replica, command)
        self.assertIn(self.revision, command)
        report = self.output.getvalue()
        for item in ("HTTP 204", "52000 ms", "1400 ms", "80 ms", "SUCCESS after 1483 ms"):
            self.assertIn(item, report)
        for item in ("private content", self.replica, self.run_id, "key"):
            self.assertNotIn(item, report)

    def test_ambiguous_receipts_do_not_pass(self):
        self.assertIsNone(probe.evidence(self.logs.rsplit("\n", 1)[0], self.run_id))
        for source, replacement in ((self.run_id, str(uuid4())), ("delivery 1", "delivery 2"),
                                    ("delivery 1", "delivery unknown"), ("52000", "unknown"),
                                    ("52000", "0"), ("52000", "1483"), ("52000", "60001"),
                                    ("WORKING", "FAILED"), ("1400", "30000"), ("True", "False"),
                                    ("SUCCESS", "RETRY"), ("1483", "1479")):
            with self.subTest(replacement=replacement):
                self.assertRaises(RuntimeError, probe.evidence, self.logs.replace(source, replacement), self.run_id)
        self.assertRaises(RuntimeError, probe.evidence, self.logs + "\n" + self.logs, self.run_id)

    def test_final_receipt_must_still_match(self):
        self.cli.side_effect = [subprocess.CompletedProcess([], 0, data) for data in (self.logs, self.logs + "\n" + self.logs)]
        self.assertRaises(RuntimeError, self.invoke)
        self.submit.assert_called_once()
        self.assertNotIn("SUCCESS", self.output.getvalue())

    def test_unsettled_queue_stops_without_replay(self):
        self.monotonic.side_effect = [0, 1, 1, 5, 361]
        self.empty.return_value = False
        self.cli.side_effect = [subprocess.CompletedProcess([], 0, self.logs)]
        self.assertRaisesRegex(RuntimeError, "Missing worker", self.invoke)
        self.empty.assert_called_once()
        self.submit.assert_called_once()
        self.assertNotIn("SUCCESS", self.output.getvalue())

    def test_competing_consumer_or_revision_change_invalidates_observation(self):
        self.running.return_value = "Running"
        self.assertRaisesRegex(RuntimeError, "competing", self.invoke)
        self.submit.assert_called_once()
        self.running.return_value = "Stopped"
        self.cli.side_effect = [subprocess.CompletedProcess([], 0, self.logs)]
        self.state.side_effect = [self.app(1, revision="changed")]
        self.assertRaisesRegex(RuntimeError, "evidence changed", probe.observe, self.scope, "domain", "identity",
                               self.run_id, self.revision, 0)
        self.submit.assert_called_once()
