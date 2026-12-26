"""Mutations of the actual reviewed unbound compiler contract, no cloud access."""
import copy
from contextlib import redirect_stdout
import io
import json
import unittest

import check_group_administration_model as check

BUNDLE = "fictional checked local bundle"


def fixture():
    data = check.read(check.EXPECTED)
    data["metadata"]["_generator"]["templateHash"] = "1234567890"
    data["variables"]["script"] = BUNDLE
    return data


class GroupAdministrationModelTests(unittest.TestCase):
    def test_reference_fixture_and_checked_bundled_source(self):
        actual = check.compiled_contract(fixture(), BUNDLE)
        self.assertEqual(json.loads(check.EXPECTED.read_text(encoding="utf-8")), actual)
        self.assertNotIn("script", actual["variables"])
        self.assertNotIn("templateHash", actual["metadata"]["_generator"])
        self.assertNotIn(BUNDLE, json.dumps(actual))
        with redirect_stdout(io.StringIO()):
            check.check(fixture(), BUNDLE)
        with self.assertRaises(ValueError):
            check.check(fixture(), "different code")

    def test_complete_compiler_envelope_and_only_derived_hash_varies(self):
        model = fixture()
        model["metadata"]["_generator"]["templateHash"] = "98765432101234567890"
        with redirect_stdout(io.StringIO()):
            check.check(model, BUNDLE)
        changes = (
            lambda x: x.pop("$schema"),
            lambda x: x.update({"$schema": "fictional-schema"}),
            lambda x: x.pop("contentVersion"),
            lambda x: x.update(contentVersion="2.0.0.0"),
            lambda x: x.pop("metadata"),
            lambda x: x.update(metadata=[]),
            lambda x: x["metadata"].pop("_generator"),
            lambda x: x["metadata"]["_generator"].pop("templateHash"),
            lambda x: x["metadata"]["_generator"].update(templateHash=""),
            lambda x: x["metadata"]["_generator"].update(templateHash=123),
            lambda x: x["metadata"]["_generator"].update(templateHash="1" * 21),
            lambda x: x["metadata"]["_generator"].update(templateHash=" 123"),
            lambda x: x["metadata"]["_generator"].update(name="other"),
            lambda x: x["metadata"]["_generator"].update(version="0.0.0"),
            lambda x: x["metadata"]["_generator"].update(extra="fictional"),
            lambda x: x["metadata"].update(extra="fictional"),
            lambda x: x.update(outputs={}),
        )
        for change in changes:
            value = fixture()
            change(value)
            with redirect_stdout(io.StringIO()), self.assertRaises(ValueError):
                check.check(value, BUNDLE)
        with self.assertRaises(ValueError):
            check.unique([("schema", 1), ("schema", 2)])

    def test_refuse_inexact_scope_role_identity_modes_and_parameter_schemas_even_with_old_literal(self):
        def app(x): return x["resources"][3]["properties"]
        def retain_wrong(old):
            # A substring-based check mistakenly sees the required old
            # expression even though the effective branch has changed.
            return "[if(false, " + old[1:-1] + ", 'fictional-wrong')]"
        changes = (
            lambda x:x["parameters"]["owningScope"].update(defaultValue="TEST"),
            lambda x:x["parameters"]["mode"].update(defaultValue="operator"),
            lambda x:x["parameters"]["binding"].update(type="object"),
            lambda x:x["parameters"]["guardKey"].update(defaultValue="fictional"),
            lambda x:x["parameters"]["serverDigest"].update(minLength=1),
            lambda x:x["variables"].update(senderName="fictional-group-admin"),
            lambda x:x["variables"].update(enabled="[equals(parameters('owningScope'), 'TEST')]"),
            lambda x:x["variables"].update(tableContributor=retain_wrong(x["variables"]["tableContributor"])),
            lambda x:x["resources"].append({"type":"Microsoft.Authorization/roleAssignments"}),
            lambda x:x["resources"][2].update(scope=retain_wrong(x["resources"][2]["scope"])),
            lambda x:x["resources"][2]["properties"].update(principalId=retain_wrong(x["resources"][2]["properties"]["principalId"])),
            lambda x:x["resources"][2]["properties"].update(roleDefinitionId="[variables('different')]"),
            lambda x:x["resources"][3]["identity"].update(type="SystemAssigned"),
            lambda x:app(x).update(environmentId=retain_wrong(app(x)["environmentId"])),
            lambda x:app(x)["configuration"].update(ingress={"external":True}),
            lambda x:app(x)["template"]["scale"].update(minReplicas=1),
            lambda x:app(x)["template"]["scale"].update(maxReplicas=True),
            lambda x:app(x)["template"]["volumes"][0].update(storageName=retain_wrong(app(x)["template"]["volumes"][0]["storageName"])),
            lambda x:x.update(outputs={"unapproved":{"value":"fictional"}}),
            lambda x:x.update(functions=[]),
        )
        for change in changes:
            value=fixture();change(value)
            with redirect_stdout(io.StringIO()), self.assertRaises(ValueError):
                check.check(value,BUNDLE)

    def test_refuse_changed_secret_and_exact_guard_app_account_group_owner_and_sidecar_wiring(self):
        def app(x): return x["resources"][3]["properties"]
        def admin(x): return app(x)["template"]["containers"][0]
        def sidecar(x): return app(x)["template"]["containers"][1]
        changes=(
            lambda x:app(x)["configuration"].update(secrets=app(x)["configuration"]["secrets"].replace("'guardKey'", "'operatorKey'")),
            lambda x:admin(x).update(env=admin(x)["env"].replace("'secretRef', 'admin-sender'", "'value', 'admin-sender'")),
            lambda x:admin(x).update(env=admin(x)["env"].replace("'catalog-account-fingerprint'", "'admin-sender'")),
            lambda x:admin(x).update(env=admin(x)["env"].replace("'value', 'Dispatcher'", "'value', 'Reader'")),
            lambda x:admin(x).update(env=admin(x)["env"].replace("'value', variables('senderName')","'value', 'unrelated'")),
            lambda x:admin(x).update(env=admin(x)["env"].replace("Intelliman__Storage__ApplicationState","Intelliman__GroupAdministration__TableEndpoint")),
            lambda x:admin(x).update(env=admin(x)["env"].replace("Intelliman__Destinations__{0}__GroupId","Intelliman__Destinations__other__GroupId")),
            lambda x:admin(x).update(env=admin(x)["env"].replace("OwnerAdminIds__{1}","OwnerAdminIds__0")),
            lambda x:admin(x).update(image="docker.io/niobiumnz/intelliman:latest"),
            lambda x:x["variables"].update(vendor=x["variables"]["vendor"][:-1]+"0"),
            lambda x:sidecar(x)["resources"].update(cpu=True),
            lambda x:sidecar(x).update(command=["other"]),
            lambda x:sidecar(x).update(args=["--eval","fictional"]),
            lambda x:sidecar(x)["env"][0].update(secretRef="operator-key"),
            lambda x:sidecar(x)["env"][1].update(value="administration"),
            lambda x:sidecar(x)["env"][2].update(secretRef="admin-groups"),
            lambda x:sidecar(x)["env"][3].update(secretRef="catalog-slot"),
            lambda x:sidecar(x)["env"][4].update(secretRef="admin-sender"),
            lambda x:sidecar(x)["volumeMounts"][0].update(mountPath="/fictional"),
        )
        for change in changes:
            original=fixture()
            value=copy.deepcopy(original);change(value)
            self.assertNotEqual(json.dumps(original,sort_keys=True),json.dumps(value,sort_keys=True),
                                "mutation must actually alter the verified compiler expression")
            with redirect_stdout(io.StringIO()), self.assertRaises(ValueError):
                check.check(value,BUNDLE)


if __name__ == "__main__":
    unittest.main()
