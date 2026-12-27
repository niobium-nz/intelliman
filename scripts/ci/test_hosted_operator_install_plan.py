import copy
from dataclasses import replace
import unittest

from hosted_operator_install_plan import SDK_IMAGE, ingress_identity, plan
from hosted_operator_policy import PERMANENT_HOSTS, operator_ids, exact_env, validate
from onboarding_release_schema import COMMON, LEGACY, PREFIX
from test_hosted_operator_policy import BOOTSTRAP, CLIENT, IMAGE, PRINCIPAL, expect, meta


def legacy(stage="TEST"):
    model = expect(stage)
    app, auth, rev = meta(model)
    p = app["properties"]
    p["configuration"]["ingress"] = None
    p["configuration"]["secrets"].pop()
    operator, vendor = p["template"]["containers"]
    operator["image"] = SDK_IMAGE if stage == "TEST" else "docker.io/niobiumnz/intelliman@sha256:" + "b" * 64
    operator["env"] = [x for x in operator["env"] if "HostedAccess__" not in x["name"] and x["name"] != "AllowedHosts"]
    for entry in operator["env"]:
        if entry["name"] == "ASPNETCORE_URLS":
            entry["value"] = "http://127.0.0.1:8080"
    if stage == "TEST":
        operator["command"] = ["/bin/bash", "-c"]
        operator["args"] = ["synthetic SDK launch"]
        operator["env"].append({"name": "Intelliman__WhatsAppOnboarding__Test__LegacyLinksJson", "value": "{}"})
        vendor["command"] = ["/bin/sh", "-c"]
        vendor["args"] = ["synthetic legacy bootstrap"]
    env = {"id": model.environment_id, "location": "westus2",
           "properties": {"defaultDomain": "fixture.westus2.azurecontainerapps.io"}}
    rev[0]["properties"]["template"] = copy.deepcopy(p["template"])
    return model, app, None, rev, env


def upgrade(stage="TEST", reader=True):
    model, app, auth, rev, env = legacy(stage)
    result = plan(app, auth, rev, env, {}, model, BOOTSTRAP, reader_catalog=reader)
    after = copy.deepcopy(app)
    p = after["properties"]
    p["configuration"]["ingress"] = {**result.patch["properties"]["configuration"]["ingress"], "fqdn": result.host}
    p["configuration"]["secrets"].append({"name": "onboarding-entra-client"})
    p["template"].update(result.patch["properties"]["template"])
    rev[0]["properties"]["template"] = copy.deepcopy(p["template"])
    return model, after, {"id": model.app_id + "/authConfigs/current", **result.policy}, rev, env



def stable_upgrade(stage):
    model, app, auth, revs, env = upgrade(stage)
    ingress = app["properties"]["configuration"]["ingress"]
    default = ingress["fqdn"]
    ingress["customDomains"] = [{"name": model.stable_host, "bindingType": "SniEnabled",
                                  "certificateId": model.environment_id + "/managedCertificates/fixture"}]
    selected = plan(app, auth, revs, env, {}, model, BOOTSTRAP, reader_catalog=True)
    p = app["properties"]
    if "configuration" in selected.patch["properties"] or p["configuration"]["ingress"]["fqdn"] != default:
        raise AssertionError("established fixture must retain its ingress")
    p["template"].update(selected.patch["properties"]["template"])
    auth = {"id": model.app_id + "/authConfigs/current", **selected.policy}
    revs[0]["properties"]["template"] = copy.deepcopy(p["template"])
    return model, app, auth, revs, env


