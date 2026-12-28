"""Fictional ARM responses only; no Azure or data-plane requests."""
import base64
from copy import deepcopy
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, Mock, patch
from urllib.parse import parse_qs, urlsplit

import edge_handoff_foundation_inventory as m

SUB, TENANT, CLIENT, DEPLOY, EDGE_CLIENT, EDGE, ASSIGNMENT = [
    str(i) * 8 + "-" + str(i) * 4 + "-" + str(i) * 4 + "-" + str(i) * 4 + "-" + str(i) * 12 for i in range(1,8)]


def bearer(**changes):
    claims = dict(tid=TENANT, appid=CLIENT, oid=DEPLOY, exp=2000, nbf=10, idtyp="app")
    claims.update(changes)
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return "fictional." + payload + ".signature"


def resource(path, kind, properties, **extra):
    return dict(id=path, name=path.rsplit("/", 1)[1], type=kind, properties=properties, **extra)


def assignment(scope, person, role, **extra):
    return {"id": scope + "/providers/Microsoft.Authorization/roleAssignments/" + ASSIGNMENT,
            "name": ASSIGNMENT, "properties": {
                "scope": scope, "principalId": person, "principalType": "ServicePrincipal",
                "roleDefinitionId": "/subscriptions/" + SUB + "/providers/Microsoft.Authorization/roleDefinitions/" + role,
                **extra}}


class Fixture:
    def __init__(self, stage):
        self.scope = "/subscriptions/" + SUB + "/resourceGroups/rg-intelliman-" + stage.lower() + "/providers/"
        self.storage = self.scope + "Microsoft.Storage/storageAccounts/intellimanstd" + stage.lower()
        self.blobs = self.storage + "/blobServices/default"
        self.edge = self.scope + "Microsoft.ManagedIdentity/userAssignedIdentities/intelliman-edge-storage-" + stage.lower() + "-identity"
        self.rows, self.calls, self.stage = {}, [], stage
        self.rows[(self.storage, None)] = ("Read", resource(self.storage, "Microsoft.Storage/storageAccounts", {
            "publicNetworkAccess": "Enabled", "networkAcls": {"defaultAction": "Allow"},
            "allowBlobPublicAccess": False, "allowSharedKeyAccess": False,
            "supportsHttpsTrafficOnly": True, "minimumTlsVersion": "TLS1_2", "provisioningState": "Succeeded"},
            location="westus2"))
        self.rows[(self.edge, None)] = ("Read", resource(self.edge, "Microsoft.ManagedIdentity/userAssignedIdentities", {
            "tenantId": TENANT, "clientId": EDGE_CLIENT, "principalId": EDGE}, location="westus2"))
        self.rows[(self.blobs, None)] = ("Read", resource(self.blobs, "Microsoft.Storage/storageAccounts/blobServices", {}))
        self.handoffs, self.receipts = (self.blobs + "/containers/" + n for n in ("routing-edge-handoffs", "edge-control-receipts"))
        for path, first, second in ((self.handoffs, m.CONTRIBUTOR, m.READER), (self.receipts, m.READER, m.CONTRIBUTOR)):
            self.rows[(path, None)] = ("Read", resource(path, "Microsoft.Storage/storageAccounts/blobServices/containers",
                                                       {"publicAccess": "None"}))
            for person, role in ((DEPLOY, first), (EDGE, second)):
                self.role(path, person, {"value": [assignment(path, person, role)]})
    def role(self, path, person, body):
        self.rows[(path + "/providers/Microsoft.Authorization/roleAssignments", person)] = ("Read", body)
    def get(self, path, version, *, principal=None):
        self.calls.append((path, version, principal))
        assert path.startswith(self.scope)
        assert (version == m.ROLE_API) == (principal is not None)
        return self.rows[(path, principal)]
    def run(self, token=None):
        return m.inspect(self.scope, self.stage, TENANT, CLIENT, token or bearer(), self, 1000)


