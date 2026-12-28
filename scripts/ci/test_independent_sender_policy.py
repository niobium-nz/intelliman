"""Fictional existing-account and stopped-model inputs; no cloud or secret access."""
from copy import deepcopy
import json
import compile_independent_sender_model as compiler
from pathlib import Path
import unittest
import independent_sender_policy as independent


class IndependentSenderPolicyTests(unittest.TestCase):
    def setUp(self):
        self.binding = {"environment": "TEST", "accountAlias": "sender", "slot": "im-" + "a" * 32,
                        "accountFingerprint": "b" * 64, "destinationGroups": {"north": "123@g.us", "south": "456@g.us"}}
        self.keys = {"guardKey": "c" * 64, "operatorKey": "d" * 64}
        self.value = {"revision": "sender-policy-1", "routes": [
            {"provider": "FacebookPage", "sourceId": "Page-A", "destinations": ["south", "north"]},
            {"provider": "WhatsApp", "sourceId": "Reader-A", "destinations": ["north"]}], "retainedLegacy": None}
        self.source = (Path(__file__).resolve().parents[2] / "src/Intelliman.AppHost/CatalogWorkerProd.bicep").read_text()

    def parameters(self, value=None, stage="TEST"):
        return independent.parameters(dict(self.binding, environment=stage), self.value if value is None else value,
                                      "e" * 64, self.keys, stage)["parameters"]

    def test_stopped_sender_config_has_no_monitor_release_or_settings(self):
        for stage in ("TEST", "PROD"):
            with self.subTest(stage=stage):
                p = self.parameters(stage=stage)
                self.assertEqual(set(p), {"guardKey", "operatorKey", "binding", "serverDigest", "mode", "senderPolicy"})
                self.assertEqual(p["mode"]["value"], "standby")
                self.assertEqual(p["senderPolicy"]["value"], self.value)
                self.assertEqual(p["binding"]["value"]["environment"], stage)
                source = independent.template(self.source, stage)
                self.assertIn("@allowed(['standby'])", source)
                self.assertIn("var consuming = false", source)
                self.assertIn("Intelliman__Relay__QueueContract', value: 'SourcePublicationV3'", source)
                self.assertIn("Intelliman__SenderRoutingRevision", source)
                self.assertIn("Intelliman__SenderRoutes__${route.provider}__${route.sourceId}__Destinations__${index}", source)
                self.assertIn("var queue = 'dispatchpostcommand'", source)
                self.assertIn("@secure()\nparam senderPolicy object", source)
                self.assertIn("Intelliman__LegacyDispatch__Destinations__${legacyAliases[index]}__GroupId", source)
                self.assertNotIn("Intelliman__RoutingRevision", source)
                self.assertNotIn("Intelliman__Watchers", source)
                self.assertNotIn("configurationVersion", source)
                self.assertEqual(source.count("resource sender 'Microsoft.App/containerApps@2025-07-01' ="), 1)
                self.assertIn("var senderName = 'intelliman-sender-test'" if stage == "TEST"
                              else "var senderName = 'intelliman-sender-${suffix}'", source)

    def test_retained_old_binding_requires_explicit_same_own_account_and_keeps_its_groups(self):
        self.value["retainedLegacy"] = {"routingRevision": "historical", "accountAlias": "sender",
                                         "destinationGroups": {"north": "777@g.us"}}
        p = self.parameters()
        self.assertEqual(p["senderPolicy"]["value"]["retainedLegacy"]["destinationGroups"]["north"], "777@g.us")
        self.assertEqual(p["binding"]["value"]["destinationGroups"]["north"], "123@g.us")
        self.value["retainedLegacy"]["accountAlias"] = "foreign"
        with self.assertRaises(ValueError): self.parameters()
        del self.value["retainedLegacy"]["accountAlias"]
        with self.assertRaises(ValueError): self.parameters()

    def test_refuses_foreign_configuration_and_ambiguous_environment_paths(self):
        for change in (lambda x: x.update(monitorConfig={}), lambda x: x.update(revision=""),
                       lambda x: x["routes"][0].update(sourceId="Page__A"),
                       lambda x: x["routes"][0].update(sourceId="Page_"),
                       lambda x: x["routes"][0].update(provider="unknown"),
                       lambda x: x["routes"][0].update(destinations=["missing"]),
                       lambda x: x["routes"][0].update(destinations=["north", "north"]),
                       lambda x: x["routes"].append({"provider": "FacebookPage", "sourceId": "page-a", "destinations": ["north"]}),
                       lambda x: x["routes"][0].update(monitorAccount="wrong")):
            with self.subTest(change=change):
                value = deepcopy(self.value); change(value)
                with self.assertRaises(ValueError): self.parameters(value)
        with self.assertRaises(ValueError):
            independent.template(self.source.replace("param configurationVersion string", "param changed string"), "TEST")

    def test_compiled_comparison_retains_every_other_environment_and_resource_field(self):
        old = json.loads((Path(__file__).with_name("prepared-sender-compiled-contract.json")).read_bytes())["TEST"]
        old["metadata"]["_generator"]["templateHash"] = "invented"
        old["variables"]["script"] = "fictional"
        new = deepcopy(old)
        new["parameters"].pop("configurationVersion")
        new["parameters"]["senderPolicy"] = {"type": "secureObject"}
        for key in ("policyRoutes", "legacyAliases", "legacySecrets", "legacyEnvironment", "legacyMeta"):
            new["variables"][key] = "fictional expression"
        props = new["resources"][0]["properties"]
        env = props["template"]["containers"][0]["env"]
        env = env.replace("createObject('name', 'Intelliman__RoutingRevision', 'value', parameters('configurationVersion'))",
                          "createObject('name', 'Intelliman__Relay__QueueContract', 'value', 'SourcePublicationV3'), "
                          "createObject('name', 'Intelliman__SenderRoutingRevision', 'value', parameters('senderPolicy').revision)")
        props["template"]["containers"][0]["env"] = env[:-3] + ", variables('policyRoutes'), variables('legacyMeta'), variables('legacyEnvironment')))]"
        secrets = props["configuration"]["secrets"]
        props["configuration"]["secrets"] = secrets[:-2] + ", variables('legacySecrets'))]"
        compiler.compare(old, new)
        for mutate in (lambda m: m["resources"][0]["identity"].update(type="SystemAssigned"),
                       lambda m: m["resources"][0]["properties"]["template"]["containers"][0].update(env=env + "wrong"),
                       lambda m: m["resources"][0]["properties"]["configuration"].update(secrets="wrong legacySecrets"),
                       lambda m: m["resources"].append({"type":"Microsoft.Storage/storageAccounts"}),
                       lambda m: m["variables"].update(consuming=True)):
            wrong = deepcopy(new); mutate(wrong)
            with self.assertRaises(ValueError): compiler.compare(old, wrong)
