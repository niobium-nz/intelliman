"""Fictional ARM model/metadata tests; no credentials or native writes."""
from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

from hosted_operator_policy import VENDOR_IMAGE
from prepared_sender_standby import changed_sender, existing_keys, scoped_app, template, verify_model
from azure_prepared_sender import Native

CLIENT = "11111111-2222-3333-4444-555555555555"
SUBSCRIPTION = "12345678-abcd-1234-abcd-123456789abc"
IMAGE = "docker.io/niobiumnz/intelliman@sha256:" + "c" * 64
WORKER = "fictional verified bundle"
KEYS = {"guardKey": "a" * 64, "operatorKey": "b" * 64}
ROUTE = {"revision": "r-" + "d" * 64,
         "binding": {"accountAlias": "owner-alias", "slot": "im-" + "1" * 32,
                     "accountFingerprint": "2" * 64, "destinationGroups": {"east": "123@g.us", "west": "456@g.us"}}}


def fake(stage="TEST", role="sender"):
    short = stage.lower()
    name = f"intelliman-{role}-{short}"
    scope = f"/subscriptions/{SUBSCRIPTION}/resourceGroups/rg-intelliman-{short}/providers/"
    app_id = scope + "Microsoft.App/containerApps/" + name
    identity = scope + "Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-dispatcher-" + short + "-identity"
    binding = ROUTE["binding"]
    def values(mapping):
        return [{"name": name, "value": value} for name, value in mapping.items()]
    def secret(mapping):
        return [{"name": name, "secretRef": value} for name, value in mapping.items()]
    app = {"id": app_id, "name": name, "location": "West US 2",
           "identity": {"type": "UserAssigned", "userAssignedIdentities": {identity: {"clientId": CLIENT}}},
           "properties": {"environmentId": scope + "Microsoft.App/managedEnvironments/intelliman-aca-" + short,
                          "workloadProfileName": "Consumption", "provisioningState": "Succeeded", "runningStatus": "Stopped",
                          "configuration": {"activeRevisionsMode": "Single", "ingress": None, "dapr": {"enabled": False}},
                          "template": {"scale": {"minReplicas": 0, "maxReplicas": 1, "rules": []},
                                       "volumes": [{"name": "sender", "storageType": "AzureFile", "storageName": "onboarding-sender-" + short}],
                                       "containers": [
                                           {"name": "dispatcher", "image": IMAGE,
                                            "env": values({
                                                "Intelliman__Environment": stage, "Intelliman__Role": "Dispatcher",
                                                "Intelliman__RoutingRevision": ROUTE["revision"], "Intelliman__WhatsApp__AccountAlias": binding["accountAlias"],
                                                "Intelliman__WhatsApp__Catalog__Enabled": "true", "Intelliman__WhatsApp__Runtime__Enabled": "false",
                                                "Intelliman__Dispatch__Enabled": "false"}) + secret({
                                                "WHATSAPP_SENDER_GUARD_KEY": "guard-key", "WHATSAPP_SENDER_OPERATOR_KEY": "operator-key",
                                                "Intelliman__Destinations__east__GroupId": "destination-0",
                                                "Intelliman__Destinations__west__GroupId": "destination-1"})},
                                           {"name": "supervisor", "image": VENDOR_IMAGE, "command": ["/usr/local/bin/node"], "args": ["--eval", WORKER],
                                            "volumeMounts": [{"volumeName": "sender", "mountPath": "/mnt/sender"}],
                                            "env": values({"INTELLIMAN_SENDER_MODE": "standby"}) + secret({
                                                "WHATSAPP_SENDER_GUARD_KEY": "guard-key", "INTELLIMAN_CATALOG_SLOT": "catalog-slot",
                                                "INTELLIMAN_CATALOG_ACCOUNT_FINGERPRINT": "catalog-account-fingerprint"})}]}}}
    revisions = [{"name": name + "--fake", "id": app_id + "/revisions/" + name + "--fake",
                  "properties": {"active": True, "replicas": 0}}]
    secrets = {"guard-key": KEYS["guardKey"], "operator-key": KEYS["operatorKey"], "catalog-slot": binding["slot"],
               "catalog-account-fingerprint": binding["accountFingerprint"], "destination-0": "123@g.us", "destination-1": "456@g.us"}
    return scope, app, revisions, secrets