class InventoryTests(unittest.TestCase):
    def test_test_prod_using_same_projection(self):
        for stage in ("TEST", "PROD"):
            f = Fixture(stage)
            result = f.run()
            self.assertTrue(result["deploymentIdentityVerified"])
            self.assertTrue(m.observations_complete(result))
            self.assertEqual("VerifiedPresent", result["edgeStorageIdentity"])
            self.assertEqual(9, len(f.calls))
            for row in result["containers"].values():
                self.assertIs(row["private"], True)
                for label in ("deploymentGrant", "edgeGrant"):
                    self.assertEqual({"observation": "VerifiedComplete", "expectedExactGrant": "ExactPresent",
                                      "directInheritedBlobRolePresent": False, "otherDirectExactBlobRolePresent": False}, row[label])
            rendered = json.dumps(result)
            for value in (SUB, TENANT, CLIENT, DEPLOY, EDGE_CLIENT, EDGE, ASSIGNMENT, bearer()):
                self.assertNotIn(value, rendered)

    def test_inherited_other_and_conditional_not_exact_grant(self):
        f = Fixture("PROD")
        f.role(f.handoffs, DEPLOY, {"value": [assignment(f.storage, DEPLOY, m.CONTRIBUTOR)]})
        f.role(f.handoffs, EDGE, {"value": [assignment(f.handoffs, EDGE, m.OWNER)]})
        f.role(f.receipts, DEPLOY, {"value": [assignment(f.receipts, DEPLOY, m.READER, condition="fictional", conditionVersion="2.0")]})
        row = f.run()["containers"]
        self.assertEqual("VerifiedAbsent", row["routing-edge-handoffs"]["deploymentGrant"]["expectedExactGrant"])
        self.assertTrue(row["routing-edge-handoffs"]["deploymentGrant"]["directInheritedBlobRolePresent"])
        self.assertTrue(row["routing-edge-handoffs"]["edgeGrant"]["otherDirectExactBlobRolePresent"])
        self.assertEqual("ConditionalOrMultiple", row["edge-control-receipts"]["deploymentGrant"]["expectedExactGrant"])

    def test_pagination_wrong_scope_principal_duplicate_held(self):
        f = Fixture("TEST")
        row = assignment(f.handoffs, DEPLOY, m.CONTRIBUTOR)
        for body in ({"value": [], "nextLink": "https://example.invalid"},
                     {"value": [assignment("/elsewhere", DEPLOY, m.CONTRIBUTOR)]},
                     {"value": [assignment(f.handoffs, EDGE, m.READER)]},
                     {"value": [row, row]}):
            f.role(f.handoffs, DEPLOY, body)
            self.assertEqual(m.UNKNOWN, f.run()["containers"]["routing-edge-handoffs"]["deploymentGrant"]["expectedExactGrant"])
        # Non-path and malformed typed definitions used to escape as
        # IndexError; all such rows are unconfirmed without leaking values.
        for invalid in ("incomplete", "", None, "/providers/Microsoft.Authorization/roleDefinitions/extra/" + m.CONTRIBUTOR):
            malformed = assignment(f.handoffs, DEPLOY, m.CONTRIBUTOR, roleDefinitionId=invalid)
            f.role(f.handoffs, DEPLOY, {"value": [malformed]})
            result = f.run()
            self.assertEqual(m.UNKNOWN, result["containers"]["routing-edge-handoffs"]["deploymentGrant"]["expectedExactGrant"])
            self.assertEqual("ExactPresent", result["containers"]["edge-control-receipts"]["edgeGrant"]["expectedExactGrant"])
        f.rows[(f.handoffs + "/providers/Microsoft.Authorization/roleAssignments", DEPLOY)] = ("ManagementAccessDenied", None)
        report = f.run()["containers"]["routing-edge-handoffs"]["deploymentGrant"]
        self.assertEqual("ManagementAccessDenied", report["observation"])
        self.assertEqual(m.UNKNOWN, report["expectedExactGrant"])

    def test_explicit_delegation_conditions_and_ambiguous_role_pages_never_match(self):
        for stage in ("TEST", "PROD"):
            for field, value in (("condition", "fictional restriction"), ("conditionVersion", "2.0"),
                                 ("delegatedManagedIdentityResourceId", "fictional delegated reference")):
                f = Fixture(stage)
                f.role(f.handoffs, DEPLOY, {"value": [assignment(f.handoffs, DEPLOY, m.CONTRIBUTOR, **{field: value})]})
                result = f.run()
                self.assertEqual("ConditionalOrMultiple", result["containers"]["routing-edge-handoffs"]["deploymentGrant"]["expectedExactGrant"])
                self.assertEqual(m.UNKNOWN, m.public_projection(result))
                self.assertEqual(9, len(f.calls))
                self.assertNotIn(value, json.dumps(result))
            for field, value in (("condition", False), ("conditionVersion", 0), ("delegatedManagedIdentityResourceId", []),
                                 ("Condition", "fictional"), ("PrincipalId", EDGE), ("Error", None)):
                f = Fixture(stage)
                f.role(f.handoffs, DEPLOY, {"value": [assignment(f.handoffs, DEPLOY, m.CONTRIBUTOR, **{field: value})]})
                result = f.run()
                self.assertEqual(m.UNKNOWN, result["containers"]["routing-edge-handoffs"]["deploymentGrant"]["observation"])
                self.assertEqual(m.UNKNOWN, m.public_projection(result))
                self.assertEqual(9, len(f.calls))
            for extra in ({"nextLink": ""}, {"nextLink": False}, {"NextLink": None}, {"error": None}):
                f = Fixture(stage)
                f.role(f.handoffs, DEPLOY, {"value": [assignment(f.handoffs, DEPLOY, m.CONTRIBUTOR)], **extra})
                result = f.run()
                self.assertEqual(m.UNKNOWN, result["containers"]["routing-edge-handoffs"]["deploymentGrant"]["observation"])
                self.assertEqual(m.UNKNOWN, m.public_projection(result))
                self.assertEqual(9, len(f.calls))

    def test_known_role_envelope_metadata_is_typed_and_competing_shapes_refuse(self):
        f = Fixture("TEST")
        row = assignment(f.handoffs, DEPLOY, m.CONTRIBUTOR, description="fictional private metadata",
                         condition=None, conditionVersion="", delegatedManagedIdentityResourceId=None)
        row.update(type="Microsoft.Authorization/roleAssignments", systemData={"createdAt": "2026-01-01T00:00:00Z"})
        f.role(f.handoffs, DEPLOY, {"value": [row], "nextLink": None})
        observed = f.run()
        self.assertEqual("ExpectedModelVerified", m.public_projection(observed))
        self.assertNotIn("fictional private metadata", json.dumps(observed))
        self.assertEqual(9, len(f.calls))
        for extra in ({"type": None}, {"Type": "Microsoft.Authorization/roleAssignments"},
                      {"scope": f.storage}, {"principalId": EDGE}, {"Id": row["id"]},
                      {"systemData": {"principalId": EDGE}}):
            changed = Fixture("TEST")
            changed.role(changed.handoffs, DEPLOY, {"value": [{**row, **extra}]})
            self.assertEqual(m.UNKNOWN, m.public_projection(changed.run()))
        for key in ("Scope", "RoleDefinitionId", "ConditionVersion", "properties"):
            changed = Fixture("TEST")
            bad = deepcopy(row)
            bad["properties"][key] = "fictional conflict"
            changed.role(changed.handoffs, DEPLOY, {"value": [bad]})
            self.assertEqual(m.UNKNOWN, m.public_projection(changed.run()))

    def test_resource_location_and_relevant_policy_aliases_stay_unconfirmed(self):
        for stage in ("TEST", "PROD"):
            for field, value in (("location", "West U S 2"), ("location", "westus2\n"),
                                 ("location", "Weſt US 2"), ("Id", "wrong"), ("Error", None), ("type", None)):
                f = Fixture(stage)
                f.rows[(f.storage, None)][1][field] = value
                self.assertEqual(m.UNKNOWN, m.public_projection(f.run()))
                self.assertEqual(1, len(f.calls))
            for field, value in (("AllowSharedKeyAccess", True), ("Error", None), ("defaultAction", "Deny")):
                f = Fixture(stage)
                f.rows[(f.storage, None)][1]["properties"][field] = value
                self.assertEqual(m.UNKNOWN, m.public_projection(f.run()))
            f = Fixture(stage)
            f.rows[(f.storage, None)][1]["properties"]["networkAcls"]["DefaultAction"] = "Deny"
            self.assertEqual(m.UNKNOWN, m.public_projection(f.run()))
            f = Fixture(stage)
            f.rows[(f.storage, None)][1]["allowSharedKeyAccess"] = True
            self.assertEqual(m.UNKNOWN, m.public_projection(f.run()))
            for field, value in (("PrincipalId", DEPLOY), ("ClientId", CLIENT), ("Error", None)):
                f = Fixture(stage)
                f.rows[(f.edge, None)][1]["properties"][field] = value
                observed = f.run()
                self.assertEqual(m.UNKNOWN, m.public_projection(observed))
                self.assertFalse(any(principal == EDGE for _, _, principal in f.calls))
            f = Fixture(stage)
            f.rows[(f.edge, None)][1]["location"] = "West U S 2"
            self.assertEqual(m.UNKNOWN, m.public_projection(f.run()))
            for which in ("properties", "top"):
                f = Fixture(stage)
                item = f.rows[(f.handoffs, None)][1]
                (item["properties"] if which == "properties" else item)["PublicAccess"] = "Container"
                self.assertEqual(m.UNKNOWN, m.public_projection(f.run()))
            f = Fixture(stage)
            f.rows[(f.storage, None)][1]["location"] = "West US 2"
            f.rows[(f.edge, None)][1]["location"] = "WEST US 2"
            self.assertEqual("ExpectedModelVerified", m.public_projection(f.run()))
            self.assertEqual(9, len(f.calls))

    def test_absent_container_not_absent_roles(self):
        f = Fixture("PROD")
        f.rows[(f.handoffs, None)] = ("NotFound", None)
        result = f.run()
        self.assertTrue(m.observations_complete(result))
        row = result["containers"]["routing-edge-handoffs"]
        self.assertEqual({"observation": "VerifiedAbsent", "private": m.UNKNOWN,
                          "deploymentGrant": None, "edgeGrant": None}, row)
        self.assertFalse(any(path.startswith(f.handoffs + "/") for path, _, _ in f.calls))

    def test_claims_and_identity_separation(self):
        for token in ("opaque", bearer(tid=CLIENT), bearer(exp=1000), bearer(nbf=1001),
                      bearer(azp=EDGE_CLIENT), bearer(idtyp="user")):
            f = Fixture("TEST")
            result = f.run(token)
            self.assertFalse(result["deploymentIdentityVerified"])
            self.assertFalse(m.observations_complete(result))
            self.assertEqual(1, len(f.calls))
        f = Fixture("PROD")
        f.rows[(f.edge, None)][1]["properties"]["principalId"] = DEPLOY
        result = f.run()
        self.assertEqual(m.UNKNOWN, result["edgeStorageIdentity"])
        self.assertIsNone(result["containers"]["routing-edge-handoffs"]["edgeGrant"])
        self.assertFalse(any(principal == EDGE for _, _, principal in f.calls))

    def test_denied_and_malformed_not_absence(self):
        for state in ("ManagementAccessDenied", "NotFound", m.UNKNOWN):
            f = Fixture("TEST")
            f.rows[(f.storage, None)] = (state, None)
            result = f.run()
            self.assertFalse(result["deploymentIdentityVerified"])
            self.assertEqual({}, result["containers"])
            self.assertEqual(1, len(f.calls))
        f = Fixture("TEST")
        f.rows[(f.handoffs, None)][1]["id"] = f.receipts
        row = f.run()["containers"]["routing-edge-handoffs"]
        self.assertEqual(m.UNKNOWN, row["observation"])
        self.assertIsNone(row["deploymentGrant"])

    def test_network_does_not_expose_rule_values(self):
        f = Fixture("PROD")
        p = f.rows[(f.storage, None)][1]["properties"]
        p["publicNetworkAccess"] = "Disabled"
        p["networkAcls"] = {"defaultAction": "Deny", "ipRules": [{"value": "fictional-private"}]}
        result = f.run()
        self.assertEqual("Deny", result["storagePolicy"]["defaultNetworkAction"])
        self.assertNotIn("fictional-private", json.dumps(result))


    def test_public_projection_does_not_distinguish_live_discrepancies(self):
        variants = []
        for kind in ("network", "shared-key", "container", "role", "identity", "inherited"):
            f = Fixture("PROD")
            if kind == "network":
                f.rows[(f.storage, None)][1]["properties"]["minimumTlsVersion"] = "TLS1_0"
            elif kind == "shared-key":
                f.rows[(f.storage, None)][1]["properties"]["allowSharedKeyAccess"] = True
            elif kind == "container":
                f.rows[(f.handoffs, None)] = ("NotFound", None)
            elif kind == "role":
                f.role(f.handoffs, DEPLOY, {"value": []})
            elif kind == "inherited":
                f.role(f.handoffs, DEPLOY, {"value": [assignment(f.storage, DEPLOY, m.CONTRIBUTOR)]})
            else:
                f.rows[(f.edge, None)] = ("ManagementAccessDenied", None)
            variants.append(m.public_projection(f.run()))
        self.assertEqual([m.UNKNOWN] * 6, variants)


