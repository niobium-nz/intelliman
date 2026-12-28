"""Offline mutations of the pinned compiler contract and fictional standby snapshots."""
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


class GroupAdministrationStandbyTests(unittest.TestCase):
    def test_two_distinct_bindings_keep_one_standby_contract(self):
        self.assertEqual(set(check.PROFILES), {"TEST", "PROD"})
        test, prod = [check.parameters(scope, False) for scope in ("TEST", "PROD")]
        self.assertEqual((test["owningScope"], prod["owningScope"]), ("TEST", "PROD"))
        for values in (test, prod):
            self.assertNotIn("mode", values)
            self.assertEqual(set(values), set(fixture()["parameters"]) - {"mode"})
            self.assertEqual(check.parameters(values["owningScope"], True), {**values, "mode": "standby"})
            groups = values["administration"]["groups"]
            self.assertEqual(set(groups), {"east", "west"})
            self.assertEqual(set(groups), set(values["binding"]["destinationGroups"]))
            self.assertEqual(len({owner for group in groups.values() for owner in group["ownerAdminIds"]}), 4)
        for key in test:
            if key in ("serverDigest", "location"):
                self.assertEqual(test[key], prod[key])
            else:
                self.assertNotEqual(test[key], prod[key])

    def test_scope_and_grant_are_bound_before_comparing_profiles(self):
        test, prod = [check.standby_snapshot(scope, BUNDLE) for scope in ("TEST", "PROD")]
        for snapshot, scope in ((test, "TEST"), (prod, "PROD")):
            check.check_standby(snapshot, scope, BUNDLE)
            table, identity, grant, app = snapshot["predictedResources"]
            self.assertEqual(grant["id"], table["id"] + "/providers/Microsoft.Authorization/roleAssignments/"
                             + grant["name"])
            self.assertIn(identity["id"], grant["properties"]["principalId"])
            self.assertEqual(app["identity"]["userAssignedIdentities"], {identity["id"]: {}})
            self.assertIn("'value', '" + scope + "'", app["properties"]["template"]["containers"][0]["env"])
        self.assertNotEqual(test["predictedResources"][2]["name"], prod["predictedResources"][2]["name"])
        with self.assertRaises(ValueError):
            check.check_standby(test, "PROD", BUNDLE)
        with self.assertRaises(ValueError):
            check.check_standby(prod, "TEST", BUNDLE)

    def test_reject_foreign_ownership_active_modes_and_symbolic_drift(self):
        for scope, other in (("TEST", "PROD"), ("PROD", "TEST")):
            original = check.standby_snapshot(scope, BUNDLE)
            foreign = check.standby_snapshot(other, BUNDLE)["predictedResources"]
            foreign_app = foreign[3]["properties"]
            foreign_template = foreign_app["template"]
            def resources(s): return s["predictedResources"]
            def app(s): return resources(s)[3]["properties"]
            def template(s): return app(s)["template"]
            def admin(s): return template(s)["containers"][0]
            def supervisor(s): return template(s)["containers"][1]
            changes = {
                "diagnostic": lambda s: s["diagnostics"].append({"level": "warning"}),
                "output": lambda s: s["outputs"].update(extra=True),
                "extra-grant": lambda s: resources(s).append(foreign[2]),
                "storage": lambda s: resources(s)[0].update(id=foreign[0]["id"]),
                "identity": lambda s: resources(s)[3].update(identity=foreign[3]["identity"]),
                "role-scope": lambda s: resources(s)[2].update(id=foreign[2]["id"]),
                "principal": lambda s: resources(s)[2]["properties"].update(
                    principalId=foreign[2]["properties"]["principalId"]),
                "role": lambda s: resources(s)[2]["properties"].update(
                    roleDefinitionId=foreign[2]["properties"]["roleDefinitionId"]),
                "host": lambda s: app(s).update(environmentId=foreign_app["environmentId"]),
                "mount": lambda s: template(s).update(volumes=foreign_template["volumes"]),
                "ingress": lambda s: app(s)["configuration"].update(ingress={"external": True}),
                "wake": lambda s: template(s)["scale"].update(minReplicas=1),
                "typed-zero": lambda s: template(s)["scale"].update(minReplicas=False),
                "implicit-rule": lambda s: template(s)["scale"]["rules"].append({}),
                "grace-period": lambda s: template(s).update(terminationGracePeriodSeconds=0),
                "supervisor-mode": lambda s: supervisor(s)["env"][1].update(value="administration"),
                "bundle": lambda s: supervisor(s).update(args=["--eval", "different code"]),
                "image": lambda s: admin(s).update(image="fictional:latest"),
                "binding": lambda s: admin(s).update(env=foreign_template["containers"][0]["env"]),
                "secrets": lambda s: app(s)["configuration"].update(
                    secrets=app(s)["configuration"]["secrets"].replace("'guardKey'", "'operatorKey'")),
                "owner": lambda s: admin(s).update(env=admin(s)["env"].replace("OwnerAdminIds__{1}", "OwnerAdminIds__0")),
            }
            for name, change in changes.items():
                with self.subTest(scope=scope, drift=name):
                    altered = copy.deepcopy(original)
                    change(altered)
                    self.assertNotEqual(check.canonical(altered), check.canonical(original))
                    with self.assertRaises(ValueError):
                        check.check_standby(altered, scope, BUNDLE)


if __name__ == "__main__":
    unittest.main()
