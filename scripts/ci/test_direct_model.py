"""IM-111 (#17). A declared identity does not establish which identity the worker uses."""
import unittest

from check_direct_model import check_bindings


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
