"""IM-120 (#26) and IM-111 (#185). Test the shared host separately from Direct admission."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import azure_direct_access as access
import preprocessor_host_model as host
import test_azure_direct_access as direct
from check_common_hosting_foundation import PARAM_SCHEMA, check_parameters, read
from check_common_preprocessor_host import EXACT_CONTRACT, fictional_values
from preprocessor_host_model import CONTEXT_NAMES


class PreprocessorExportTests(TestCase):
    def test_both_scopes_use_recovery_resource_name_bounds(self):
        bounds = {
            "serviceBusNamespaceName": (6, 50),
            "storageAccountName": (3, 24),
            "edgeStorageIdentityName": (3, 128),
            "edgePublisherIdentityName": (3, 128),
            "dispatcherIdentityName": (3, 128),
            "preprocessorIdentityName": (3, 128),
        }
        for stage in ("TEST", "PROD"):
            profile = fictional_values(stage)
            names = {name: profile[name] for name in CONTEXT_NAMES}
            for key, (low, high) in bounds.items():
                for size in (low, high):
                    with self.subTest(stage=stage, key=key, size=size):
                        value = "a" * size
                        self.assertEqual(value, host.host_context(stage, {**names, key: value})[key])
                for size in (low - 1, high + 1):
                    with self.subTest(stage=stage, key=key, size=size), self.assertRaises(ValueError):
                        host.host_context(stage, {**names, key: "a" * size})
            for value in ("1namespace", "NameSpace", "name-space-", "name_space", "name.space", "name-space\n"):
                with self.subTest(stage=stage, value=value), self.assertRaises(ValueError):
                    host.host_context(stage, {**names, "serviceBusNamespaceName": value})

    def test_resource_bounds_survive_a_matching_snapshot_edit(self):
        model = read(EXACT_CONTRACT)
        for name in ("storageAccountName", "serviceBusNamespaceName", *host.IDENTITIES):
            for constraint in ("minLength", "maxLength"):
                changed = deepcopy(model)
                del changed["parameters"][name][constraint]
                with self.subTest(name=name, constraint=constraint), patch.object(host, "EXACT_CONTRACT") as snapshot:
                    snapshot.read_text.return_value = host.canonical(changed)
                    changed["metadata"]["_generator"]["templateHash"] = "1"
                    with self.assertRaisesRegex(ValueError, "shared resource name bounds"):
                        host.check_common_preprocessor_model(changed)

    def test_same_image_and_disabled_capability_with_disjoint_resources(self):
        with self.assertRaises(ValueError):
            fictional_values("LOCAL")
        qa, prod = fictional_values("TEST"), fictional_values("PROD")
        physical = CONTEXT_NAMES - {"deploymentLocation"}
        self.assertTrue({qa[k] for k in physical}.isdisjoint({prod[k] for k in physical}))
        self.assertEqual(qa["serverImage"], prod["serverImage"])
        self.assertEqual(qa["deploymentLocation"], prod["deploymentLocation"])
        for stage, values, other in (("TEST", qa, prod), ("PROD", prod, qa)):
            self.assertEqual(stage, values["deploymentStage"])
            self.assertEqual(CONTEXT_NAMES | {"deploymentStage", "serverImage", "provision", "enableWorker"},
                             set(values))
            self.assertIs(values["enableWorker"], False)
            self.assertIs(values["provision"], False)
            bound = {"$schema": PARAM_SCHEMA, "contentVersion": "1.0.0.0",
                     "parameters": {key: {"value": value} for key, value in values.items()}}
            check_parameters(bound, values)
            changes = {name: other[name] for name in physical | {"deploymentStage"}}
            changes.update(enableWorker=True, provision=True, providerKey="unexpected-marker")
            for name, value in changes.items():
                mixed = deepcopy(bound)
                mixed["parameters"][name] = {"value": value}
                with self.subTest(stage=stage, key=name), self.assertRaises(ValueError):
                    check_parameters(mixed, values)

    def test_private_parameters_remain_empty_and_secure(self):
        params = read(EXACT_CONTRACT)["parameters"]
        for key, kind, default in (("providerKey", "securestring", ""),
                                   ("routeProjection", "secureObject", {}),
                                   ("profileProjection", "secureObject", {})):
            self.assertEqual(kind, params[key]["type"])
            self.assertEqual(default, params[key]["defaultValue"])

    def test_dispatch_sender_stays_unconditional_even_when_snapshot_is_updated(self):
        model = read(EXACT_CONTRACT)
        sender, = [r for r in model["resources"] if r["type"] == "Microsoft.Authorization/roleAssignments"
                   and "'dispatchpostcommand'" in r["scope"]]

        def check():
            # Simulate updating the compiled snapshot alongside the template.
            # Only the independent role checks can reject a change here.
            with patch.object(host, "EXACT_CONTRACT") as snapshot:
                snapshot.read_text.return_value = host.canonical(model)
                compiled = deepcopy(model)
                compiled["metadata"]["_generator"]["templateHash"] = "1"
                host.check_common_preprocessor_model(compiled)

        check()
        for change in ({"condition": "restricted", "conditionVersion": "2.0"},
                       {"delegatedManagedIdentityResourceId": "other"},
                       {"roleDefinitionId": "[variables('receive')]"}):
            with self.subTest(change=change), patch.dict(sender["properties"], change):
                with self.assertRaisesRegex(ValueError, "ten exact"):
                    check()


class DirectCompatibilityTests(direct.DirectAccessFixture):
    def test_preprocessor_provisioning_cannot_pass_the_direct_only_inventory(self):
        # Use the same ten conditional assignments checked against both compiled
        # exports. Translate only these exact ARM expressions to synthetic records.
        model = read(EXACT_CONTRACT)
        grants = [row for row in model["resources"] if row["type"] == "Microsoft.Authorization/roleAssignments"]
        self.assertEqual(10, len(grants))
        identities = ("edgeStorage", "edgePublisher", "dispatcher", "preprocessor")
        principals = {f"[reference(resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', "
                      f"parameters('{name}IdentityName')), '2024-11-30').principalId]": i
                      for i, name in enumerate(identities)}
        scopes = {}
        for table in ("PreprocessInputs", "PublicationIntents", "RewriteResults"):
            expression = ("[resourceId('Microsoft.Storage/storageAccounts/tableServices/tables', "
                          f"parameters('storageAccountName'), 'default', '{table}')]")
            scopes[expression] = access.host.STORAGE + "/tableServices/default/tables/" + table
        for queue in ("preprocesspostcommand", "dispatchpostcommand"):
            expression = ("[resourceId('Microsoft.ServiceBus/namespaces/queues', "
                          f"parameters('serviceBusNamespaceName'), '{queue}')]")
            scopes[expression] = access.host.BUS + "/queues/" + queue
        media = ("[resourceId('Microsoft.Storage/storageAccounts/blobServices/containers', "
                 "parameters('storageAccountName'), 'default', 'intelliman-media')]")
        scopes[media] = access.host.STORAGE + "/blobServices/default/containers/intelliman-media"
        definitions = {"tableReader": access.TABLE_READER, "tableWriter": access.TABLE_WRITER,
                       "blobWriter": access.BLOB_WRITER, "send": access.activation.SENDER,
                       "receive": access.activation.RECEIVER}
        roles = {}
        for name, guid in definitions.items():
            self.assertEqual(f"[subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '{guid}')]",
                             model["variables"][name])
            roles[f"[variables('{name}')]"] = guid

        owners = {"storage": 0, "publisher": 1, "dispatcher": 2}
        direct_principals = {name: self.principals[i] for name, i in owners.items()}
        self.principals.append(str(uuid4()))
        self.roles.extend(self.role(owners[g.purpose], g.path, g.role) for g in access.prepared_state_grants(self.scope))

        def failures():
            return {name for name, ok in access.assignments(self.scope, direct_principals).items() if not ok}

        self.assertEqual(18, len(self.roles))
        self.assertEqual(set(), failures())
        additional = []
        for grant in grants:
            self.assertEqual("[variables('admitted')]", grant["condition"])
            properties = grant["properties"]
            self.assertEqual("ServicePrincipal", properties["principalType"])
            owner = principals[properties["principalId"]]
            path = scopes[grant["scope"]]
            row = self.role(owner, self.scope + path, roles[properties["roleDefinitionId"]])
            self.assertNotIn(row, additional)
            additional.append(row)
            self.roles.append(row)
            with self.subTest(owner=identities[owner], path=path):
                if identities[owner] != "preprocessor":
                    self.assertEqual({access.RESTRICTED}, failures())
                elif path == access.host.BUS + "/queues/dispatchpostcommand":
                    self.assertEqual({access.QUEUE_POLICY}, failures())
                else:
                    # Direct does not attest this other identity's non-dispatch scopes.
                    self.assertEqual(set(), failures())
            self.roles.pop()
        self.roles.extend(additional)
        self.assertEqual({access.QUEUE_POLICY, access.RESTRICTED}, failures())
