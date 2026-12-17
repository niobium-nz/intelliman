"""All F05 and F06 dependencies are simulated. No CLI, cloud, network or provider calls."""
from contextlib import contextmanager, redirect_stdout
from copy import deepcopy
import hashlib
import io
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

import azure_activation as probe
from azure_activation import host


class ActivationTest(unittest.TestCase):
    def setUp(self):
        self.output = self.enterContext(redirect_stdout(io.StringIO()))
        self.scope = "/subscriptions/fixture/resourceGroups/rg-intelliman-test/providers/"
        self.enterContext(patch.object(host, "checked_scope", return_value=self.scope))
        self.verify = self.enterContext(patch.object(host, "verify"))
        self.hosts = self.enterContext(patch.object(host, "check_hosting"))
        self.apps = {(self.scope+host.hosting_ids(role)[1]).lower() for role in host.ROLES}
        self.enterContext(patch.object(host, "inventory", return_value=self.apps))
        self.enterContext(patch.object(host, "az", side_effect=self.azure))
        self.enterContext(patch.object(host, "read_resource", side_effect=self.resource))
        self.enterContext(patch.object(probe.subprocess, "run", side_effect=self.logs))
        self.enterContext(patch.object(probe.subprocess, "Popen", side_effect=AssertionError("No process")))
        self.enterContext(patch.object(probe.http.client, "HTTPConnection", side_effect=AssertionError("No socket")))
        self.enterContext(patch.object(probe, "publisher", self.publisher))
        self.original_exchange = probe.exchange
        self.enterContext(patch.object(probe, "exchange", side_effect=self.submit))
        self.enterContext(patch.object(probe.time, "monotonic", side_effect=lambda: self.time))
        self.enterContext(patch.object(probe.time, "sleep", side_effect=self.sleep))
        self.states = dict.fromkeys(host.ROLES, "Running")
        self.after_write = {}
        self.writes = []
        self.time = 0
        self.published = []
        self.started = False
        self.ready = True
        self.sender = True
        self.media = self.scope + host.STORAGE + "/blobServices/default/containers/intelliman-media"
        self.blob_grant = {"scope": self.media, "principalId": "Dispatcher", "roleDefinitionId": probe.BLOB_READER}
        self.direct_grants = [{"dataActions": ["Microsoft.ServiceBus/*/send/action"]}]
        self.timing = {"lockDuration": "PT1M", "maxDeliveryCount": 10}
        self.image = host.IMAGE
        self.busy = 0
        self.dead = 0
        self.replicas = 0
        self.changed = False
        self.dropped = False
        self.ambiguous = False
        self.mutations = {}

    def sleep(self, _):
        self.time += 120

    @contextmanager
    def publisher(self, _):
        self.started = True
        try:
            yield "private"
        finally:
            self.started = False

    def resource(self, path, version):
        self.assertTrue(path.startswith(self.scope))
        for role in host.ROLES:
            if path == self.scope + host.hosting_ids(role)[1]:
                pending = self.after_write.get(role) if any(r == role for r, _ in self.writes) else None
                return {"properties": {"runningStatus": self.states[role],
                                       "provisioningState": pending.pop(0) if pending else "Succeeded"}}
            if path == self.scope + host.hosting_ids(role)[2]:
                return {"properties": {"principalId": role}}
        self.assertIn(path, [probe.queue(self.scope, q) for q in host.QUEUES])
        return {"properties": {**self.timing, "status": "Active", "messageCount": self.busy,
                               "countDetails": {"deadLetterMessageCount": self.dead}}}

    def azure(self, *args):
        if args[:3] == ("role", "assignment", "list"):
            path = args[args.index("--scope") + 1]
            if path == self.media:
                return [self.blob_grant] if self.blob_grant else []
            name = path.split("/")[-1]
            rows = [{"scope": path, "principalId": role, "roleDefinitionId": probe.RECEIVER}
                    for role, queue in host.ROLES.items() if queue == name]
            if name == probe.DISPATCH and self.ready:
                rows.append({"scope": path, "principalId": "Preprocessor", "roleDefinitionId": probe.SENDER})
            return rows
        self.assertEqual(args[:4], ("rest", "--method", "get", "--url"))
        if "Microsoft.Authorization/permissions" in args[4]:
            if probe.queue(self.scope, probe.DISPATCH) + "/providers/" in args[4]:
                return {"value": self.direct_grants}
            self.assertIn(probe.PREPROCESS, args[4])
            return {"value": [{"dataActions": ["Microsoft.ServiceBus/*/send/action"]}] if self.sender else []}
        for role in host.ROLES:
            app, resource, _ = host.hosting_ids(role)
            if app not in args[4]:
                continue
            revision = app + ("--new" if self.changed and self.started else "--initial")
            if "/replicas?" in args[4]:
                return {"value": [{"name": revision + "-replica"}]}
            server = {"name": "server", "image": self.image, "env": [
                {"name": "Intelliman__Role", "value": role}, {"name": "Intelliman__Environment", "value": "TEST"},
                {"name": "Intelliman__TransportProbeRunId", "value": host.PROBE},
                {"name": "Intelliman__PipelineMode", "value": "Direct"},
                {"name": "Intelliman__Watchers__FacebookPage__Enabled", "value": "false"},
                {"name": "Intelliman__Watchers__WhatsApp__Enabled", "value": "false"}]}
            row = {"id": self.scope + resource + "/revisions/" + revision, "name": revision, "properties": {
                "active": True, "replicas": 1 if self.published else self.replicas,
                "template": {"containers": [server]}}}
            return {"value": [row], **self.mutations}
        self.fail("Unexpected ARM call")

    def submit(self, key, data):
        self.assertTrue(self.started)
        self.assertEqual(key, "private")
        self.assertEqual(data["profileVersion"], "pass-through-v1")
        self.assertEqual(data["dispatch"]["destinations"], [{"destinationId": "no-send"}])
        self.assertEqual(data["dispatch"]["jobId"], host.PROBE)
        self.published.append(deepcopy(data))
        if self.ambiguous:
            raise TimeoutError()

    def logs(self, args, **options):
        self.assertFalse(self.started)
        if args[:4] == ["az", "rest", "--method", "post"]:
            url = args[args.index("--url") + 1]
            role, = [r for r in host.ROLES if host.hosting_ids(r)[1] in url]
            op = url.split("?")[0].split("/")[-1]
            self.assertIn(op, ("start", "stop"))
            self.assertEqual(url, "https://management.azure.com" + self.scope + host.hosting_ids(role)[1]
                             + "/" + op + "?api-version=" + host.APP_VERSION)
            self.writes.append((role, op))
            self.states[role] = "Running" if op == "start" else "Stopped"
            return subprocess.CompletedProcess(args, 0)
        self.assertEqual(args[:4], ["az", "containerapp", "logs", "show"])
        if "system" in args:
            return subprocess.CompletedProcess(args, 0, "private KEDAScalerFailed Unauthorized")
        self.assertTrue(options["capture_output"])
        role, = [role for role in host.ROLES if host.hosting_ids(role)[0] in args]
        run = "wrong" if self.dropped and role == "Dispatcher" else host.PROBE
        return subprocess.CompletedProcess(args, 0, f"private\nF06 transport probe {run} accepted by {role}\n")

    def trial(self):
        probe.run("publish", host.PROBE, Path("unused"))

    def test_inspection_reports_missing_access_without_publishing(self):
        self.sender = False
        probe.run("inspect", "", None)
        self.assertIn("publisher send: unconfirmed", self.output.getvalue())
        self.assertFalse(self.published)
        self.hosts.assert_called_once_with(self.scope)
        self.verify.assert_called_once_with(self.scope + host.BUS, host.BUS)

    def sender_report(self, flag="false", trial=""):
        self.output.seek(0)
        self.output.truncate()
        with patch.dict(os.environ, {"OPERATOR_SETTING_AVAILABLE": flag}):
            with patch.object(probe, "publisher", side_effect=AssertionError("No publisher")):
                probe.run("inspect-sender", trial, None)
        self.assertFalse(self.published or self.writes)
        return self.output.getvalue()

    def test_sender_inspection_keeps_operator_and_queue_permissions_separate(self):
        self.sender = False
        result = self.sender_report("true")
        self.verify.assert_any_call(self.scope + host.STORAGE, host.STORAGE)
        for line in ("setting — available, identity unverified", "publisher send: unconfirmed",
                     "dispatchpostcommand — found", "reader role — found", "lockDuration=PT1M, maxDeliveryCount=10",
                     "handlerTimeoutInSec=60, lockRenewalInSec=20", "Observed Dispatcher replicas — 0"):
            self.assertIn(line, result)
        self.assertNotIn(self.scope, result)
        self.assertNotIn(probe.BLOB_READER, result)

    def test_sender_inspection_reports_missing_inputs_and_stopped_state(self):
        self.blob_grant = None
        self.direct_grants = []
        self.states["Dispatcher"] = "Stopped"
        result = self.sender_report()
        for line in ("setting — unavailable", "publisher send: found", "dispatchpostcommand — unconfirmed",
                     "reader role — unconfirmed", "Dispatcher app state — Stopped"):
            self.assertIn(line, result)
        self.assertNotIn("Observed Dispatcher replicas", result)

    def test_sender_inspection_rejects_wrong_scope_principal_role_and_conditions(self):
        for bad in ({"scope": self.scope}, {"principalId": "Preprocessor"},
                    {"roleDefinitionId": probe.RECEIVER}, {"condition": "private"}):
            with self.subTest(bad=bad), patch.dict(self.blob_grant, bad):
                self.assertIn("reader role — unconfirmed", self.sender_report())
        for bad in ({"notDataActions": ["private"]}, {"condition": "private"},
                    {"dataActions": ["*"]}, {"dataActions": None}):
            with self.subTest(bad=bad), patch.dict(self.direct_grants[0], bad):
                result = self.sender_report()
                self.assertIn("dispatchpostcommand — unconfirmed", result)
                self.assertNotIn("private", result)

    def test_sender_inspection_rejects_replay_and_untrusted_input(self):
        with self.assertRaises(RuntimeError):
            self.sender_report(trial=host.PROBE)
        self.hosts.assert_not_called()
        with self.assertRaises(RuntimeError):
            self.sender_report("private")
        for bad in ({"lockDuration": "private"}, {"maxDeliveryCount": True}, {"maxDeliveryCount": -1}):
            with patch.dict(self.timing, bad), self.assertRaises(RuntimeError):
                self.sender_report()
            self.assertNotIn("private", self.output.getvalue())
        self.assertFalse(self.published or self.writes)

    def test_one_no_send_publication_then_both_receipts(self):
        self.trial()
        self.assertEqual(len(self.published), 1)
        self.assertIn("both callbacks observed", self.output.getvalue())
        self.assertNotIn("private", self.output.getvalue())

    def test_wrong_operation_or_id_fails_before_inspection(self):
        for args in [("publish", ""), ("publish", "other"), ("inspect", host.PROBE), ("deploy", "")]:
            with self.assertRaises(RuntimeError):
                probe.run(*args, None)
        self.hosts.assert_not_called()

    def test_stale_or_busy_targets_block_publication(self):
        for name, bad in [("ready", False), ("sender", False), ("image", "other"), ("busy", 1), ("dead", 1),
                          ("replicas", 1), ("replicas", None), ("changed", True), ("mutations", {"nextLink": "more"})]:
            with self.subTest(name=name), patch.object(self, name, bad), self.assertRaises(RuntimeError):
                self.trial()
        self.assertFalse(self.published)

    def test_no_replay_after_uncertain_publish(self):
        self.ambiguous = True
        with self.assertRaises(TimeoutError):
            self.trial()
        self.assertEqual(len(self.published), 1)
        self.assertFalse(self.started)

    def test_no_pass_for_different_dispatcher_marker(self):
        self.dropped = True
        with self.assertRaisesRegex(RuntimeError, "Missing activation"):
            self.trial()
        self.assertEqual(len(self.published), 1)
        self.assertNotIn("both callbacks observed", self.output.getvalue())

    def test_pinned_config_and_single_queue(self):
        self.assertEqual(hashlib.sha256(probe.COMPONENT.read_bytes()).hexdigest(), probe.CONFIG_SHA)
        self.assertNotIn(probe.DISPATCH, probe.COMPONENT.read_text())
        self.assertIn("intelliman-probe-test=preprocesspostcommand", probe.COMPONENT.read_text())

    def test_wire_protocol_is_local_and_requires_204(self):
        with patch.object(probe.http.client, "HTTPConnection") as http:
            client = http.return_value
            client.getresponse.return_value.status = 200
            with self.assertRaisesRegex(RuntimeError, "Do not replay"):
                self.original_exchange("key", probe.fixture())
            http.assert_called_once_with("127.0.0.1", 3500, timeout=40)
            self.assertEqual(client.request.call_args.args[:2],
                             ("POST", "/v1.0/publish/intelliman-probe-test-bus/preprocesspostcommand"))
            client.close.assert_called_once()


    def test_inspect_reports_both_roles_and_sanitizes_diagnostics(self):
        self.replicas = 1
        probe.run("inspect", "", None)
        output = self.output.getvalue()
        for role in host.ROLES:
            self.assertIn(f"Observed {role} replicas: 1", output)
            self.assertIn(f"{role} recent system markers: KEDAScalerFailed, Unauthorized", output)
        self.assertNotIn("private", output)
        self.assertIn("not ready", output)
        self.assertFalse(self.published or self.writes)

    def test_incomplete_inventory_blocks_f06_before_the_publisher(self):
        self.apps.clear()
        self.assertRaisesRegex(RuntimeError, "TEST apps", self.trial)
        self.assertFalse(self.started or self.writes or self.published)

    def test_f06_resume_and_publish_refuse_a_paired_queue_window(self):
        self.apps.add((self.scope+probe.sender.RESOURCE).lower())
        with patch.object(probe.sender, "context", return_value=("host", "client")), \
             patch.object(probe.sender, "replica_state", side_effect=RuntimeError("paired")) as guard:
            self.assertRaisesRegex(RuntimeError, "paired", self.trial)
            self.states = dict.fromkeys(host.ROLES, "Stopped")
            self.assertRaisesRegex(RuntimeError, "paired", probe.run, "resume", host.PROBE, None)
            self.assertEqual(guard.call_count, 2)
            self.assertEqual(set(guard.call_args.kwargs["allowed_scripts"]), {
                probe.sender.PREVIOUS_SCRIPT, probe.sender.SCRIPT, probe.sender.TRIAL_SCRIPT, probe.sender.LEGACY_TRIAL_SCRIPT})
        self.assertFalse(self.writes or self.published)

    def test_pause_and_resume_for_the_reviewed_trial_only(self):
        self.sender = False
        self.replicas = 1
        probe.run("pause", host.PROBE, None)
        probe.run("pause", host.PROBE, None)
        self.assertEqual(self.writes, [(r, "stop") for r in host.ROLES])
        with self.assertRaisesRegex(RuntimeError, "access"):
            probe.run("resume", host.PROBE, None)
        self.sender = True
        self.replicas = 0
        probe.run("inspect", "", None)
        self.assertNotIn("Cold baseline observed.", self.output.getvalue())
        with self.assertRaisesRegex(RuntimeError, "enabled"):
            self.trial()
        probe.run("resume", host.PROBE, None)
        self.assertEqual(self.writes, [(r, op) for op in ("stop", "start") for r in host.ROLES])
        self.assertFalse(self.published)

    def test_both_operations_wait_for_provisioning_even_when_power_status_already_matches(self):
        for op, command in (("pause", "stop"), ("resume", "start")):
            with self.subTest(op=op):
                self.writes.clear()
                self.after_write = {role: ["InProgress", "InProgress"] for role in host.ROLES}
                observed = []

                def wait(_):
                    observed.append(tuple(self.writes))

                with patch.object(probe.time, "sleep", side_effect=wait):
                    probe.run(op, host.PROBE, None)
                first = (("Dispatcher", command),)
                both = first + (("Preprocessor", command),)
                self.assertEqual(observed, [first, first, both, both])
                self.assertEqual(tuple(self.writes), both)
        self.assertFalse(self.published)

    def test_failed_or_unconfirmed_provisioning_never_advances_to_second_app(self):
        for state in ("Failed", "Canceled", "Deleting", "InProgress", None, "unrecognized"):
            with self.subTest(state=state):
                self.states = dict.fromkeys(host.ROLES, "Running")
                self.writes.clear()
                self.after_write = {"Dispatcher": [state] * 35}
                with self.assertRaises(RuntimeError):
                    probe.run("pause", host.PROBE, None)
                self.assertEqual(self.writes, [("Dispatcher", "stop")])
        self.assertFalse(self.published)

    def test_recheck_both_apps_after_last_power_change(self):
        def check(_):
            if len(self.writes) == 2:
                self.states["Dispatcher"] = "Running"

        self.hosts.side_effect = check
        with self.assertRaisesRegex(RuntimeError, "Dispatcher"):
            probe.run("pause", host.PROBE, None)
        self.assertEqual(self.writes, [(role, "stop") for role in host.ROLES])
        self.assertFalse(self.published)

    def test_active_work_and_scope_drift_prevent_power_changes(self):
        for field, value in (("busy", 1), ("dead", 1), ("image", "other"),
                             ("states", dict.fromkeys(host.ROLES, "Progressing"))):
            with self.subTest(field=field), patch.object(self, field, value), self.assertRaises(RuntimeError):
                probe.run("pause", host.PROBE, None)
        with self.assertRaises(RuntimeError):
            probe.run("pause", "", None)
        self.assertFalse(self.writes or self.published)