class Response(io.BytesIO):
    def __init__(self, status, body, **headers):
        super().__init__(json.dumps(body).encode())
        self.status, self.headers = status, headers
    def getheader(self, key):
        return self.headers.get(key)


class TransportTests(unittest.TestCase):
    def read(self, status, raw, **headers):
        connection = MagicMock()
        connection.getresponse.return_value = Response(status, raw, **headers)
        connect = Mock(return_value=connection)
        value = m.ArmReader("fictional", connect).get("/subscriptions/" + SUB +
            "/providers/Microsoft.Authorization/roleAssignments", m.ROLE_API, principal=DEPLOY)
        connect.assert_called_once_with("management.azure.com", timeout=25)
        method, path = connection.request.call_args.args
        self.assertEqual("GET", method)
        self.assertEqual({"api-version": [m.ROLE_API], "$filter": [f"principalId eq '{DEPLOY}'"]},
                         parse_qs(urlsplit(path).query))
        connection.close.assert_called_once()
        self.assertEqual(1, connection.request.call_count)
        return value

    def test_filter_rejects_invalid_principal_before_connecting(self):
        connect = Mock()
        reader = m.ArmReader("fictional", connect)
        path = f"/subscriptions/{SUB}/providers/Microsoft.Authorization/roleAssignments"
        for principal in ("", "00000000-0000-0000-0000-000000000000", f"'{DEPLOY}'"):
            with self.subTest(principal=principal), self.assertRaises(ValueError):
                reader.get(path, m.ROLE_API, principal=principal)
        connect.assert_not_called()

    def test_one_filtered_GET_no_redirect_or_retry(self):
        self.assertEqual(("Read", {"value": []}), self.read(200, {"value": []}))
        self.assertEqual((m.UNKNOWN, None), self.read(400, {"error": {"code": "InvalidFilter"}}))
        self.assertEqual(("ManagementAccessDenied", None), self.read(403, {"private": "do not read"}))
        self.assertEqual((m.UNKNOWN, None), self.read(302, {"url": "https://example.invalid"}))
        self.assertEqual(("NotFound", None), self.read(404, {"error": {"code": "ResourceNotFound"}}))
        self.assertEqual((m.UNKNOWN, None), self.read(404, {"error": {"code": "Unknown"}}))
        self.assertEqual((m.UNKNOWN, None), self.read(200, {"value": []}, **{"Content-Range": "bytes 0-3/4"}))
        self.assertEqual((m.UNKNOWN, None), self.read(200, {"value": []}, **{"Content-Length": "100"}))


