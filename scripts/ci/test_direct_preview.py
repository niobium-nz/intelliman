"""IM-111. Validate private inputs and a synthetic deployment preview without contacting Azure."""
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import azure_direct_preview as preview
import check_worker_parameters as bindings
import test_azure_sender as sender_fixture


IMAGE = json.loads(Path(__file__).with_name("direct-release.json").read_bytes())["image"]


def fixture():
    return dict(mode="worker", configurationVersion="config.v1", serverDigest="a" * 64,
                destinationAliases=["north", "south-2"],
                destinationGroups={"north": "123@g.us", "south-2": "123-456@g.us"},
                guardKey="b" * 64, operatorKey="synthetic-operator-" * 2)


def encode(values):
    return json.dumps({k: {"value": v} for k, v in values.items()}).encode()


class BindingTests(unittest.TestCase):
    def setUp(self):
        self.expected = dict(mode="worker", image="docker.io/niobiumnz/intelliman@sha256:" + "a" * 64,
                             version="config.v1")

    def test_private_input_matches_both_release_and_configuration(self):
        for mode in ("worker", "operator", "standby"):
            data = bindings.read(io.BytesIO(encode(dict(fixture(), mode=mode))))
            bindings.check(data, **dict(self.expected, mode=mode))

    def test_release_and_mode_mismatch(self):
        for change in (dict(version="config.v2"), dict(mode="operator"),
                       dict(image=self.expected["image"].replace("niobiumnz", "another")),
                       dict(image=self.expected["image"] + "0")):
            with self.assertRaises(ValueError):
                bindings.check(fixture(), **dict(self.expected, **change))

    def test_ambiguous_or_invalid_environment_keys(self):
        for key in ("North", "north", "south_", "so__uth", "alias:extra", "", "x" * 129, "so/uth"):
            data = dict(fixture(), destinationAliases=["north", key],
                        destinationGroups={"north": "1@g.us", key: "2@g.us"})
            with self.assertRaises(ValueError):
                bindings.check(data, **self.expected)

    def test_keys_targets_and_sensitive_fields(self):
        for change in (dict(extra=1), dict(guardKey="0" * 62), dict(operatorKey="b" * 64),
                       dict(operatorKey="a" * 40 + "\n"), dict(destinationAliases=[]),
                       dict(destinationGroups={"north": "123@g.us"}),
                       dict(destinationGroups={"north": "1@g.us", "south-2": "1@g.us"}),
                       dict(destinationGroups={"north": "1@g.us", "south-2": "2@private"})):
            with self.assertRaises(ValueError):
                bindings.check(dict(fixture(), **change), **self.expected)

    def test_reject_duplicate_oversized_or_malformed_parameters(self):
        for raw in (b'{"x":0,"x":1}', b"\xff", b" " * 65537, json.dumps(fixture()).encode(),
                    encode(fixture()).replace(b'"value"', b'"reference"', 1),
                    encode(fixture()).replace(b'"123@g.us"', b'"123@g.us","north":"765@g.us"')):
            with self.assertRaises(ValueError):
                bindings.read(io.BytesIO(raw))

    def test_command_never_prints_private_values(self):
        for data, code in [(fixture(), 0), (dict(fixture(), operatorKey="bad"), 1)]:
            p = subprocess.run([sys.executable, "-I", "-B", bindings.__file__, "worker",
                                self.expected["image"], self.expected["version"]],
                               input=encode(data), capture_output=True, timeout=10)
            self.assertEqual(p.returncode, code)
            for marker in (b"north", b"@g.us", b"synthetic-operator", b"b" * 40, b"Traceback"):
                self.assertNotIn(marker, p.stdout + p.stderr)


class PreviewFixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.model = self.root / "intelliman-direct.json"
        self.model.write_bytes(b'{"variables":{"vendor":"pinned","script":"guard"}}')
        self.scope = sender_fixture.SCOPE
        self.app = self.scope + preview.APP + "/revisions"
        self.queue = dict(properties=dict(status="Active", messageCount=0, lockDuration="PT1M", maxDeliveryCount=10,
                                         countDetails=dict(activeMessageCount=0, deadLetterMessageCount=0,
                                                           scheduledMessageCount=0)))
        self.revision = dict(id=self.app + "/ready", name="ready", properties=dict(active=True, replicas=0))
        self.changes = [dict(resourceId=self.scope + path, changeType="Modify")
                        for path in (preview.APP, preview.COMPONENT)]
        self.current = sender_fixture.app()
        self.mount = dict(accountName=preview.sender.ACCOUNT, shareName="sender", accessMode="ReadWrite")
        self.resources = {
            self.scope + preview.QUEUE: self.queue,
            self.scope + preview.APP: self.current,
            self.scope + preview.sender.FILES: dict(location=preview.host.REGION, sku=dict(name="Standard_LRS"),
                tags=dict(purpose=preview.sender.PURPOSE), properties=dict(provisioningState="Succeeded",
                allowSharedKeyAccess=True, allowBlobPublicAccess=False, supportsHttpsTrafficOnly=True,
                minimumTlsVersion="TLS1_2")),
            self.scope + preview.sender.SHARE: dict(properties=dict(shareQuota=1, enabledProtocols="SMB")),
            self.scope + preview.sender.MOUNT: dict(properties=dict(azureFile=self.mount)),
        }
        self.calls = []
        self.files = []
        self.result = dict(properties=dict(provisioningState="Succeeded"))
        self.preview = dict(status="Succeeded", changes=self.changes)
        digest = hashlib.sha256(self.model.read_bytes()).hexdigest()
        for p in (patch.dict(os.environ, OPERATION="validate-direct", QUEUE_RUN="", CHECKED_IMAGE=""),
                  patch.object(preview, "TEMPLATE", ("direct", digest)),
                  patch.object(preview.host, "checked_scope", return_value=self.scope),
                  patch.object(preview.host, "verify"),
                  patch.object(preview.azure_state, "inventory", return_value=(set(), True)),
                  patch.object(preview.host, "read_resource", side_effect=lambda name, version: self.resources[name]),
                  patch.object(preview.host, "get_list", side_effect=self.inventory),
                  patch.object(preview.host, "az", side_effect=self.cli)):
            p.start()
            self.addCleanup(p.stop)

    def inventory(self, name):
        if name == self.app:
            return [self.revision]
        self.assertEqual(name, self.revision["id"] + "/replicas")
        return []

    def cli(self, *args):
        self.assertEqual(args[:2], ("deployment", "group"))
        self.assertIn(args[2], ("validate", "what-if"))
        params = args[args.index("--parameters") + 1]
        self.assertTrue(params.startswith("@"))
        private = Path(params[1:])
        self.files.append(private)
        with private.open("rb") as f:
            values = bindings.read(f)
        if os.environ["OPERATION"] in ("inspect-release", "detach-resolver"):
            self.assertEqual(values["serverDigest"], IMAGE.split(":")[-1])
            if args[2] == "what-if":
                self.proposed(values["mode"])
        else:
            self.assertEqual(values["serverDigest"], "0" * 64)
        self.assertNotIn(values["guardKey"], str(args))
        self.calls.append((args[2], values["mode"]))
        return self.result if args[2] == "validate" else self.preview

    def proposed(self, mode):
        worker = mode == "worker"
        identity = self.scope + preview.sender.IDENTITY
        client = f"[reference('{identity}', '2024-11-30').clientId]"
        storage = f"[reference('{self.scope}{preview.host.STORAGE}', '2024-01-01').primaryEndpoints.blob]"
        server = dict(name="dispatcher", image=IMAGE, resources=dict(cpu=0.5, memory="1Gi"), env=[
            dict(name="Intelliman__WhatsApp__Runtime__Enabled", value=str(mode != "standby")),
            dict(name="Intelliman__Dispatch__Enabled", value=str(worker)),
            dict(name="AZURE_CLIENT_ID", value=client),
            dict(name="Intelliman__Environment", value="TEST"),
            dict(name="Intelliman__Role", value="Dispatcher"),
            dict(name="Intelliman__Direct__Enabled", value="true"),
            dict(name="Intelliman__ConfigurationVersion", value="synthetic-check"),
            dict(name="Intelliman__Storage__Media", value=storage),
            dict(name="Intelliman__WhatsApp__AccountAlias", value="sender"),
            dict(name="Intelliman__Dapr__PubSubName", value="intelliman-sender-test-bus"),
            dict(name="Intelliman__Dapr__PublisherAppId", value="intelliman-edge-test"),
            dict(name="Intelliman__Dapr__PublisherComponent", value="intelliman-edge-queues"),
            dict(name="WHATSAPP_SENDER_GUARD_KEY", secretRef="guard-key"),
            dict(name="WHATSAPP_SENDER_OPERATOR_KEY", secretRef="operator-key"),
            dict(name="Intelliman__Destinations__dryrun__GroupId", secretRef="destination-0")])
        vendor = dict(name="supervisor", image="pinned", command=["/usr/local/bin/node"], args=["--eval", "guard"],
                      resources=dict(cpu=1, memory="2Gi"),
                      env=[dict(name="INTELLIMAN_SENDER_MODE", value="worker" if worker else "operator"),
                           dict(name="WHATSAPP_SENDER_GUARD_KEY", secretRef="guard-key")],
                      volumeMounts=[dict(volumeName="sender", mountPath="/mnt/sender")])
        rule = dict(name="queue", custom=dict(type="azure-servicebus", identity=identity, metadata=dict(
            namespace="intelliman-sb-test", queueName="dispatchpostcommand", messageCount="1")))
        config = dict(activeRevisionsMode="Single", ingress=dict(external=False),
                      secrets=[dict(name=n) for n in ("guard-key", "operator-key", "destination-0")],
                      dapr=dict(enabled=True, appId="intelliman-sender-test", appPort=8080,
                                appProtocol="http") if worker else None)
        scale = dict(minReplicas=int(mode == "operator"), maxReplicas=1, rules=[rule] if worker else [])
        props = dict(configuration=config, environmentId=self.scope + preview.host.ENVIRONMENT,
                     workloadProfileName="Consumption", template=dict(containers=[vendor, server], scale=scale,
                     volumes=[dict(name="sender", storageType="AzureFile", storageName="im102-sender")]))
        self.changes[0]["after"] = dict(properties=props,
                                         identity=dict(type="UserAssigned", userAssignedIdentities={identity: {}}))
        metadata = {"namespaceName": "intelliman-sb-test.servicebus.windows.net", "azureClientId": client,
                    "disableEntityManagement": "true", "maxActiveMessages": "1", "maxConcurrentHandlers": "1",
                    "lockRenewalInSec": "20", "handlerTimeoutInSec": "60"}
        self.changes[1]["after"] = dict(properties=dict(componentType="pubsub.azure.servicebus.queues",
            version="v1", scopes=["intelliman-sender-test"], ignoreErrors=False,
            metadata=[dict(name=k, value=v) for k, v in metadata.items()]))
        return config, scale, server, vendor


