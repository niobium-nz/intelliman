"""Offline IM-103 paired worker transitions with a synthetic ARM control plane."""
from contextlib import redirect_stdout
from copy import deepcopy
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import azure_worker as worker
import test_azure_sender as fixture
from azure_worker import direct, host, sender


def merge(target, update):
    for key, value in update.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            merge(target[key], value)
        else:
            target[key] = deepcopy(value)


class WorkerTests(unittest.TestCase):
    def setUp(self):
        enter = self.enterContext
        self.output = enter(redirect_stdout(StringIO()))
        self.run_id = str(uuid4())
        self.directory = Path(enter(tempfile.TemporaryDirectory()))
        self.variables = {"server": sender.SERVER, "script": "observer", "directScript": "direct"}
        model = json.dumps({"variables": self.variables}).encode()
        (self.directory/"intelliman-sender.json").write_bytes(model)
        enter(patch.object(sender, "TEMPLATE", ("sender", hashlib.sha256(model).hexdigest())))
        for mode, label in (("SCRIPT", "observer"), ("CONSENT_SCRIPT", "approval"), ("DIRECT_SCRIPT", "direct")):
            enter(patch.object(sender, mode, hashlib.sha256(label.encode()).hexdigest()))
        enter(patch.dict(os.environ, EXPECTED_TENANT=fixture.TENANT, QUEUE_RUN=self.run_id, ATTEMPT="1"))
        self.cli = enter(patch.object(subprocess, "run", side_effect=AssertionError("No subprocess")))
        enter(patch.object(sender, "get", side_effect=AssertionError("No HTTPS wake")))
        self.scope = enter(patch.object(host, "checked_scope", return_value=fixture.SCOPE))
        enter(patch.object(sender, "context", return_value=(fixture.DOMAIN, fixture.IDENTITY)))
        enter(patch.object(sender, "check_storage"))
        enter(patch.object(host, "verify"))
        enter(patch.object(host, "check_hosting"))
        self.isolation = enter(patch.object(direct, "isolation"))
        self.grant = enter(patch.object(direct, "access", return_value=True))
        self.component = enter(patch.object(direct, "component", return_value=True))
        self.data = fixture.app()
        self.count = 0
        self.revision = None
        self.props = self.data["properties"]
        name = sender.APP+"--approval"
        self.props.update(runningStatus="Running", latestReadyRevisionName=name, latestRevisionName=name)
        self.config = self.props["configuration"]
        self.config["secrets"] = [{"name": s} for s in ("client", "operator", "observer")]
        self.template = self.props["template"]
        server, sidecar = self.template["containers"]
        server["image"] = sender.QUEUE_SERVER
        mode, = [e for e in server["env"] if e["name"].endswith("__ChooseDestination")]
        mode.update(name="Intelliman__SenderSignIn__QueueTrialRunId", value=self.run_id)
        sidecar["args"][1] = "approval"
        sidecar["env"].append({"name": "INTELLIMAN_QUEUE_RUN", "value": self.run_id})
        enter(patch.object(host, "read_resource", side_effect=self.read))
        enter(patch.object(host, "get_list", side_effect=self.listing))
        enter(patch.object(worker.time, "sleep"))
        self.changes = []
        self.submit = enter(patch.object(sender, "patch_app", side_effect=self.apply))

    def read(self, path, version):
        self.assertEqual(version, host.APP_VERSION)
        if "/revisions/" in path:
            self.assertEqual(path, fixture.SCOPE+sender.RESOURCE+"/revisions/"+self.props["latestReadyRevisionName"])
            return {"properties": {"active": True, "replicas": self.count, "template": self.revision or self.template}}
        self.assertEqual(path, fixture.SCOPE+sender.RESOURCE)
        return deepcopy(self.data)

    def listing(self, path):
        name = self.props["latestReadyRevisionName"]
        if path.endswith("/replicas"):
            return [{"name": name+"-one", "id": path+"/"+name+"-one"}] if self.count else []
        self.assertEqual(path, fixture.SCOPE+sender.RESOURCE+"/revisions")
        return [{"name": name, "id": path+"/"+name, "properties": {"active": True, "replicas": self.count}}]

    def apply(self, scope, item, changes):
        self.assertEqual(scope, fixture.SCOPE)
        self.assertEqual(item, self.data)
        self.assertEqual(set(changes["configuration"]).intersection({"secrets", "registries"}), set())
        self.changes.append(deepcopy(changes))
        if "template" in changes:
            self.assertIsNone(self.config.get("ingress"))
            self.assertEqual(set(changes["template"]), {"containers", "scale"})
            name = sender.APP+"--step"+str(len(self.changes))
            self.props.update(latestReadyRevisionName=name, latestRevisionName=name)
        merge(self.props, changes)
        if self.config.get("ingress"):
            self.config["ingress"]["fqdn"] = fixture.DOMAIN
            self.assertFalse(self.config.get("dapr"))

    def invoke(self, operation="activate-paired-worker"):
        worker.run(operation, self.directory)

    def test_activate_observe_and_retire_without_exposing_worker_or_secrets(self):
        self.invoke()
        self.assertEqual(self.changes[0], {"configuration": {"ingress": None}})
        self.assertEqual(self.config["dapr"]["appId"], sender.APP)
        self.assertIsNone(self.config["ingress"])
        self.assertEqual(self.template["scale"]["rules"][0]["custom"]["metadata"]["queueName"], "dispatchpostcommand")
        self.assertEqual([e["name"] for e in self.template["containers"][0]["env"]],
                         ["Intelliman__Environment", "Intelliman__Role",
                          "Intelliman__DirectProbe__RunId", "Intelliman__DirectProbe__Key"])
        self.count = 1
        self.invoke("inspect-paired-worker")
        self.assertIn("paired worker. Replica count — 1", self.output.getvalue())
        self.assertRaises(RuntimeError, self.invoke, "retire-paired-worker")
        self.assertEqual(len(self.changes), 2)
        self.count = 0
        self.grant.return_value = False
        self.invoke("retire-paired-worker")
        self.assertEqual(len(self.changes), 4)
        self.assertFalse(self.config.get("dapr"))
        self.assertTrue(self.config["ingress"]["external"])
        self.assertEqual(self.template["scale"]["rules"], [])
        self.assertNotIn(self.run_id, str(self.template))
        self.assertRaises(RuntimeError, self.invoke)
        for private in (fixture.DOMAIN, fixture.TENANT, fixture.IDENTITY, self.run_id):
            self.assertNotIn(private, self.output.getvalue())

    def test_nondefault_ingress_must_not_be_discarded_by_detachment(self):
        ingress = self.config["ingress"]
        for changes in ({"ipSecurityRestrictions": [{"name": "test", "action": "Allow",
                                                      "ipAddressRange": "192.0.2.0/26"}]},
                        {"clientCertificateMode": "Require"}, {"clientCertificateMode": "accept"},
                        {"corsPolicy": {"allowedOrigins": ["https://example.invalid"]}},
                        {"exposedPort": 3000}, {"stickySessions": {"affinity": "sticky"}},
                        {"traffic": [{"latestRevision": True, "weight": 100, "label": "test"}]}):
            with self.subTest(changes=changes), patch.dict(ingress, changes):
                self.assertRaisesRegex(RuntimeError, "Unexpected sender ingress", self.invoke)
                self.submit.assert_not_called()
        ingress.update(ipSecurityRestrictions=[], clientCertificateMode="ignore", exposedPort=0,
                       stickySessions={"affinity": "none"}, corsPolicy=None)
        self.invoke()
        self.invoke("retire-paired-worker")
        self.assertEqual(len(self.changes), 4)
        self.assertTrue(self.config["ingress"]["external"])
        self.assertFalse(self.config["ingress"]["allowInsecure"])

    def test_live_revision_must_match_the_same_approval(self):
        self.revision = deepcopy(self.template)
        self.revision["containers"][0]["image"] = sender.TRIAL_SERVER
        self.assertRaisesRegex(RuntimeError, "Unexpected Dispatcher", self.invoke)
        self.submit.assert_not_called()

    def test_refuse_stale_or_active_approval_before_changes(self):
        with patch.dict(os.environ, QUEUE_RUN=str(uuid4())):
            self.assertRaises(RuntimeError, self.invoke)
        self.count = 1
        self.assertRaises(RuntimeError, self.invoke)
        self.submit.assert_not_called()

    def test_wrong_operation_attempt_or_run_refused_before_login(self):
        self.assertRaises(RuntimeError, self.invoke, "publish")
        for args in ({"ATTEMPT": "2"}, {"QUEUE_RUN": ""}, {"QUEUE_RUN": "not-a-run"}):
            with patch.dict(os.environ, args):
                self.assertRaises(RuntimeError, self.invoke)
        self.assertRaises(RuntimeError, self.invoke, "restore-offline-worker")
        self.scope.assert_not_called()

    def test_never_detach_without_confirmed_publisher_or_component(self):
        for check in (self.component, self.grant):
            check.return_value = False
            self.assertRaises(RuntimeError, self.invoke)
            check.return_value = True
        self.submit.assert_not_called()

    def test_loss_of_isolation_after_detach_prevents_worker_and_allows_cancellation(self):
        self.isolation.side_effect = [None, RuntimeError("queue changed")]
        self.assertRaisesRegex(RuntimeError, "queue changed", self.invoke)
        self.isolation.side_effect = None
        self.assertEqual(len(self.changes), 1)
        self.invoke("inspect-paired-worker")
        self.assertIn("offline approval", self.output.getvalue())
        self.assertRaises(RuntimeError, self.invoke)
        self.invoke("cancel-offline-worker")
        self.assertTrue(self.config["ingress"]["external"])
        self.assertFalse(self.config.get("dapr"))
        self.assertNotIn(self.run_id, str(self.template))

    def test_detachment_wake_requires_a_fresh_guarded_transition_from_zero(self):
        resume = "resume-offline-worker"
        self.assertRaises(RuntimeError, self.invoke, resume)
        self.submit.assert_not_called()

        def wake(*args):
            self.apply(*args)
            self.count = 1

        self.submit.side_effect = wake
        self.assertRaisesRegex(RuntimeError, "active sender", self.invoke)
        self.invoke("inspect-paired-worker")
        self.assertIn("offline approval. Replica count — 1", self.output.getvalue())
        self.assertRaisesRegex(RuntimeError, "active sender", self.invoke, resume)
        self.count = 0
        with patch.dict(os.environ, QUEUE_RUN=str(uuid4())):
            self.assertRaises(RuntimeError, self.invoke, resume)
        for check in (self.grant, self.component):
            check.return_value = False
            self.assertRaises(RuntimeError, self.invoke, resume)
            check.return_value = True
        self.isolation.side_effect = RuntimeError("queue changed")
        self.assertRaisesRegex(RuntimeError, "queue changed", self.invoke, resume)
        self.isolation.side_effect = None
        self.assertEqual(self.changes, [{"configuration": {"ingress": None}}])

        self.invoke(resume)
        self.assertIsNone(self.config["ingress"])
        self.assertTrue(self.config["dapr"]["enabled"])
        self.assertIn(self.run_id, str(self.template))
        self.count = 0
        self.assertRaises(RuntimeError, self.invoke, resume)
        self.assertEqual(len(self.changes), 2)

    def test_failed_retirement_only_restores_the_offline_observer(self):
        self.invoke()
        self.isolation.side_effect = [None, RuntimeError("interrupted")]
        self.assertRaisesRegex(RuntimeError, "interrupted", self.invoke, "retire-paired-worker")
        self.isolation.side_effect = None
        self.invoke("inspect-paired-worker")
        self.assertIn("offline observer", self.output.getvalue())
        self.assertIsNone(self.config["ingress"])
        with patch.dict(os.environ, QUEUE_RUN=""):
            self.invoke("restore-offline-worker")
            self.assertRaises(RuntimeError, self.invoke, "restore-offline-worker")
        self.assertTrue(self.config["ingress"]["external"])

    def detached(self):
        self.config["ingress"] = None
        self.count = 1
        self.power_calls = []

        def command(argv, **kwargs):
            self.assertTrue(kwargs["capture_output"])
            self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
            self.assertEqual(argv[:5], ["az", "rest", "--method", "post", "--url"])
            self.assertEqual(argv[6:], ["--only-show-errors", "--output", "none"])
            action = "stop" if self.props["runningStatus"] == "Running" else "start"
            self.assertEqual(argv[5], "https://management.azure.com" + fixture.SCOPE + sender.RESOURCE
                             + "/" + action + "?api-version=" + host.APP_VERSION)
            self.props["runningStatus"] = "Stopped" if action == "stop" else "Running"
            self.count = 0 if action == "stop" else 1
            self.power_calls.append(action)
            return subprocess.CompletedProcess(argv, 0)

        self.cli.side_effect = command

    def wake_on_detach(self):
        def wake(*args):
            self.apply(*args)
            self.detached()
        self.submit.side_effect = wake

    def test_detach_only_stops_the_newly_awake_approval_and_waits_for_replica_list(self):
        self.wake_on_detach()
        reads = []

        def draining(path):
            if path.endswith("/replicas") and self.props["runningStatus"] == "Stopped":
                reads.append(path)
                if len(reads) < 3:
                    return [{"name": "draining"}]
            return self.listing(path)

        with patch.object(host, "get_list", side_effect=draining):
            self.invoke("detach-approval-worker")
        self.assertEqual(len(reads), 4)  # Two draining reads, empty, then full snapshot.
        self.assertEqual(self.power_calls, ["stop"])
        self.assertEqual(self.changes, [{"configuration": {"ingress": None}}])
        self.assertEqual(self.grant.call_count, 2)
        self.assertEqual(self.component.call_count, 2)
        self.assertEqual(self.isolation.call_count, 2)
        self.invoke("inspect-paired-worker")
        self.assertIn("offline approval. Replica count — 0", self.output.getvalue())
        self.assertRaises(RuntimeError, self.invoke, "detach-approval-worker")
        self.assertEqual(len(self.changes), 1)

    def test_detach_without_a_wake_leaves_the_offline_approval_running_at_zero(self):
        self.invoke("detach-approval-worker")
        self.assertEqual(self.changes, [{"configuration": {"ingress": None}}])
        self.assertEqual(self.props["runningStatus"], "Running")
        self.assertIn("No stop requested", self.output.getvalue())
        self.cli.assert_not_called()

    def test_detach_refuses_wrong_run_warm_page_and_lost_permission(self):
        with patch.dict(os.environ, QUEUE_RUN=str(uuid4())):
            self.assertRaises(RuntimeError, self.invoke, "detach-approval-worker")
        self.count = 1
        self.assertRaises(RuntimeError, self.invoke, "detach-approval-worker")
        self.submit.assert_not_called()
        self.count = 0
        self.wake_on_detach()
        self.grant.side_effect = [True, False]
        self.assertRaisesRegex(RuntimeError, "publisher permission", self.invoke, "detach-approval-worker")
        self.assertEqual(self.changes, [{"configuration": {"ingress": None}}])
        self.cli.assert_not_called()

    def test_stop_never_replays_or_accepts_a_persistent_replica(self):
        self.detached()

        def stale(path):
            if path.endswith("/replicas") and self.props["runningStatus"] == "Stopped":
                return [{"name": "draining"}]
            return self.listing(path)

        with patch.object(host, "get_list", side_effect=stale):
            self.assertRaisesRegex(RuntimeError, "unconfirmed", self.invoke, "stop-offline-worker")
        self.assertEqual(self.power_calls, ["stop"])
        self.submit.assert_not_called()

    def test_stop_checks_for_revision_drift_while_waiting_for_drain(self):
        self.detached()
        command = self.cli.side_effect

        def drift(*args, **kwargs):
            result = command(*args, **kwargs)
            self.props["latestReadyRevisionName"] = sender.APP + "--another"
            return result

        self.cli.side_effect = drift
        self.assertRaisesRegex(RuntimeError, "changed during power", self.invoke, "stop-offline-worker")
        self.assertEqual(self.power_calls, ["stop"])
        self.submit.assert_not_called()

    def test_stop_only_offline_approval_then_cancel_without_publisher_grant(self):
        self.detached()
        self.grant.return_value = False
        self.invoke("stop-offline-worker")
        self.assertEqual(self.power_calls, ["stop"])
        self.assertRaises(RuntimeError, self.invoke, "stop-offline-worker")
        self.assertRaises(RuntimeError, self.invoke, "start-verified-worker")
        self.assertRaises(RuntimeError, self.invoke, "resume-offline-worker")
        self.invoke("inspect-paired-worker")
        self.assertIn("manually stopped", self.output.getvalue())
        self.submit.assert_not_called()
        self.invoke("cancel-offline-worker")
        self.assertEqual(self.power_calls, ["stop", "start"])
        self.assertEqual(len(self.changes), 2)
        self.assertNotIn(self.run_id, str(self.template))
        self.assertFalse(self.config.get("dapr"))
        self.assertTrue(self.config["ingress"]["external"])

    def test_resume_from_stopped_approval_still_requires_running_worker_for_baseline(self):
        self.detached()
        self.invoke("stop-offline-worker")
        self.invoke("resume-offline-worker")
        self.assertEqual(self.power_calls, ["stop", "start"])
        self.assertTrue(self.config["dapr"]["enabled"])
        self.assertIsNone(self.config["ingress"])
        self.assertRaises(RuntimeError, self.invoke, "stop-offline-worker")
        self.props["runningStatus"] = "Stopped"
        self.count = 0
        self.assertRaises(RuntimeError, worker.snapshot, fixture.SCOPE, fixture.DOMAIN, fixture.IDENTITY,
                          worker.WORKER, self.run_id)
        self.grant.return_value = False
        self.assertRaises(RuntimeError, self.invoke, "start-verified-worker")
        self.grant.return_value = True
        self.invoke("start-verified-worker")
        self.assertEqual(self.power_calls, ["stop", "start", "start"])
        self.assertRaises(RuntimeError, self.invoke, "start-verified-worker")

    def test_stop_rejects_web_or_idle_sender_drift_wrong_run_and_lost_isolation(self):
        self.count = 1
        self.assertRaises(RuntimeError, self.invoke, "stop-offline-worker")
        self.detached()
        for value in ("", str(uuid4())):
            with patch.dict(os.environ, QUEUE_RUN=value):
                self.assertRaises(RuntimeError, self.invoke, "stop-offline-worker")
        with patch.dict(self.template["scale"], rules=[{"http": {}}]):
            self.assertRaises(RuntimeError, self.invoke, "stop-offline-worker")
        self.count = 0
        self.assertRaises(RuntimeError, self.invoke, "stop-offline-worker")
        self.count = 1
        self.isolation.side_effect = RuntimeError("work present")
        self.assertRaises(RuntimeError, self.invoke, "stop-offline-worker")
        self.cli.assert_not_called()

    def test_stopped_sender_with_residual_replica_or_wrong_revision_blocks_update(self):
        self.detached()
        self.props["runningStatus"] = "Stopped"
        self.assertRaises(RuntimeError, self.invoke, "cancel-offline-worker")
        self.count = 0
        with patch.object(host, "get_list", side_effect=lambda path: self.listing(path) if not
                          path.endswith("/replicas") else [{"name": "unexpected"}]):
            self.assertRaises(RuntimeError, self.invoke, "cancel-offline-worker")
        self.revision = deepcopy(self.template)
        self.revision["containers"][0]["image"] = "unexpected"
        self.assertRaises(RuntimeError, self.invoke, "cancel-offline-worker")
        self.submit.assert_not_called()
        self.cli.assert_not_called()

    def test_ready_revision_scaler_blocks_detached_stop_independently_of_desired_template(self):
        self.detached()
        for kind in ("http", "tcp", "azureQueue", "custom"):
            self.revision = deepcopy(self.template)
            self.revision["scale"]["rules"] = [{kind: {}}]
            with self.subTest(kind=kind):
                self.assertRaisesRegex(RuntimeError, "without ingress or scale rules", self.invoke,
                                       "stop-offline-worker")
        self.cli.assert_not_called()
        self.submit.assert_not_called()

    def test_stop_after_detached_observer_wake_does_not_reenable_approval(self):
        self.detached()
        self.count = 0
        def wake(*args):
            self.apply(*args)
            self.count = 1
        self.submit.side_effect = wake
        self.assertRaisesRegex(RuntimeError, "active sender", self.invoke, "cancel-offline-worker")
        self.assertRaises(RuntimeError, self.invoke, "stop-offline-worker")
        self.submit.side_effect = self.apply
        with patch.dict(os.environ, QUEUE_RUN=""):
            self.invoke("stop-offline-worker")
            self.invoke("restore-offline-worker")
        self.assertEqual(self.power_calls, ["stop", "start"])
        self.assertTrue(self.config["ingress"]["external"])
        self.assertNotIn(self.run_id, str(self.template))

    def test_lost_stop_response_is_never_replayed(self):
        self.detached()
        self.cli.side_effect = subprocess.TimeoutExpired("private", 90)
        self.assertRaisesRegex(RuntimeError, "Inspect without replay", self.invoke, "stop-offline-worker")
        self.cli.assert_called_once()
        self.submit.assert_not_called()
        self.assertNotIn("private", self.output.getvalue())

    def test_unknown_network_change_never_advances_to_worker(self):
        self.submit.side_effect = None
        self.assertRaisesRegex(RuntimeError, "Unconfirmed TEST update", self.invoke)
        self.submit.assert_called_once()
        self.assertFalse(self.config.get("dapr"))

    def test_lost_response_after_the_worker_change_is_observed_without_reactivation(self):
        def lost(*args):
            self.apply(*args)
            if len(self.changes) == 2:
                raise RuntimeError("Uncertain sender update")

        self.submit.side_effect = lost
        self.assertRaisesRegex(RuntimeError, "Uncertain", self.invoke)
        self.invoke("inspect-paired-worker")
        self.assertIn("paired worker. Replica count — 0", self.output.getvalue())
        self.assertRaises(RuntimeError, self.invoke)
        self.assertRaises(RuntimeError, self.invoke, "cancel-offline-worker")
        self.assertEqual(len(self.changes), 2)
        self.invoke("retire-paired-worker")
        self.assertEqual(len(self.changes), 4)

    def test_wrong_scaler_identity_subscription_or_exposed_worker_fails_inspection(self):
        self.invoke()
        custom = self.template["scale"]["rules"][0]["custom"]
        for obj, changes in [(custom, {"identity": "different"}), (custom, {"auth": [{}]}),
                             (custom["metadata"], {"queueName": host.QUEUES[1]}),
                             (self.config, {"ingress": {"external": False}}),
                             (self.config["dapr"], {"appId": "other"}),
                             (self.config, {"secrets": []})]:
            with patch.dict(obj, changes):
                self.assertRaises(RuntimeError, self.invoke, "inspect-paired-worker")
        self.assertEqual(len(self.changes), 2)