class StandbyTests(unittest.TestCase):
    def check(self, stage, app, revisions, secrets, *, stopped=True):
        scope = fake(stage)[0]
        return verify_model(scope, stage, app, revisions, CLIENT, ROUTE, IMAGE, WORKER, KEYS,
                            lambda names: {name: secrets[name] for name in names}, stopped=stopped)

    def test_exact_sender_both_stages_and_keys(self):
        for stage in ("TEST", "PROD"):
            _, app, rev, values = fake(stage)
            self.assertEqual("Stopped", self.check(stage, app, rev, values))
            self.assertEqual(KEYS, existing_keys(lambda names: {name: values[name] for name in names}))

    def test_cross_stage_identity_recipient_runtime_and_replica_rejected(self):
        for item in ("identity", "runtime", "mount", "dapr", "alias", "replica", "binding"):
            _, app, rev, values = fake()
            p = app["properties"]
            if item == "identity":
                app["identity"]["userAssignedIdentities"] = fake("PROD")[1]["identity"]["userAssignedIdentities"]
            elif item == "runtime":
                next(e for e in p["template"]["containers"][0]["env"] if e["name"] == "Intelliman__Dispatch__Enabled")["value"] = "true"
            elif item == "mount":
                p["template"]["volumes"][0]["storageName"] = "onboarding-sender-prod"
            elif item == "dapr":
                p["configuration"]["dapr"]["enabled"] = True
            elif item == "alias":
                p["template"]["containers"][0]["env"].append({"name": "Intelliman__Destinations__extra__GroupId", "secretRef": "destination-2"})
            elif item == "replica":
                rev[0]["properties"]["replicas"] = 1
            else:
                values["destination-0"] = "999@g.us"
            with self.subTest(item=item), self.assertRaises(ValueError):
                self.check("TEST", app, rev, values)

    def test_stopped_postcondition_and_stable_keys(self):
        _, app, rev, values = fake()
        app["properties"]["runningStatus"] = "Running"
        self.assertEqual("Running", self.check("TEST", app, rev, values, stopped=False))
        with self.assertRaises(ValueError):
            self.check("TEST", app, rev, values)
        values["operator-key"] = "x" * 64
        with self.assertRaises(ValueError):
            self.check("TEST", app, rev, values, stopped=False)

    def test_what_if_exact_sender_only(self):
        aid = fake()[1]["id"]
        preview = {"status": "Succeeded", "changes": [{"resourceId": aid, "changeType": "Modify"}]}
        self.assertEqual("Modify", changed_sender(preview, aid))
        for change in ({"resourceId": aid + "-other", "changeType": "Modify"}, {"resourceId": aid, "changeType": "Create"},
                       {"resourceId": aid, "changeType": "Modify"}):
            altered = deepcopy(preview)
            altered["changes"].append(change)
            with self.assertRaises(ValueError):
                changed_sender(altered, aid)

    def test_same_environment_templates_and_only_standby(self):
        source = (Path(__file__).resolve().parents[2] / "src/Intelliman.AppHost/CatalogWorkerProd.bicep").read_text()
        for stage in ("TEST", "PROD"):
            model = template(source, stage)
            self.assertIn("@allowed(['standby'])", model)
            self.assertIn("var consuming = false", model)
            self.assertIn("var stage = '" + stage + "'", model)
            self.assertIn("name: 'onboarding-sender-" + stage.lower() + "'", model)
            self.assertNotIn("intelliman-catalog-smoke-test", model)

    def test_native_boundary_checks_real_replica_inventory_and_both_queues(self):
        scope = fake()[0]
        native = Native(scope, "TEST", CLIENT)
        from operations_health import COUNT_FIELDS
        queue = {"properties": {"status": "Active", "messageCount": 0, "countDetails": {key: 0 for key in COUNT_FIELDS}}}
        with patch.object(native, "read_app", side_effect=lambda role: fake(role=role)[1:3]), \
             patch("azure_prepared_sender.azure.get_list", return_value=[]), \
             patch("azure_prepared_sender.azure.read_resource", return_value=queue) as read:
            native.boundary()
            self.assertEqual(2, read.call_count)
            queue["properties"]["countDetails"]["deadLetterMessageCount"] = 1
            with self.assertRaises(ValueError):
                native.boundary()
        with patch.object(native, "read_app", side_effect=lambda role: fake(role=role)[1:3]), \
             patch("azure_prepared_sender.azure.get_list", return_value=[{"name": "live"}]):
            with self.assertRaises(ValueError):
                native.boundary()


if __name__ == "__main__":
    unittest.main()
