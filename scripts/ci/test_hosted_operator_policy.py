import copy
import hashlib
import unittest

from hosted_operator_policy import Expected, PERMANENT_HOSTS, VENDOR_IMAGE, operator_ids, public_receipt, exact_managed_certificate, selected_host, typed_environment_domain, typed_region_coordinate, validate, westus2
from onboarding_release_schema import COMMON, LEGACY, PREFIX
from dataclasses import replace

SUB = "e4c2f808-7ead-4cb9-84bd-d351d95ad900"
TENANT = "e18a86ae-c23a-421e-b813-d97cf992cd96"
CLIENT = "f1ca6422-8978-44fa-9109-dfd8695ea9d0"
PRINCIPAL = "db73ab01-91df-4260-8879-42cb7b7f3644"
MANAGED = "11111111-2222-3333-4444-555555555555"
BOOTSTRAP = "fictional pinned guard; no provider"
IMAGE = "docker.io/niobiumnz/intelliman@sha256:" + "a" * 64


def expect(stage="TEST", principals=(PRINCIPAL,)):
    return Expected(f"/subscriptions/{SUB}/resourceGroups/rg-intelliman-{stage.lower()}/providers/", stage,
                    IMAGE, TENANT, CLIENT, principals, MANAGED, hashlib.sha256(BOOTSTRAP.encode()).hexdigest())


def meta(expected, *, stopped=True):
    host = expected.name + ".fixture.westus2.azurecontainerapps.io"
    prefix = expected.prefix
    env = [{"name": k, "value": v} for k, v in {
        "ASPNETCORE_URLS": "http://0.0.0.0:8080",
        "AllowedHosts": "localhost;127.0.0.1;[::1];" + host,
        "Intelliman__Environment": expected.stage,
        "Intelliman__Role": "Dispatcher",
        "Intelliman__WhatsAppOnboarding__Enabled": "true",
        prefix + "ClientId": MANAGED,
        prefix + "TableEndpoint": f"https://intellimanstd{expected.stage.lower()}.table.core.windows.net/",
        prefix + "HostedAccess__Enabled": "true",
        prefix + "HostedAccess__Host": host,
        prefix + "HostedAccess__OperatorPrincipals": ",".join(expected.operator_principals),
    }.items()] + [{"name": prefix + name, "secretRef": secret, "value": None}
                  for name, secret in [("OperatorKey", "onboarding-operator"), ("RuntimeKey", "onboarding-runtime")]]
    vendor = [{"name": name, "value": value} for name, value in [
        ("WHATSAPP_API_PORT", "3108"), ("WAHA_DASHBOARD_ENABLED", "False"),
        ("WHATSAPP_SWAGGER_ENABLED", "False"), ("WAHA_PRINT_QR", "False")
    ]] + [{"name": "WAHA_API_KEY", "secretRef": "onboarding-runtime"}]
    app = {
        "id": expected.app_id, "name": expected.name, "location": "westus2",
        "identity": {"type": "UserAssigned", "userAssignedIdentities": {expected.identity_id: {"clientId": MANAGED}}},
        "properties": {
            "environmentId": expected.environment_id, "provisioningState": "Succeeded",
            "workloadProfileName": "Consumption", "runningStatus": "Stopped" if stopped else "Running",
            "configuration": {
                "activeRevisionsMode": "Single", "ingress": {"external": True, "allowInsecure": False, "targetPort": 8080,
                "transport": "auto", "fqdn": host}, "dapr": None,
                "secrets": [{"name": name} for name in ("onboarding-operator", "onboarding-runtime", "onboarding-entra-client")]
            },
            "template": {
                "scale": {"minReplicas": 0, "maxReplicas": 1, "rules": []},
                "volumes": [{"name": "onboarding-auth", "storageType": "AzureFile",
                             "storageName": f"onboarding-sender-{expected.stage.lower()}"}],
                "containers": [
                    {"name": "operator", "image": IMAGE, "env": env, "resources":{"cpu":1.0,"memory":"2Gi"}},
                    {"name": "onboarding-waha", "image": VENDOR_IMAGE, "env": vendor,
                     "command": ["/usr/local/bin/node"], "args": ["--eval", BOOTSTRAP],
                     "resources":{"cpu":0.5,"memory":"1Gi"},
                     "volumeMounts": [{"volumeName": "onboarding-auth", "mountPath": "/mnt/onboarding"}]}
                ],
            },
        }
    }
    auth = {
        "id": expected.app_id + "/authConfigs/current",
        "properties": {
            "platform": {"enabled": True},
            "globalValidation": {"unauthenticatedClientAction": "RedirectToLoginPage",
                                 "redirectToProvider": "azureactivedirectory", "excludedPaths": []},
            "httpSettings": {"requireHttps": True},
            "identityProviders": {"azureActiveDirectory": {
                "enabled": True, "registration": {"clientId": CLIENT,
                    "clientSecretSettingName": "onboarding-entra-client",
                    "openIdIssuer": f"https://login.microsoftonline.com/{TENANT}/v2.0"},
                "validation": {"allowedAudiences": [CLIENT], "defaultAuthorizationPolicy": {
                    "allowedPrincipals": {"identities": list(expected.operator_principals)}}}}},
            "login": {"tokenStore": {"enabled": False}, "allowedExternalRedirectUrls": ["https://" + host]},
        }
    }
    revision = expected.name + "--fixture"
    revisions = [{"name": revision, "id": expected.app_id + "/revisions/" + revision,
                  "properties": {"active": True, "replicas": 0 if stopped else 1,
                                 "template": copy.deepcopy(app["properties"]["template"])}}]
    app["properties"]["latestRevisionName"]=revision
    app["properties"]["latestReadyRevisionName"]=revision
    return app, auth, revisions