class InstallPlanTests(unittest.TestCase):
    def test_patch_only_owned_operator_listener_image_and_exact_guard_not_shared_storage_or_secrets(self):
        for stage in ("TEST", "PROD"):
            model, app, auth, rev, env = legacy(stage)
            app['location'] = 'West US 2'
            env['location'] = 'West US 2'
            original = copy.deepcopy(app)
            result = plan(app, auth, rev, env, {}, model, BOOTSTRAP, reader_catalog=True)
            self.assertEqual(original, app)
            self.assertTrue(result.needs_secret)
            self.assertTrue(result.needs_native_policy)
            p = result.patch["properties"]
            self.assertEqual(set(p), {"configuration", "template"})
            self.assertEqual(set(p["configuration"]), {"ingress"})
            self.assertEqual(p["configuration"]["ingress"]["targetPort"], 8080)
            self.assertFalse(p["configuration"]["ingress"]["allowInsecure"])
            self.assertEqual(p["template"]["scale"]["minReplicas"], 0)
            self.assertNotIn("volumes", p["template"])
            op, wa = p["template"]["containers"]
            self.assertEqual(op["image"], IMAGE)
            self.assertNotIn("command", op)
            self.assertNotIn("args", op)
            self.assertEqual(wa["args"], ["--eval", BOOTSTRAP])
            self.assertEqual(wa["volumeMounts"], app["properties"]["template"]["containers"][1]["volumeMounts"])
            prefix = "Intelliman__WhatsAppOnboarding__" + stage.title() + "__"
            values = {item["name"]: item.get("value") for item in op["env"]}
            self.assertEqual("true", values[prefix + "RoutingDrafts__ReaderCatalogEnabled"])
            self.assertEqual("true", values[prefix + "RoutingDrafts__Enabled"])
            self.assertEqual(PRINCIPAL, values[prefix + "HostedAccess__OperatorPrincipals"])
            self.assertEqual("localhost;127.0.0.1;[::1];" + result.host, values["AllowedHosts"])
            self.assertNotIn("Intelliman__Relay__Enabled", values)
            self.assertNotIn(PRINCIPAL, repr(result.summary()))
            self.assertNotIn(CLIENT, repr(result.summary()))

    def test_initial_preview_refuses_malformed_scope_coordinates_before_any_projection(self):
        for stage in ("TEST","PROD"):
            for fault in ("app-name-control","app-region-confusable","env-id-confusable","env-id-control",
                          "env-region-control","env-domain-invalid"):
                model,app,auth,revisions,environment=legacy(stage)
                if fault=="app-name-control":app["name"]=model.name+"\n"
                elif fault=="app-region-confusable":app["location"]="Weſt US 2"
                elif fault=="env-id-confusable":environment["id"]=model.environment_id.replace("/subscriptions/","/ſubscriptions/")
                elif fault=="env-id-control":environment["id"]=model.environment_id+"\n"
                elif fault=="env-region-control":environment["location"]="West US 2\n"
                elif fault=="env-domain-invalid":environment["properties"]["defaultDomain"]="-fixture.westus2.azurecontainerapps.io"
                with self.subTest(stage=stage,fault=fault),self.assertRaises(ValueError):
                    plan(app,auth,revisions,environment,{},model,BOOTSTRAP,reader_catalog=True)

    def test_stopped_existing_common_migration_accepts_documented_read_only_provider_omission(self):
        for stage in ("TEST","PROD"):
            old,app,auth,revs,env=upgrade(stage)
            target=replace(old,schema=COMMON,configured_stable_host=old.stable_host,
                           server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
            for container in app["properties"]["template"]["containers"]:
                container["resources"]["ephemeralStorage"]="8Gi"
            original=copy.deepcopy(app);original_revs=copy.deepcopy(revs)
            result=plan(app,auth,revs,env,{},target,BOOTSTRAP,reader_catalog=True,current_model=old)
            self.assertTrue(result.patch)
            self.assertEqual(original,app);self.assertEqual(original_revs,revs)
            for container in result.patch["properties"]["template"]["containers"]:
                self.assertNotIn("ephemeralStorage",container["resources"])

    def test_established_migration_reports_precise_fixed_failure_without_relaxing_guard(self):
        for stage in ("TEST", "PROD"):
            for fault, phase in (("duplicate", "plan-existing-secret-reference-shape"),
                    ("malformed", "plan-existing-secret-reference-shape"),
                    ("runtime", "plan-existing-operator-runtime-references"),
                    ("native", "plan-existing-native-client-reference"),
                    ("redirect", "plan-established-exact-canonical-origin")):
                old, app, auth, revs, env = upgrade(stage)
                target = replace(old, schema=COMMON, configured_stable_host=old.stable_host,
                                 server_image="docker.io/niobiumnz/intelliman@sha256:" + "e"*64)
                entries = app["properties"]["configuration"]["secrets"]
                if fault == "duplicate":
                    entries.append(copy.deepcopy(entries[0]))
                elif fault == "malformed":
                    entries.append({"name": 123})
                elif fault == "runtime":
                    entries[:] = [entry for entry in entries if entry["name"] != "onboarding-runtime"]
                elif fault == "native":
                    entries[:] = [entry for entry in entries if entry["name"] != "onboarding-entra-client"]
                else:
                    auth["properties"]["login"]["allowedExternalRedirectUrls"] = []
                original = copy.deepcopy((app, auth, revs, env))
                phases = []
                with self.assertRaises(ValueError):
                    plan(app, auth, revs, env, {}, target, BOOTSTRAP, reader_catalog=True,
                         current_model=old, report_phase=phases.append)
                self.assertEqual(phase, phases[-1])
                self.assertEqual(original, (app, auth, revs, env))

    def test_established_stable_origin_drift_never_plans_an_ordinary_upgrade(self):
        for stage in ("TEST","PROD"):
            for fault in ("missing",None,[],"default","foreign"):
                old, app, auth, revs, env = stable_upgrade(stage)
                target = replace(old, schema=COMMON, configured_stable_host=old.stable_host,
                                 server_image="docker.io/niobiumnz/intelliman@sha256:" + "e"*64)
                login=auth["properties"]["login"]
                if fault=="missing":
                    login.pop("allowedExternalRedirectUrls")
                elif fault=="default":
                    login["allowedExternalRedirectUrls"]=["https://"+app["properties"]["configuration"]["ingress"]["fqdn"]]
                elif fault=="foreign":
                    login["allowedExternalRedirectUrls"]=["https://other.invalid"]
                else:
                    login["allowedExternalRedirectUrls"]=fault
                original=copy.deepcopy((app,auth,revs,env))
                with self.subTest(stage=stage,fault=fault), self.assertRaises(ValueError):
                    plan(app,auth,revs,env,{},target,BOOTSTRAP,reader_catalog=True,current_model=old)
                self.assertEqual(original,(app,auth,revs,env))

    def test_established_ingress_preserves_exact_documented_access_controls_without_exposing_values(self):
        for stage in ("TEST", "PROD"):
            for transport in ("http", "http2", "Auto", "HTTP", "Http2"):
                old, app, auth, revisions, env = upgrade(stage)
                target = replace(old, schema=COMMON, configured_stable_host=old.stable_host,
                                 server_image="docker.io/niobiumnz/intelliman@sha256:" + "e"*64)
                ingress = app["properties"]["configuration"]["ingress"]
                ingress.update({
                    "transport": transport, "exposedPort": 0, "clientCertificateMode": "require",
                    "ipSecurityRestrictions": [
                        {"action": "Allow", "name": "fictional-rule", "ipAddressRange": "192.0.2.0/24",
                         "description": "fictional restriction"}],
                    "corsPolicy": {"allowCredentials": True, "allowedOrigins": ["https://fixture.invalid"],
                                   "allowedHeaders": ["x-fixture"], "allowedMethods": ["GET"],
                                   "exposeHeaders": ["X-Fixture"], "maxAge": 60},
                    "stickySessions": {"affinity": "sticky"},
                    "traffic": [{"latestRevision": True, "weight": 100, "label": None, "revisionName": None}],
                })
                original = copy.deepcopy(app)
                with self.subTest(stage=stage, transport=transport):
                    result = plan(app, auth, revisions, env, {}, target, BOOTSTRAP, reader_catalog=True,
                                  current_model=old)
                    self.assertEqual(original, app)
                    self.assertEqual({"template"}, set(result.patch["properties"]))
                    self.assertEqual(result.current_ingress_identity, result.target_ingress_identity)
                    self.assertNotIn("192.0.2.0", repr(result.summary()))
                    self.assertNotIn("fixture.invalid", repr(result.summary()))
                    self.assertEqual(original, app)

    def test_unknown_or_ambiguous_established_ingress_refuses_before_write_plan(self):
        variants = {
            "unknown": {"newProviderRestriction": False},
            "tcp": {"transport": "tcp"},
            "extra-port": {"additionalPortMappings": [{"targetPort": 9000}]},
            "explicit-tcp-port": {"exposedPort": 443},
            "typed-tcp-port": {"exposedPort": False},
            "malformed-mtls": {"clientCertificateMode": "disabled"},
            "unknown-rule-field": {"ipSecurityRestrictions": [
                {"action": "Allow", "name": "fixture", "ipAddressRange": "192.0.2.0/24", "unknown": False}]},
            "mixed-rules": {"ipSecurityRestrictions": [
                {"action": "Allow", "name": "a", "ipAddressRange": "192.0.2.0/24"},
                {"action": "Deny", "name": "b", "ipAddressRange": "198.51.100.0/24"}]},
            "unknown-cors": {"corsPolicy": {"unknown": True}},
            "malformed-cors": {"corsPolicy": {"allowCredentials": 1}},
            "unknown-sticky": {"stickySessions": {"affinity": "none", "unknown": False}},
            "named-traffic": {"traffic": [{"latestRevision": True, "weight": 100, "label": "fixture"}]},
            "fixed-revision": {"traffic": [{"latestRevision": True, "weight": 100, "revisionName": "old"}]},
            "split-traffic": {"traffic": [{"latestRevision": True, "weight": 50}]},
            "typed-weight": {"traffic": [{"latestRevision": True, "weight": 100.0}]},
            "unknown-domain-field": {"customDomains": [{"name": "fixture.invalid", "bindingType": "Disabled",
                                                        "newProviderBinding": True}]},
        }
        categories = {
            "unknown": "unknown-fields", "tcp": "transport", "extra-port": "additional-ports",
            "explicit-tcp-port": "exposed-port", "typed-tcp-port": "exposed-port",
            "malformed-mtls": "client-certificate-mode", "unknown-rule-field": "ip-rule-shape",
            "mixed-rules": "ip-rule-cohort", "unknown-cors": "cors-shape",
            "malformed-cors": "cors-credentials", "unknown-sticky": "sticky-shape",
            "named-traffic": "traffic-label-present", "fixed-revision": "traffic-revision-present",
            "split-traffic": "traffic-weight", "typed-weight": "traffic-weight",
            "unknown-domain-field": "custom-domain-entry-shape",
        }
        for stage in ("TEST", "PROD"):
            for label, overrides in variants.items():
                old, app, auth, revisions, env = upgrade(stage)
                target = replace(old, schema=COMMON, configured_stable_host=old.stable_host,
                                 server_image="docker.io/niobiumnz/intelliman@sha256:" + "e"*64)
                app["properties"]["configuration"]["ingress"].update(overrides)
                original = copy.deepcopy((app,auth,revisions,env))
                phases = []
                with self.subTest(stage=stage, fault=label), self.assertRaises(ValueError):
                    plan(app, auth, revisions, env, {}, target, BOOTSTRAP, reader_catalog=True,
                         current_model=old, report_phase=phases.append)
                self.assertEqual("plan-ingress-" + categories[label], phases[-1])
                self.assertEqual(original, (app,auth,revisions,env))

    def test_redacted_ingress_diagnostics_do_not_change_acceptance_or_emit_values(self):
        _, app, _, _, _ = upgrade()
        base = app["properties"]["configuration"]["ingress"]
        phases = []
        self.assertEqual(ingress_identity(base), ingress_identity(base, report_phase=phases.append))
        self.assertEqual([], phases)
        marker = "fictional-private-revision"
        variants = (
            ({"external": False}, "external"),
            ({"allowInsecure": True}, "allow-insecure"),
            ({"targetPort": 1}, "target-port"),
            ({"traffic": [{"latestRevision": False, "weight": 100}]}, "traffic-latest"),
            ({"traffic": [{"latestRevision": True, "weight": 100, "label": ""}]}, "traffic-label-empty"),
            ({"traffic": [{"latestRevision": True, "weight": 100, "revisionName": ""}]}, "traffic-revision-empty"),
            ({"traffic": [{"latestRevision": True, "weight": 100, "revisionName": marker}]}, "traffic-revision-current"),
            ({"traffic": [{"latestRevision": True, "weight": 100, "revisionName": "fictional-other"}]}, "traffic-revision-present"),
            ({"corsPolicy": {"maxAge": -1}}, "cors-max-age"),
            ({"ipSecurityRestrictions": [{"action": "Deny", "name": marker,
                                         "ipAddressRange": "fictional-private-cidr/24"}]}, "ip-rule-cidr"),
        )
        for change, category in variants:
            data = {**copy.deepcopy(base), **change}
            original = copy.deepcopy(data)
            phases = []
            with self.subTest(category=category), self.assertRaises(ValueError):
                ingress_identity(data, report_phase=phases.append, current_revision=marker)
            self.assertEqual(["plan-ingress-" + category], phases)
            self.assertNotIn(marker, repr(phases))
            self.assertNotIn("fictional-private-cidr", repr(phases))
            self.assertEqual(original, data)

    def test_transport_case_equivalence_does_not_admit_other_modes_or_mutate(self):
        _, app, _, _, _ = upgrade()
        base = app["properties"]["configuration"]["ingress"]
        identities = set()
        for mode in ("auto", "http", "http2"):
            expected = ingress_identity({**base, "transport": mode})
            identities.add(expected)
            for observed in (mode, mode.upper(), mode.title(), mode.swapcase()):
                data = {**copy.deepcopy(base), "transport": observed}
                original = copy.deepcopy(data)
                phases = []
                with self.subTest(mode=mode, observed=observed):
                    self.assertEqual(expected, ingress_identity(data, report_phase=phases.append))
                self.assertEqual([], phases)
                self.assertEqual(original, data)
        self.assertEqual(3, len(identities))
        for refused in ("tcp", "TCP", "http1", "https", "", " auto", "AUTO\n",
                        "Ａuto", "hｔtp", None, False, 0, ["auto"], {"mode": "auto"}):
            data = {**copy.deepcopy(base), "transport": refused}
            phases = []
            with self.subTest(refused=refused), self.assertRaises(ValueError):
                ingress_identity(data, report_phase=phases.append)
            self.assertEqual(["plan-ingress-transport"], phases)
        absent = copy.deepcopy(base)
        del absent["transport"]
        with self.assertRaises(ValueError):
            ingress_identity(absent)

    def test_ingress_custody_does_not_equate_security_controls_or_transport(self):
        _, app, _, _, _ = upgrade()
        ingress = app["properties"]["configuration"]["ingress"]
        before = ingress_identity(ingress)
        known_defaults = {**ingress, "exposedPort": 0, "customDomains": [], "ipSecurityRestrictions": None,
                          "stickySessions": {"affinity": "none"},
                          "traffic": [{"latestRevision": True, "weight": 100, "label": None}]}
        self.assertEqual(before, ingress_identity(known_defaults))
        for change in ({"clientCertificateMode": "require"}, {"transport": "http2"},
                       {"corsPolicy": {"allowCredentials": False}}, {"stickySessions": {"affinity": "sticky"}},
                       {"ipSecurityRestrictions": [{"action": "Deny", "name": "fixture",
                                                    "ipAddressRange": "192.0.2.0/24"}]}):
            self.assertNotEqual(before, ingress_identity({**ingress, **change}))

    def test_both_operator_ids_derive_from_same_protected_configuration(self):
        model, app, auth, rev, env = legacy()
        ids = operator_ids(PRINCIPAL + ",12345678-1234-1234-1234-123456789abc")
        model = replace(model, operator_principals=ids)
        result = plan(app, auth, rev, env, {}, model, BOOTSTRAP, reader_catalog=True)
        native = result.policy["properties"]["identityProviders"]["azureActiveDirectory"]["validation"]["defaultAuthorizationPolicy"]["allowedPrincipals"]
        self.assertEqual(list(ids), native["identities"])
        values = {item["name"]: item.get("value") for item in result.patch["properties"]["template"]["containers"][0]["env"]}
        self.assertEqual(",".join(ids), values["Intelliman__WhatsAppOnboarding__Test__HostedAccess__OperatorPrincipals"])
        self.assertNotIn(PRINCIPAL, repr(result.summary()))

    def test_stopped_existing_operator_missing_host_filter_gets_exact_config_repair(self):
        model, app, auth, rev, env = upgrade()
        operator = app["properties"]["template"]["containers"][0]
        operator["env"] = [row for row in operator["env"] if row["name"] != "AllowedHosts"]
        result = plan(app, auth, rev, env, {}, model, BOOTSTRAP, reader_catalog=True)
        values = {row["name"]: row.get("value") for row in result.patch["properties"]["template"]["containers"][0]["env"]}
        self.assertEqual("localhost;127.0.0.1;[::1];" + result.host, values["AllowedHosts"])
        self.assertFalse(result.needs_secret)
        self.assertFalse(result.needs_native_policy)
        self.assertEqual(IMAGE, result.patch["properties"]["template"]["containers"][0]["image"])

    def test_bound_stable_domain_is_selected_and_preserved_across_stopped_image_install(self):
        for stage in ("TEST", "PROD"):
            model, app, auth, rev, env = upgrade(stage)
            ingress = app["properties"]["configuration"]["ingress"]
            default = ingress["fqdn"]
            alias = PERMANENT_HOSTS[stage]
            binding = {"name": alias, "bindingType": "SniEnabled", "certificateId": model.environment_id + "/managedCertificates/fixture"}
            ingress["customDomains"] = [binding]
            result = plan(app, auth, rev, env, {}, model, BOOTSTRAP, reader_catalog=True)
            self.assertEqual(alias, result.host)
            self.assertTrue(result.needs_native_policy)
            self.assertEqual(["https://" + alias], result.policy["properties"]["login"]["allowedExternalRedirectUrls"])
            self.assertNotIn("configuration", result.patch["properties"])
            self.assertEqual([binding], ingress["customDomains"])
            values = {row["name"]: row.get("value") for row in result.patch["properties"]["template"]["containers"][0]["env"]}
            self.assertEqual("localhost;127.0.0.1;[::1];" + alias, values["AllowedHosts"])
            self.assertEqual(alias, values["Intelliman__WhatsAppOnboarding__" + stage.title() + "__HostedAccess__Host"])
            p = app["properties"]
            self.assertEqual(default, p["configuration"]["ingress"]["fqdn"])
            p["template"].update(result.patch["properties"]["template"])
            repaired = {"id": model.app_id + "/authConfigs/current", **result.policy}
            rev[0]["properties"]["template"] = copy.deepcopy(app["properties"]["template"])
            self.assertEqual({}, plan(app, repaired, rev, env, {}, model, BOOTSTRAP, reader_catalog=True).patch)

    def test_missing_same_stage_cookie_origin_is_a_stopped_auth_only_repair(self):
        model, app, auth, rev, env = upgrade()
        existing = copy.deepcopy(app)
        auth["properties"]["login"].pop("allowedExternalRedirectUrls")
        wanted = plan(app, auth, rev, env, {}, model, BOOTSTRAP, reader_catalog=True)
        self.assertTrue(wanted.needs_native_policy)
        self.assertEqual(existing, app)
        self.assertEqual(["https://" + wanted.host], wanted.policy["properties"]["login"]["allowedExternalRedirectUrls"])
        repaired = {"id": model.app_id + "/authConfigs/current", **wanted.policy}
        after = plan(app, repaired, rev, env, {}, model, BOOTSTRAP, reader_catalog=True)
        self.assertEqual({}, after.patch)
        self.assertFalse(after.needs_native_policy)
        for value in (["https://intelliman.niobium.co.nz"], ["https://foreign.invalid"], ["*"]):
            auth["properties"]["login"]["allowedExternalRedirectUrls"] = value
            with self.assertRaises(ValueError):
                plan(app, auth, rev, env, {}, model, BOOTSTRAP, reader_catalog=True)

    def test_already_installed_stopped_is_noop_not_repeat_patch(self):
        model, app, auth, rev, env = upgrade()
        result = plan(app, auth, rev, env, {}, model, BOOTSTRAP, reader_catalog=True)
        self.assertEqual({}, result.patch)
        self.assertFalse(result.needs_secret)
        self.assertFalse(result.needs_native_policy)
        self.assertFalse(result.summary()["operatorPatchPrepared"])

    def test_unverified_source_context_or_active_lease_or_wrong_mount_cannot_plan(self):
        for fault in ("active", "lease", "mount", "port", "auth", "wrongenv", "bootstrap", "otheridentity"):
            model, app, auth, rev, env = upgrade()
            tags = {}
            bootstrap = BOOTSTRAP
            if fault == "active":
                app["properties"]["runningStatus"] = "Running"
                rev[0]["properties"]["replicas"] = 1
            elif fault == "lease":
                tags["intelliman-operator-owner"] = "fixture"
            elif fault == "mount":
                app["properties"]["template"]["volumes"][0]["storageName"] = "foreign"
            elif fault == "port":
                app["properties"]["configuration"]["ingress"]["targetPort"] = 3108
            elif fault == "auth":
                auth["properties"]["platform"]["enabled"] = False
            elif fault == "wrongenv":
                env["id"] = env["id"].replace("-test", "-prod")
            elif fault == "bootstrap":
                bootstrap = "unverified"
            elif fault == "otheridentity":
                app["identity"]["userAssignedIdentities"]["/other"] = {"clientId": CLIENT}
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                plan(app, auth, rev, env, tags, model, bootstrap, reader_catalog=True)

    def test_page_only_install_without_reader_grant_does_not_claim_reader_scope(self):
        model, app, auth, rev, env = upgrade(reader=False)
        result = plan(app, auth, rev, env, {}, model, BOOTSTRAP, reader_catalog=False)
        self.assertEqual({}, result.patch)
        # Adding reader capability later requires a new verified plan, not an
        # implicit role change.
        with_reader = plan(app, auth, rev, env, {}, model, BOOTSTRAP, reader_catalog=True)
        self.assertTrue(with_reader.patch)
        self.assertFalse(with_reader.needs_secret)
        self.assertFalse(with_reader.needs_native_policy)


    def test_exact_verified_legacy_to_common_is_one_stopped_custody_preserving_patch(self):
        for stage in ("TEST","PROD"):
            old, app, auth, rev, env = upgrade(stage)
            target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"f"*64,
                           schema=COMMON,configured_stable_host=old.stable_host)
            op=app["properties"]["template"]["containers"][0]
            historic='{"fixture": {"ordered":[1,2]}}'
            if not any(x["name"]==old.prefix+"LegacyLinksJson" for x in op["env"]):
                op["env"].append({"name":old.prefix+"LegacyLinksJson","value":historic})
            old_env=exact_env(op)
            historic=old_env[old.prefix+"LegacyLinksJson"]["value"]
            rev[0]["properties"]["template"] = copy.deepcopy(app["properties"]["template"])
            original=copy.deepcopy(app)
            result=plan(app,auth,rev,env,{},target,BOOTSTRAP,reader_catalog=True,current_model=old)
            self.assertEqual(original,app)
            self.assertFalse(result.needs_native_policy)
            self.assertFalse(result.needs_secret)
            template=result.patch["properties"]["template"]
            self.assertNotIn("volumes",template)
            self.assertEqual(original["properties"]["template"]["containers"][1]["volumeMounts"],template["containers"][1]["volumeMounts"])
            new=exact_env(template["containers"][0]);self.assertEqual(target.server_image,template["containers"][0]["image"])
            self.assertFalse(any(k.startswith(old.prefix) for k in new))
            self.assertEqual(historic,new[PREFIX+"LegacyLinksJson"]["value"])
            self.assertEqual(old_env[old.prefix+"TableEndpoint"]["value"],new[PREFIX+"TableEndpoint"]["value"])
            for key in ("OperatorKey","RuntimeKey"):
                self.assertEqual(old_env[old.prefix+key]["secretRef"],new[PREFIX+key]["secretRef"])
                self.assertNotIn("value",new[PREFIX+key])
            after=copy.deepcopy(app);props=after["properties"]
            props["template"].update(template)
            self.assertEqual(app["properties"]["configuration"]["ingress"], props["configuration"]["ingress"])
            self.assertNotIn("configuration", result.patch["properties"])
            rev[0]["properties"]["template"] = copy.deepcopy(props["template"])
            self.assertTrue(validate(after,auth,rev,target,stopped=True)["nativeAuthenticationVerified"])
            self.assertEqual({},plan(after,auth,rev,env,{},target,BOOTSTRAP,reader_catalog=True,current_model=target).patch)
            with self.assertRaises(ValueError):plan(after,auth,rev,env,{},old,BOOTSTRAP,reader_catalog=True,current_model=target)
            with self.assertRaises(ValueError):plan(app,auth,rev,env,{},target,BOOTSTRAP,reader_catalog=True)
            with self.assertRaises(ValueError):plan(app,auth,rev,env,{},target,BOOTSTRAP,reader_catalog=True,current_model=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"9"*64))


    def test_verified_prior_same_schema_must_match_real_active_revision(self):
        for stage in ("TEST","PROD"):
            old,app,auth,rev,env=upgrade(stage)
            target=replace(old,server_image="docker.io/niobiumnz/intelliman@sha256:"+"f"*64)
            self.assertTrue(plan(app,auth,rev,env,{},target,BOOTSTRAP,reader_catalog=True,current_model=old).patch)
            for changed in ("image","environment","replica","latest","missing-ingress"):
                altered=copy.deepcopy(app);actual=copy.deepcopy(rev)
                if changed=="image":
                    actual[0]["properties"]["template"]["containers"][0]["image"]=target.server_image
                elif changed=="environment":
                    actual[0]["properties"]["template"]["containers"][0]["env"].append({"name":"Intelliman__Relay__Enabled","value":"true"})
                elif changed=="replica":
                    actual[0]["properties"]["replicas"]=1
                elif changed=="latest":
                    altered["properties"]["latestRevisionName"]=target.name+"--other"
                else:
                    altered["properties"]["configuration"]["ingress"]=None
                with self.subTest(stage=stage,changed=changed),self.assertRaises(ValueError):
                    plan(altered,auth,actual,env,{},target,BOOTSTRAP,reader_catalog=True,current_model=old)

    def test_structured_legacy_settings_preserved_without_packed_mixing(self):
        old,app,auth,rev,env=upgrade()
        target=replace(old,schema=COMMON,configured_stable_host=old.stable_host,
                       server_image="docker.io/niobiumnz/intelliman@sha256:"+"e"*64)
        operator=app["properties"]["template"]["containers"][0]
        operator["env"]=[item for item in operator["env"] if item["name"]!=old.prefix+"LegacyLinksJson"]
        pairs={"LegacyLinks__old-sender__VerifiedAtUtc":"2026-12-22T00:00:00.0000000+00:00",
               "LegacyLinks__old-sender__GroupAliases__0":"LegacyNews"}
        for key,val in pairs.items():operator["env"].append({"name":old.prefix+key,"value":val})
        rev[0]["properties"]["template"]=copy.deepcopy(app["properties"]["template"])
        result=plan(app,auth,rev,env,{},target,BOOTSTRAP,reader_catalog=True,current_model=old)
        new=exact_env(result.patch["properties"]["template"]["containers"][0])
        for key,val in pairs.items():self.assertEqual(val,new[PREFIX+key]["value"])
        operator["env"].append({"name":old.prefix+"LegacyLinksJson","value":"{}"})
        rev[0]["properties"]["template"]=copy.deepcopy(app["properties"]["template"])
        with self.assertRaises(ValueError):plan(app,auth,rev,env,{},target,BOOTSTRAP,reader_catalog=True,current_model=old)


if __name__ == "__main__":
    unittest.main()
