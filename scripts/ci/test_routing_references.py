"""Fictional routing inventories; no cloud or private account inputs."""
import io
import json
import os
import unittest
from unittest.mock import patch

import check_worker_parameters as bindings


class RoutingReferencesTests(unittest.TestCase):
    def test_one_private_map_yields_installer_and_readonly_references(self):
        mapping = {"south": "123@g.us", "north": "456@g.us"}
        with patch.dict(os.environ, {"ROUTING_REVISION": "r3"}, clear=True):
            private = bindings.route_settings(mapping)
            exported = bindings.public_references(io.BytesIO(json.dumps(mapping).encode()))
        self.assertEqual(exported, {"routingRevision": "r3", "destinationAliases": ["south", "north"]})
        self.assertNotIn("@g.us", json.dumps(exported))
        with patch.dict(os.environ, {"ROUTING_REFERENCES": json.dumps(exported)}, clear=True):
            self.assertEqual(bindings.route_settings(), private)

    def test_existing_reference_order_preserves_previously_indexed_secrets(self):
        old = {"DIRECT_CONFIGURATION_VERSION": "r3", "DIRECT_DESTINATION_ALIASES": '["north","south"]'}
        with patch.dict(os.environ, old, clear=True):
            self.assertEqual(bindings.route_settings({"south": "123@g.us", "north": "456@g.us"}),
                             ("r3", ["north", "south"]))

    def test_workflow_credentials_do_not_silently_choose_a_different_group_map(self):
        env = {"DESTINATION_GROUPS": '{"north":"123@g.us"}',
               "DIRECT_DESTINATION_GROUPS": '{"north":"456@g.us"}'}
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaisesRegex(ValueError, "Conflicting old and new settings"):
                bindings.compatible_env("DESTINATION_GROUPS", "DIRECT_DESTINATION_GROUPS", pop=True)
            self.assertFalse(set(env).intersection(os.environ))

    def test_rejects_inconsistent_or_unknown_group_binding(self):
        refs = {"routingRevision": "r3", "destinationAliases": ["south"]}
        with patch.dict(os.environ, {"ROUTING_REVISION": "r4", "ROUTING_REFERENCES": json.dumps(refs)}, clear=True):
            with self.assertRaises(ValueError):
                bindings.route_settings()
        with patch.dict(os.environ, {"ROUTING_REFERENCES": json.dumps(refs)}, clear=True):
            with self.assertRaises(ValueError):
                bindings.route_settings({"north": "789@g.us"})
        with patch.dict(os.environ, {"ROUTING_REVISION": "r3"}, clear=True):
            for malformed in (b'{"north": "123@g.us", "north": "456@g.us"}', b'{"bad":"not-a-group"}'):
                with self.assertRaises(ValueError):
                    bindings.public_references(io.BytesIO(malformed))
