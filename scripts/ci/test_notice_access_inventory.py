"""#178. Fictional ARM reads under the ordinary, existing TEST identity model."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import os
from pathlib import Path
import re
import unittest
from unittest.mock import patch
from uuid import UUID

import notice_access_inventory as notice


def identifier(n):
    return str(UUID(int=n))


SUB, TENANT, CALLER, EDGE, DISPATCHER = map(identifier, range(1, 6))
SCOPE = f"/subscriptions/{SUB}/resourceGroups/rg-intelliman-test/providers/"
ID_TYPE = "Microsoft.ManagedIdentity/userAssignedIdentities"
EDGE_ID = SCOPE + ID_TYPE + "/intelliman-edge-storage-test-identity"
SENDER_ID = SCOPE + ID_TYPE + "/intelliman-dispatcher-test-identity"
TABLE = SCOPE + "Microsoft.Storage/storageAccounts/intellimanstdtest/tableServices/default/tables/"
NOTICES, CONTROL = TABLE + "SessionRecoveryNotices", TABLE + "RecoveryControl"
ROLE = "/providers/Microsoft.Authorization/roleAssignments"
WRITER = "/providers/Microsoft.Authorization/roleDefinitions/0a9a7e1f-b9d0-4cc4-a60d-0319b160aaa3"
ENV = {
    "GITHUB_REPOSITORY": "niobium-nz/intelliman", "GITHUB_REPOSITORY_ID": "1495945697",
    "GITHUB_REF": "refs/heads/main", "GITHUB_REF_PROTECTED": "true", "GITHUB_EVENT_NAME": "workflow_run",
    "GITHUB_WORKFLOW_REF": "niobium-nz/intelliman/.github/workflows/azure-test-feature.yml@refs/heads/main",
    "GITHUB_WORKFLOW_SHA": "a"*40, "GITHUB_SHA": "a"*40, "GITHUB_RUN_ID": "123", "GITHUB_RUN_ATTEMPT": "1",
    "VERIFIED_LANE": "main", "VERIFIED_SHA": "a"*40, "CI_RUN": "120", "CI_ATTEMPT": "1",
    "EXPECTED_TENANT": TENANT, "EXPECTED_SUBSCRIPTION": SUB, "EXPECTED_CLIENT": CALLER,
    "RESOURCE_GROUP": "rg-intelliman-test", "LOCATION": "westus2", "AZURE_RESOURCE_PREFIX": "intelliman",
}


def resource(path, kind, **props):
    return {"id": path, "name": path.split("/")[-1], "type": kind, "properties": props}


def assignment(path, principal, name):
    return resource(path + ROLE + "/" + name, "Microsoft.Authorization/roleAssignments",
                    scope=path, principalId=principal, principalType="ServicePrincipal",
                    roleDefinitionId="/subscriptions/" + SUB + WRITER, condition=None, conditionVersion=None)


class Fixture:
    def __init__(self):
        self.calls = []
        self.items = {}
        for path, principal, client in ((EDGE_ID, EDGE, identifier(6)), (SENDER_ID, DISPATCHER, identifier(7))):
            obj = resource(path, ID_TYPE, clientId=client, principalId=principal, tenantId=TENANT)
            self.items[path, None] = dict(obj, location="West US 2")
        self.items[EDGE_ID, None]["tags"] = {"purpose": "intelliman-edge-storage-test"}
        for path in (NOTICES, CONTROL):
            self.items[path, None] = resource(path, "Microsoft.Storage/storageAccounts/tableServices/tables",
                                             tableName=path.split("/")[-1], signedIdentifiers=[])
        self.items[NOTICES + ROLE, EDGE] = {"value": [assignment(NOTICES, EDGE, identifier(8))]}
        self.items[NOTICES + ROLE, DISPATCHER] = {"value": [assignment(NOTICES, DISPATCHER, identifier(9))]}
        self.items[CONTROL + ROLE, DISPATCHER] = {"value": [assignment(CONTROL, DISPATCHER, identifier(10))]}
        self.items[CONTROL + ROLE, EDGE] = {"value": []}

    def get(self, path, version, *, principal=None):
        expected = "2022-04-01" if principal else "2024-11-30" if path in (EDGE_ID, SENDER_ID) else "2024-01-01"
        assert version == expected and (path, principal) in self.items and (path, principal) not in self.calls
        self.calls.append((path, principal))
        body = self.items[path, principal]
        return (body, None) if isinstance(body, str) else ("Read", deepcopy(body))


class NoticeWorkflowTests(unittest.TestCase):
    def test_only_verified_first_attempt_main_observes_after_direct_inventory(self):
        workflows = Path(__file__).resolve().parents[2] / ".github/workflows"
        if not workflows.is_dir():
            self.skipTest("Workflow sources are absent in a scripts/ci sparse checkout")
        source = (workflows / "azure-test-feature.yml").read_text(encoding="utf-8")
        command = "scripts/ci/notice_access_inventory.py"
        self.assertEqual(source.count(command), 1)

        # Scope checks to individual inventory steps. The source job has its
        # own checkout and the Direct step shares several environment names.
        inventory = re.split(r"(?m)^  \S", source.split("\n  inventory:\n", 1)[1], maxsplit=1)[0]
        job, *steps = inventory.split("\n      - ")
        self.assertIn("    needs: source\n", job)
        self.assertIn("github.ref == 'refs/heads/main' && github.ref_protected", job)
        self.assertIn("    environment:\n      name: test\n      deployment: false", job)

        def step_index(marker):
            matches = [i for i, step in enumerate(steps) if marker in step]
            self.assertEqual(len(matches), 1, marker)
            return matches[0]

        checkout = step_index("uses: actions/checkout@")
        login = step_index("uses: azure/login@")
        direct = step_index("scripts/ci/azure_feature.py")
        observe = step_index(command)
        self.assertTrue(checkout < login < direct < observe)
        for setting in ("ref: ${{ github.sha }}", "persist-credentials: false", "sparse-checkout: scripts/ci"):
            self.assertIn("          " + setting, steps[checkout].splitlines())

        step = steps[observe]
        guard = re.findall(r"(?m)^        if: >-\n((?:          .+\n)+)", step)
        self.assertEqual([" ".join(value.split()) for value in guard], [
            "needs.source.outputs.lane == 'main' && needs.source.outputs.commit == github.sha && "
            "github.run_attempt == 1 && github.event.workflow_run.run_attempt == 1"])
        env = step.split("\n        env:\n", 1)[1].split("\n        run: |", 1)[0]
        self.assertCountEqual([line.strip() for line in env.splitlines()], [
            "EXPECTED_TENANT: ${{ secrets.AZURE_TENANT_ID }}", "EXPECTED_SUBSCRIPTION: ${{ secrets.AZURE_SUBSCRIPTION_ID }}",
            "EXPECTED_CLIENT: ${{ secrets.AZURE_CLIENT_ID }}", "RESOURCE_GROUP: ${{ vars.AZURE_RESOURCE_GROUP }}",
            "LOCATION: ${{ vars.AZURE_LOCATION }}", "AZURE_RESOURCE_PREFIX: intelliman",
            "VERIFIED_SHA: ${{ needs.source.outputs.commit }}", "VERIFIED_LANE: ${{ needs.source.outputs.lane }}",
            "CI_RUN: ${{ github.event.workflow_run.id }}", "CI_ATTEMPT: ${{ github.event.workflow_run.run_attempt }}"])
        self.assertIn('          set -euo pipefail\n          test "$(git rev-parse HEAD)" = "$GITHUB_SHA"\n'
                      '          python3 -B -E -s ' + command + ' | tee -a "$GITHUB_STEP_SUMMARY"', step)


class NoticeAccessTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, ENV, clear=True))
        self.enterContext(patch("subprocess.run", side_effect=AssertionError("No external commands")))
        self.cli = self.enterContext(patch.object(notice.azure, "az", side_effect=self.az))

    def az(self, *args):
        if args == ("account", "show"):
            return {"environmentName": "AzureCloud", "state": "Enabled", "id": SUB, "tenantId": TENANT,
                    "user": {"name": CALLER, "type": "servicePrincipal"}}
        if args == ("group", "show", "--name", "rg-intelliman-test"):
            return {"id": SCOPE.removesuffix("/providers/"), "location": "westus2"}
        self.assertEqual(args, ("account", "get-access-token", "--resource", "https://management.azure.com/",
                                "--subscription", SUB, "--query", "accessToken"))
        return "fictional-private-value"

    def result(self, f):
        with patch.object(notice, "ArmReader", return_value=f) as reader, redirect_stdout(StringIO()) as logs:
            output = notice.report(os.environ)
        reader.assert_called_once_with("fictional-private-value")
        self.assertEqual("", logs.getvalue())
        self.assertEqual(output, {"schema": 1, "environment": "TEST", "source": "a"*40, "run": 123,
                                  "ciRun": 120, "attempt": 1, "ciAttempt": 1,
                                  "noticeAndControlModel": output["noticeAndControlModel"],
                                  "dataPlaneRead": False, "effectiveAccessVerified": False,
                                  "runtimeVerified": False, "partitionOwnershipVerified": False,
                                  "resourceMutation": False})
        for value in (SUB, TENANT, EDGE, DISPATCHER, CALLER, "fictional-private-value", "roleAssignments"):
            self.assertNotIn(value, json.dumps(output))
        return output["noticeAndControlModel"]

    def test_normal_role_matrix_without_data_plane_reads(self):
        f = Fixture()
        f.items[NOTICES + ROLE, EDGE]["value"][0]["properties"]["roleDefinitionId"] = WRITER
        self.assertEqual(notice.MATCH, self.result(f))
        self.assertCountEqual(f.items.keys(), f.calls)
        self.assertEqual(8, len(f.calls))
        # Keep this narrow check in sync with the independent Direct access inventory.
        grants = {(g.purpose, g.path, g.role) for g in notice.access.prepared_state_grants(SCOPE)
                  if g.path in (NOTICES, CONTROL)}
        self.assertEqual(grants, {(owner, TABLE + name, notice.access.TABLE_WRITER)
                                  for name, owners in notice.WRITERS.items() for owner in owners})

    def test_workflow_source_and_attempt_admitted_before_login(self):
        for key, value in (("GITHUB_REPOSITORY", "other/repo"), ("GITHUB_REPOSITORY_ID", "10"),
                           ("GITHUB_REF", "refs/heads/feature/other"), ("GITHUB_REF_PROTECTED", "false"),
                           ("GITHUB_WORKFLOW_REF", "other"), ("GITHUB_EVENT_NAME", "workflow_dispatch"),
                           ("GITHUB_RUN_ATTEMPT", "2"), ("CI_ATTEMPT", "2"), ("VERIFIED_LANE", "feature"),
                           ("VERIFIED_SHA", "b"*40), ("GITHUB_WORKFLOW_SHA", "b"*40),
                           ("CI_RUN", "123"), ("GITHUB_RUN_ID", "1\n"), ("CI_RUN", "099")):
            with self.subTest(key=key), patch.dict(os.environ, {key: value}), self.assertRaises(ValueError):
                notice.report(os.environ)
        self.cli.assert_not_called()

    def test_wrong_test_scope_or_deployment_client_stops_before_token_request(self):
        for key, value in (("EXPECTED_CLIENT", identifier(90)), ("RESOURCE_GROUP", "rg-intelliman-prod"),
                           ("EXPECTED_SUBSCRIPTION", identifier(99)), ("EXPECTED_TENANT", identifier(100))):
            with self.subTest(key=key), patch.dict(os.environ, {key: value}), self.assertRaises((ValueError, RuntimeError)):
                notice.report(os.environ)
        self.assertFalse(any("get-access-token" in c.args for c in self.cli.call_args_list))

    def test_access_denied_unknown_or_missing_is_not_a_match(self):
        for key in Fixture().items:
            for error in ("NotFound", "ManagementAccessDenied", "Unconfirmed"):
                f = Fixture()
                f.items[key] = error
                with self.subTest(key=key, error=error):
                    self.assertEqual(notice.UNKNOWN, self.result(f))

    def test_crossed_resources_and_identities_are_held(self):
        for path, fields in (
            (EDGE_ID, {"id": SENDER_ID}), (EDGE_ID, {"location": "westus"}),
            (EDGE_ID, {"tags": {"purpose": "intelliman-edge-publisher-test"}}),
            (SENDER_ID, {"type": "other"}), (SENDER_ID, {"name": "other"}),
            (CONTROL, {"id": NOTICES}), (NOTICES, {"name": "sessionrecoverynotices"}),
            (NOTICES, {"type": "Microsoft.Storage/storageAccounts"}),
        ):
            f = Fixture()
            f.items[path, None].update(fields)
            self.assertEqual(notice.UNKNOWN, self.result(f))
        for path, fields in (
            (SENDER_ID, {"tenantId": identifier(10)}), (SENDER_ID, {"principalId": EDGE}),
            (SENDER_ID, {"clientId": CALLER}), (SENDER_ID, {"clientId": EDGE}),
            (EDGE_ID, {"principalId": identifier(0)}), (SENDER_ID, {"clientId": DISPATCHER}),
            (CONTROL, {"tableName": "SessionRecoveryNotices"}), (CONTROL, {"signedIdentifiers": ["unknown"]}),
        ):
            f = Fixture()
            f.items[path, None]["properties"].update(fields)
            self.assertEqual(notice.UNKNOWN, self.result(f))

    def test_only_complete_exact_unconditional_writer_bindings(self):
        for fields in ({"conditionVersion": "2.0"}, {"condition": False}, {"condition": "private"},
                       {"delegatedManagedIdentityResourceId": EDGE_ID}, {"principalType": "User"},
                       {"principalId": EDGE}, {"roleDefinitionId": "/subscriptions/" + TENANT + WRITER},
                       {"scope": NOTICES}, {"scope": TABLE.split("/tableServices")[0]},
                       {"roleDefinitionId": WRITER + "/extra"}, {"roleDefinitionId": notice.access.TABLE_READER}):
            f = Fixture()
            f.items[CONTROL + ROLE, DISPATCHER]["value"][0]["properties"].update(fields)
            with self.subTest(fields=fields):
                self.assertEqual(notice.UNKNOWN, self.result(f))
        for fields in ({"id": "wrong"}, {"type": "other"}, {"name": identifier(0)}):
            f = Fixture()
            f.items[CONTROL + ROLE, DISPATCHER]["value"][0].update(fields)
            self.assertEqual(notice.UNKNOWN, self.result(f))

    def test_unexpected_edge_grant_duplicate_missing_or_partial_page(self):
        for page in ({"value": []}, {"nextLink": "https://example.invalid"},
                     {"value": [assignment(CONTROL, DISPATCHER, identifier(8))]},
                     {"value": [assignment(CONTROL, DISPATCHER, identifier(10))]*2}):
            f = Fixture()
            f.items[CONTROL + ROLE, DISPATCHER].update(page)
            self.assertEqual(notice.UNKNOWN, self.result(f))
        for page in ({"value": [assignment(CONTROL, EDGE, identifier(30))]}, {"value": None}, {},
                     {"value": [], "nextLink": "https://example.invalid"}):
            f = Fixture()
            f.items[CONTROL + ROLE, EDGE] = page
            self.assertEqual(notice.UNKNOWN, self.result(f))

    def test_late_response_is_held_and_no_further_reads_start(self):
        f = Fixture()
        ticks = iter([0, 0, 60])
        with self.assertRaises(ValueError):
            notice.observe(f, SCOPE, TENANT, CALLER, now=lambda: next(ticks))
        self.assertEqual(f.calls, [(EDGE_ID, None)])
