"""Offline IM-103 #9 paired component checks. No sign-in, subprocess or HTTP access."""
from contextlib import redirect_stdout
import hashlib
from io import StringIO
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import azure_direct as direct
from azure_direct import activation, host, sender

SCOPE = "/subscriptions/test/resourceGroups/rg-intelliman-test/providers/"
IDENTITY = "test-client"
OWNER = "test-principal"


def bus():
    metadata = {"azureClientId": IDENTITY, "namespaceName": "intelliman-sb-test.servicebus.windows.net",
                "disableEntityManagement": "true", "maxActiveMessages": "1", "maxConcurrentHandlers": "1",
                "handlerTimeoutInSec": "60", "lockRenewalInSec": "20"}
    return {"componentType": "pubsub.azure.servicebus.queues", "version": "v1", "ignoreErrors": False,
            "scopes": [sender.APP], "metadata": [{"name": k, "value": v} for k, v in metadata.items()]}


class DirectTest(unittest.TestCase):
    def setUp(self):
        enter = self.enterContext
        self.stdout = enter(redirect_stdout(StringIO()))
        enter(patch.dict(os.environ, ATTEMPT="1", QUEUE_RUN=""))
        self.directory = Path(enter(tempfile.TemporaryDirectory()))
        self.model = self.directory / "intelliman-senderbus.json"
        self.model.write_bytes(b"model")
        enter(patch.object(direct, "BUS_TEMPLATE", ("senderbus", hashlib.sha256(b"model").hexdigest())))
        enter(patch.object(subprocess, "run", side_effect=AssertionError("Unexpected CLI")))
        enter(patch.object(sender, "get", side_effect=AssertionError("No HTTP wake")))
        self.scope = enter(patch.object(host, "checked_scope", return_value=SCOPE))
        enter(patch.object(sender, "context", return_value=("test-host", IDENTITY)))
        enter(patch.object(host, "check_hosting"))
        enter(patch.object(host, "verify"))
        enter(patch.object(sender, "check_storage"))
        self.observer = enter(patch.object(sender, "replica_state", return_value=({}, 0)))
        self.receiver = enter(patch.object(activation, "direct_roles", return_value={(OWNER, activation.RECEIVER)}))
        self.granted = enter(patch.object(activation, "explicit_send_action", return_value=False))
        self.validate = enter(patch.object(host, "validate", return_value=["checked-template"]))
        self.deployed = False
        self.component = bus()
        self.components = [{"id": SCOPE+direct.COMPONENTS+"/"+host.hosting_ids(role)[0]+"-bus"} for role in host.ROLES]
        self.apps = {(SCOPE+host.hosting_ids(role)[1]).lower() for role in host.ROLES} | {(SCOPE+sender.RESOURCE).lower()}
        self.state = {"runningStatus": "Stopped", "provisioningState": "Succeeded"}
        self.replicas = [{"properties": {"replicas": 0}}]
        self.queue = {"lockDuration": "PT1M", "maxDeliveryCount": 10, "status": "Active", "messageCount": 0,
                      "countDetails": {"activeMessageCount": 0, "scheduledMessageCount": 0, "deadLetterMessageCount": 0}}
        enter(patch.object(host, "inventory", side_effect=lambda: self.apps))
        enter(patch.object(host, "get_list", side_effect=self.listing))
        enter(patch.object(host, "read_resource", side_effect=self.resource))
        self.write = enter(patch.object(host, "az", side_effect=self.create))

    def listing(self, path):
        if path == SCOPE+direct.COMPONENTS:
            return self.components + ([{"id": SCOPE+direct.COMPONENT}] if self.deployed else [])
        self.assertIn(path, [SCOPE+host.hosting_ids(role)[1]+"/revisions" for role in host.ROLES])
        return self.replicas

    def resource(self, path, version):
        if path == SCOPE+sender.IDENTITY:
            return {"properties": {"principalId": OWNER}}
        if path == SCOPE+direct.COMPONENT:
            return {"properties": self.component}
        if path in [SCOPE+host.hosting_ids(role)[1] for role in host.ROLES]:
            return {"properties": self.state}
        self.assertIn(path, [activation.queue(SCOPE, name) for name in host.QUEUES])
        return {"properties": self.queue}

    def create(self, *args):
        self.assertEqual(args, ("deployment", "group", "create", "checked-template"))
        self.deployed = True
        return {"properties": {"provisioningState": "Succeeded"}}

    def stage(self):
        direct.run("stage-paired-bus", self.directory)

    def test_inspection_is_read_only_even_when_component_is_absent(self):
        for present in (False, True):
            self.deployed = present
            direct.run("inspect-paired-bus", self.directory)
        self.write.assert_not_called()
        self.validate.assert_not_called()
        for private in (IDENTITY, OWNER, SCOPE):
            self.assertNotIn(private, self.stdout.getvalue())

    def test_approval_preflight_requires_the_component_and_cannot_deploy_it(self):
        self.assertRaises(RuntimeError, direct.run, "prepare-queue-sender", self.directory)
        self.deployed = True
        direct.run("prepare-queue-sender", self.directory)
        self.write.assert_not_called()
        self.validate.assert_not_called()

    def test_create_once_after_fresh_checks_without_publisher_privileges(self):
        self.stage()
        self.stage()
        self.validate.assert_called_once_with(self.directory, direct.BUS_TEMPLATE)
        self.write.assert_called_once()
        self.assertEqual(self.observer.call_count, 4)
        self.observer.assert_called_with(SCOPE, "test-host", IDENTITY, allowed_scripts=(sender.SCRIPT,))
        self.granted.assert_called_with(activation.queue(SCOPE, activation.DISPATCH))
        self.assertIn("unconfirmed", self.stdout.getvalue())

    def test_unrelated_app_or_component_never_overwritten(self):
        self.apps.add((SCOPE+"Microsoft.App/containerApps/unexpected").lower())
        self.assertRaises(RuntimeError, self.stage)
        self.apps.remove((SCOPE+"Microsoft.App/containerApps/unexpected").lower())
        self.components.append({"id": SCOPE+direct.COMPONENTS+"/unexpected"})
        self.assertRaises(RuntimeError, self.stage)
        self.write.assert_not_called()

    def test_bad_input_and_template_block_before_azure(self):
        for key, value in [("ATTEMPT", "2"), ("QUEUE_RUN", "anything")]:
            with patch.dict(os.environ, {key: value}):
                self.assertRaises(RuntimeError, self.stage)
        self.assertRaises(RuntimeError, direct.run, "publish", self.directory)
        self.model.write_bytes(b"changed")
        self.assertRaises(RuntimeError, self.stage)
        self.scope.assert_not_called()

    def test_receiver_and_limit_drift_or_missing_counters_prevent_staging(self):
        for changes in ({"messageCount": 1}, {"messageCount": False}, {"countDetails": {}},
                        {"lockDuration": "PT2M"}, {"maxDeliveryCount": 9}, {"status": "Disabled"}):
            with patch.dict(self.queue, changes):
                self.assertRaises(RuntimeError, self.stage)
        for name in self.queue["countDetails"]:
            with patch.dict(self.queue["countDetails"], {name: 1}):
                self.assertRaises(RuntimeError, self.stage)
        for assignments in (set(), {(OWNER, activation.RECEIVER), ("other", activation.RECEIVER)}):
            self.receiver.return_value = assignments
            self.assertRaises(RuntimeError, self.stage)
        self.write.assert_not_called()

    def test_no_running_or_draining_consumers_or_active_sender(self):
        with patch.dict(self.state, runningStatus="Running"):
            self.assertRaises(RuntimeError, self.stage)
        for rows in ([], [{"properties": {}}], [{"properties": {"replicas": 1}}]):
            self.replicas = rows
            self.assertRaises(RuntimeError, self.stage)
        self.replicas = [{"properties": {"replicas": 0}}]
        self.observer.return_value = ({}, 1)
        self.assertRaises(RuntimeError, self.stage)
        self.write.assert_not_called()

    def test_existing_component_must_match_its_one_consumer_and_identity(self):
        self.deployed = True
        for change in [lambda p: p.update(scopes=[]), lambda p: p.update(scopes=[sender.APP, "other"]),
                       lambda p: p.update(ignoreErrors=True), lambda p: p.update(secrets=[{}]),
                       lambda p: p["metadata"].append(p["metadata"][0]),
                       lambda p: p["metadata"][0].update(secretRef="other"), lambda p: p["metadata"][0].update(value="other")]:
            self.component = bus()
            change(self.component)
            self.assertRaises(RuntimeError, self.stage)
        self.write.assert_not_called()

    def test_component_appearing_or_queue_work_during_validation_prevents_write(self):
        self.validate.side_effect = lambda *_: setattr(self, "deployed", True)
        self.assertRaises(RuntimeError, self.stage)
        self.deployed = False
        self.validate.side_effect = lambda *_: self.queue.update(messageCount=1)
        self.assertRaises(RuntimeError, self.stage)
        self.write.assert_not_called()

    def test_uncertain_or_invisible_deployment_never_retried(self):
        for result in (RuntimeError("uncertain"), {"properties": {"provisioningState": "Succeeded"}}):
            self.write.reset_mock()
            self.write.side_effect = [result]
            self.assertRaises(RuntimeError, self.stage)
            self.write.assert_called_once()
