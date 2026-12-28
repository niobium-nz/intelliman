"""IM-120/#26 and #185: fictional, credential-free mixed-route model evidence."""
from collections import Counter
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
import re
from unittest import TestCase
from uuid import UUID

import preprocessor_access_model as model

HERE = Path(__file__).resolve().parent


def ident(number):
    return str(UUID(int=number))


def plan(environment="TEST", *, all_prepared=True, designated=False):
    base = 100 if environment == "TEST" else 200
    stage = environment.lower()
    return model.SelectedPlan(
        environment, ident(base), f"fictional-{stage}", f"fictional{stage}storage",
        f"fictional-{stage}-bus", tuple(ident(base + i) for i in range(1, 5)),
        model.CAPABILITIES if all_prepared else frozenset({"publication"}),
        (ident(base + 5), ident(base + 6)) if designated else None,
    )


def raw_row(selected, number, principal, scope, role, principal_type="ServicePrincipal", **fields):
    assignment = ident(number)
    return {"id": scope + model.ASSIGNMENT + assignment, "name": assignment,
            "type": "Microsoft.Authorization/roleAssignments", "properties": {
                "principalId": principal, "scope": scope, "principalType": principal_type,
                "roleDefinitionId": selected.subscription + model.DEFINITION + role, **fields}}


def expected_rows(selected):
    return [raw_row(selected, i, *key) for i, key in enumerate(model.selected_grants(selected), 1000)]


def inherited_row(row):
    return {"id": row["id"], **row["properties"]}


def compare(selected, rows, inherited=None, **changes):
    inputs = {"direct_group": selected.group, "inherited_query_group": selected.group,
              "scoped_identity_binding_verified": True, "complete_direct": True,
              "complete_inherited": True}
    inputs.update(changes)
    return model.compare(selected, {"value": rows} if isinstance(rows, list) else rows,
                         [] if inherited is None else inherited, **inputs)


def grant_signature(grant):
    return grant.purpose, grant.family, grant.resource, grant.role


class SourceContractTests(TestCase):
    def test_direct_exact_roles_are_unchanged(self):
        # Parse the existing source, not a repeated list of the role IDs.
        source = (HERE.parents[1] / "src/Intelliman.AppHost/DirectAccess.bicep").read_text()
        definitions = dict(re.findall(
            r"var (\w+) = subscriptionResourceId\('Microsoft.Authorization/roleDefinitions', '([a-f0-9-]+)'\)", source))
        scopes = {"dispatch": ("queue", "dispatchpostcommand"), "media": ("media", "intelliman-media"),
                  "observations": ("table", "SourceObservations"), "progress": ("table", "FacebookPollProgress")}
        purposes = {"publisher": "edgePublisher", "edgeStorage": "edgeStorage", "dispatcher": "dispatcher"}
        actual = []
        for block in re.findall(r"resource \w+ 'Microsoft.Authorization/roleAssignments@2022-04-01' = if \(\w+\) \{(.*?)\n\}", source, re.S):
            scope, = re.findall(r"\n  scope: (\w+)\n", block)
            role, = re.findall(r"\n    roleDefinitionId: (\w+)\n", block)
            principal, = re.findall(r"\n    principalId: (\w+)\.properties\.principalId\n", block)
            self.assertIn("principalType: 'ServicePrincipal'", block)
            actual.append((purposes[principal], *scopes[scope], definitions[role]))
        self.assertEqual(Counter(map(grant_signature, model.DIRECT)), Counter(actual))
        self.assertEqual(6, len(actual))

    def test_every_conditional_grant_matches_the_existing_compiled_contract(self):
        families = {"Microsoft.Storage/storageAccounts/tableServices/tables": ("table", "storageAccountName", "'default', "),
                    "Microsoft.Storage/storageAccounts/blobServices/containers": ("media", "storageAccountName", "'default', "),
                    "Microsoft.ServiceBus/namespaces/queues": ("queue", "serviceBusNamespaceName", "")}
        actual = {}
        for filename in ("preprocessor-host-compiled-contract.json", "reliability-state-compiled-contract.json",
                         "notice-control-state-compiled-contract.json"):
            compiled = json.loads((HERE / filename).read_text())
            for resource in compiled["resources"]:
                if resource["type"] != "Microsoft.Authorization/roleAssignments":
                    continue
                p = resource["properties"]
                self.assertEqual({"roleDefinitionId", "principalId", "principalType"}, p.keys())
                self.assertEqual("ServicePrincipal", p["principalType"])
                condition, = re.findall(r"^\[variables\('(\w+)'\)\]$", resource["condition"])
                purpose, = re.findall(r"^\[reference\(resourceId\('Microsoft.ManagedIdentity/userAssignedIdentities', parameters\('(\w+)IdentityName'\)\), '2024-11-30'\).principalId\]$", p["principalId"])
                variable, = re.findall(r"^\[variables\('(\w+)'\)\]$", p["roleDefinitionId"])
                role, = re.findall(r"^\[subscriptionResourceId\('Microsoft.Authorization/roleDefinitions', '([a-f0-9-]+)'\)\]$", compiled["variables"][variable])
                resource_type, parameter, default, name = re.fullmatch(r"\[resourceId\('([^']+)', parameters\('([^']+)'\), ('default', )?'([^']+)'\)\]", resource["scope"]).groups()
                family, expected_parameter, expected_default = families[resource_type]
                self.assertEqual((expected_parameter, expected_default), (parameter, default or ""))
                actual.setdefault(condition, []).append((purpose, family, name, role))
        expected = {"admitted": model.PREPROCESSOR, **{k + "Enabled": v for k, v in model.PREPARED.items()}}
        self.assertEqual({key: Counter(map(grant_signature, grants)) for key, grants in expected.items()},
                         {key: Counter(grants) for key, grants in actual.items()})
        self.assertEqual(22, sum(map(len, actual.values())))