class PreviewTests(PreviewFixture):
    def test_inspection_requires_exact_checked_image_and_no_queue_input(self):
        for operation, image, run in (("inspect-release", "", ""), ("inspect-release", IMAGE + "f", ""),
                                      ("inspect-release", IMAGE, "trial"), ("validate-direct", IMAGE, ""),
                                      ("detach-resolver", IMAGE + "f", ""), ("detach-resolver", IMAGE, "trial")):
            with patch.dict(os.environ, OPERATION=operation, CHECKED_IMAGE=image, QUEUE_RUN=run):
                with self.assertRaises(RuntimeError):
                    preview.run(self.root)
        preview.host.checked_scope.assert_not_called()

    def test_publication_supplies_digest_for_all_three_previews(self):
        with patch.dict(os.environ, OPERATION="inspect-release", CHECKED_IMAGE=IMAGE):
            preview.run(self.root)
        self.assertEqual(self.calls, [("validate", "standby"), ("what-if", "standby"),
                                      ("validate", "operator"), ("what-if", "operator"),
                                      ("validate", "worker"), ("what-if", "worker")])
        self.assertTrue(all(not f.exists() for f in self.files))

    def test_detachment_requires_the_same_three_release_plans(self):
        with patch.dict(os.environ, OPERATION="detach-resolver", CHECKED_IMAGE=IMAGE):
            preview.run(self.root)
        self.assertEqual(self.calls, [(operation, mode) for mode in ("standby", "operator", "worker")
                                      for operation in ("validate", "what-if")])

    def test_reject_unexpected_images_ingress_and_activation(self):
        for mode in ("worker", "standby", "operator"):
            config, scale, server, vendor = self.proposed(mode)
            changes = [
                (server, "image", IMAGE + "0"),
                (vendor, "image", "wrong"),
                (vendor["env"][0], "value", "operator" if mode == "worker" else "worker"),
                (vendor["volumeMounts"][0], "mountPath", "/app/.sessions"),
                (server, "volumeMounts", vendor["volumeMounts"]),
                (config, "ingress", {"external": True}),
                (config, "ingress", {"external": False, "targetPort": 80}),
                (config, "dapr", {"enabled": mode != "worker"}),
                (scale, "minReplicas", int(mode != "operator")),
                (scale, "maxReplicas", True),
                (server["env"][1], "value", str(mode != "worker")),
                (server["env"][0], "value", str(mode == "standby")),
                (scale, "rules", [] if mode == "worker" else [{}]),
            ]
            for target, key, value in changes:
                with self.subTest(mode=mode, field=key), patch.dict(target, {key: value}):
                    with self.assertRaises((RuntimeError, ValueError)):
                        preview.inspect_release(self.preview, self.scope, mode, IMAGE, "pinned", "guard")
        _, scale, _, _ = self.proposed("worker")
        scale["rules"][0]["custom"]["metadata"]["namespace"] = "foreign"
        with self.assertRaises(RuntimeError):
            preview.inspect_release(self.preview, self.scope, "worker", IMAGE, "pinned", "guard")

    def test_release_rejects_other_identity_or_dapr_scope(self):
        config, scale, server, _ = self.proposed("worker")
        app = self.changes[0]["after"]
        component = self.changes[1]["after"]["properties"]
        changes = [
            (app["identity"], "type", "SystemAssigned"),
            (app["identity"], "userAssignedIdentities", {"another": {}}),
            (app["properties"], "environmentId", "another"),
            (app["properties"], "workloadProfileName", "another"),
            (config["dapr"], "appProtocol", "grpc"),
            (config["dapr"], "appPort", 3001),
            (scale["rules"][0], "http", {"metadata": {}}),
            (scale["rules"][0], "tcp", {"metadata": {}}),
            (scale["rules"][0], "azureQueue", {"queueName": "other", "queueLength": 1}),
            (config, "identitySettings", [{"identity": self.scope + preview.sender.IDENTITY, "lifecycle": "Init"}]),
            (config, "identitySettings", [{"identity": self.scope + preview.sender.IDENTITY, "lifecycle": "None"}]),
            (scale["rules"][0]["custom"], "identity", "another"),
            (scale["rules"][0]["custom"], "auth", [{"secretRef": "extra"}]),
            (component, "scopes", ["intelliman-sender-test", "other"]),
            (component["metadata"][1], "value", "unknown client"),
            (component["metadata"][2], "value", "false"),
            (server["env"][2], "value", "another client"),
        ]
        for target, key, value in changes:
            with self.subTest(field=key), patch.dict(target, {key: value}), self.assertRaises(RuntimeError):
                preview.inspect_release(self.preview, self.scope, "worker", IMAGE, "pinned", "guard")

    def test_operator_rejects_wrong_bindings_or_changed_command(self):
        config, scale, server, vendor = self.proposed("operator")
        env = {e["name"]: e for e in server["env"]}
        changes = [
            (server, "args", ["something"]),
            (vendor, "command", ["other"]),
            (vendor, "args", ["--eval", "changed"]),
            (vendor["env"][1], "secretRef", "operator-key"),
            (config, "secrets", config["secrets"][:2]),
            (config["secrets"][1], "keyVaultUrl", "other"),
            (config, "registries", [{"server": "another"}]),
            (server, "env", server["env"] + [server["env"][0]]),
            (env["Intelliman__Environment"], "value", "PROD"),
            (env["Intelliman__ConfigurationVersion"], "value", "unrelated"),
            (env["Intelliman__Storage__Media"], "value", "other"),
            (env["Intelliman__Dapr__PublisherAppId"], "value", "intelliman-edge-prod"),
            (env["Intelliman__Destinations__dryrun__GroupId"], "secretRef", "guard-key"),
            (env["WHATSAPP_SENDER_OPERATOR_KEY"], "value", "inline"),
            (config, "dapr", {"enabled": 0}),
            (config, "dapr", []),
            (scale, "rules", [{"custom": {}}]),
        ]
        for target, key, value in changes:
            with self.subTest(field=key), patch.dict(target, {key: value}), self.assertRaises(RuntimeError):
                preview.inspect_release(self.preview, self.scope, "operator", IMAGE, "pinned", "guard")

    def test_operator_plan_drift_prevents_worker_preview(self):
        original = self.proposed

        def drift(mode):
            _, scale, _, _ = original(mode)
            if mode == "operator":
                scale["minReplicas"] = 0

        with patch.dict(os.environ, OPERATION="inspect-release", CHECKED_IMAGE=IMAGE), \
                patch.object(self, "proposed", side_effect=drift), self.assertRaises(RuntimeError):
            preview.run(self.root)
        self.assertEqual(self.calls[-1], ("what-if", "operator"))
        self.assertTrue(all(not f.exists() for f in self.files))

    def test_live_share_and_active_revision_must_match_before_preview(self):
        props = self.current["properties"]
        volume, = props["template"]["volumes"]
        for target, key, value in ((self.mount, "accountName", "another"), (self.mount, "shareName", "wrong"),
                                   (self.mount, "accessMode", "ReadOnly"), (props, "environmentId", "foreign"),
                                   (props, "latestReadyRevisionName", "previous"), (volume, "storageName", "other")):
            with self.subTest(field=key), patch.dict(target, {key: value}), self.assertRaises(RuntimeError):
                preview.run(self.root)
        self.assertEqual(self.calls, [])

    def test_cannot_change_or_create_mount(self):
        for kind in ("Modify", "Create", "Delete"):
            change = dict(resourceId=self.scope + preview.sender.MOUNT, changeType=kind)
            with self.assertRaises(RuntimeError):
                preview.inspect_changes(dict(self.preview, changes=self.changes + [change]), self.scope)
        self.proposed("worker")
        self.changes[0]["after"]["properties"]["template"]["volumes"][0]["storageName"] = "other"
        with self.assertRaises(RuntimeError):
            preview.inspect_release(self.preview, self.scope, "worker", IMAGE, "pinned", "guard")

    def test_only_three_validations_and_one_worker_preview(self):
        preview.run(self.root)
        self.assertEqual(self.calls, [("validate", "standby"), ("validate", "operator"),
                                      ("validate", "worker"), ("what-if", "worker")])
        self.assertTrue(all(not f.exists() for f in self.files))

    def test_no_foreign_operation_queue_input_or_wrong_template(self):
        for env in (dict(OPERATION="provision-direct"), dict(QUEUE_RUN="trial")):
            with patch.dict(os.environ, **env), self.assertRaises(RuntimeError):
                preview.run(self.root)
        self.model.write_bytes(b"changed")
        with self.assertRaises(RuntimeError):
            preview.run(self.root)
        preview.host.checked_scope.assert_not_called()
        self.assertEqual(self.calls, [])

    def test_table_queue_and_sender_preconditions(self):
        preview.azure_state.inventory.return_value = (set(), False)
        with self.assertRaises(RuntimeError):
            preview.run(self.root)
        preview.azure_state.inventory.return_value = (set(), True)
        self.queue["properties"]["countDetails"]["scheduledMessageCount"] = 1
        with self.assertRaises(RuntimeError):
            preview.run(self.root)
        self.queue["properties"]["countDetails"]["scheduledMessageCount"] = 0
        self.revision["properties"]["replicas"] = 1
        with self.assertRaises(RuntimeError):
            preview.run(self.root)
        self.assertEqual(self.calls, [])

    def test_reject_new_revision_and_unknown_replicas(self):
        changed = dict(self.revision, name="new", id=self.app + "/new")
        preview.host.get_list.side_effect = [[self.revision], [], [changed], []]
        with self.assertRaisesRegex(RuntimeError, "changed"):
            preview.run(self.root)
        preview.host.get_list.side_effect = [[self.revision], [{}]]
        with self.assertRaisesRegex(RuntimeError, "inventory"):
            preview.run(self.root)

    def test_rejected_validation_stops_and_cleans_temporary_file(self):
        self.result = dict(error=dict(code="example"))
        with self.assertRaises(RuntimeError):
            preview.run(self.root)
        self.assertEqual(self.calls, [("validate", "standby")])
        self.assertFalse(self.files[0].exists())

    def test_preview_rejects_unexpected_changes_and_errors(self):
        for other in [dict(resourceId=self.scope + "other", changeType="Create"), self.changes[0]]:
            with self.assertRaises(RuntimeError):
                preview.inspect_changes(dict(self.preview, changes=self.changes + [other]), self.scope)
        for key in ("Delete", "Unsupported", "NoChange", "Ignore"):
            changed = copy.deepcopy(self.preview)
            changed["changes"][0]["changeType"] = key
            with self.assertRaises(RuntimeError):
                preview.inspect_changes(changed, self.scope)
        with self.assertRaises(RuntimeError):
            preview.inspect_changes(dict(self.preview, status="Failed"), self.scope)