class ReceiptTests(unittest.TestCase):
    def test_real_entrypoint_one_finite_receipt_and_no_raw_values(self):
        for stage, denied in (("TEST", False), ("PROD", True)):
            f = Fixture(stage)
            if denied:
                f.rows[(f.storage, None)] = ("ManagementAccessDenied", None)
            with TemporaryDirectory() as directory:
                root = Path(directory)
                env = {"GITHUB_REPOSITORY": m.REPOSITORY, "GITHUB_REF": "refs/heads/main",
                       "GITHUB_REF_PROTECTED": "true", "GITHUB_EVENT_NAME": "workflow_dispatch",
                       "GITHUB_RUN_ATTEMPT": "1", "GITHUB_SHA": "a" * 40, "GITHUB_RUN_ID": "123",
                       "STAGE": stage, "EXPECTED_TENANT": TENANT, "EXPECTED_CLIENT": CLIENT,
                       "EXPECTED_SUBSCRIPTION": SUB, "RUNNER_TEMP": directory,
                       "GITHUB_OUTPUT": str(root / "output"), "GITHUB_STEP_SUMMARY": str(root / "summary")}
                def checked_scope(actual):
                    self.assertEqual(actual, stage)
                    print("scope diagnostic must not leak")
                    return f.scope
                with patch.dict(os.environ, env, clear=True), patch.object(m, "require_scope", checked_scope), \
                        patch.object(m.azure, "az", return_value=bearer()) as command, \
                        patch.object(m, "ArmReader", return_value=f), patch.object(m.time, "time", return_value=1000):
                    if denied:
                        with self.assertRaises(SystemExit):
                            m.main()
                    else:
                        m.main()
                    command.assert_called_once_with("account", "get-access-token", "--resource", "https://management.azure.com/",
                                                    "--subscription", SUB, "--query", "accessToken")
                raw = (root / "edge-foundation-inventory.json").read_bytes()
                value = json.loads(raw)
                self.assertEqual(m.UNKNOWN if denied else "ExpectedModelVerified", value["foundationModel"])
                self.assertEqual({"schema", "environment", "source", "run", "foundationModel",
                                  "readOnly", "dataPlaneRead", "roleChanges", "activated"}, set(value))
                self.assertNotIn(b"storagePolicy", raw)
                self.assertNotIn(b"deploymentGrant", raw)
                self.assertNotIn(b"ManagementAccessDenied", raw)
                self.assertIs(value["roleChanges"], False)
                self.assertIs(value["activated"], False)
                self.assertEqual("receiptWritten=true\n", (root / "output").read_text())
                for value in (TENANT, CLIENT, DEPLOY, bearer(), "scope diagnostic"):
                    self.assertNotIn(value, (root / "summary").read_text())
                    self.assertNotIn(value.encode(), raw)


if __name__ == "__main__":
    unittest.main()