class MixedRouteEvidenceTests(TestCase):
    def assert_nonoperative(self, result):
        for name in ("effectiveDataPlaneAuthorityProven", "representativeRuntimeAcceptance", "resourceMutation", "deploymentAuthorized"):
            self.assertIs(result[name], False, name)

    def assert_unconfirmed(self, result):
        self.assertEqual("unconfirmed", result["comparison"])
        for name in ("expectedAssignmentsPresent", "unexpectedNamedAssignmentsPresent", "unexpectedVisibleQueueAssignmentsPresent", "designatedTestOwnerObserved"):
            self.assertIsNone(result[name], name)
        self.assert_nonoperative(result)

    def test_disjoint_environments_same_selected_model(self):
        qa, prod = plan(), plan("PROD")
        qa_rows, prod_rows = expected_rows(qa), expected_rows(prod)
        a, b = compare(qa, qa_rows), compare(prod, prod_rows)
        self.assertEqual(a, b)
        self.assertEqual("matched-selected-model", a["comparison"])
        self.assertEqual(28, len(a["expectedAssignmentsPresent"]))
        self.assertTrue(all(a["expectedAssignmentsPresent"].values()))
        self.assert_nonoperative(a)
        self.assertTrue(set(model.selected_grants(qa)).isdisjoint(model.selected_grants(prod)))
        self.assert_unconfirmed(compare(qa, prod_rows))
        rendered = json.dumps(a)
        for text in (qa.group, qa.subscription, qa.storage_account, qa.namespace, *qa.principals):
            self.assertNotIn(text, rendered)

    def test_complete_absence_and_optional_model_difference(self):
        selected = plan(all_prepared=False)
        rows = expected_rows(selected)
        result = compare(selected, rows)
        self.assertEqual("matched-selected-model", result["comparison"])
        self.assertEqual(20, len(result["expectedAssignmentsPresent"]))
        result = compare(selected, rows[:-1])
        self.assertEqual("different", result["comparison"])
        self.assertEqual(19, sum(result["expectedAssignmentsPresent"].values()))
        self.assertIs(result["unexpectedNamedAssignmentsPresent"], False)
        self.assertTrue(all(v is False for v in compare(selected, [])["expectedAssignmentsPresent"].values()))
        # Never assume another prepared capability is enabled just from a grant.
        g = model.PREPARED["notices"][0]
        extra = raw_row(selected, 999, selected.principals[0], selected.resource(g.family, g.resource), g.role)
        result = compare(selected, rows + [extra])
        self.assertEqual("different", result["comparison"])
        self.assertIs(result["unexpectedNamedAssignmentsPresent"], True)
        self.assert_nonoperative(result)

    def test_read_completeness_scope_and_identity_are_independent(self):
        selected = plan()
        rows = expected_rows(selected)
        for change in ({"direct_group": plan("PROD").group}, {"inherited_query_group": None},
                       {"scoped_identity_binding_verified": 1}, {"complete_direct": False}, {"complete_inherited": None}):
            with self.subTest(change=change):
                self.assert_unconfirmed(compare(selected, rows, **change))
        for envelope in ({"value": rows, "nextLink": "more"}, {"value": rows, "nextLink": False}, {"value": rows, "nextLink": ""},
                         {"value": rows, "error": {}}, {"value": None}, {"value": [rows[0]] * 513}):
            self.assert_unconfirmed(compare(selected, envelope))
        self.assert_unconfirmed(compare(selected, rows, {"value": []}))
        self.assertEqual("matched-selected-model", compare(selected, {"value": rows, "nextLink": None})["comparison"])

    def test_named_broad_group_and_duplicate_assignments_are_not_matches(self):
        selected = plan()
        rows = expected_rows(selected)
        for extra in (raw_row(selected, 997, selected.principals[3], selected.bus, model.BUS_SENDER),
                      raw_row(selected, 997, selected.principals[3], selected.group, model.BLOB_WRITER),
                      raw_row(selected, 997, selected.principals[0], selected.resource("table", "PreprocessInputs"), model.TABLE_WRITER)):
            same_group = extra["properties"]["scope"] == selected.group
            result = compare(selected, rows + [extra], [inherited_row(extra)] if same_group else [])
            self.assertEqual("different", result["comparison"])
            self.assertIs(result["unexpectedNamedAssignmentsPresent"], True)
        self.assert_unconfirmed(compare(selected, rows + [rows[0]]))
        broad = raw_row(selected, 998, selected.principals[3], selected.subscription, model.BUS_OWNER)
        result = compare(selected, rows, [inherited_row(broad)])
        self.assertEqual("different", result["comparison"])
        self.assertIs(result["unexpectedNamedAssignmentsPresent"], True)
        self.assertIs(result["unexpectedVisibleQueueAssignmentsPresent"], True)

    def test_same_group_assignment_in_two_reads_must_be_coherent(self):
        selected = plan()
        rows = expected_rows(selected)
        assignment = raw_row(selected, 994, ident(888), selected.group, model.BUS_RECEIVER)
        result = compare(selected, rows + [assignment], [inherited_row(assignment)])
        self.assertEqual("different", result["comparison"])
        self.assertIs(result["unexpectedVisibleQueueAssignmentsPresent"], True)
        conditional = deepcopy(assignment)
        conditional["properties"]["condition"] = "fictional condition A"
        inherited = inherited_row(conditional)
        inherited["condition"] = "fictional condition B"
        self.assert_unconfirmed(compare(selected, rows + [conditional], [inherited]))
        self.assert_unconfirmed(compare(selected, rows + [assignment]))
        self.assert_unconfirmed(compare(selected, rows, [inherited_row(assignment)]))
        self.assert_unconfirmed(compare(selected, rows + [assignment], [{**inherited_row(assignment), "type": "other"}]))
        self.assert_unconfirmed(compare(selected, rows, [inherited, inherited]))

    def test_exact_selected_grant_needs_unconditional_service_principal(self):
        selected = plan()
        rows = expected_rows(selected)
        for field, value in (("condition", "fictional restriction"), ("conditionVersion", "2.0"),
                             ("delegatedManagedIdentityResourceId", "other"), ("principalType", "User")):
            changed = deepcopy(rows)
            changed[0]["properties"][field] = value
            result = compare(selected, changed)
            self.assertEqual("different", result["comparison"])
            self.assertIs(result["unexpectedNamedAssignmentsPresent"], True)
            self.assertFalse(all(result["expectedAssignmentsPresent"].values()))
            self.assertNotIn(value, json.dumps(result))
        for field, value in (("condition", False), ("conditionVersion", 0), ("delegatedManagedIdentityResourceId", [])):
            changed = deepcopy(rows)
            changed[0]["properties"][field] = value
            self.assert_unconfirmed(compare(selected, changed))

    def test_only_the_specific_designated_human_subscription_grant_is_excepted(self):
        selected = plan(designated=True)
        rows = expected_rows(selected)
        admin = raw_row(selected, 106, ident(105), selected.subscription, model.BUS_OWNER, "User")
        result = compare(selected, rows, [inherited_row(admin)])
        self.assertEqual("matched-selected-model", result["comparison"])
        self.assertIs(result["designatedTestOwnerObserved"], True)
        self.assert_nonoperative(result)
        for extra in (raw_row(selected, 107, ident(105), selected.subscription, model.BUS_OWNER, "User"),
                      raw_row(selected, 106, ident(105), selected.subscription, model.BUS_OWNER, "Group"),
                      raw_row(selected, 106, ident(105), selected.subscription, model.BUS_OWNER, "User", conditionVersion="2.0")):
            result = compare(selected, rows, [inherited_row(extra)])
            self.assertEqual("different", result["comparison"])
            self.assertIs(result["designatedTestOwnerObserved"], False)
        self.assert_unconfirmed(compare(replace(selected, designated_test_owner=(selected.principals[3], ident(106))), rows))
        prod = plan("PROD")
        self.assert_unconfirmed(compare(replace(prod, designated_test_owner=(ident(205), ident(206))), expected_rows(prod)))
        self.assertIs(compare(selected, rows)["designatedTestOwnerObserved"], False)

    def test_unrelated_visible_queue_roles_at_either_queue_or_ancestor(self):
        selected = plan()
        rows = expected_rows(selected)
        for scope in (selected.resource("queue", model.DISPATCH), selected.resource("queue", model.PREPROCESS), selected.bus, selected.group, selected.subscription):
            g = raw_row(selected, 996, ident(888), scope, model.BUS_SENDER)
            if scope == selected.subscription:
                result = compare(selected, rows, [inherited_row(g)])
            elif scope == selected.group:
                result = compare(selected, rows + [g], [inherited_row(g)])
            else:
                result = compare(selected, rows + [g])
            self.assertEqual("different", result["comparison"])
            self.assertIs(result["unexpectedVisibleQueueAssignmentsPresent"], True)
        other = raw_row(selected, 996, ident(888), selected.resource("queue", "other-queue"), model.BUS_OWNER)
        result = compare(selected, rows + [other])
        self.assertEqual("matched-selected-model", result["comparison"])
        self.assert_nonoperative(result)

    def test_invalid_or_uncertain_coordinates_do_not_prove_match(self):
        selected = plan()
        rows = expected_rows(selected)
        for invalid in (replace(selected, subscription_id="not-a-guid"), replace(selected, resource_group="bad\n"),
                        replace(selected, resource_group="bad."), replace(selected, storage_account="OTHER"),
                        replace(selected, namespace="UPPER-case"), replace(selected, prepared=frozenset()),
                        replace(selected, principals=(selected.principals[0],) * 4)):
            result = model.compare(invalid, {"value": rows}, [], direct_group=selected.group,
                                   inherited_query_group=selected.group, scoped_identity_binding_verified=True,
                                   complete_direct=True, complete_inherited=True)
            self.assert_unconfirmed(result)
        for field, value in (("principalId", "not-a-guid"), ("roleDefinitionId", plan("PROD").subscription + model.DEFINITION + model.BUS_OWNER),
                             ("scope", selected.group + "/providers/../foo"),
                             ("scope", selected.bus + "/queues"), ("principalType", None)):
            changed = deepcopy(rows)
            changed[0]["properties"][field] = value
            self.assert_unconfirmed(compare(selected, changed))
        for field, value in (("name", None), ("id", rows[0]["id"] + "\n"), ("type", "Microsoft.Authorization/ſoleAssignments")):
            changed = deepcopy(rows)
            changed[0][field] = value
            self.assert_unconfirmed(compare(selected, changed))

    def test_conflicting_or_aliased_authority_fields_never_qualify(self):
        selected = plan()
        rows = expected_rows(selected)
        for changes in ({"principalId": ident(999)}, {"condition": "other authority"},
                        {"Condition": "other authority"}, {"scope": selected.subscription},
                        {"systemData": {"principalId": ident(999)}}):
            altered = deepcopy(rows)
            altered[0].update(changes)
            self.assert_unconfirmed(compare(selected, altered))
        for field in ("Condition", "PrincipalId", "Scope", "RoleDefinitionId", "properties"):
            changed = deepcopy(rows)
            changed[0]["properties"][field] = "fictional contradictory marker"
            self.assert_unconfirmed(compare(selected, changed))
        foreign = raw_row(selected, 993, ident(888), selected.group, model.BUS_RECEIVER)
        for changes in ({"properties": {"principalId": selected.principals[0]}},
                        {"ConditionVersion": "2.0"}, {"PrincipalId": ident(999)},
                        {"roleDefinitionName": "unexpected lookup result"}):
            inherited = {**inherited_row(foreign), **changes}
            self.assert_unconfirmed(compare(selected, rows + [foreign], [inherited]))

    def test_documented_non_authority_metadata_does_not_leak_or_replace_scope(self):
        selected = plan()
        rows = expected_rows(selected)
        for row in rows:
            row["properties"].update(description="fictional private marker", createdBy=ident(987),
                                     updatedBy=None, createdOn="2026-01-01T00:00:00Z")
            row["systemData"] = {"createdAt": "2026-01-01T00:00:00Z", "createdByType": "Application"}
        result = compare(selected, rows)
        self.assertEqual("matched-selected-model", result["comparison"])
        self.assertNotIn("fictional private marker", json.dumps(result))
        self.assertNotIn(ident(987), json.dumps(result))
        normal = raw_row(selected, 993, ident(888), selected.group, model.TABLE_READER, "User")
        inherited = {**inherited_row(normal), "description": "read metadata only", "principalName": "",
                     "roleDefinitionName": None, "type": normal["type"], "name": normal["name"]}
        self.assertEqual("matched-selected-model", compare(selected, rows + [normal], [inherited])["comparison"])
        altered = deepcopy(rows)
        altered[0]["properties"]["description"] = {"principalId": ident(999)}
        self.assert_unconfirmed(compare(selected, altered))

    def test_known_provider_scope_shapes_are_typed_not_unrelated_by_default(self):
        selected = plan()
        rows = expected_rows(selected)
        storage = selected.group + "/providers/Microsoft.Storage/storageAccounts/" + selected.storage_account
        invalid = (selected.bus + "/queues/invalid@name", selected.bus + "/queues/_bad",
                   selected.bus + "/queues/fictional/other/child", selected.bus + "/unrecognized/child",
                   selected.group + "/providers/Microsoft.ServiceBus/namespaces/x",
                   storage + "/blobServices/default/containers/bad--name",
                   storage + "/blobServices/default/containers/bad@name",
                   storage + "/tableServices/default/tables/1invalid",
                   storage + "/tableServices/alternate/tables/ValidTable",
                   storage + "/unsupported/other", selected.group + "/providers/Microsoft.Storage/storageAccounts/x")
        for scope in invalid:
            with self.subTest(scope=scope):
                extra = raw_row(selected, 993, ident(888), scope, model.BUS_SENDER)
                self.assert_unconfirmed(compare(selected, rows + [extra]))
        # The known other queue and storage child are not ancestors of a selected queue.
        for scope in (selected.bus + "/queues/other_q.1", storage + "/fileServices/default/shares/other-share",
                      storage + "/tableServices/default/tables/OtherTable"):
            extra = raw_row(selected, 993, ident(888), scope, model.BUS_SENDER)
            self.assertEqual("matched-selected-model", compare(selected, rows + [extra])["comparison"])

    def test_case_normalization_is_ascii_and_literal(self):
        selected = plan()
        rows = expected_rows(selected)
        for row in rows:
            for field in ("id", "name", "type"):
                row[field] = row[field].upper()
            for field in ("scope", "principalId", "roleDefinitionId"):
                row["properties"][field] = row["properties"][field].upper()
        self.assertEqual("matched-selected-model", compare(selected, rows, direct_group=selected.group.upper())["comparison"])
        foreign = raw_row(selected, 990, ident(999), "/providers/Microsoft.Management/managementGroups/fictional", model.BUS_OWNER)
        self.assert_unconfirmed(compare(selected, rows, [inherited_row(foreign)]))