class HostedPolicyTests(unittest.TestCase):
    def test_exact_environment_native_auth_and_stopped_window(self):
        for stage in ("TEST", "PROD"):
            expected = expect(stage)
            result = validate(*meta(expected), expected, stopped=True)
            self.assertEqual("Stopped", result["runningStatus"])
            self.assertEqual(0, result["replicas"])
            self.assertTrue(result["nativeAuthenticationVerified"])
            public = public_receipt(result)
            self.assertNotIn("privateRevision", public)
            self.assertNotIn(PRINCIPAL, repr(public))
            self.assertNotIn(CLIENT, repr(public))
            self.assertNotIn("fixture.westus2", repr(public))
            self.assertEqual(1, validate(*meta(expected, stopped=False), expected, stopped=False)["replicas"])
        with self.assertRaises(ValueError):
            validate(*meta(expect("TEST")), expect("PROD"), stopped=True)

    def test_both_schemas_bind_same_native_policy_and_never_mix_namespaces(self):
        for stage in ("TEST", "PROD"):
            for schema in (LEGACY, COMMON):
                expected = replace(expect(stage), schema=schema,
                                   configured_stable_host=f"{stage.lower()}.fixture.invalid" if schema == COMMON else None)
                app, auth, revisions = meta(expected)
                self.assertTrue(validate(app,auth,revisions,expected,stopped=True)["nativeAuthenticationVerified"])
                self.assertEqual(expected.prefix, PREFIX if schema == COMMON else PREFIX+stage.title()+"__")
                for wrong in (PREFIX+"Other__ClientId", PREFIX+"Prod__RuntimeKey", PREFIX+"Test__RuntimeKey", PREFIX+"ClientId"):
                    if wrong.startswith(expected.prefix) and wrong[len(expected.prefix):].split("__",1)[0] in {"RuntimeKey","ClientId"}:
                        continue
                    modified=copy.deepcopy(app);env=modified["properties"]["template"]["containers"][0]["env"]
                    env.append({"name":wrong,"value":MANAGED})
                    with self.assertRaises(ValueError): validate(modified,auth,revisions,expected,stopped=True)
                altered=copy.deepcopy(app);env=altered["properties"]["template"]["containers"][0]["env"]
                env.append({"name":(expected.prefix+"ClientId").lower(),"value":MANAGED})
                with self.assertRaises(ValueError):validate(altered,auth,revisions,expected,stopped=True)

    def test_common_schema_requires_configured_canonical_alias_and_exact_binding(self):
        for bad in (None,"https://fixture.invalid","fixture.invalid:443","localhost","127.0.0.1","fixture.invalid."):
            with self.assertRaises(ValueError): replace(expect(),schema=COMMON,configured_stable_host=bad)
        expected = replace(expect(),schema=COMMON,configured_stable_host="qa.operator.fixture.invalid")
        app, auth, revisions=meta(expected)
        ingress=app["properties"]["configuration"]["ingress"]
        ingress["customDomains"]=[{"name":expected.stable_host,"bindingType":"SniEnabled",
                                   "certificateId":expected.environment_id+"/managedCertificates/cert"}]
        self.assertEqual(expected.stable_host, selected_host(ingress,expected))
        ingress["customDomains"][0]["certificateId"]="/different/managedCertificates/cert"
        with self.assertRaises(ValueError):selected_host(ingress,expected)

    def test_exact_active_revision_image_namespace_and_latest_identity_required(self):
        expected=expect();app,auth,revisions=meta(expected)
        for bad in ("image","namespace","latest","missing-template","override"):
            a,r=copy.deepcopy(app),copy.deepcopy(revisions)
            if bad=="latest":a["properties"]["latestRevisionName"]=expected.name+"--other"
            elif bad=="missing-template":r[0]["properties"].pop("template")
            else:
                op=r[0]["properties"]["template"]["containers"][0]
                if bad=="image":op["image"]="docker.io/niobiumnz/intelliman@sha256:"+"9"*64
                elif bad=="namespace":op["env"].append({"name":PREFIX+"ClientId","value":MANAGED})
                else:op["command"]=["unverified"]
            with self.subTest(bad=bad),self.assertRaises(ValueError):validate(a,auth,r,expected,stopped=True)
        # A stopped revision may not yet have a latestReady name. Running with
        # a real replica requires an exact ready revision for operator use.
        app,auth,revisions=meta(expected,stopped=False)
        app["properties"]["latestReadyRevisionName"]=expected.name+"--old"
        with self.assertRaises(ValueError):validate(app,auth,revisions,expected,stopped=False)
        self.assertTrue(validate(app,auth,revisions,expected,stopped=False,require_ready=False)["hostedAccessVerified"])

    def test_active_template_drift_diagnostic_uses_fixed_field_category_not_values(self):
        expected=expect()
        app,auth,revs=meta(expected)
        app["properties"]["template"]["containers"][0]["resources"]={"cpu":1,"memory":"2Gi"}
        revs[0]["properties"]["template"]["containers"][0]["resources"]={"cpu":2,"memory":"3Gi"}
        phases=[]
        with self.assertRaises(ValueError):
            validate(app,auth,revs,expected,stopped=True,report_phase=phases.append)
        self.assertEqual("metadata-active-desired-operator-resources-memory",phases[-1])
        self.assertIn("metadata-active-desired-operator-resources-cpu",phases)
        self.assertNotIn("2Gi",repr(phases))
        self.assertNotIn("3Gi",repr(phases))

    def test_read_only_provider_ephemeral_omission_is_narrowly_equivalent_in_both_directions(self):
        for stage in ("TEST","PROD"):
            expected=expect(stage)
            for desired,active in (("8Gi",None),(None,"8Gi"),("8Gi",""),("8Gi","8Gi")):
                app,auth,revs=meta(expected)
                for part in app["properties"]["template"]["containers"]:
                    if desired is not None:part["resources"]["ephemeralStorage"]=desired
                for part in revs[0]["properties"]["template"]["containers"]:
                    if active is not None:part["resources"]["ephemeralStorage"]=active
                phases=[]
                result=validate(app,auth,revs,expected,stopped=True,report_phase=phases.append)
                self.assertTrue(result["nativeAuthenticationVerified"])
                self.assertEqual(0,result["replicas"])
                if desired!=active:
                    self.assertIn("metadata-active-desired-operator-provider-readonly-ephemeral-omission",phases)
                    self.assertIn("metadata-active-desired-onboarding-waha-provider-readonly-ephemeral-omission",phases)

    def test_resource_comparison_refuses_real_or_malformed_drift_and_unknown_fields(self):
        expected=expect()
        for wrong,label in (
            ({"cpu":2,"memory":"2Gi","ephemeralStorage":None},"metadata-active-desired-operator-resources-cpu"),
            ({"cpu":1,"memory":"2048Mi"},"metadata-active-desired-operator-resources-memory"),
            ({"cpu":1,"memory":"2Gi","ephemeralStorage":"4Gi"},"metadata-active-desired-operator-resources-ephemeral-mismatch"),
            ({"cpu":True,"memory":"2Gi"},"active-template-resource-binding"),
            ({"cpu":1,"memory":"fictional-private-resource"},"active-template-resource-binding"),
            ({"cpu":1,"memory":"2Gi","ephemeralStorage":"fictional-private-resource"},"active-template-resource-binding"),
            ({"cpu":1,"memory":"2Gi","unknown":"fictional-private-resource"},"active-template-resource-binding"),
            (None,"active-template-resource-binding")):
            app,auth,revs=meta(expected)
            app["properties"]["template"]["containers"][0]["resources"]["ephemeralStorage"]="8Gi"
            revs[0]["properties"]["template"]["containers"][0]["resources"]=wrong
            phases=[]
            with self.subTest(wrong=wrong),self.assertRaises(ValueError):
                validate(app,auth,revs,expected,stopped=True,report_phase=phases.append)
            self.assertEqual(label,phases[-1])
            self.assertNotIn("fictional-private-resource",repr(phases))

    def test_running_replica_must_belong_to_the_exact_active_revision(self):
        expected=expect();app,auth,revisions=meta(expected,stopped=False)
        inactive=copy.deepcopy(revisions[0])
        inactive["name"]=expected.name+"--older"
        inactive["id"]=expected.app_id+"/revisions/"+inactive["name"]
        inactive["properties"]["active"]=False
        revisions[0]["properties"]["replicas"]=0
        revisions.append(inactive)
        for ready in (False,True):
            with self.assertRaises(ValueError):
                validate(app,auth,revisions,expected,stopped=False,require_ready=ready)
        inactive["properties"]["replicas"]=0
        revisions[0]["properties"]["replicas"]=1
        self.assertEqual(1,validate(app,auth,revisions,expected,stopped=False)["replicas"])

    def test_identical_desired_active_templates_with_incompatible_role_settings_are_refused(self):
        for stage in ("TEST","PROD"):
            for schema in (LEGACY,COMMON):
                expected=replace(expect(stage),schema=schema,configured_stable_host="qa.fixture.invalid" if schema==COMMON else None)
                for name, value in (
                    ("Intelliman__Watchers__WhatsApp__Enabled","true"),
                    ("Intelliman__Watchers__FacebookPage__Enabled","true"),
                    ("Intelliman__GroupAdministration__Enabled","true"),
                    ("Intelliman__StartupProbeRunId","fixture"),
                    ("Intelliman__TransportProbeRunId","fixture"),
                    ("Intelliman__DirectProbe__Target","fixture"),
                    ("Intelliman__Preprocessing__Enabled","true"),
                    ("Intelliman__Relay__RecoveryControl__Enabled","true"),
                    ("Intelliman__Invitation__Enabled","true"),
                    ("DOTNET_ENVIRONMENT","Development"),
                    (expected.prefix+"RoutingDrafts__PreprocessingEnabled","true")):
                    with self.subTest(stage=stage,schema=schema,name=name):
                        app,auth,revisions=meta(expected)
                        for template in (app["properties"]["template"],revisions[0]["properties"]["template"]):
                            template["containers"][0]["env"].append({"name":name,"value":value})
                        with self.assertRaises(ValueError):validate(app,auth,revisions,expected,stopped=True)
                app,auth,revisions=meta(expected)
                for template in (app["properties"]["template"],revisions[0]["properties"]["template"]):
                    template["containers"][0]["env"].append({"name":"Intelliman__Watchers__WhatsApp__Enabled","value":"false"})
                self.assertTrue(validate(app,auth,revisions,expected,stopped=True)["nativeAuthenticationVerified"])

    def test_two_distinct_operators_same_set_on_native_and_application_layers(self):
        second = "12345678-1234-1234-1234-123456789abc"
        principals = operator_ids(PRINCIPAL + "," + second)
        expected = expect(principals=principals)
        app, auth, revisions = meta(expected)
        native = auth["properties"]["identityProviders"]["azureActiveDirectory"]["validation"]["defaultAuthorizationPolicy"]["allowedPrincipals"]
        native["identities"].reverse()
        self.assertEqual("Stopped", validate(app, auth, revisions, expected, stopped=True)["runningStatus"])
        for wrong in ([PRINCIPAL], [PRINCIPAL, second, MANAGED], [PRINCIPAL, PRINCIPAL]):
            native["identities"] = wrong
            with self.assertRaises(ValueError):
                validate(app, auth, revisions, expected, stopped=True)
        native["identities"] = list(principals)
        env = app["properties"]["template"]["containers"][0]["env"]
        next(item for item in env if item["name"].endswith("HostedAccess__OperatorPrincipals"))["value"] = PRINCIPAL
        with self.assertRaises(ValueError):
            validate(app, auth, revisions, expected, stopped=True)
        for bad in ("", PRINCIPAL + ",", PRINCIPAL + "," + PRINCIPAL, PRINCIPAL + ",invalid"):
            with self.assertRaises(ValueError):
                operator_ids(bad)

    def test_arm_display_region_and_resource_name_casing_are_same_scope(self):
        expected = expect()
        app, auth, revisions = meta(expected)
        app["name"] = app["name"].upper()
        app["location"] = "West US 2"
        self.assertEqual(0, validate(app, auth, revisions, expected, stopped=True)["replicas"])
        app["location"] = "West US 2 EUAP"
        with self.assertRaises(ValueError):
            validate(app, auth, revisions, expected, stopped=True)

    def test_strict_ascii_scope_names_and_literal_region_representations(self):
        expected=expect()
        for location in ("westus2","WESTUS2","West US 2","WEST US 2"):
            self.assertTrue(westus2(location))
            app,auth,revisions=meta(expected)
            app["name"]=expected.name.upper()
            app["location"]=location
            self.assertEqual(0,validate(app,auth,revisions,expected,stopped=True)["replicas"])
        self.assertEqual("eastus",typed_region_coordinate("East US"))
        for location in ("Weſt US 2","West US 2\n","West US2","West  US 2"," westus2","???"):
            with self.subTest(location=location):
                self.assertIsNone(typed_region_coordinate(location))
                app,auth,revisions=meta(expected);app["location"]=location
                with self.assertRaises(ValueError):validate(app,auth,revisions,expected,stopped=True)
        app,auth,revisions=meta(expected);app["name"]=expected.name.replace("test","teſt")
        with self.assertRaises(ValueError):validate(app,auth,revisions,expected,stopped=True)

    def test_typed_environment_domain_and_canonical_alias_reject_confusables_and_invalid_dns(self):
        for domain in ("fixture.westus2.azurecontainerapps.io","other.eastus.azurecontainerapps.io"):
            self.assertTrue(typed_environment_domain(domain))
        for domain in ("fixture.weſtus2.azurecontainerapps.io","fixture.westus2.azurecontainerapps.io\n",
                       "-fixture.westus2.azurecontainerapps.io","http://fixture.westus2.azurecontainerapps.io",
                       "fixture.westus2.azurecontainerapps.io.","not-a-native-domain"):
            self.assertFalse(typed_environment_domain(domain))
        expected=expect()
        app,_,_=meta(expected)
        ingress=app["properties"]["configuration"]["ingress"]
        default=ingress["fqdn"]
        binding={"name":expected.stable_host.upper(),"bindingType":"SniEnabled",
                 "certificateId":expected.environment_id+"/managedCertificates/fixture"}
        ingress["customDomains"]=[binding]
        self.assertEqual(expected.stable_host,selected_host(ingress,expected))
        binding["name"]=expected.stable_host.replace("test","teſt")
        self.assertEqual(default,selected_host(ingress,expected))
        binding["name"]=expected.stable_host
        binding["certificateId"]=binding["certificateId"].replace("/subscriptions/","/ſubscriptions/")
        with self.assertRaises(ValueError):selected_host(ingress,expected)
        ingress["customDomains"]=[]
        ingress["fqdn"]=expected.name+".-fixture.westus2.azurecontainerapps.io"
        with self.assertRaises(ValueError):selected_host(ingress,expected)

    def test_managed_certificate_requires_actual_named_resource_in_exact_environment(self):
        for stage in ("TEST","PROD"):
            expected=expect(stage)
            app,_,_=meta(expected)
            ingress=app["properties"]["configuration"]["ingress"]
            parent=expected.environment_id+"/managedCertificates/"
            row={"name":expected.stable_host,"bindingType":"SniEnabled","certificateId":parent+"fixture-name_1.v2"}
            ingress["customDomains"]=[row]
            self.assertTrue(exact_managed_certificate(row["certificateId"],expected))
            self.assertEqual(expected.stable_host,selected_host(ingress,expected))
            row["certificateId"]=row["certificateId"].upper()
            self.assertEqual(expected.stable_host,selected_host(ingress,expected))
            for suffix in (".","..","...","","../fixture","fixture/..","%2e","%2E%2E","fixture?x=1",
                           "fixture#fragment","fixture\n","a"*256):
                with self.subTest(stage=stage,suffix=suffix):
                    row["certificateId"]=parent+suffix
                    self.assertFalse(exact_managed_certificate(row["certificateId"],expected))
                    with self.assertRaises(ValueError):selected_host(ingress,expected)
            row["certificateId"]=parent.replace("intelliman-aca-"+stage.lower(),"fictional-other")+"fixture"
            self.assertFalse(exact_managed_certificate(row["certificateId"],expected))

    def test_native_access_refuses_any_missing_or_broader_policy(self):
        expected = expect()
        app, auth, revisions = meta(expected)
        for change in (
            lambda p: p["platform"].update(enabled=False),
            lambda p: p["globalValidation"].update(unauthenticatedClientAction="AllowAnonymous"),
            lambda p: p["globalValidation"].update(excludedPaths=["/operator"]),
            lambda p: p["httpSettings"].update(requireHttps=False),
            lambda p: p["identityProviders"].update(google={"enabled": True}),
            lambda p: p["identityProviders"].update(customOpenIdConnectProviders={"other": {"enabled": True}}),
            lambda p: p["identityProviders"]["azureActiveDirectory"]["registration"].update(openIdIssuer="https://login.microsoftonline.com/common/v2.0"),
            lambda p: p["identityProviders"]["azureActiveDirectory"]["validation"].update(allowedAudiences=[CLIENT, MANAGED]),
            lambda p: p["identityProviders"]["azureActiveDirectory"]["validation"]["defaultAuthorizationPolicy"]["allowedPrincipals"].update(identities=[PRINCIPAL, MANAGED]),
            lambda p: p["login"]["tokenStore"].update(enabled=True),
            lambda p: p["login"].update(allowedExternalRedirectUrls=[]),
            lambda p: p["login"].update(allowedExternalRedirectUrls=["https://unrelated.invalid"]),
            lambda p: p["login"]["allowedExternalRedirectUrls"].append("https://unrelated.invalid"),
        ):
            changed = copy.deepcopy(auth)
            change(changed["properties"])
            with self.assertRaises(ValueError):
                validate(app, changed, revisions, expected, stopped=True)
        with self.assertRaises(ValueError):
            validate(app, {}, revisions, expected, stopped=True)

    def test_ingress_port_host_runtime_and_custody_isolation(self):
        expected = expect()
        app, auth, revisions = meta(expected)
        for change in (
            lambda p: p["configuration"].update(ingress=None),
            lambda p: p["configuration"]["ingress"].update(allowInsecure=True),
            lambda p: p["configuration"]["ingress"].update(targetPort=3108),
            lambda p: p["configuration"]["ingress"].update(additionalPortMappings=[{"targetPort": 3108}]),
            lambda p: p["configuration"]["ingress"].update(fqdn="intelliman-onboarding-prod.fixture.westus2.azurecontainerapps.io"),
            lambda p: p["configuration"].update(dapr={"enabled": True}),
            lambda p: p["template"]["scale"].update(maxReplicas=2),
            lambda p: p["template"]["scale"].update(rules=[{"name": "queue"}]),
            lambda p: p["template"]["containers"][0].update(image=VENDOR_IMAGE),
            lambda p: p["template"]["containers"][0]["env"].append({"name": "Intelliman__Dispatch__Enabled", "value": "true"}),
            lambda p: p["template"]["containers"][1].update(args=["--eval", "different guard"]),
            lambda p: p["template"]["volumes"][0].update(storageName="other"),
            lambda p: p["template"]["containers"][1]["volumeMounts"][0].update(subPath="other"),
        ):
            changed = copy.deepcopy(app)
            change(changed["properties"])
            with self.assertRaises(ValueError):
                validate(changed, auth, revisions, expected, stopped=True)

    def test_selected_permanent_host_requires_exact_same_stage_managed_certificate(self):
        for stage in ("TEST", "PROD"):
            expected = expect(stage)
            app, auth, revisions = meta(expected)
            ingress = app["properties"]["configuration"]["ingress"]
            default = ingress["fqdn"]
            alias = PERMANENT_HOSTS[stage]
            certificate = expected.environment_id + "/managedCertificates/fixture"
            ingress["customDomains"] = [{"name": alias, "bindingType": "Disabled"}]
            self.assertEqual(default, selected_host(ingress, expected))
            self.assertEqual(default, validate(app, auth, revisions, expected, stopped=True)["privateHost"])
            ingress["customDomains"] = [{"name": alias, "bindingType": "SniEnabled", "certificateId": certificate}]
            self.assertEqual(alias, selected_host(ingress, expected))
            with self.assertRaises(ValueError):
                validate(app, auth, revisions, expected, stopped=True)  # old app host is still default
            env = app["properties"]["template"]["containers"][0]["env"]
            next(row for row in env if row["name"] == "AllowedHosts")["value"] = "localhost;127.0.0.1;[::1];" + alias
            next(row for row in env if row["name"].endswith("HostedAccess__Host"))["value"] = alias
            # Correct application host alone is not native-cookie origin admission.
            with self.assertRaises(ValueError):
                validate(app, auth, revisions, expected, stopped=True)
            auth["properties"]["login"]["allowedExternalRedirectUrls"] = ["https://" + alias]
            # Matching desired settings are insufficient until the revision reports them.
            with self.assertRaises(ValueError): validate(app, auth, revisions, expected, stopped=True)
            revisions[0]["properties"]["template"] = copy.deepcopy(app["properties"]["template"])
            result = validate(app, auth, revisions, expected, stopped=True)
            self.assertEqual(alias, result["privateHost"])
            self.assertNotIn(alias, repr(public_receipt(result)))
            for invalid in (certificate.replace("-" + stage.lower(), "-other"), "/unrelated", ""):
                ingress["customDomains"][0]["certificateId"] = invalid
                with self.assertRaises(ValueError):
                    validate(app, auth, revisions, expected, stopped=True)
            other = PERMANENT_HOSTS["TEST" if stage == "PROD" else "PROD"]
            ingress["customDomains"] = [{"name": other, "bindingType": "SniEnabled", "certificateId": certificate}]
            self.assertEqual(default, selected_host(ingress, expected))
            with self.assertRaises(ValueError):
                validate(app, auth, revisions, expected, stopped=True)

    def test_exact_host_filter_is_required_for_authenticated_external_requests(self):
        for stage in ("TEST", "PROD"):
            expected = expect(stage)
            app, auth, revisions = meta(expected)
            env = app["properties"]["template"]["containers"][0]["env"]
            allowed = next(item for item in env if item["name"] == "AllowedHosts")
            original = allowed["value"]
            for wrong in ("*", "localhost;127.0.0.1;[::1]", original + ";unrelated.invalid",
                          original.replace("onboarding-" + stage.lower(), "onboarding-other")):
                allowed["value"] = wrong
                with self.assertRaises(ValueError):
                    validate(app, auth, revisions, expected, stopped=True)
            env.remove(allowed)
            with self.assertRaises(ValueError):
                validate(app, auth, revisions, expected, stopped=True)

    def test_no_stopped_readback_if_replica_or_unrelated_identity_or_revision(self):
        expected = expect()
        app, auth, revisions = meta(expected)
        for change in (
            lambda r: r[0]["properties"].update(replicas=1),
            lambda r: r[0]["properties"].update(active=False),
            lambda r: r[0].update(id=expected.app_id + "/revisions/unrelated"),
            lambda r: r.append(copy.deepcopy(r[0])),
        ):
            changed = copy.deepcopy(revisions)
            change(changed)
            with self.assertRaises(ValueError):
                validate(app, auth, changed, expected, stopped=True)
        app["identity"]["userAssignedIdentities"]["/unrelated"] = {"clientId": MANAGED}
        with self.assertRaises(ValueError):
            validate(app, auth, revisions, expected, stopped=True)

    def test_unknown_shape_never_passes(self):
        expected = expect()
        app, auth, revisions = meta(expected)
        for malformed in ({}, {"properties": None}, {"identity": False, "properties": app["properties"]}):
            with self.assertRaises(ValueError):
                validate(malformed, auth, revisions, expected, stopped=True)


if __name__ == "__main__":
    unittest.main()
