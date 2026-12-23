"""IM-111 (#17). A declared identity does not establish which identity the worker uses."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from check_direct_model import check_bindings, check_pairing


class DirectBindingTests(unittest.TestCase):
    def setUp(self):
        # Keep declarations fixed while independently changing each generated consumer.
        self.props = {
            "environmentId": "[resourceId('environment', variables('env'))]",
            "template": {
                "scale": {"rules": "'identity', resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', variables('id')), 'metadata'"},
                "containers": [{"env": "createObject('name', 'AZURE_CLIENT_ID', 'value', reference('identity').clientId)"}],
            },
        }
        self.sender = {"properties": self.props, "identity": {
            "type": "UserAssigned",
            "userAssignedIdentities": {"[format('{0}', resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', variables('id')))]": {}},
        }}
        self.metadata = [{"name": "azureClientId", "value": "[reference('identity').clientId]"}]
        self.resources = {
            "environment": {"name": "[variables('env')]", "type": "environment"},
            "identity": {"name": "[variables('id')]", "type": "Microsoft.ManagedIdentity/userAssignedIdentities"},
            "sender": self.sender, "component": {"properties": {"metadata": self.metadata}},
        }
        check_bindings(self.resources)

    def test_sender_must_use_the_declared_environment(self):
        self.props["environmentId"] = "[resourceId('environment', variables('other'))]"
        with self.assertRaisesRegex(ValueError, "sender environment"):
            check_bindings(self.resources)

    def test_sender_must_use_only_the_declared_identity(self):
        self.sender["identity"]["userAssignedIdentities"] = {"[variables('other')]": {}}
        with self.assertRaisesRegex(ValueError, "sender identity"):
            check_bindings(self.resources)

    def test_scaler_must_use_the_same_identity(self):
        self.props["template"]["scale"]["rules"] = "'identity', variables('other'), 'metadata'"
        with self.assertRaisesRegex(ValueError, "scaler identity"):
            check_bindings(self.resources)

    def test_server_client_must_reference_the_declared_identity(self):
        self.props["template"]["containers"][0]["env"] = "createObject('name', 'AZURE_CLIENT_ID', 'value', 'other')"
        with self.assertRaisesRegex(ValueError, "Server identity"):
            check_bindings(self.resources)

    def test_dapr_must_have_one_matching_client(self):
        self.metadata.append({"name": "azureClientId", "value": "other"})
        with self.assertRaisesRegex(ValueError, "Dapr identity"):
            check_bindings(self.resources)


class FirstPairingTests(unittest.TestCase):
    def setUp(self):
        self.standby = {
            "metadata": {"_generator": {"templateHash": "1"}},
            "variables": {"stage": "PROD", "consuming": "[equals(parameters('mode'), 'worker')]"},
            "parameters": {"mode": {"type": "string", "allowedValues": ["standby"], "defaultValue": "standby"},
                           "destinationAliases": {"type": "array", "items": {"type": "string"}, "allowedValues": [[]]}},
            "resources": {"sender": {"properties": {"configuration": {"ingress": None}, "template": {
                "containers": [{"name": "dispatcher", "image": "approved",
                                "env": "[createObject('name', 'Intelliman__Direct__Enabled', 'value', 'false')]"},
                               {"name": "supervisor", "env": [
                    {"name": "INTELLIMAN_SENDER_MODE", "value": "operator"}]}],
                "scale": {"minReplicas": "operator", "maxReplicas": 1}}}}},
        }
        self.pairing = deepcopy(self.standby)
        self.pairing["metadata"]["_generator"]["templateHash"] = "2"
        self.pairing["parameters"]["mode"]["allowedValues"].append("bootstrap")
        self.pairing["variables"]["consuming"] = False
        self.props = self.pairing["resources"]["sender"]["properties"]
        self.template = self.props["template"]
        self.template["containers"][0]["env"] = "[createObject('name', 'Intelliman__Direct__Enabled', 'value', 'true')]"
        self.pairing["parameters"]["destinationAliases"] = {"type": "array", "items": {"type": "string"}, "minLength": 1}
        self.template["scale"]["minReplicas"] = "[if(equals(parameters('mode'), 'bootstrap'), 1, 0)]"
        self.mode = self.template["containers"][1]["env"][0]
        self.mode["value"] = "[if(equals(parameters('mode'), 'bootstrap'), 'bootstrap', 'operator')]"

    def test_only_reviewed_changes_are_allowed(self):
        check_pairing(self.standby, self.pairing)
        self.assertEqual(self.standby["parameters"]["mode"]["allowedValues"], ["standby"])

    def test_reject_drift_even_when_default_mode_is_unchanged(self):
        for target, changes in (
            (self.pairing["parameters"]["mode"], dict(defaultValue="bootstrap")),
            (self.pairing["parameters"]["mode"], dict(allowedValues=["standby", "bootstrap", "worker"])),
            (self.pairing["variables"], dict(consuming=True)), (self.pairing["variables"], dict(consuming=0)),
            (self.props["configuration"], dict(ingress={})), (self.props["configuration"], dict(dapr={})),
            (self.template["containers"][0], dict(image="other")), (self.mode, dict(value="bootstrap")),
            (self.template["scale"], dict(minReplicas=1)), (self.template["scale"], dict(maxReplicas=2)),
            (self.standby["variables"], dict(stage="TEST")),
            (self.standby["parameters"]["destinationAliases"], dict(allowedValues=[["not-allowed"]])),
            (self.pairing["parameters"]["destinationAliases"], dict(minLength=0)),
            (self.template["containers"][0], {"env": "[createObject('name', 'Intelliman__Direct__Enabled', 'value', 'false')]"}),
        ):
            with self.subTest(changes=changes), patch.dict(target, changes):
                with self.assertRaises(ValueError):
                    check_pairing(self.standby, self.pairing)
