"""IM-111 (#17, #185). Confine deployment differences to known ownership fields."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from check_direct_parity import check_infrastructure, check_manifests, check_state, check_worker


def compiled(stamp, **fields):
    return {"metadata": {"_generator": {"name": "bicep", "templateHash": stamp}}, **fields}


def worker(stage, mount):
    template = {"volumes": [{"storageName": mount}], "scale": {"maxReplicas": 1},
                "containers": [{"image": "reviewed", "env": ["unchanged"]}]}
    name = "[format('{0}/{1}', format('intelliman-aca-{0}', variables('suffix')), '" + mount + "')]"
    return compiled("1" if stage == "TEST" else "2", variables={"stage": stage},
                    resources={"mount": {"name": name}, "sender": {"properties": {"template": template}}})


def infrastructure(prefix, stage):
    name = prefix + stage
    return compiled("1", resources=[{"name": name}, {"dependsOn": ["[reference('" + name + "')]"]}],
                    outputs={"label": "unchanged"}, properties={"disableLocalAuth": True})


def state(stage):
    return compiled("1" if stage == "test" else "2", resources=[
        {"type": "Microsoft.Storage/storageAccounts/tableServices/tables", "apiVersion": "2024-01-01",
         "name": f"[format('{{0}}/{{1}}/{{2}}', 'intellimanstd{stage}', 'default', '{table}')]",
         "properties": {}}
        for table in ("SourceObservations", "FacebookPollProgress")])


class DirectParityTests(unittest.TestCase):
    def test_compare_exact_two_table_model_with_only_owning_account_difference(self):
        test, prod = state("test"), state("prod")
        original = deepcopy((test, prod))
        check_state(test, prod)
        self.assertEqual((test, prod), original)
        for model, other in ((test, prod), (prod, test)):
            for change in (
                dict(name=other["resources"][0]["name"]),
                dict(name=model["resources"][1]["name"]),
                dict(type="Microsoft.Storage/storageAccounts"),
                dict(apiVersion="2023-01-01"),
                dict(properties={"unexpected": True}),
            ):
                with self.subTest(change=change), patch.dict(model["resources"][0], change), self.assertRaises(ValueError):
                    check_state(test, prod)
            for change in (dict(resources=[]), dict(resources=list(reversed(model["resources"]))),
                           dict(resources=[*model["resources"], deepcopy(model["resources"][0])]),
                           dict(outputs={"extra": {"value": "unexpected"}})):
                with self.subTest(change=change), patch.dict(model, change), self.assertRaises(ValueError):
                    check_state(test, prod)
        with patch.dict(test["metadata"]["_generator"], templateHash=""), self.assertRaises(ValueError):
            check_state(test, prod)

    def test_only_change_owner_and_mount(self):
        test = worker("TEST", "im102-sender")
        prod = worker("PROD", "direct-sender-prod")
        original = deepcopy((test, prod))
        check_worker(test, prod)
        self.assertEqual((test, prod), original)
        for model in (test, prod):
            resources = model["resources"]
            template = resources["sender"]["properties"]["template"]
            for field, change in (
                (model["variables"], dict(stage="unscoped")),
                (resources["mount"], dict(name="another account")),
                (template["volumes"][0], dict(storageName="other")),
                (template["scale"], dict(maxReplicas=True)),
                (template["containers"][0], dict(image="other")),
                (template["containers"][0], dict(env=["other"])),
                (resources["sender"]["properties"], dict(ingress={})),
                (model["metadata"]["_generator"], dict(name="other")),
            ):
                with self.subTest(change=change), patch.dict(field, change), self.assertRaises(ValueError):
                    check_worker(test, prod)

    def test_compare_full_derived_models_with_exact_resource_references(self):
        for prefix in ("intellimanstd", "intelliman-sb-"):
            test, prod = infrastructure(prefix, "test"), infrastructure(prefix, "prod")
            check_infrastructure(test, prod, prefix)
            for field, change in (
                (test["resources"][0], dict(name=prefix + "prod")),
                (test["resources"][1], dict(dependsOn=prod["resources"][1]["dependsOn"])),
                (prod["resources"][0], dict(name=prefix + "test")),
                (test["outputs"], dict(label="changed")),
                (test["properties"], dict(disableLocalAuth=1)),
                (test["metadata"]["_generator"], dict(templateHash="")),
            ):
                with self.subTest(change=change), patch.dict(field, change), self.assertRaises(ValueError):
                    check_infrastructure(test, prod, prefix)

    def test_manifest_must_match_capabilities_and_resource_ownership(self):
        test, prod = {"environment": "TEST"}, {"environment": "PROD"}
        check_manifests(test, prod, access=True)
        with self.assertRaises(ValueError):
            check_manifests(test, dict(prod, templates=["extra"]), access=True)
        test.update(serviceBusNamespace="intelliman-sb-test", storageAccount="intellimanstdtest")
        prod.update(serviceBusNamespace="intelliman-sb-prod", storageAccount="intellimanstdprod")
        check_manifests(test, prod, access=False)
        for change in (dict(storageAccount=test["storageAccount"]), dict(queues=["other"]),
                       dict(serviceBusNamespace=test["serviceBusNamespace"])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check_manifests(test, dict(prod, **change), access=False)
