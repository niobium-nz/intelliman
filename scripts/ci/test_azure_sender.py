"""Offline IM-102 policy and HTTPS checks. No login, deployment, vendor or group access."""
from contextlib import redirect_stdout
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlencode
from uuid import uuid4

import azure_activation as activation
import azure_sender as sender
import azure_test as host

SCOPE = "/subscriptions/test/resourceGroups/rg-intelliman-test/providers/"
DOMAIN = sender.APP+".example.westus2.azurecontainerapps.io"
TENANT, CLIENT, HUMAN, DEPLOYER, IDENTITY = (str(uuid4()) for _ in range(5))


def app():
    prefix = "Intelliman__SenderSignIn__"
    values = {"AllowedHosts": "localhost;127.0.0.1;" + DOMAIN, "Intelliman__Environment": "TEST",
              prefix+"ChooseDestination": "true",
              "Intelliman__Role": "Dispatcher", prefix+"Enabled": "true", prefix+"Host": DOMAIN,
              prefix+"TenantId": TENANT, prefix+"ManagedIdentityClientId": IDENTITY}
    refs = {prefix+"ClientId": "client", prefix+"OperatorId": "operator", prefix+"WahaKey": "observer"}
    server = {"name": "dispatcher", "image": sender.SERVER, "env":
              [{"name": k, "value": v} for k, v in values.items()] + [{"name": k, "secretRef": v} for k, v in refs.items()]}
    supervisor = {"name": "supervisor", "image": sender.VENDOR, "command": ["/usr/local/bin/node"],
                  "args": ["--eval", "script"], "env": [{"name": "INTELLIMAN_OBSERVER", "secretRef": "observer"}],
                  "volumeMounts": [{"volumeName": "sender", "mountPath": "/mnt/sender"}]}
    return {"location": host.REGION, "tags": {"purpose": sender.PURPOSE},
            "identity": {"type": "UserAssigned", "userAssignedIdentities": {SCOPE+sender.IDENTITY: {}}},
            "properties": {"provisioningState": "Succeeded", "environmentId": SCOPE+host.ENVIRONMENT,
                           "workloadProfileName": "Consumption", "latestRevisionName": "ready", "latestReadyRevisionName": "ready",
                           "configuration": {"activeRevisionsMode": "Single", "ingress": {
                               "external": True, "targetPort": 8080, "allowInsecure": False, "transport": "Auto",
                               "fqdn": DOMAIN, "traffic": [{"latestRevision": True, "weight": 100}]}},
                           "template": {"scale": {"minReplicas": 0, "maxReplicas": 1}, "containers": [server, supervisor],
                                        "volumes": [{"name": "sender", "storageType": "AzureFile", "storageName": "im102-sender"}]}}}


