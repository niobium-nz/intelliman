"""Offline IM-102 policy and HTTPS checks. No login, deployment, vendor or group access."""
from contextlib import redirect_stdout
import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlencode
from uuid import uuid4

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
        install(patch.dict(os.environ, EXPECTED_TENANT=TENANT, SELECTED_OPERATOR=HUMAN, DEPLOYMENT_CLIENT=DEPLOYER,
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

    def get(self, domain, path):
        self.assertEqual(domain, DOMAIN)
        self.requests.append(path)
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
