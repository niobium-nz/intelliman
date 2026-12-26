from base64 import urlsafe_b64encode
from contextlib import redirect_stdout
import io
import json
import os
import unittest
from unittest.mock import patch

from hosted_operator_prerequisites import TABLE_READER, TABLE_CONTRIBUTOR, host_state, install_admission_metadata, known_read, object_id, registration_status, read_step, scoped_role_assignments, PrerequisiteFailure, run
from test_hosted_operator_policy import CLIENT, MANAGED, PRINCIPAL, SUB, TENANT, expect, meta


class PrerequisiteTests(unittest.TestCase):
    def test_exact_scope_does_not_use_incompatible_all_flag(self):
        model = expect()
        table = model.scope + "Microsoft.Storage/storageAccounts/fictional/tableServices/default/tables/Reader"
        calls = []
        def read(*args):
            calls.append(args)
            return []
        self.assertEqual([], scoped_role_assignments(table, MANAGED, read=read))
        self.assertEqual([("role", "assignment", "list", "--scope", table, "--assignee-object-id", MANAGED,
                           "--include-inherited", "--fill-principal-name", "false", "--fill-role-definition-name", "false")], calls)

    def test_current_host_scope_and_stopped_counts_are_independently_verified(self):
        for stage in ("TEST", "PROD"):
            model = expect(stage)
            app, auth, rev = meta(model)
            environment = {"id": model.environment_id, "location": "westus2",
                           "properties": {"defaultDomain": "fixture.westus2.azurecontainerapps.io"}}
            identity = {"id": model.identity_id, "properties": {"clientId": MANAGED}}
            app["location"] = "West US 2"
            app["name"] = app["name"].upper()
            environment["location"] = "West US 2"
            observed = host_state(model.scope, stage, app, environment, identity, rev)
            self.assertTrue(observed["stopped"])
            self.assertEqual(0, observed["replicas"])
            self.assertTrue(observed["nativeSecretPresent"])
            rev[0]["properties"]["replicas"] = 1
            self.assertFalse(host_state(model.scope, stage, app, environment, identity, rev)["stopped"])
            rev[0]["properties"].update(active=False, replicas=0)
            inactive = host_state(model.scope, stage, app, environment, identity, rev)
            self.assertTrue(inactive["stopped"])
            self.assertEqual(0, inactive["activeRevisions"])
            identity["id"] = "/unrelated"
            with self.assertRaises(ValueError):
                host_state(model.scope, stage, app, environment, identity, rev)

    def test_install_admission_metadata_reports_only_fixed_checks_in_both_environments(self):
        for stage in ("TEST", "PROD"):
            model = expect(stage)
            app, auth, _ = meta(model)
            cfg = app["properties"]["configuration"]
            default = cfg["ingress"]["fqdn"]
            observed = {"host": default}
            alias = model.stable_host
            cfg["secrets"][0]["value"] = "fictional-sensitive-not-public"
            cfg["secrets"].append({"name": "unrelated-fictional-secret", "value": "fictional-value"})
            def inspect(configured=alias):
                report = install_admission_metadata(app, auth, observed, model.environment_id, stage, configured)
                serialized = json.dumps(report)
                for private in (default, alias, model.environment_id, "fictional-sensitive",
                                "unrelated-fictional-secret", "fictional-value",
                                "onboarding-operator", "onboarding-runtime", "onboarding-entra-client"):
                    self.assertNotIn(private, serialized)
                return report
            report = inspect()
            self.assertEqual({"secretReferenceShapeVerified": True, "secretReferenceNamesUnique": True,
                "operatorRuntimeReferencesPresent": True, "nativeClientReferencePresent": True,
                "configuredStableHostValid": True, "configuredStableHostMatchesLegacy": True,
                "establishedIngressScopeAndShapeVerified": True, "nativeAuthResourceScopeVerified": True,
                "legacyAndConfiguredSelectionMatch": True, "selectedIngressHost": "Default",
                "nativeRedirectClassification": "ExactSelectedCanonical"}, report)
            cfg["ingress"]["customDomains"] = [{"name": alias, "bindingType": "SniEnabled",
                "certificateId": model.environment_id + "/managedCertificates/fixture"}]
            self.assertEqual("Stable", inspect()["selectedIngressHost"])
            self.assertEqual("OtherSameEnvironmentOrigin", inspect()["nativeRedirectClassification"])
            auth["properties"]["login"]["allowedExternalRedirectUrls"] = ["https://" + alias]
            self.assertEqual("ExactSelectedCanonical", inspect()["nativeRedirectClassification"])
            # Independently verified managed domain, strict listener tuple and
            # exact scoped auth resource are prerequisites to an exact label.
            original_id = auth["id"]
            auth["id"] = "/unrelated/authConfigs/current"
            self.assertFalse(inspect()["nativeAuthResourceScopeVerified"])
            self.assertEqual("Unverified", inspect()["nativeRedirectClassification"])
            auth["id"] = original_id
            for field, wrong in (("fqdn", model.name + ".other.westus2.azurecontainerapps.io"),
                                 ("fqdn", None), ("external", False), ("targetPort", 8123),
                                 ("allowInsecure", True), ("additionalPortMappings", [{"targetPort": 3108}])):
                original = cfg["ingress"].get(field)
                cfg["ingress"][field] = wrong
                report = inspect()
                self.assertFalse(report["establishedIngressScopeAndShapeVerified"])
                self.assertFalse(report["legacyAndConfiguredSelectionMatch"])
                self.assertEqual("Unverified", report["selectedIngressHost"])
                self.assertEqual("Unverified", report["nativeRedirectClassification"])
                cfg["ingress"][field] = original
            self.assertFalse(inspect("different.invalid")["legacyAndConfiguredSelectionMatch"])
            self.assertFalse(inspect("different.invalid")["configuredStableHostMatchesLegacy"])
            self.assertFalse(inspect(default)["configuredStableHostValid"])
            self.assertFalse(inspect(None)["configuredStableHostValid"])
            auth["properties"]["login"]["allowedExternalRedirectUrls"] = []
            self.assertEqual("Absent", inspect()["nativeRedirectClassification"])
            auth["properties"]["login"]["allowedExternalRedirectUrls"] = ["https://unrelated-fictional.invalid"]
            self.assertEqual("OtherOrMalformed", inspect()["nativeRedirectClassification"])
            cfg["secrets"].append({"name": "onboarding-runtime"})
            self.assertFalse(inspect()["secretReferenceNamesUnique"])
            cfg["secrets"] = [{"name": "onboarding-entra-client"}]
            self.assertFalse(inspect()["operatorRuntimeReferencesPresent"])
            cfg["secrets"] = [{"name": "onboarding-runtime"}, {"name": "onboarding-operator"}]
            self.assertFalse(inspect()["nativeClientReferencePresent"])
            cfg["secrets"].append(None)
            self.assertFalse(inspect()["secretReferenceShapeVerified"])
            cfg["ingress"]["customDomains"][0]["certificateId"] = "/unrelated"
            self.assertEqual("Unverified", inspect()["selectedIngressHost"])
            self.assertFalse(inspect()["legacyAndConfiguredSelectionMatch"])
            self.assertEqual("Unverified", install_admission_metadata(
                app, None, observed, model.environment_id, stage, alias)["nativeRedirectClassification"])

    def test_full_read_only_report_keeps_unavailable_or_malformed_auth_redacted(self):
        for stage in ("TEST", "PROD"):
            model = expect(stage)
            app, auth, revs = meta(model)
            environment = {"id": model.environment_id, "location": "westus2",
                           "properties": {"defaultDomain": "fixture.westus2.azurecontainerapps.io"}}
            identity = {"id": model.identity_id, "properties": {"clientId": MANAGED, "principalId": PRINCIPAL}}
            context = {"EXPECTED_TENANT": TENANT, "EXPECTED_SUBSCRIPTION": SUB, "EXPECTED_CLIENT": CLIENT,
                       "ONBOARDING_ENTRA_CLIENT_ID": CLIENT, "ONBOARDING_OPERATOR_OBJECT_IDS": PRINCIPAL,
                       "ONBOARDING_STABLE_HOSTNAME": model.stable_host}
            def cli(*args):
                if args == ("account", "show"):
                    return {"environmentName": "AzureCloud", "state": "Enabled", "tenantId": TENANT, "id": SUB,
                            "user": {"type": "servicePrincipal", "name": CLIENT}}
                raise RuntimeError("fictional-private-provider-data")
            for malformed in (None, {"id": auth["id"], "properties": None},
                              {"id": auth["id"], "properties": []},
                              {"id": auth["id"], "properties": {"platform": []}},
                              {"id": "/unrelated", "properties": auth["properties"]}):
                def read(path, api):
                    return {model.app_id: app, model.environment_id: environment,
                            model.identity_id: identity, auth["id"]: malformed}[path]
                with (patch.dict(os.environ, context, clear=True),
                      patch("hosted_operator_prerequisites.require_scope", return_value=model.scope),
                      patch("hosted_operator_prerequisites.azure.az", side_effect=cli),
                      patch("hosted_operator_prerequisites.azure.read_resource", side_effect=read),
                      patch("hosted_operator_prerequisites.azure.get_list", return_value=revs),
                      redirect_stdout(io.StringIO()) as stdout):
                    result = run(stage)
                self.assertEqual("UnknownOrAbsent", result["nativeAuthentication"])
                self.assertEqual("Unverified", result["installAdmissionMetadata"]["nativeRedirectClassification"])
                self.assertEqual("DirectoryReadUnavailable", result["registration"])
                self.assertEqual(0, result["resourceWrites"])
                self.assertTrue(result["stopped"])
                self.assertEqual(0, result["replicas"])
                public = stdout.getvalue() + json.dumps(result)
                for private in (TENANT, SUB, CLIENT, PRINCIPAL, MANAGED, model.stable_host,
                                "fictional-private-provider-data", "fixture.westus2.azurecontainerapps.io"):
                    self.assertNotIn(private, public)

    def test_unavailable_native_lookup_is_reported_by_fixed_safe_step_not_provider_payload(self):
        def unreadable():
            raise RuntimeError("fictional private user value")
        with self.assertRaisesRegex(PrerequisiteFailure, "^OperatorAppReadUnavailable$"):
            read_step("OperatorAppReadUnavailable", unreadable)

    def test_specific_table_or_parent_grant_on_correct_principal_is_not_treated_as_absent(self):
        table = "/subscriptions/fixture/resourceGroups/rg/providers/Microsoft.Storage/storageAccounts/fixture/tableServices/default/tables/fixture"
        parent = table.split("/tableServices/", 1)[0]
        definition = "/providers/Microsoft.Authorization/roleDefinitions/"
        for scope in (table, parent):
            for role in (TABLE_READER, TABLE_CONTRIBUTOR):
                rows = [{"principalId": PRINCIPAL, "scope": scope, "roleDefinitionId": definition + role}]
                self.assertEqual("KnownReadGrant", known_read(rows, PRINCIPAL, table))
                self.assertEqual("ReadGrantNotVerified", known_read(rows, MANAGED, table))
                rows[0]["condition"] = "fixture condition"
                self.assertEqual("ReadGrantNotVerified", known_read(rows, PRINCIPAL, table))
        self.assertEqual("ReadGrantNotVerified", known_read([
            {"principalId": PRINCIPAL, "scope": table + "other", "roleDefinitionId": definition + TABLE_READER}], PRINCIPAL, table))

    def test_registration_requires_correct_tenant_kind_and_exact_callback_but_does_not_assume_missing_by_permission(self):
        host = "intelliman-onboarding-test.fixture.westus2.azurecontainerapps.io"
        fixture = {"appId": CLIENT, "signInAudience": "AzureADMyOrg", "web": {"redirectUris": ["https://" + host + "/.auth/login/aad/callback"]}}
        self.assertEqual("TenantAndCallbackVerified", registration_status([fixture], host, CLIENT))
        self.assertEqual("NoMatchingRegistration", registration_status([], host))
        self.assertEqual("AmbiguousRegistration", registration_status([fixture, fixture], host))
        self.assertEqual("ConfiguredRegistrationMismatch", registration_status([fixture], host, MANAGED))
        fixture["signInAudience"] = "AzureADMultipleOrgs"
        self.assertEqual("RegistrationNeedsExactCallback", registration_status([fixture], host))

    def test_workload_object_readback_is_scoped_to_authenticated_tenant_and_client(self):
        claims = {"tid": TENANT, "appid": CLIENT, "oid": PRINCIPAL}
        def token():
            return "fake." + urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=") + ".fixture"
        self.assertEqual(PRINCIPAL, object_id(token(), TENANT, CLIENT))
        with self.assertRaises(ValueError):
            object_id(token(), TENANT, MANAGED)
        claims["tid"] = MANAGED
        with self.assertRaises(ValueError):
            object_id(token(), TENANT, CLIENT)


if __name__ == "__main__":
    unittest.main()