class SenderTests(unittest.TestCase):
    def setUp(self):
        output = redirect_stdout(StringIO())
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)

        def install(patcher):
            patcher.start()
            self.addCleanup(patcher.stop)
        install(patch.dict(os.environ, EXPECTED_TENANT=TENANT, SELECTED_OPERATOR=HUMAN, DEPLOYMENT_CLIENT=DEPLOYER, QUEUE_RUN="",
                           WEB_CLIENT=CLIENT, ATTEMPT="1", CLIENT_PRESENT="true"))
        install(patch.object(sender, "SCRIPT", hashlib.sha256(b"script").hexdigest()))
        install(patch.object(host, "checked_scope", return_value=SCOPE))
        install(patch.object(host, "read_resource", side_effect=self.read))
        install(patch.object(host, "inventory", side_effect=lambda: self.occupied))
        install(patch.object(host, "az", side_effect=self.az))
        install(patch.object(sender, "get", side_effect=self.get))
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.directory = Path(self.folder.name)
        (self.directory/"intelliman-sender.json").write_bytes(b"template")
        install(patch.object(sender, "TEMPLATE", ("sender", hashlib.sha256(b"template").hexdigest())))
        self.occupied = set()
        self.mounts = []
        self.commands = []
        self.requests = []
        self.inputs = []
        self.data = app()
        self.files = {"location": host.REGION, "tags": {"purpose": sender.PURPOSE}, "sku": {"name": "Standard_LRS"},
                      "properties": {"provisioningState": "Succeeded", "allowSharedKeyAccess": True, "allowBlobPublicAccess": False,
                                     "supportsHttpsTrafficOnly": True, "minimumTlsVersion": "TLS1_2"}}
        self.redirect = {"client_id": CLIENT, "response_type": "code", "response_mode": "form_post",
                         "redirect_uri": "https://"+DOMAIN+"/operator/signin", "state": "state", "nonce": "nonce",
                         "code_challenge": "test", "code_challenge_method": "S256"}
        self.denial = (403, {"Cache-Control": "private, no-store"}, b"")
        self.post_denial = self.denial
        self.collision = False

    def read(self, resource, version):
        return {SCOPE+sender.RESOURCE: self.data, SCOPE+sender.FILES: self.files,
                SCOPE+host.ENVIRONMENT: {"location": host.REGION, "properties": {
                    "provisioningState": "Succeeded", "defaultDomain": DOMAIN.split(".", 1)[1],
                    "workloadProfiles": [{"workloadProfileType": "Consumption"}]}},
                SCOPE+sender.IDENTITY: {"properties": {"tenantId": TENANT, "clientId": IDENTITY}},
                SCOPE+sender.SHARE: {"properties": {"shareQuota": 1, "enabledProtocols": "SMB"}},
                SCOPE+sender.MOUNT: {"properties": {"azureFile": {"accountName": sender.ACCOUNT, "shareName": "sender",
                                                                 "accessMode": "ReadWrite"}}}}[resource]

    def az(self, *args):
        if args[0] == "rest":
            self.assertEqual(args[1:3], ("--method", "get"))
            return {"value": self.mounts}
        self.assertEqual(args[:2], ("deployment", "group"))
        self.commands.append(args[2])
        self.assertIn("Incremental", args)
        self.assertIn("Provider", args)
        self.assertNotIn(CLIENT, str(args))
        self.assertNotIn(HUMAN, str(args))
        self.assertTrue(args[-1].startswith("@"))
        self.path = Path(args[-1][1:])
        self.inputs.append(json.loads(self.path.read_text()))
        if self.collision:
            self.occupied.add((SCOPE+sender.RESOURCE).lower())
        return {"properties": {"provisioningState": "Succeeded"}}

    def get(self, domain, path, *, post=False):
        self.assertEqual(domain, DOMAIN)
        self.requests.append(path)
        image = self.data["properties"]["template"]["containers"][0]["image"]
        if post:
            if image == sender.QUEUE_SERVER and path.endswith("/deliver"):
                return 404, {"Cache-Control": "private, no-store"}, b""
            self.assertIn(path, ["/operator/whatsapp/sender/preview", "/operator/whatsapp/sender/deliver",
                                 "/operator/whatsapp/sender/authorize"])
            return self.post_denial
        if path.endswith("/groups") and image in (sender.TRIAL_SERVER, sender.ADAPTER_SERVER, sender.QUEUE_SERVER):
            return 404, {"Cache-Control": "private, no-store"}, b""
        if path == "/health":
            return 200, {}, b""
        if path == "/operator/login":
            return 302, {"Location": "https://login.microsoftonline.com/"+TENANT+"/oauth2/v2.0/authorize?"
                         + urlencode(self.redirect)}, b""
        return self.denial

    def test_validate_uses_only_disposable_inputs(self):
        sender.run("validate-sender", self.directory)
        self.assertEqual(self.commands, ["validate"])
        self.assertNotIn(CLIENT, str(self.inputs))
        self.assertNotIn(HUMAN, str(self.inputs))
        self.assertFalse(self.path.exists() or self.requests)

    def test_first_deployment_verifies_without_following_redirect_or_using_login(self):
        with redirect_stdout(StringIO()) as output:
            sender.run("provision-sender", self.directory)
        self.assertEqual(self.commands, ["validate", "create"])
        self.assertEqual(self.inputs[0], self.inputs[1])
        self.assertEqual(self.inputs[0]["clientId"]["value"], CLIENT)
        self.assertEqual(self.inputs[0]["operatorId"]["value"], HUMAN)
        key = self.inputs[0]["wahaKey"]["value"]
        self.assertRegex(key, r"^[a-f0-9]{64}$")
        self.assertFalse(self.path.exists())
        self.assertEqual(self.requests, ["/health", "/operator/whatsapp/sender", "/operator/whatsapp/sender/status",
                                         "/operator/whatsapp/sender/qr", "/operator/whatsapp/sender/groups", "/operator/login"])
        for value in [TENANT, HUMAN, CLIENT, IDENTITY, key, DOMAIN]:
            self.assertNotIn(value, output.getvalue())

    def test_check_does_not_redeploy(self):
        self.occupied.add((SCOPE+sender.RESOURCE).lower())
        sender.run("check-sender", self.directory)
        self.assertEqual(self.commands, [])
        self.assertEqual(self.requests[-1], "/operator/login")

    def setup_refresh(self, count=0):
        template = json.dumps({"variables": {"script": "script", "trialScript": "trial",
                                             "adapterScript": "adapter", "adapterServer": sender.ADAPTER_SERVER,
                                             "selectionScript": "selection",
                                             "consentScript": "consent", "queueServer": sender.QUEUE_SERVER,
                                             "trialServer": sender.TRIAL_SERVER, "server": sender.SERVER}}).encode()
        (self.directory/"intelliman-sender.json").write_bytes(template)
        self.enterContext(patch.object(sender, "TEMPLATE", ("sender", hashlib.sha256(template).hexdigest())))
        self.enterContext(patch.object(sender, "PREVIOUS_SCRIPT", hashlib.sha256(b"old").hexdigest()))
        self.enterContext(patch.object(sender, "TRIAL_SCRIPT", hashlib.sha256(b"trial").hexdigest()))
        self.enterContext(patch.object(sender, "ADAPTER_SCRIPT", hashlib.sha256(b"adapter").hexdigest()))
        self.enterContext(patch.object(sender, "CONSENT_SCRIPT", hashlib.sha256(b"consent").hexdigest()))
        self.enterContext(patch.object(sender.time, "sleep"))
        props = self.data["properties"]
        name = sender.APP + "--initial"
        props.update(runningStatus="Running", latestRevisionName=name, latestReadyRevisionName=name)
        props["template"]["containers"][1]["args"][1] = "old"
        revision = SCOPE + sender.RESOURCE + "/revisions/" + name
        row = {"name": name, "id": revision, "properties": {"active": True, "replicas": count}}
        replicas = [{"name": name+"-one", "id": revision+"/replicas/"+name+"-one"}] if count else []
        self.enterContext(patch.object(host, "get_list", side_effect=[[row], replicas, [row]]))
        self.submit = self.enterContext(patch.object(subprocess, "run", side_effect=AssertionError("Unexpected write")))

    def test_refresh_replaces_only_reviewed_script_from_idle_revision(self):
        self.setup_refresh()
        expected = app()["properties"]["template"]["containers"]
        self.data["etag"] = '"test"'

        def submit(args, **options):
            self.assertEqual(args[:6], ["az", "rest", "--method", "patch", "--url",
                "https://management.azure.com"+SCOPE+sender.RESOURCE+"?api-version="+host.APP_VERSION])
            self.assertIn('If-Match="test"', args)
            self.assertEqual(options["stdout"], subprocess.DEVNULL)
            self.assertEqual(options["stderr"], subprocess.DEVNULL)
            for value in (HUMAN, CLIENT, IDENTITY, "dispatcher", "--eval"):
                self.assertNotIn(value, str(args))
            self.path = Path(args[args.index("--body")+1][1:])
            self.assertEqual(json.loads(self.path.read_text()), {"properties": {"template": {"containers": expected}}})
            self.data = app()
            return subprocess.CompletedProcess(args, 0)

        self.submit.side_effect = submit
        sender.run("refresh-sender", self.directory)
        self.submit.assert_called_once()
        self.assertFalse(self.path.exists() or self.commands)
        self.assertEqual(self.requests[-1], "/operator/login")

    def use_trial(self, item, script="trial"):
        server, supervisor = item["properties"]["template"]["containers"]
        server["image"] = sender.TRIAL_SERVER
        mode, = [e for e in server["env"] if e["name"].endswith("__ChooseDestination")]
        mode["name"] = "Intelliman__SenderSignIn__DeliveryTrial"
        supervisor["args"][1] = script

    def transition(self, retiring, script="trial"):
        self.setup_refresh()
        expected = app()
        if retiring:
            self.use_trial(self.data, script)
        else:
            self.use_trial(expected)

        def submit(args, **options):
            data = json.loads(Path(args[args.index("--body")+1][1:]).read_text())
            self.assertEqual(data, {"properties": {"template": {
                "containers": expected["properties"]["template"]["containers"]}}})
            self.data = expected
            return subprocess.CompletedProcess(args, 0)

        self.submit.side_effect = submit
        sender.run("retire-trial-sender" if retiring else "trial-sender", self.directory)
        self.submit.assert_called_once()
        self.assertEqual(self.requests[-1], "/operator/login")
        for action in ("preview", "deliver"):
            self.assertEqual("/operator/whatsapp/sender/"+action in self.requests, not retiring)
        self.assertFalse(self.commands)

    def test_trial_enables_only_pinned_pair_on_idle_pairing_host(self):
        self.transition(False)

    def test_retirement_restores_non_sending_observer(self):
        self.transition(True)

    def test_deployed_trial_can_retire_to_the_current_observer(self):
        with patch.object(sender, "LEGACY_TRIAL_SCRIPT", hashlib.sha256(b"legacy").hexdigest()):
            self.transition(True, "legacy")

    def test_deployed_trial_is_readable_but_not_a_pairing_revision(self):
        self.setup_refresh()
        self.use_trial(self.data, "legacy")
        with patch.object(sender, "LEGACY_TRIAL_SCRIPT", hashlib.sha256(b"legacy").hexdigest()):
            with redirect_stdout(StringIO()) as output:
                activation.run("inspect-sender-replicas", "", None)
            self.assertIn("TEST supervisor — delivery trial.", output.getvalue())
            with patch.dict(os.environ):
                self.assertRaisesRegex(RuntimeError, "Unexpected WAHA", sender.run, "trial-sender", self.directory)
            self.data["properties"]["template"]["containers"][0]["image"] = sender.SERVER
            self.assertRaisesRegex(RuntimeError, "Unexpected Dispatcher", sender.run, "retire-trial-sender", self.directory)
        self.submit.assert_not_called()
        self.assertFalse(self.requests or self.commands)

    def selection_state(self, count=0):
        self.setup_refresh(count)
        self.data["properties"]["template"]["containers"][1]["args"][1] = "script"
        self.enterContext(patch.object(sender, "SELECTION_SCRIPT", hashlib.sha256(b"selection").hexdigest()))
        def revisions(path):
            rev = self.data["properties"]["latestReadyRevisionName"]
            base = SCOPE + sender.RESOURCE + "/revisions/" + rev
            if path.endswith("/replicas"):
                return [{"name": rev+"-one", "id": base+"/replicas/"+rev+"-one"}] if count else []
            return [{"name": rev, "id": base, "properties": {"active": True, "replicas": count}}]
        self.enterContext(patch.object(host, "get_list", side_effect=revisions))
        def update(scope, before, patch):
            self.assertEqual(scope, SCOPE)
            self.assertEqual(set(patch), {"template"})
            self.assertEqual(set(patch["template"]), {"containers"})
            props = self.data["properties"]
            props["template"]["containers"] = patch["template"]["containers"]
            name = props["latestReadyRevisionName"] + "-next"
            props.update(latestRevisionName=name, latestReadyRevisionName=name)
        return self.enterContext(patch.object(sender, "patch_app", side_effect=update))

    def test_selection_transitions_only_update_containers_and_never_open_operator(self):
        submit = self.selection_state()
        with patch.dict(os.environ, CHECKED_IMAGE=sender.selection_image()):
            sender.run("prepare-selection-sender", self.directory)
        server, supervisor = self.data["properties"]["template"]["containers"]
        self.assertEqual(server["image"], sender.selection_image())
        self.assertEqual(supervisor["args"][1], "selection")
        self.assertTrue(any(e["name"].endswith("__SelectionTransfer") for e in server["env"]))
        self.assertFalse(any(e["name"].endswith("__ChooseDestination") for e in server["env"]))
        with patch.dict(os.environ, WEB_CLIENT=CLIENT, DEPLOYMENT_CLIENT=DEPLOYER):
            sender.run("check-selection-sender", self.directory)
        submit.assert_called_once()
        with patch.dict(os.environ, WEB_CLIENT=CLIENT, DEPLOYMENT_CLIENT=DEPLOYER):
            sender.run("retire-selection-sender", self.directory)
        self.assertEqual(submit.call_count, 2)
        self.assertEqual(self.data["properties"]["template"]["containers"][0]["image"], sender.SERVER)
        self.assertFalse(self.requests or self.commands)

    def test_selection_prepare_waits_for_old_and_current_replicas_without_reapplying(self):
        submit = self.selection_state()
        observed_zero = (self.data, 0)
        readings = [observed_zero, sender.SenderScalePending("old still active"),
                    sender.SenderScalePending("old still draining"), (self.data, 1), observed_zero]
        with patch.object(sender, "replica_state", side_effect=readings) as state:
            with patch.dict(os.environ, CHECKED_IMAGE=sender.selection_image()):
                sender.run("prepare-selection-sender", self.directory)
        submit.assert_called_once()
        self.assertEqual(state.call_count, len(readings))
        self.assertFalse(self.requests or self.commands)

    def test_selection_read_only_check_does_not_wait_on_an_active_operator(self):
        with patch.object(sender, "replica_state", return_value=(self.data, 1)) as state:
            with self.assertRaisesRegex(RuntimeError, "not at zero"):
                sender.selection_zero(SCOPE, DOMAIN, IDENTITY, sender.SELECTION_SCRIPT, after_update=False)
        state.assert_called_once()

    def test_selection_readback_does_not_wait_on_invalid_configuration(self):
        with patch.object(sender, "replica_state", side_effect=RuntimeError("unexpected digest")) as state:
            with self.assertRaisesRegex(RuntimeError, "unexpected digest"):
                sender.selection_zero(SCOPE, DOMAIN, IDENTITY, sender.SELECTION_SCRIPT, after_update=True)
        state.assert_called_once()

    def test_selection_readback_stops_at_its_deadline(self):
        with patch.object(sender, "replica_state", side_effect=sender.SenderScalePending("old revision")) as state:
            with patch.object(sender.time, "monotonic", side_effect=[10, 20, 370]):
                with patch.object(sender.time, "sleep") as delay:
                    with self.assertRaisesRegex(RuntimeError, "do not repeat the update"):
                        sender.selection_zero(SCOPE, DOMAIN, IDENTITY, sender.SELECTION_SCRIPT, after_update=True)
        delay.assert_called_once_with(10)
        self.assertEqual(state.call_count, 2)

    def test_selection_transition_refuses_unverified_image_or_nonzero_sender(self):
        submit = self.selection_state(count=1)
        with patch.dict(os.environ, CHECKED_IMAGE=sender.selection_image()):
            self.assertRaisesRegex(RuntimeError, "Sender is active", sender.run,
                                  "prepare-selection-sender", self.directory)
        submit.assert_not_called()
        self.assertFalse(self.requests or self.commands)

    def test_selection_transition_checks_the_exact_image_in_the_run(self):
        submit = self.selection_state()
        with patch.dict(os.environ, CHECKED_IMAGE="other"):
            self.assertRaisesRegex(RuntimeError, "selection image was not verified", sender.run,
                                  "prepare-selection-sender", self.directory)
        submit.assert_not_called()
        self.assertFalse(self.requests or self.commands)

    def test_trial_refuses_active_sender_and_wrong_direction(self):
        self.setup_refresh(count=1)
        with patch.dict(os.environ):
            self.assertRaisesRegex(RuntimeError, "Unexpected WAHA", sender.run, "retire-trial-sender", self.directory)
        self.assertRaisesRegex(RuntimeError, "Sender is active", sender.run, "trial-sender", self.directory)
        self.submit.assert_not_called()
        self.assertFalse(self.commands or self.requests)

    def test_trial_refuses_mismatched_image_or_script_before_write(self):
        self.setup_refresh()
        for setting in ("TRIAL_SCRIPT", "TRIAL_SERVER"):
            with patch.dict(os.environ), patch.object(sender, setting, "wrong"):
                self.assertRaises(RuntimeError, sender.run, "trial-sender", self.directory)
        self.submit.assert_not_called()
        self.assertFalse(self.commands or self.requests)

    def test_trial_inspection_stays_read_only_and_checks_mode(self):
        self.setup_refresh()
        self.use_trial(self.data)
        with redirect_stdout(StringIO()) as output:
            activation.run("inspect-sender-replicas", "", None)
        self.assertIn("TEST supervisor — delivery trial.", output.getvalue())
        self.submit.assert_not_called()
        self.assertFalse(self.requests or self.commands)
        server = self.data["properties"]["template"]["containers"][0]
        server["env"].append({"name": "Intelliman__SenderSignIn__ChooseDestination", "value": "true"})
        self.assertRaisesRegex(RuntimeError, "Unexpected Dispatcher", sender.run, "check-sender", self.directory)

    def test_trial_rejects_anonymous_post_success_or_disclosure(self):
        self.use_trial(self.data)
        for response in [(403, {}, b""), (403, {"Cache-Control": "no-store"}, b"private"), (200, {}, b"")]:
            self.post_denial = response
            with self.assertRaisesRegex(RuntimeError, "anonymous"):
                sender.check_https(DOMAIN, TENANT, CLIENT, trial=True)
            self.assertTrue(self.requests[-1].endswith("/preview"))

    @staticmethod
    def use_adapter(item):
        server, supervisor = item["properties"]["template"]["containers"]
        server["image"] = sender.ADAPTER_SERVER
        mode, = [e for e in server["env"] if e["name"].endswith("__ChooseDestination")]
        mode["name"] = "Intelliman__SenderSignIn__AdapterTrial"
        supervisor["args"][1] = "adapter"

    def adapter_transition(self, retiring):
        self.setup_refresh()
        expected = app()
        self.data["properties"]["template"]["containers"][1]["args"][1] = "script"
        self.use_adapter(self.data if retiring else expected)

        def submit(args, **options):
            data = json.loads(Path(args[args.index("--body")+1][1:]).read_text())
            self.assertEqual(data, {"properties": {"template": {
                "containers": expected["properties"]["template"]["containers"]}}})
            self.data = expected
            return subprocess.CompletedProcess(args, 0)

        self.submit.side_effect = submit
        sender.run("retire-adapter-sender" if retiring else "prepare-adapter-sender", self.directory)
        self.submit.assert_called_once()
        self.assertFalse(self.commands)
        self.assertEqual(self.requests[-1], "/operator/login")
        self.assertNotIn("/operator/whatsapp/sender/authorize", self.requests)
        for action in ("preview", "deliver"):
            self.assertEqual("/operator/whatsapp/sender/"+action in self.requests, not retiring)

    def test_provision_requires_resolver_even_if_the_adapter_is_valid_for_inspection(self):
        self.use_adapter(self.data)
        with patch.object(sender, "ADAPTER_SCRIPT", hashlib.sha256(b"adapter").hexdigest()):
            with patch.dict(os.environ):
                self.assertRaisesRegex(RuntimeError, "Unexpected WAHA", sender.run, "provision-sender", self.directory)
            self.assertEqual(self.commands, ["validate", "create"])
            self.assertFalse(self.requests)
            sender.run("check-sender", self.directory)
        self.assertEqual(self.commands, ["validate", "create"])
        self.assertIn("/operator/whatsapp/sender/preview", self.requests)

    def test_adapter_from_idle_resolver_only_patches_containers(self):
        self.adapter_transition(False)

    def test_adapter_retirement_restores_original_resolver(self):
        self.adapter_transition(True)

    def test_adapter_inspection_is_management_only(self):
        self.setup_refresh()
        self.use_adapter(self.data)
        with redirect_stdout(StringIO()) as output:
            activation.run("inspect-sender-replicas", "", None)
        self.assertIn("typed client trial", output.getvalue())
        self.assertFalse(self.requests or self.commands)
        self.submit.assert_not_called()

    def test_adapter_refuses_busy_resolver(self):
        self.setup_refresh(count=1)
        self.data["properties"]["template"]["containers"][1]["args"][1] = "script"
        self.assertRaisesRegex(RuntimeError, "Sender is active", sender.run, "prepare-adapter-sender", self.directory)
        self.submit.assert_not_called()
        self.assertFalse(self.commands or self.requests)

    def test_adapter_refuses_retirement_while_busy(self):
        self.setup_refresh(count=1)
        self.use_adapter(self.data)
        self.assertRaisesRegex(RuntimeError, "Sender is active", sender.run, "retire-adapter-sender", self.directory)
        self.submit.assert_not_called()
        self.assertFalse(self.commands or self.requests)

    def test_adapter_rejects_wrong_pins_queue_input_and_pairing_or_trial_sources(self):
        self.setup_refresh()
        with patch.dict(os.environ):
            self.assertRaisesRegex(RuntimeError, "Unexpected WAHA", sender.run, "prepare-adapter-sender", self.directory)
        self.use_trial(self.data)
        with patch.dict(os.environ):
            self.assertRaisesRegex(RuntimeError, "Unexpected WAHA", sender.run, "prepare-adapter-sender", self.directory)
        self.data = app()
        with patch.dict(os.environ, QUEUE_RUN=str(uuid4())):
            self.assertRaisesRegex(RuntimeError, "queue run blank", sender.run, "prepare-adapter-sender", self.directory)
        for setting in ("ADAPTER_SCRIPT", "ADAPTER_SERVER"):
            with patch.dict(os.environ), patch.object(sender, setting, "wrong"):
                self.assertRaises(RuntimeError, sender.run, "prepare-adapter-sender", self.directory)
        self.submit.assert_not_called()
        self.assertFalse(self.commands or self.requests)

    def test_adapter_rejects_repeat_and_cross_mode_transitions(self):
        self.setup_refresh()
        self.use_adapter(self.data)
        for operation in ("prepare-adapter-sender", "retire-trial-sender", "prepare-queue-sender"):
            with patch.dict(os.environ):
                self.assertRaisesRegex(RuntimeError, "Unexpected WAHA", sender.run, operation, self.directory)
        self.submit.assert_not_called()
        self.assertFalse(self.commands or self.requests)

    def use_consent(self, item, run):
        server, supervisor = item["properties"]["template"]["containers"]
        server["image"] = sender.QUEUE_SERVER
        mode, = [e for e in server["env"] if e["name"].endswith("__ChooseDestination")]
        mode.update(name="Intelliman__SenderSignIn__QueueTrialRunId", value=run)
        supervisor["args"][1] = "consent"
        supervisor["env"].append({"name": "INTELLIMAN_QUEUE_RUN", "value": run})

    def test_preparation_patches_only_idle_observer_containers_with_a_fresh_run(self):
        self.setup_refresh()
        self.data["properties"]["template"]["containers"][1]["args"][1] = "script"
        observed = []

        def submit(args, **kwargs):
            body = json.loads(Path(args[args.index("--body")+1][1:]).read_text())
            supervisor = body["properties"]["template"]["containers"][1]
            run = sender.consent_run(supervisor)
            observed.append(run)
            self.data = app()
            self.use_consent(self.data, run)
            self.assertEqual(body, {"properties": {"template": {
                "containers": self.data["properties"]["template"]["containers"]}}})
            return subprocess.CompletedProcess(args, 0)

        self.submit.side_effect = submit
        with redirect_stdout(StringIO()) as out:
            sender.run("prepare-queue-sender", self.directory)
        self.submit.assert_called_once()
        self.assertIn(observed[0], out.getvalue())
        self.assertEqual(self.requests[-4:], ["/operator/whatsapp/sender/" + action
                         for action in ("preview", "authorize", "deliver")] + ["/operator/login"])
        self.assertFalse(self.commands)

    def test_retirement_removes_both_run_settings_and_restores_observer(self):
        self.setup_refresh()
        os.environ["QUEUE_RUN"] = str(uuid4())
        self.use_consent(self.data, os.environ["QUEUE_RUN"])

        def submit(args, **kwargs):
            body = json.loads(Path(args[args.index("--body")+1][1:]).read_text())
            self.data = app()
            self.assertEqual(body, {"properties": {"template": {
                "containers": self.data["properties"]["template"]["containers"]}}})
            return subprocess.CompletedProcess(args, 0)

        self.submit.side_effect = submit
        sender.run("retire-queue-sender", self.directory)
        self.submit.assert_called_once()
        self.assertNotIn("/operator/whatsapp/sender/authorize", self.requests)
        self.assertFalse(self.commands)

    def test_approval_replica_inspection_recovers_only_public_run_without_wake(self):
        self.setup_refresh()
        run = str(uuid4())
        self.use_consent(self.data, run)
        with redirect_stdout(StringIO()) as output:
            activation.run("inspect-sender-replicas", "", None)
        self.assertIn("Public TEST queue run — " + run, output.getvalue())
        self.assertFalse(self.requests or self.commands)
        with patch.dict(os.environ):
            self.assertRaisesRegex(RuntimeError, "Unexpected WAHA", sender.run, "check-sender", self.directory)
        self.assertFalse(self.requests)
        with patch.dict(os.environ, QUEUE_RUN=run):
            sender.run("check-queue-sender", self.directory)
        self.assertEqual(self.requests[-1], "/operator/login")
        self.submit.assert_not_called()

    def test_preparation_refuses_the_deployed_two_post_trial(self):
        self.setup_refresh()
        self.use_trial(self.data)
        self.assertRaisesRegex(RuntimeError, "Unexpected WAHA", sender.run, "prepare-queue-sender", self.directory)
        self.submit.assert_not_called()
        self.assertFalse(self.requests)

    def test_approval_never_accepts_an_active_or_different_run_for_retirement(self):
        for count in (0, 1):
            with self.subTest(count=count), patch.dict(os.environ):
                self.data = app()
                self.setup_refresh(count)
                run = str(uuid4())
                self.use_consent(self.data, run)
                os.environ["QUEUE_RUN"] = run if count else str(uuid4())
                error = "Sender is active" if count else "active TEST queue run differs"
                self.assertRaisesRegex(RuntimeError, error, sender.run, "retire-queue-sender", self.directory)
                self.submit.assert_not_called()
        self.assertFalse(self.requests)

    def test_queue_arguments_cannot_select_a_new_permit_or_omit_its_id(self):
        for operation, run in [("prepare-queue-sender", str(uuid4())), ("retire-queue-sender", ""),
                               ("check-queue-sender", "AAAAAAAA-AAAA-4AAA-8AAA-AAAAAAAAAAAA"), ("check-queue-sender", "bad"),
                               ("trial-sender", str(uuid4()))]:
            with patch.dict(os.environ, QUEUE_RUN=run):
                self.assertRaises(RuntimeError, sender.run, operation, self.directory)
        host.checked_scope.assert_not_called()

    def test_approval_requires_matching_run_image_and_private_settings(self):
        self.setup_refresh()
        run = str(uuid4())
        for change in [lambda app, side: side["env"][1].update(value=str(uuid4())),
                       lambda app, side: side["env"][1].update(secretRef="observer"),
                       lambda app, side: app.update(image=sender.TRIAL_SERVER),
                       lambda app, side: side["env"].append({"name": "other"}),
                       lambda app, side: app["env"].append({"name": "Intelliman__DirectProbe__RunId", "value": run})]:
            self.data = app()
            self.use_consent(self.data, run)
            change(*self.data["properties"]["template"]["containers"])
            with patch.dict(os.environ, QUEUE_RUN=run):
                self.assertRaises(RuntimeError, sender.run, "check-queue-sender", self.directory)
        self.submit.assert_not_called()
        self.assertFalse(self.requests)

    def test_approval_rejects_anonymous_authorization_or_enabled_delivery(self):
        self.setup_refresh()
        run = str(uuid4())
        self.use_consent(self.data, run)
        for route, status in [("authorize", 200), ("deliver", 403), ("groups", 403)]:
            def route_change(domain, path, *, post=False):
                if path.endswith("/"+route):
                    return status, {"Cache-Control": "no-store"}, b""
                return self.get(domain, path, post=post)

            with patch.object(sender, "get", side_effect=route_change), patch.dict(os.environ, QUEUE_RUN=run):
                self.assertRaisesRegex(RuntimeError, "anonymous", sender.run, "check-queue-sender", self.directory)
        self.submit.assert_not_called()

    def test_refresh_refuses_live_replica(self):
        self.setup_refresh(count=1)
        with self.assertRaisesRegex(RuntimeError, "Sender is active"):
            sender.run("refresh-sender", self.directory)
        self.submit.assert_not_called()
        self.assertFalse(self.commands or self.requests)

    def test_inspection_recognizes_pairing_revision_without_updating_it(self):
        self.setup_refresh()
        with redirect_stdout(StringIO()) as output:
            activation.run("inspect-sender-replicas", "", None)
        self.assertIn("TEST supervisor — pairing revision.", output.getvalue())
        self.submit.assert_not_called()
        self.assertFalse(self.requests or self.commands)

    def test_check_accepts_prior_pinned_script_but_does_not_allow_it_as_upgrade_result(self):
        self.setup_refresh()
        sender.run("check-sender", self.directory)
        self.assertEqual(self.requests[-1], "/operator/login")
        self.submit.assert_not_called()
        with self.assertRaisesRegex(RuntimeError, "Unexpected WAHA"):
            sender.check_app(self.data, SCOPE, DOMAIN, IDENTITY)

    def test_refresh_refuses_unknown_or_already_updated_supervisor(self):
        self.setup_refresh()
        for script in ("different", "script"):
            self.data["properties"]["template"]["containers"][1]["args"][1] = script
            with patch.dict(os.environ):
                self.assertRaisesRegex(RuntimeError, "Unexpected WAHA", sender.run, "refresh-sender", self.directory)
        self.submit.assert_not_called()

    def test_refresh_refuses_mismatched_export(self):
        self.setup_refresh()
        with patch.object(sender, "SCRIPT", "wrong"):
            self.assertRaisesRegex(RuntimeError, "exported supervisor", sender.run, "refresh-sender", self.directory)
        self.submit.assert_not_called()

    def test_refresh_does_not_repeat_uncertain_write(self):
        self.setup_refresh()
        self.submit.side_effect = subprocess.TimeoutExpired("secret", 120)
        with self.assertRaisesRegex(RuntimeError, "Uncertain sender update") as error:
            sender.run("refresh-sender", self.directory)
        self.assertNotIn("secret", str(error.exception))
        self.submit.assert_called_once()
        self.assertFalse(self.commands or self.requests)

    def test_refresh_requires_new_ready_revision(self):
        self.setup_refresh()
        self.submit.side_effect = [subprocess.CompletedProcess([], 0)]
        self.assertRaisesRegex(RuntimeError, "not confirmed", sender.run, "refresh-sender", self.directory)
        self.submit.assert_called_once()
        self.assertFalse(self.commands or self.requests)

    def inspect(self, count, *, change=None, paged=False):
        # Use the real routing, host checks and inventory parser with ARM replies only.
        path = SCOPE + sender.RESOURCE + "/revisions"
        name = sender.APP + "--test"
        props = self.data["properties"]
        props.update(runningStatus="Running", latestRevisionName=name, latestReadyRevisionName=name)
        revision = {"name": name, "id": path+"/"+name, "properties": {"active": True, "replicas": count}}
        replicas = path + "/" + name + "/replicas"
        replica = {"name": name+"-private", "id": replicas+"/"+name+"-private"}
        first = {"value": [revision]}
        inventory = {"value": [replica] if count else []}
        last = json.loads(json.dumps(first))
        if change:
            change(props, first, inventory, last)
        url = "https://management.azure.com" + path + "?api-version=" + host.APP_VERSION
        target = "https://management.azure.com" + replicas + "?api-version=" + host.APP_VERSION
        replies = [first, inventory, last]
        expected = [url, target, url]
        if paged:
            more = url + "&pageSize=1&skipToken=private%2Fcursor%3D"
            old = sender.APP + "--old"
            page = {"value": [{"name": old, "id": path + "/" + old,
                               "properties": {"active": False, "replicas": 0}}], "nextLink": more}
            # Put the active revision on page two of both snapshots.
            replies = [page, first, inventory, page, last]
            expected = [url, more, target, url, more]
        calls = []

        def rest(*args):
            self.assertEqual(args[:4], ("rest", "--method", "get", "--url"))
            calls.append(args[4])
            return replies[len(calls)-1]

        with patch.object(host, "az", side_effect=rest), redirect_stdout(StringIO()) as out:
            activation.run("inspect-sender-replicas", "", None)
        self.assertEqual(calls, expected)
        self.assertIn("Observed TEST sender replicas — "+str(count), out.getvalue())
        for value in (name, "private", DOMAIN, IDENTITY, CLIENT, TENANT):
            self.assertNotIn(value, out.getvalue())
        self.assertFalse(self.requests or self.commands or self.inputs)

    def test_replica_inspection_uses_management_only(self):
        with patch.dict(os.environ, {"EXPECTED_TENANT": TENANT}, clear=True):
            self.inspect(0)
            self.inspect(1)

    def test_sender_checks_every_page_before_and_after_the_replica_read(self):
        with patch.dict(os.environ, {"EXPECTED_TENANT": TENANT}, clear=True):
            self.inspect(0, paged=True)
            self.inspect(1, paged=True)

    def test_later_revision_page_cannot_hide_drift_or_a_draining_replica(self):
        with patch.dict(os.environ, {"EXPECTED_TENANT": TENANT}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "count changed"):
                self.inspect(0, paged=True, change=lambda p, a, r, b: b["value"][0]["properties"].update(replicas=1))
            with self.assertRaisesRegex(RuntimeError, "draining sender revision"):
                self.inspect(0, paged=True, change=lambda p, a, r, b: a["value"][0]["properties"].update(
                    active=False, replicas=1))
        self.assertFalse(self.requests or self.commands or self.inputs)

    def test_preceding_active_revision_means_handoff_is_pending_not_zero(self):
        old = sender.APP + "--old"
        previous = {"name": old, "id": SCOPE + sender.RESOURCE + "/revisions/" + old,
                    "properties": {"active": True, "replicas": 0}}
        with patch.dict(os.environ, {"EXPECTED_TENANT": TENANT}, clear=True):
            with self.assertRaisesRegex(sender.SenderScalePending, "only the ready"):
                self.inspect(0, change=lambda p, a, r, b: a["value"].append(previous))
        self.assertFalse(self.requests or self.commands or self.inputs)

    def test_replica_inventory_can_be_one_read_behind_during_scale_down(self):
        with patch.dict(os.environ, {"EXPECTED_TENANT": TENANT}, clear=True):
            with self.assertRaisesRegex(sender.SenderScalePending, "inventory and revision disagree"):
                self.inspect(1, change=lambda p, a, r, b: r["value"].clear())
            with self.assertRaisesRegex(sender.SenderScalePending, "count changed"):
                self.inspect(0, change=lambda p, a, r, b: b["value"][0]["properties"].update(replicas=1))
            with self.assertRaisesRegex(RuntimeError, "Unexpected TEST sender replica inventory") as wrong:
                self.inspect(1, change=lambda p, a, r, b: r["value"][0].update(id="unexpected"))
            self.assertNotIsInstance(wrong.exception, sender.SenderScalePending)
        self.assertFalse(self.requests or self.commands or self.inputs)

    def test_replica_inspection_rejects_trial_and_configuration_drift(self):
        with self.assertRaises(RuntimeError):
            activation.run("inspect-sender-replicas", host.PROBE, None)
        self.data["properties"]["template"]["containers"][1]["image"] = "different"
        self.assertRaises(RuntimeError, self.inspect, 0)
        self.assertFalse(self.requests or self.commands)

    def test_replica_inspection_does_not_confuse_stopped_or_ambiguous_with_zero(self):
        for change in [
            lambda p, a, r, b: p.update(runningStatus="Stopped"),
            lambda p, a, r, b: p.update(runningStatus="Progressing"),
            lambda p, a, r, b: a.update(nextLink="more"),
            lambda p, a, r, b: r.update(nextLink="more"),
            lambda p, a, r, b: a["value"].append(a["value"][0]),
            lambda p, a, r, b: b["value"].append({"properties": {"active": False, "replicas": 1}}),
            lambda p, a, r, b: a["value"][0].update(id="other"),
            lambda p, a, r, b: a["value"][0]["properties"].update(active=False),
            lambda p, a, r, b: a["value"][0]["properties"].update(active=None),
            lambda p, a, r, b: b["value"][0]["properties"].update(replicas=1),
            lambda p, a, r, b: b["value"][0].update(name="other"),
            lambda p, a, r, b: r["value"].append({"name": "unexpected"})
        ]:
            with self.subTest(change=change):
                self.assertRaises(RuntimeError, self.inspect, 0, change=change)
        self.assertFalse(self.requests or self.commands)

    def test_replica_inspection_rejects_invalid_count_or_unrelated_replica(self):
        for count in (False, True, -1, 2, "0", None):
            with self.subTest(count=count):
                self.assertRaises(RuntimeError, self.inspect, count)
        self.assertRaises(RuntimeError, self.inspect, 1, change=lambda p, a, r, b: r["value"][0].update(id="other"))
        self.assertRaises(RuntimeError, self.inspect, 1, change=lambda p, a, r, b: r["value"].clear())
        self.assertFalse(self.requests or self.commands)

    def test_fail_closed_for_rerun_or_wrong_operation(self):
        for operation in ["provision", "run-guard", "send"]:
            self.assertRaises(RuntimeError, sender.run, operation, self.directory)
        os.environ["ATTEMPT"] = "2"
        self.assertRaises(RuntimeError, sender.run, "provision-sender", self.directory)
        self.assertFalse(self.commands)

    def test_reject_reused_deployment_app(self):
        os.environ["WEB_CLIENT"] = DEPLOYER
        self.assertRaises(RuntimeError, sender.run, "provision-sender", self.directory)
        self.assertFalse(self.commands)

    def test_reject_template_tampering(self):
        (self.directory/"intelliman-sender.json").write_bytes(b"modified")
        self.assertRaises(RuntimeError, sender.run, "provision-sender", self.directory)
        self.assertFalse(self.commands)

    def test_reject_racing_deployment(self):
        self.collision = True
        self.assertRaises(RuntimeError, sender.run, "provision-sender", self.directory)
        self.assertEqual(self.commands, ["validate"])
        self.assertFalse(self.path.exists())

    def test_refuse_existing_mount_or_storage(self):
        self.mounts.append({"id": SCOPE+sender.MOUNT})
        self.assertRaises(RuntimeError, sender.vacant, SCOPE)
        self.mounts.clear()
        self.occupied.add((SCOPE+sender.FILES).lower())
        self.assertRaises(RuntimeError, sender.vacant, SCOPE)

    def test_fail_closed_on_public_blob_access(self):
        self.files["properties"]["allowBlobPublicAccess"] = True
        self.assertRaises(RuntimeError, sender.run, "check-sender", self.directory)
        self.assertFalse(self.requests)

    def test_reject_drift(self):
        for alter in (
            lambda config, layout: config["ingress"].update(allowInsecure=True),
            lambda config, layout: config["ingress"].update(targetPort=3000),
            lambda config, layout: config["ingress"].update(additionalPortMappings=[{}]),
            lambda config, layout: config.update(dapr={"enabled": True}),
            lambda config, layout: layout["scale"].update(maxReplicas=2),
            lambda config, layout: layout["containers"][1].update(args=["--eval", "changed"]),
            lambda config, layout: layout["containers"][0].update(volumeMounts=[{}]),
            lambda config, layout: layout["containers"][0]["env"].append({"name": "OTHER", "value": "true"}),
            lambda config, layout: next(item for item in layout["containers"][0]["env"]
                                        if item["name"].endswith("__ChooseDestination")).update(value="false"),
            lambda config, layout: layout["volumes"][0].update(storageName="synthetic"),
        ):
            data = app()
            alter(data["properties"]["configuration"], data["properties"]["template"])
            self.assertRaises(RuntimeError, sender.check_app, data, SCOPE, DOMAIN, IDENTITY)

    def test_reject_anonymous_disclosure_or_cached_denial(self):
        for response in [(403, {}, b""), (403, {"Cache-Control": "no-store"}, b"private"), (200, {}, b"")]:
            self.denial = response
            self.assertRaises(RuntimeError, sender.check_https, DOMAIN, TENANT, CLIENT)

    def test_reject_changed_redirect_or_pkce(self):
        for key, value in [("redirect_uri", "https://other.example"), ("client_id", DEPLOYER),
                           ("code_challenge_method", "plain"), ("nonce", "")]:
            with patch.dict(self.redirect, {key: value}):
                self.assertRaises(RuntimeError, sender.check_https, DOMAIN, TENANT, CLIENT)
